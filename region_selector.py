"""全屏半透明覆盖层：鼠标拖拽框选录制区域。"""
from __future__ import annotations

import tkinter as tk

from winapi import virtual_screen


class RegionSelector:
    def __init__(self, master: tk.Tk):
        self.master = master
        self.result: dict | None = None
        self._win: tk.Toplevel | None = None
        self._canvas: tk.Canvas | None = None
        self._start: tuple[int, int] | None = None
        self._outline = None

    def pick(self) -> dict | None:
        vx, vy, vw, vh = virtual_screen()
        self.result = None
        self._start = None

        win = tk.Toplevel(self.master)
        self._win = win
        win.geometry(f"{vw}x{vh}+{vx}+{vy}")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.32)
        win.configure(bg="#dbeafe")

        canvas = tk.Canvas(win, width=vw, height=vh, bg="#dbeafe", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self._canvas = canvas
        canvas.create_text(
            vw // 2, 48,
            text="按住鼠标左键拖拽框选录制区域 · 按 Esc 取消",
            fill="#0c447c", font=("Microsoft YaHei UI", 16),
        )

        canvas.bind("<ButtonPress-1>", self._on_down)
        canvas.bind("<B1-Motion>", self._on_move)
        canvas.bind("<ButtonRelease-1>", self._on_up)
        win.bind("<Escape>", lambda _event: self._finish(None))
        win.grab_set()
        win.focus_force()

        self.master.wait_window(win)
        return self.result

    def _on_down(self, event) -> None:
        self._start = (event.x, event.y)
        if self._outline:
            self._canvas.delete(self._outline)

    def _on_move(self, event) -> None:
        if not self._start:
            return
        x0, y0 = self._start
        if self._outline:
            self._canvas.delete(self._outline)
        self._outline = self._canvas.create_rectangle(
            x0, y0, event.x, event.y,
            outline="#185fa5", width=3, fill="#85b7eb", stipple="gray50",
        )

    def _on_up(self, event) -> None:
        if not self._start:
            return
        x0, y0 = self._start
        vx, vy, _vw, _vh = virtual_screen()
        left, top = vx + min(x0, event.x), vy + min(y0, event.y)
        width, height = abs(event.x - x0), abs(event.y - y0)
        if width < 40 or height < 40:
            self._finish(None)
            return
        self._finish({"left": left, "top": top, "width": width, "height": height})

    def _finish(self, result: dict | None) -> None:
        self.result = result
        if self._win is not None:
            try:
                self._win.grab_release()
            except Exception:
                pass
            self._win.destroy()
            self._win = None
