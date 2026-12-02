"""屏幕上方飘字倒计时：深色轮廓 + 白色填充，无蒙版。"""
from __future__ import annotations

import io
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from winapi import virtual_screen

TRANSPARENT = "#010203"  # 透明色：窗口与图片背景同色，由 transparentcolor 抠掉


def _font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("msyhbd.ttc", "msyh.ttc", "arialbd.ttf", "arial.ttf"):
        p = Path("C:/Windows/Fonts") / name
        if p.is_file():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


class CountdownOverlay:
    """只在屏幕上方中央显示描边数字，不遮挡桌面。"""

    def __init__(self, root: tk.Tk, seconds: int = 3):
        self.root = root
        self.seconds = seconds
        self.count = seconds
        self._after: str | None = None
        self.win: tk.Toplevel | None = None
        self.label: tk.Label | None = None
        self._images: dict[str, tk.PhotoImage] = {}

    def _make_image(self, digit: str, size: int) -> tk.PhotoImage:
        pad = size // 3
        img = Image.new("RGBA", (size + pad * 2, size + pad * 2), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        font = _font(size)
        box = draw.textbbox((0, 0), digit, font=font)
        x = (img.width - (box[2] - box[0])) / 2 - box[0]
        y = (img.height - (box[3] - box[1])) / 2 - box[1]
        draw.text(
            (x, y), digit, font=font, fill=(255, 255, 255, 255),
            stroke_width=max(3, size // 32), stroke_fill=(31, 41, 55, 255),
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return tk.PhotoImage(data=buf.getvalue())

    def show(self, on_done) -> None:
        self.on_done = on_done
        vx, vy, vw, vh = virtual_screen()
        font_size = max(72, int(vh * 0.24))
        w = font_size * 2
        h = int(font_size * 1.6)

        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=TRANSPARENT)
        try:
            self.win.attributes("-transparentcolor", TRANSPARENT)
        except tk.TclError:
            pass
        # 屏幕上方中央
        self.win.geometry(f"{w}x{h}+{vx + vw // 2 - w // 2}+{vy + int(vh * 0.10)}")

        for d in range(1, self.seconds + 1):
            self._images[str(d)] = self._make_image(str(d), font_size)

        self.label = tk.Label(self.win, bg=TRANSPARENT, image=self._images[str(self.seconds)])
        self.label.pack()

        self.count = self.seconds
        self._render()
        self._schedule()

    def _render(self) -> None:
        if self.label is not None and self.label.winfo_exists():
            img = self._images.get(str(self.count))
            if img is not None:
                self.label.configure(image=img)

    def _schedule(self) -> None:
        if self.count > 0:
            self.count -= 1
            self._after = self.root.after(1000, self._tick)
        else:
            self._after = self.root.after(600, self._finish)

    def _tick(self) -> None:
        if self.count > 0:
            self._render()
            self._schedule()
        else:
            if self.label is not None and self.label.winfo_exists():
                self.label.configure(image="")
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
        self._images.clear()
