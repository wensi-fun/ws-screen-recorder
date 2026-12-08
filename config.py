"""配置读写与资源路径解析。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_NAME = "ws-screen-recorder"
CONFIG_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
CONFIG_FILE = CONFIG_DIR / "config.json"
LOG_DIR = CONFIG_DIR / "logs"

DEFAULTS = {
    "mode": "自定义区域",
    "region": None,
    "fps": 30,
    "output_dir": str(Path.home() / "Videos" / APP_NAME),
    "hide_on_record": True,
    "show_corner_marks": True,
    "show_mouse_cursor": True,
    "ffmpeg": "",
    "hotkeys": {"toggle": "ctrl+alt+r", "pause": "ctrl+alt+p"},
}


def load_config() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    cfg = dict(DEFAULTS)
    cfg.update(data)
    cfg["hotkeys"] = {**DEFAULTS["hotkeys"], **(data.get("hotkeys") or {})}
    # 旧版本把 mode 存成英文（region / fullscreen / window），统一迁移到中文显示值
    aliases = {"region": "自定义区域", "fullscreen": "全屏",
               "full": "全屏", "window": "指定窗口"}
    if cfg.get("mode") in aliases:
        cfg["mode"] = aliases[cfg["mode"]]
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def app_dir() -> Path:
    """exe 所在目录（打包后）或源码目录（开发时）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_path(name: str) -> Path:
    """兼容 PyInstaller 单文件模式的资源目录。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def find_ffmpeg(cfg: dict | None = None) -> str:
    """按用户指定 -> exe 同目录 -> 打包内嵌 -> 项目 bin -> PATH 的顺序找 ffmpeg。

    exe 同目录优先级最高：轻量版把 ffmpeg.exe 放在 exe 旁边，
    避免它被打进 PyInstaller 包体、每次启动都要解压。
    """
    if cfg:
        custom = cfg.get("ffmpeg")
        if custom and Path(custom).is_file():
            return str(custom)

    beside = app_dir() / "ffmpeg.exe"
    if beside.is_file():
        return str(beside)

    bundled = resource_path("ffmpeg.exe")
    if bundled.is_file():
        return str(bundled)

    local = app_dir() / "bin" / "ffmpeg.exe"
    if local.is_file():
        return str(local)

    return "ffmpeg"
