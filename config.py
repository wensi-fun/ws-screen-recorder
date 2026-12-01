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
    "mode": "region",
    "region": None,
    "fps": 30,
    "output_dir": str(Path.home() / "Videos" / APP_NAME),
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
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def resource_path(name: str) -> Path:
    """兼容 PyInstaller 单文件模式的资源目录。"""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def find_ffmpeg(cfg: dict | None = None) -> str:
    """按用户指定 -> 打包内嵌 -> 项目 bin -> PATH 的顺序找 ffmpeg。"""
    if cfg:
        custom = cfg.get("ffmpeg")
        if custom and Path(custom).is_file():
            return str(custom)

    bundled = resource_path("ffmpeg.exe")
    if bundled.is_file():
        return str(bundled)

    local = Path(__file__).resolve().parent / "bin" / "ffmpeg.exe"
    if local.is_file():
        return str(local)

    return "ffmpeg"
