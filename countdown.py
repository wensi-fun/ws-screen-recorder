"""全屏倒计时覆盖层：屏幕正中大字 3 → 2 → 1 → 消失。"""
from __future__ import annotations

import tkinter as tk

from winapi import virtual_screen


class CountdownOverlay:
    """覆盖整个虚拟桌面的半透明层，中央显示大号倒计时数字。"""

    def __init__(self, root: tk.Tk, seconds: int = 3):
        self.root = root
        self.seconds = seconds
        self.count = seconds
        self._after: str | None = None
        self.win: tk.Toplevel | None = None
        self.label: tk.Label | None = None

    def show(self, on_done) -> None:
        """显示倒计时；on_done 在数字消失后于主线程调用。"""
        self.on_done = on_done
        vx, vy, vw, vh = virtual_screen()
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        # 开灯模式：浅色半透明遮罩 + 深色数字，醒目但不刺眼
        self.win.configure(bg="#f5f7fa")
        try:
            self.win.attributes("-alpha", 0.88)
        except tk.TclError:
            pass
        self.win.geometry(f"{vw}x{vh}+{vx}+{vy}")

        # 数字约为屏幕高度的 1/4，足够醒目又不至于惊吓
        font_size = max(72, int(vh * 0.24))
        self.label = tk.Label(
            self.win,
            text=str(self.seconds),
            font=("Microsoft YaHei UI", font_size, "bold"),
            fg="#1f2937",
            bg="#f5f7fa",
        )
        self.label.place(relx=0.5, rely=0.5, anchor="center")

        self.count = self.seconds
        self._render()
        self._schedule()

    def _render(self) -> None:
        if self.label is not None and self.label.winfo_exists():
            self.label.config(text=str(self.count))

    def _schedule(self) -> None:
        if self.count > 0:
            self.count -= 1
            self._after = self.root.after(1000, self._tick)
        else:
            # 1 消失后再停留一小会儿，然后关闭并开始录制
            self._after = self.root.after(600, self._finish)

    def _tick(self) -> None:
        if self.count > 0:
            self._render()
            self._schedule()
        else:
            # 数字降为 0 时隐藏文字（1 已经消失）
            if self.label is not None and self.label.winfo_exists():
                self.label.config(text="")
            self._schedule()

    def _finish(self) -> None:
        self.hide()
        self.on_done()

    def cancel(self) -> None:
        if self._after is not None:
            try:
                self.root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        self.hide()

    def hide(self) -> None:
        if self.win is not None and self.win.winfo_exists():
            self.win.destroy()
        self.win = None
        self.label = None
