"""WS Screen Recorder —— Windows 10 本机录屏工具主程序。"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from winapi import enable_dpi_awareness

enable_dpi_awareness()

import keyboard
import pystray
from PIL import Image, ImageDraw

from config import LOG_DIR, find_ffmpeg, load_config, save_config
from corner_marks import CornerMarks
from countdown import CountdownOverlay
from recorder import RecordError, ScreenRecorder
from region_selector import RegionSelector
from winapi import clamp_region, list_windows, virtual_screen, window_rect

TITLE = "WS Screen Recorder"
MODES = ("全屏", "自定义区域", "指定窗口")
FPS_OPTIONS = (15, 24, 30, 60)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.rec = ScreenRecorder(
            find_ffmpeg(self.cfg), log_dir=str(LOG_DIR), on_error=self._on_recorder_error
        )
        self.windows: list[dict] = []
        self.selected_hwnd: int | None = None
        self.tray: pystray.Icon | None = None
        self.float_bar: tk.Toplevel | None = None
        self.timer_label: tk.Label | None = None
        self.status_var = tk.StringVar(value="就绪")
        self.timer_var = tk.StringVar(value="00:00")
        self.mode_var = tk.StringVar(value=self.cfg.get("mode", "region"))
        self.fps_var = tk.StringVar(value=str(self.cfg.get("fps", 30)))
        self.out_var = tk.StringVar(value=self.cfg.get("output_dir", ""))
        self.hide_var = tk.BooleanVar(value=bool(self.cfg.get("hide_on_record", True)))
        self.corner_var = tk.BooleanVar(value=bool(self.cfg.get("show_corner_marks", True)))
        self.mouse_var = tk.BooleanVar(value=bool(self.cfg.get("show_mouse_cursor", True)))
        self._corner: CornerMarks | None = None
        self._rec_mode = "全屏"
        self._hidden_by_record = False
        self._last_tray_sec = -1
        self._bar_state = "expanded"
        self._bar_y = 0
        self._bar_geom: dict = {}
        self._bar_anim: str | None = None
        self._bar_leave_after: str | None = None
        self._countdown = 0
        self._pending_start: tuple[dict, Path] | None = None
        self._overlay: CountdownOverlay | None = None
        self._drag = {"x": 0, "y": 0}

        self._build_ui()
        self._setup_hotkeys()
        self._setup_tray()
        self.root.after(200, self._tick)
        self.root.after(100, self._warmup_ffmpeg)

    def _warmup_ffmpeg(self) -> None:
        """后台预热 FFmpeg，消除首次点录制时的冷启动延迟（慢盘上可达十几秒）。"""
        def worker() -> None:
            try:
                tmp = Path(tempfile.gettempdir()) / "ws-screen-recorder-warmup.mp4"
                rec = ScreenRecorder(find_ffmpeg(self.cfg), log_dir=str(LOG_DIR))
                rec.start({"left": 0, "top": 0, "width": 64, "height": 48}, 15, str(tmp))
                time.sleep(0.4)
                rec.stop()
                try:
                    tmp.unlink()
                except OSError:
                    pass
            except Exception:
                pass  # 预热失败不影响正常录制

        threading.Thread(target=worker, daemon=True, name="warmup").start()

    # ---------------- UI ----------------

    def _build_ui(self) -> None:
        root = self.root
        root.title(TITLE)
        root.geometry("640x650")
        root.minsize(580, 560)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        style = ttk.Style()
        style.configure("TButton", font=("Microsoft YaHei UI", 10), padding=5)
        style.configure("TLabel", font=("Microsoft YaHei UI", 10))
        style.configure("TLabelframe.Label", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Big.TButton", font=("Microsoft YaHei UI", 12, "bold"), padding=10)

        main = ttk.Frame(root, padding=16)
        main.pack(fill="both", expand=True)

        head = ttk.Frame(main)
        head.pack(fill="x", pady=(0, 14))
        ttk.Label(head, text="WS Screen Recorder", font=("Microsoft YaHei UI", 17, "bold")).pack(anchor="w")
        ttk.Label(head, text="Windows 本机录屏 · MP4 / H.264 · 无需安装环境",
                  foreground="#64748b").pack(anchor="w", pady=(2, 0))

        scope = ttk.LabelFrame(main, text="录制范围", padding=12)
        scope.pack(fill="x", pady=(0, 10))
        row0 = ttk.Frame(scope)
        row0.pack(fill="x")
        ttk.Label(row0, text="模式").pack(side="left")
        mode_combo = ttk.Combobox(row0, textvariable=self.mode_var, values=MODES,
                                  state="readonly", width=16)
        mode_combo.pack(side="left", padx=(8, 0))
        mode_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_mode_change())

        self.region_row = ttk.Frame(scope)
        self.region_row.pack(fill="x", pady=(10, 0))
        ttk.Label(self.region_row, text="区域", width=4).pack(side="left")
        self.region_label = ttk.Label(self.region_row, foreground="#475569")
        self.region_label.pack(side="left", padx=(6, 0))
        ttk.Button(self.region_row, text="重新框选", command=self._choose_region).pack(side="right")

        self.window_row = ttk.Frame(scope)
        self.window_row.pack(fill="x", pady=(10, 0))
        ttk.Label(self.window_row, text="窗口", width=4).pack(side="left")
        self.window_combo = ttk.Combobox(self.window_row, values=[], state="readonly", width=46)
        self.window_combo.pack(side="left", padx=(6, 0))
        self.window_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_window_selected())
        ttk.Button(self.window_row, text="刷新", command=self._refresh_windows, width=8).pack(side="right")

        settings = ttk.LabelFrame(main, text="录制设置", padding=12)
        settings.pack(fill="x", pady=(0, 10))
        row1 = ttk.Frame(settings)
        row1.pack(fill="x")
        ttk.Label(row1, text="帧率").pack(side="left")
        fps_combo = ttk.Combobox(row1, textvariable=self.fps_var,
                                 values=[str(v) for v in FPS_OPTIONS], state="readonly", width=6)
        fps_combo.pack(side="left", padx=(8, 0))
        ttk.Label(row1, text="fps").pack(side="left", padx=(4, 0))

        row2 = ttk.Frame(settings)
        row2.pack(fill="x", pady=(10, 0))
        ttk.Label(row2, text="保存目录").pack(side="left")
        entry = ttk.Entry(row2, textvariable=self.out_var)
        entry.pack(side="left", fill="x", expand=True, padx=(8, 6))
        ttk.Button(row2, text="浏览", command=self._browse_output, width=7).pack(side="left")
        ttk.Button(row2, text="打开", command=self._open_output, width=7).pack(side="left", padx=(4, 0))

        row3 = ttk.Frame(settings)
        row3.pack(fill="x", pady=(10, 0))
        ttk.Checkbutton(
            row3, text="录制时隐藏本窗口（像微信截图那样，用热键 / 托盘控制）",
            variable=self.hide_var, command=self._on_hide_toggle,
        ).pack(anchor="w")

        row4 = ttk.Frame(settings)
        row4.pack(fill="x", pady=(6, 0))
        ttk.Checkbutton(
            row4, text="区域录制时显示四角定位线（只在屏幕显示，不录进视频）",
            variable=self.corner_var, command=self._on_corner_toggle,
        ).pack(anchor="w")
        ttk.Checkbutton(
            row4, text="录制时显示鼠标（含点击高亮，会录进视频）",
            variable=self.mouse_var, command=self._on_mouse_toggle,
        ).pack(anchor="w", pady=(2, 0))

        action = ttk.LabelFrame(main, text="录制控制", padding=12)
        action.pack(fill="both", expand=True)
        self.start_btn = ttk.Button(action, text="开始录制", style="Big.TButton",
                                    command=self.toggle_record)
        self.start_btn.pack(fill="x")

        info = ttk.Frame(action)
        info.pack(fill="x", pady=(12, 0))
        ttk.Label(info, textvariable=self.status_var).pack(side="left")
        ttk.Label(info, textvariable=self.timer_var, font=("Consolas", 13),
                  foreground="#0f6e56").pack(side="right")

        hint = ttk.Frame(action)
        hint.pack(fill="x", pady=(10, 0))
        hk = self.cfg["hotkeys"]
        ttk.Label(hint, text=f"全局热键：{hk['toggle']} 开始/结束 · {hk['pause']} 暂停/继续",
                  foreground="#64748b").pack(anchor="w")
        ttk.Label(hint, text=f"FFmpeg：{find_ffmpeg(self.cfg)}", foreground="#94a3b8",
                  font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(4, 0))

        self._on_mode_change()
        self._refresh_region_label()

    def _on_mode_change(self) -> None:
        mode = self.mode_var.get()
        # 兼容历史配置里残留的英文值
        aliases = {"region": "自定义区域", "fullscreen": "全屏",
                   "full": "全屏", "window": "指定窗口"}
        if mode in aliases:
            mode = aliases[mode]
            self.mode_var.set(mode)
        region_state = "normal" if mode == "自定义区域" else "disabled"
        window_state = "normal" if mode == "指定窗口" else "disabled"
        for child in self.region_row.winfo_children():
            try:
                child.configure(state=region_state)
            except tk.TclError:
                pass
        for child in self.window_row.winfo_children():
            try:
                child.configure(state=window_state)
            except tk.TclError:
                pass
        if mode == "指定窗口" and not self.windows:
            self._refresh_windows()
        self.cfg["mode"] = mode
        self._persist()

    def _on_hide_toggle(self) -> None:
        self.cfg["hide_on_record"] = bool(self.hide_var.get())
        self._persist()

    def _on_corner_toggle(self) -> None:
        self.cfg["show_corner_marks"] = bool(self.corner_var.get())
        self._persist()

    def _on_mouse_toggle(self) -> None:
        self.cfg["show_mouse_cursor"] = bool(self.mouse_var.get())
        self._persist()

    def _refresh_region_label(self) -> None:
        region = self.cfg.get("region")
        if region:
            text = f"{region['width']} × {region['height']}  @  ({region['left']}, {region['top']})"
        else:
            text = "未选择，开始前会自动提示框选"
        self.region_label.config(text=text)

    def _refresh_windows(self) -> None:
        self.windows = list_windows()
        self.window_combo.config(values=[w["title"] for w in self.windows])
        self.selected_hwnd = None
        if self.windows:
            self.window_combo.current(0)
            self._on_window_selected()

    def _on_window_selected(self) -> None:
        idx = self.window_combo.current()
        self.selected_hwnd = self.windows[idx]["hwnd"] if 0 <= idx < len(self.windows) else None

    def _choose_region(self) -> None:
        region = RegionSelector(self.root).pick()
        if region:
            self.cfg["region"] = region
            self._persist()
            self._refresh_region_label()
            self.status_var.set("区域已更新")

    def _browse_output(self) -> None:
        folder = filedialog.askdirectory(initialdir=self.out_var.get() or None)
        if folder:
            self.out_var.set(folder)
            self.cfg["output_dir"] = folder
            self._persist()

    def _open_output(self) -> None:
        folder = Path(self.out_var.get())
        if folder.is_dir():
            subprocess.run(["explorer", str(folder)], check=False)
        else:
            messagebox.showinfo("提示", "保存目录尚不存在")

    # ---------------- 录制流程 ----------------

    def toggle_record(self) -> None:
        if self.rec.running or self._countdown > 0:
            self._cancel_countdown()
            self.stop_record()
        else:
            self.start_record()

    def start_record(self) -> None:
        if self.rec.running:
            return
        mode = self.mode_var.get()
        self._rec_mode = mode
        region = None
        if mode == "全屏":
            vx, vy, vw, vh = virtual_screen()
            region = {"left": vx, "top": vy, "width": vw, "height": vh}
        elif mode == "自定义区域":
            region = self.cfg.get("region")
            if not region:
                self._choose_region()
                region = self.cfg.get("region")
            if not region:
                self.status_var.set("已取消录制")
                return
        else:
            if self.selected_hwnd is None:
                messagebox.showwarning("提示", "请先选择一个窗口")
                return
            region = window_rect(self.selected_hwnd)
            if not region:
                messagebox.showwarning("提示", "窗口已关闭，请刷新后重试")
                return

        try:
            region = clamp_region(region)
        except ValueError as exc:
            messagebox.showwarning("区域无效", str(exc))
            return

        folder = Path(self.out_var.get().strip() or str(Path.home() / "Videos"))
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            messagebox.showerror("错误", f"无法创建保存目录：{exc}")
            return
        output = folder / time.strftime("录屏_%Y%m%d_%H%M%S.mp4")

        self.cfg["fps"] = int(self.fps_var.get())
        self.cfg["output_dir"] = str(folder)
        self._persist()

        self._pending_start = (region, output)
        self._countdown = 3
        self.start_btn.config(state="disabled", text="准备中…")
        self._overlay = CountdownOverlay(self.root, seconds=3)
        self._overlay.show(self._begin_record)

    def _show_corner(self, region: dict) -> None:
        """区域/窗口录制时显示四角定位线；全屏不显示，用户关闭也不显示。"""
        self._hide_corner()
        if self._rec_mode == "全屏" or not self.corner_var.get():
            return
        try:
            self._corner = CornerMarks(self.root, region)
            self._corner.show()
        except Exception:
            self._corner = None

    def _hide_corner(self) -> None:
        if self._corner is not None:
            try:
                self._corner.hide()
            except Exception:
                pass
            self._corner = None

    def _begin_record(self) -> None:
        """倒计时结束后真正开始抓帧（主线程）。"""
        self._countdown = 0
        self._overlay = None
        if not self._pending_start:
            return
        region, output = self._pending_start
        self._pending_start = None
        try:
            self.rec.start(region, int(self.fps_var.get()), str(output),
                           show_cursor=bool(self.mouse_var.get()))
        except RecordError as exc:
            messagebox.showerror("无法开始录制", str(exc))
            self.start_btn.config(state="normal", text="开始录制")
            self.status_var.set("启动失败")
            return
        self._show_corner(region)
        self.start_btn.config(state="normal", text="结束录制")
        self.status_var.set(f"录制中 → {output.name}")
        self._last_tray_sec = -1
        self._set_tray_recording(True)
        if self.hide_var.get():
            # 像微信截图：本窗口隐藏，悬浮条收起到屏幕顶端只露一条边
            # 鼠标移到边上会快速滑出，移开后自动收回
            self.root.withdraw()
            self._hidden_by_record = True
            self._set_tray_title("录制中 · 00:00（Ctrl+Alt+R 结束）")
            self._show_float_bar(collapsed=True)
        else:
            self._show_float_bar()

    def _cancel_countdown(self) -> None:
        self._countdown = 0
        self._pending_start = None
        self._hide_corner()
        if self._overlay is not None:
            self._overlay.cancel()
            self._overlay = None
        self.start_btn.config(state="normal", text="开始录制")

    def stop_record(self) -> None:
        if not self.rec.running:
            return
        self.status_var.set("正在编码收尾，请稍候…")
        threading.Thread(target=self._stop_worker, daemon=True).start()

    def _stop_worker(self) -> None:
        rc, err = self.rec.stop()
        path = self.rec.output_path

        def done() -> None:
            self.start_btn.config(text="开始录制")
            self._hide_corner()
            self._restore_window()
            self._hide_float_bar()
            self._set_tray_recording(False)
            self._set_tray_title(TITLE)
            if rc == 0 and Path(path).is_file():
                self.status_var.set(f"已保存：{path}")
                if messagebox.askyesno("录制完成", f"文件已保存：\n{path}\n\n打开所在文件夹？"):
                    subprocess.run(["explorer", "/select,", path], check=False)
            else:
                self.status_var.set("录制失败")
                messagebox.showerror("录制失败", err or f"FFmpeg 返回码 {rc}，请查看日志目录")

        self.root.after(0, done)

    def toggle_pause(self) -> None:
        paused = self.rec.toggle_pause()
        if not self.rec.running:
            return
        self.status_var.set("已暂停" if paused else "录制中")
        if self.float_bar is not None and self.float_bar.winfo_exists():
            for child in self.float_bar.winfo_children():
                if isinstance(child, tk.Button) and child.cget("text") in ("暂停", "继续"):
                    child.config(text="继续" if paused else "暂停")

    def _on_recorder_error(self, msg: str) -> None:
        self.root.after(0, lambda: messagebox.showerror("录制出错", msg))

    # ---------------- 悬浮控制条 ----------------

    BAR_W, BAR_H, BAR_PEEK = 340, 46, 12

    def _show_float_bar(self, collapsed: bool = False) -> None:
        if self.float_bar is not None and self.float_bar.winfo_exists():
            return
        bar = tk.Toplevel(self.root)
        self.float_bar = bar
        bar.overrideredirect(True)
        bar.attributes("-topmost", True)
        bar.configure(bg="#1e293b")
        vx, vy, vw, vh = virtual_screen()
        w, h, peek = self.BAR_W, self.BAR_H, self.BAR_PEEK
        x = vx + vw // 2 - w // 2
        expanded_y = vy + 4
        collapsed_y = vy - (h - peek)
        self._bar_geom = {"x": x, "expanded_y": expanded_y, "collapsed_y": collapsed_y,
                          "w": w, "h": h}

        # 底部一小截亮色把手：收起后露在屏幕顶端的就是它
        handle = tk.Frame(bar, bg="#38bdf8", height=3)
        handle.pack(side="bottom", fill="x")

        grip = tk.Label(bar, text="||", bg="#1e293b", fg="#94a3b8", cursor="fleur")
        grip.pack(side="left", padx=(10, 4))
        self.timer_label = tk.Label(bar, text="00:00", bg="#1e293b", fg="#f8fafc",
                                    font=("Consolas", 13))
        self.timer_label.pack(side="left", padx=6)
        tk.Button(bar, text="暂停", bg="#334155", fg="#f8fafc", bd=0, width=7,
                  command=lambda: self.root.after(0, self.toggle_pause)).pack(side="left", padx=3)
        tk.Button(bar, text="结束", bg="#b91c1c", fg="#ffffff", bd=0, width=7,
                  command=lambda: self.root.after(0, self.stop_record)).pack(side="left", padx=3)

        grip.bind("<ButtonPress-1>", self._bar_down)
        grip.bind("<B1-Motion>", self._bar_move)
        # 鼠标碰到露出的边缘就滑出；离开后自动收回（仅隐藏模式）
        bar.bind("<Enter>", self._bar_enter)
        bar.bind("<Leave>", self._bar_leave)

        if collapsed:
            self._bar_state = "collapsed"
            self._bar_y = collapsed_y
        else:
            self._bar_state = "expanded"
            self._bar_y = expanded_y
        bar.geometry(f"{w}x{h}+{x}+{self._bar_y}")

    def _bar_enter(self, _event=None) -> None:
        if self._bar_state == "collapsed":
            self._animate_bar(True)

    def _bar_leave(self, _event=None) -> None:
        if not self._hidden_by_record or self._bar_state != "expanded":
            return
        if self._bar_leave_after is not None:
            try:
                self.root.after_cancel(self._bar_leave_after)
            except tk.TclError:
                pass
        # 稍等一下再收，避免鼠标只是短暂划过
        self._bar_leave_after = self.root.after(500, self._bar_leave_check)

    def _bar_leave_check(self) -> None:
        self._bar_leave_after = None
        bar = self.float_bar
        if bar is None or not bar.winfo_exists() or self._bar_state != "expanded":
            return
        # 指针又回到条上就不收
        try:
            x, y = self.root.winfo_pointerxy()
            under = bar.winfo_containing(x, y)
            if under is not None:
                return
        except Exception:
            pass
        self._animate_bar(False)

    def _animate_bar(self, expand: bool) -> None:
        bar = self.float_bar
        if bar is None or not bar.winfo_exists():
            return
        if self._bar_anim is not None:
            try:
                self.root.after_cancel(self._bar_anim)
            except tk.TclError:
                pass
            self._bar_anim = None
        g = self._bar_geom
        if not g:
            return
        start = self._bar_y
        target = g["expanded_y"] if expand else g["collapsed_y"]
        steps, delay = 8, 18  # ~144ms，快速收放
        self._bar_state = "animating"

        def frame(i: int) -> None:
            self._bar_anim = None
            if self.float_bar is not bar or not bar.winfo_exists():
                return
            y = start + (target - start) * (i + 1) / steps
            self._bar_y = int(round(y))
            bar.geometry(f"{g['w']}x{g['h']}+{g['x']}+{self._bar_y}")
            if i + 1 < steps:
                self._bar_anim = self.root.after(delay, lambda: frame(i + 1))
            else:
                self._bar_state = "expanded" if expand else "collapsed"
                # 收回后指针若还停在露出的边上，立刻再滑出
                if not expand and self._hidden_by_record:
                    try:
                        px, py = self.root.winfo_pointerxy()
                        if bar.winfo_containing(px, py) is not None:
                            self.root.after(60, lambda: self._animate_bar(True))
                    except Exception:
                        pass

        frame(0)

    def _bar_down(self, event) -> None:
        self._drag["x"] = event.x_root - self.float_bar.winfo_x()
        self._drag["y"] = event.y_root - self.float_bar.winfo_y()

    def _bar_move(self, event) -> None:
        self.float_bar.geometry(
            f"+{event.x_root - self._drag['x']}+{event.y_root - self._drag['y']}"
        )

    def _hide_float_bar(self) -> None:
        for key in ("_bar_anim", "_bar_leave_after"):
            after_id = getattr(self, key, None)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, key, None)
        if self.float_bar is not None and self.float_bar.winfo_exists():
            self.float_bar.destroy()
        self.float_bar = None
        self.timer_label = None
        self._bar_state = "expanded"
        self._bar_geom = {}

    def _tick(self) -> None:
        if self.rec.running:
            secs = int(self.rec.elapsed())
            text = f"{secs // 60:02d}:{secs % 60:02d}"
            self.timer_var.set(text)
            if self.timer_label is not None and self.timer_label.winfo_exists():
                self.timer_label.config(text=text)
            if self._hidden_by_record and secs != self._last_tray_sec:
                self._last_tray_sec = secs
                self._set_tray_title(f"录制中 · {text}（Ctrl+Alt+R 结束）")
        self.root.after(200, self._tick)

    def _set_tray_title(self, title: str) -> None:
        if self.tray is None:
            return
        try:
            self.tray.title = title
        except Exception:
            pass

    def _restore_window(self) -> None:
        if self._hidden_by_record:
            self._hidden_by_record = False
            try:
                self.root.deiconify()
                self.root.lift()
            except tk.TclError:
                pass
        self._last_tray_sec = -1

    # ---------------- 托盘 / 热键 / 退出 ----------------

    def _tray_icon_image(self, recording: bool = False) -> Image.Image:
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        color = (185, 28, 28, 255) if recording else (71, 85, 105, 255)
        draw.ellipse((6, 6, 58, 58), fill=color)
        draw.rounded_rectangle((23, 20, 41, 44), radius=4, fill=(255, 255, 255, 255))
        return img

    def _setup_tray(self) -> None:
        menu = pystray.Menu(
            pystray.MenuItem("显示主窗口", lambda *_: self.root.after(0, self._tray_show)),
            pystray.MenuItem("开始 / 结束录制", lambda *_: self.root.after(0, self.toggle_record)),
            pystray.MenuItem("暂停 / 继续", lambda *_: self.root.after(0, self.toggle_pause)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", lambda *_: self.root.after(0, self.quit_app)),
        )
        try:
            self.tray = pystray.Icon("ws-screen-recorder", self._tray_icon_image(), TITLE, menu)
            threading.Thread(target=self.tray.run, daemon=True).start()
        except Exception as exc:
            print("托盘启动失败（不影响录制）：", exc)

    def _tray_show(self) -> None:
        # 录制中隐藏窗口时，不允许托盘菜单把它喊回来污染画面
        if self._hidden_by_record:
            return
        try:
            self.root.deiconify()
            self.root.lift()
        except tk.TclError:
            pass

    def _set_tray_recording(self, recording: bool) -> None:
        if self.tray is not None:
            try:
                self.tray.icon = self._tray_icon_image(recording)
            except Exception:
                pass

    def _setup_hotkeys(self) -> None:
        hk = self.cfg["hotkeys"]
        keyboard.add_hotkey(hk["toggle"], lambda: self._ui_action(self.toggle_record))
        keyboard.add_hotkey(hk["pause"], lambda: self._ui_action(self.toggle_pause))

    def _ui_action(self, action) -> None:
        try:
            if self.root.focus_get().winfo_class() in ("Entry", "TEntry", "Combobox"):
                return
        except Exception:
            pass
        self.root.after(0, action)

    def _persist(self) -> None:
        save_config(self.cfg)

    def _on_close(self) -> None:
        if self.rec.running and not messagebox.askokcancel("退出", "正在录制，确定结束并退出吗？"):
            return
        self.quit_app()

    def quit_app(self) -> None:
        if self._overlay is not None:
            self._overlay.cancel()
            self._overlay = None
        self._hide_corner()
        if self.rec.running:
            self.rec.stop()
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
        self._persist()
        self.root.destroy()


def selftest() -> int:
    """无界面自检：用内嵌 FFmpeg 录 2 秒小区域，结果写到临时文件。"""
    result = Path(tempfile.gettempdir()) / "ws-screen-recorder-selftest.txt"
    video = Path(tempfile.gettempdir()) / "ws-screen-recorder-selftest.mp4"
    try:
        rec = ScreenRecorder(find_ffmpeg(), log_dir=str(LOG_DIR))
        rec.start({"left": 0, "top": 0, "width": 320, "height": 240}, 15, str(video))
        time.sleep(2)
        rc, err = rec.stop()
        size = video.stat().st_size if video.is_file() else 0
        ok = rc == 0 and size > 1000
        msg = f"{'OK' if ok else 'FAIL'} | ffmpeg={find_ffmpeg()} | rc={rc} | size={size} | err={err}"
    except Exception as exc:
        ok = False
        msg = f"FAIL | {exc}"
    result.write_text(msg, encoding="utf-8")
    return 0 if ok else 1


def main() -> None:
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
