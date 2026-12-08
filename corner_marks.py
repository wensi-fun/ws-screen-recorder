"""区域录制时的四角定位线：白色填充 + 深色描边，只在屏幕显示、不进成片。

实现要点：
- 一个覆盖整个录制区域的 Toplevel，靠 Tk 的 -transparentcolor 抠掉背景，
  只在四角画短 L 线。
- 线画在区域边界「外侧」，mss 只抓区域矩形，所以绝不会被录进视频。
- WS_EX_TRANSPARENT 让鼠标穿透，不拦点击、不进 Alt+Tab。

坑（2026-12-08 修复）：
- 图片背景不能用 RGBA 的 (0,0,0,0)：Tk 的 PhotoImage 不按 alpha 合成，
  会把透明像素渲染成黑色 #000000，和抠像键 #010203 对不上 → 整块黑。
  改为直接画成抠像键颜色本身。
- 不要手动 SetWindowLong 加 WS_EX_LAYERED：-transparentcolor 已由 Tk 设好
  colorkey，手动改 exstyle 会把它冲掉，同样导致整块黑。只加 WS_EX_TRANSPARENT。
"""
from __future__ import annotations

import ctypes
import io
import tkinter as tk

from PIL import Image, ImageDraw

TRANSPARENT = "#010203"  # 与 countdown.py 同款透明色键
TRANSPARENT_RGB = (1, 2, 3)
ARM = 24                 # L 线每条边的长度
WIDTH = 4                # 线宽（视觉上约 3px + 描边）
OFFSET = 6               # 线画在区域边界外侧的偏移

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20


def _click_through(hwnd: int) -> None:
    """让覆盖层鼠标穿透。失败时静默降级（仅影响交互，不影响显示）。"""
    try:
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        # 只加 WS_EX_TRANSPARENT；不要动 WS_EX_LAYERED，
        # -transparentcolor 已用它设好 colorkey，覆盖会导致整块变黑。
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_TRANSPARENT)
    except Exception:
        pass


class CornerMarks:
    def __init__(self, root: tk.Tk, region: dict):
        self.root = root
        self.left = int(region["left"])
        self.top = int(region["top"])
        self.w = int(region["width"])
        self.h = int(region["height"])
        self.win: tk.Toplevel | None = None
        self._img: tk.PhotoImage | None = None

    def _image(self) -> tk.PhotoImage:
        """生成整块区域的图，仅四角有 L 线，其余是抠像键颜色。"""
        pad = OFFSET + WIDTH + 2
        iw, ih = self.w + pad * 2, self.h + pad * 2
        # 背景直接画成抠像键颜色（不用 RGBA 透明），Tk 渲染时才会被抠掉
        img = Image.new("RGB", (iw, ih), TRANSPARENT_RGB)
        draw = ImageDraw.Draw(img)
        # 区域在图中的矩形：左上角 (pad, pad)，右下角 (pad+w, pad+h)
        x0, y0 = pad, pad
        x1, y1 = pad + self.w, pad + self.h
        outer = OFFSET
        fill, stroke = (255, 255, 255), (31, 41, 55)
        corners = [
            (x0 - outer, y0 - outer, 1, 1),   # 左上，向右下延伸
            (x1 + outer, y0 - outer, -1, 1),  # 右上，向左下延伸
            (x0 - outer, y1 + outer, 1, -1),  # 左下，向右上延伸
            (x1 + outer, y1 + outer, -1, -1), # 右下，向左上延伸
        ]
        for cx, cy, dx, dy in corners:
            # 先画深色粗线作描边，再画白色细线填充
            pts = [(cx, cy + dy * ARM), (cx, cy), (cx + dx * ARM, cy)]
            draw.line(pts, fill=stroke, width=WIDTH + 2, joint="curve")
            draw.line(pts, fill=fill, width=WIDTH, joint="curve")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return tk.PhotoImage(data=buf.getvalue())

    def show(self) -> None:
        if self.win is not None and self.win.winfo_exists():
            return
        win = tk.Toplevel(self.root)
        self.win = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=TRANSPARENT)
        try:
            win.attributes("-transparentcolor", TRANSPARENT)
        except tk.TclError:
            pass
        self._img = self._image()
        pad = OFFSET + WIDTH + 2
        label = tk.Label(win, image=self._img, bg=TRANSPARENT, bd=0, highlightthickness=0)
        label.pack()
        win.geometry(f"{self.w + pad * 2}x{self.h + pad * 2}"
                     f"+{self.left - pad}+{self.top - pad}")
        win.update_idletasks()
        _click_through(int(win.winfo_id()))

    def hide(self) -> None:
        if self.win is not None and self.win.winfo_exists():
            self.win.destroy()
        self.win = None
        self._img = None
