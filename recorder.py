"""屏幕录制核心：mss 抓帧 -> FFmpeg 管道编码 MP4。"""
from __future__ import annotations

import ctypes
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

import mss

from cursor_draw import CursorCompositor

# Windows 下 time.sleep 默认约 15ms 粒度，会导致抓帧循环掉帧、视频时长短于真实时长。
# 提到 1ms 精度，进程退出时由 timeEndPeriod 恢复。
_TIMER_PERIOD_SET = False
try:
    if os.name == "nt":
        ctypes.windll.winmm.timeBeginPeriod(1)
        _TIMER_PERIOD_SET = True
except Exception:
    pass


class RecordError(Exception):
    pass


def even(n: int) -> int:
    """H.264 yuv420p 需要偶数宽高。"""
    return int(n) - (int(n) % 2)


class ScreenRecorder:
    """线程化录制器。所有回调都不在 UI 线程直接执行。"""

    def __init__(
        self,
        ffmpeg_exe: str,
        log_dir: str | None = None,
        on_error: Callable[[str], None] | None = None,
    ):
        self.ffmpeg_exe = ffmpeg_exe
        self.log_dir = Path(log_dir) if log_dir else None
        self.on_error = on_error or (lambda msg: None)

        self._proc: subprocess.Popen | None = None
        self._log_handle = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._lock = threading.Lock()
        self._t0 = 0.0
        self._paused_at = 0.0
        self._paused_total = 0.0
        self._frames = 0
        self.output_path = ""
        self.last_error = ""
        self._show_cursor = False
        self._compositor = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def elapsed(self) -> float:
        """墙钟计时，与帧写入解耦；暂停时长不计入。"""
        if self._t0 == 0.0:
            return 0.0
        end = self._paused_at if self._paused_at else time.perf_counter()
        return max(0.0, end - self._t0 - self._paused_total)

    def frame_count(self) -> int:
        with self._lock:
            return self._frames

    def start(self, region: dict, fps: int, output_path: str,
              show_cursor: bool = False) -> None:
        if self.running:
            raise RecordError("录制已经在进行中")

        w, h = even(region["width"]), even(region["height"])
        if w < 16 or h < 16:
            raise RecordError("录制区域太小，请重新框选")

        self._region = {
            "left": int(region["left"]),
            "top": int(region["top"]),
            "width": w,
            "height": h,
        }
        self.fps = int(fps)
        self.output_path = str(output_path)
        Path(self.output_path).parent.mkdir(parents=True, exist_ok=True)
        self.last_error = ""

        # 鼠标合成：仅在本次录制显式开启时创建，预热/自检不画鼠标
        self._show_cursor = bool(show_cursor)
        if self._show_cursor:
            try:
                self._compositor = CursorCompositor(self._region, w, h)
            except Exception:
                # 合成器初始化失败不能阻断录制，降级为不画鼠标
                self._show_cursor = False
                self._compositor = None

        cmd = [
            self.ffmpeg_exe,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-f", "rawvideo",
            "-pixel_format", "bgra",
            "-video_size", f"{w}x{h}",
            "-framerate", str(self.fps),
            "-i", "pipe:0",
            "-an",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            self.output_path,
        ]

        if self.log_dir:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            self._log_handle = open(
                self.log_dir / f"ffmpeg-{time.strftime('%Y%m%d-%H%M%S')}.log", "wb"
            )
        else:
            self._log_handle = subprocess.DEVNULL

        popen_kwargs = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.DEVNULL,
            "stderr": self._log_handle,
        }
        if os.name == "nt":
            # 隐藏 FFmpeg 的控制台黑窗口；关掉那个窗口等于杀掉编码进程，会 broken pipe
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

        try:
            self._proc = subprocess.Popen(cmd, **popen_kwargs)
        except Exception as exc:
            raise RecordError(f"无法启动 FFmpeg：{exc}") from exc

        self._stop.clear()
        self._paused.clear()
        with self._lock:
            self._frames = 0
        self._t0 = time.perf_counter()
        self._paused_at = 0.0
        self._paused_total = 0.0
        self._thread = threading.Thread(target=self._loop, daemon=True, name="capture")
        self._thread.start()

    def _loop(self) -> None:
        interval = 1.0 / self.fps
        try:
            with mss.mss() as sct:
                # 按绝对时刻排帧。抓帧慢于目标帧率时补写重复帧，
                # 保证「视频时长 == 真实录制时长」，不会出现显示 6 秒视频只有 4 秒。
                next_frame = time.perf_counter()
                while not self._stop.is_set():
                    now = time.perf_counter()
                    due = 0
                    while next_frame <= now:
                        due += 1
                        next_frame += interval
                    if due > 16:  # 长时间卡顿后不疯狂补帧
                        due = 1
                        next_frame = now + interval

                    if self._paused.is_set():
                        # 暂停时不写帧，也不补帧；恢复后重新对齐时间轴
                        next_frame = now + interval
                        time.sleep(min(interval, 0.02))
                        continue

                    if due:
                        # 每个调度点抓一帧真实画面；若落后多个帧位，用这帧补齐
                        frame = sct.grab(self._region)
                        data = frame.bgra
                        if self._show_cursor and self._compositor is not None:
                            try:
                                data = self._compositor.apply(data)
                            except Exception:
                                pass  # 单帧合成失败不能中断录制
                        for _ in range(due):
                            self._proc.stdin.write(data)
                            with self._lock:
                                self._frames += 1

                    sleep_for = next_frame - time.perf_counter()
                    if sleep_for > 0:
                        time.sleep(sleep_for)
        except Exception as exc:
            self.last_error = str(exc)
            self.on_error(str(exc))
        finally:
            if self._proc is not None and self._proc.stdin is not None:
                try:
                    self._proc.stdin.close()
                except Exception:
                    pass

    def pause(self) -> None:
        if self.running and not self._paused_at:
            self._paused_at = time.perf_counter()
            self._paused.set()

    def resume(self) -> None:
        if self._paused_at:
            self._paused_total += time.perf_counter() - self._paused_at
            self._paused_at = 0.0
        self._paused.clear()

    def toggle_pause(self) -> bool:
        """返回切换后的暂停状态。"""
        if not self.running:
            return False
        if self._paused.is_set():
            self.resume()
        else:
            self.pause()
        return self.paused

    def stop(self, timeout: int = 30) -> tuple[int, str]:
        """结束录制，等待编码完成，返回 (ffmpeg 返回码, 错误信息)。"""
        if not self.running:
            return 0, self.last_error

        self._stop.set()
        self._thread.join(timeout=8)
        rc = -1
        if self._proc is not None:
            try:
                rc = self._proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                rc = self._proc.wait(timeout=5)
            if self._proc.stdin is not None:
                try:
                    self._proc.stdin.close()
                except Exception:
                    pass
        if self._log_handle is not None and self._log_handle is not subprocess.DEVNULL:
            try:
                self._log_handle.close()
            except Exception:
                pass
        self._thread = None
        self._proc = None
        self._compositor = None
        return rc, self.last_error
