"""Win32 辅助：DPI 感知、虚拟屏幕尺寸、顶层窗口枚举。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32


def enable_dpi_awareness() -> None:
    """必须在创建 Tk 窗口之前调用，否则框选坐标会错位。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def virtual_screen() -> tuple[int, int, int, int]:
    """返回多显示器虚拟桌面的 (x, y, width, height)。"""
    return (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


def window_rect(hwnd: int) -> dict | None:
    r = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return {
        "left": r.left,
        "top": r.top,
        "width": r.right - r.left,
        "height": r.bottom - r.top,
    }


def clamp_region(region: dict) -> dict:
    """把区域裁剪到虚拟桌面内，避免抓帧越界。"""
    vx, vy, vw, vh = virtual_screen()
    left = max(vx, int(region["left"]))
    top = max(vy, int(region["top"]))
    right = min(vx + vw, int(region["left"] + region["width"]))
    bottom = min(vy + vh, int(region["top"] + region["height"]))
    if right <= left or bottom <= top:
        raise ValueError("录制区域已经超出屏幕范围")
    return {"left": left, "top": top, "width": right - left, "height": bottom - top}


def list_windows() -> list[dict]:
    """列出可见、有标题且尺寸合理的顶层窗口。"""
    result: list[dict] = []
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        rect = window_rect(hwnd)
        if not rect or rect["width"] < 120 or rect["height"] < 80:
            return True
        result.append({"hwnd": hwnd, "title": title, "rect": rect})
        return True

    user32.EnumWindows(proc_type(callback), 0)
    result.sort(key=lambda item: item["title"].lower())
    return result
