"""在抓取的 BGRA 帧上合成鼠标箭头与点击高亮圈。

设计取舍：
- 直接用 PIL 在 BGRA bytes 上绘制，不转 RGB 往返，尽量降低每帧开销。
- 箭头为白色填充 + 深色描边的简化形状（与倒计时/角标视觉一致）。
- 点击时记录时间戳，画一个短暂扩散的圆圈；左右键都响应。
- 全部是纯计算，不碰 UI，可在录制线程里直接调用。
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

from PIL import Image, ImageDraw

VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
CLICK_LIFE = 0.42       # 点击圈存活秒数
CLICK_RADIUS = 22       # 扩散最大半径（随箭头一起缩小）

user32 = ctypes.windll.user32


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


def cursor_pos() -> tuple[int, int]:
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _arrow_points(x: int, y: int) -> list[tuple[int, int]]:
    """经典箭头轮廓，顶点在 (0,0)，整体约 11×17 px（接近 Windows 默认指针大小）。

    2026-12-08：原尺寸 13×20 + 粗描边，视频里放大后显得过大，缩到接近真实指针。
    """
    base = [(0, 0), (0, 14), (4, 11), (6, 17), (9, 15), (6, 9), (11, 9)]
    return [(x + px, y + py) for px, py in base]


class CursorCompositor:
    def __init__(self, region: dict, width: int, height: int):
        self.left = int(region["left"])
        self.top = int(region["top"])
        self.w = width
        self.h = height
        self._clicks: list[tuple[int, int, float]] = []
        self._prev_down = False

    def _poll_click(self) -> None:
        down = bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) or \
               bool(user32.GetAsyncKeyState(VK_RBUTTON) & 0x8000)
        if down and not self._prev_down:
            sx, sy = cursor_pos()
            self._clicks.append((sx, sy, time.perf_counter()))
        self._prev_down = down

    def _prune(self, now: float) -> None:
        if self._clicks:
            self._clicks = [c for c in self._clicks if now - c[2] < CLICK_LIFE]

    def apply(self, bgra: bytes) -> bytes:
        """把鼠标与点击圈画进一帧 BGRA 数据，返回新的 BGRA bytes。"""
        self._poll_click()
        now = time.perf_counter()
        self._prune(now)

        sx, sy = cursor_pos()
        x, y = sx - self.left, sy - self.top
        in_frame = 0 <= x < self.w and 0 <= y < self.h

        if not in_frame and not self._clicks:
            return bgra

        # PIL 的 RGBA 通道顺序是 R,G,B,A；数据本身是 BGRA。
        # 用 rawmode="BGRA" 读入，PIL 内部会转成真正的 RGBA，画完再用 BGRA 输出。
        img = Image.frombytes("RGBA", (self.w, self.h), bgra, "raw", "BGRA")
        draw = ImageDraw.Draw(img)

        if in_frame:
            pts = _arrow_points(x, y)
            draw.line(pts + [pts[0]], fill=(31, 41, 55, 255), width=3, joint="curve")
            draw.line(pts + [pts[0]], fill=(255, 255, 255, 255), width=2, joint="curve")

        for cx, cy, t in self._clicks:
            age = (now - t) / CLICK_LIFE
            r = 4 + age * CLICK_RADIUS
            lx, ly = cx - self.left, cy - self.top
            box = (lx - r, ly - r, lx + r, ly + r)
            draw.ellipse(box, outline=(31, 41, 55, 255), width=3)
            draw.ellipse(box, outline=(255, 255, 255, 255), width=2)

        return img.tobytes("raw", "BGRA")
