"""Opt-in post-production controls. Legacy style defaults remain unchanged."""
import math
from pathlib import Path

BOUNDS = {"subtitle_center": (0.60, 0.86), "tail_center": (0.60, 0.86),
          "outline": (0, 6), "shadow": (0, 4), "duck_db": (0, 12),
          "target_lufs": (-24, -11), "target_lra": (3, 15)}


def options(ep):
    config = ep.get("post", {})
    if not isinstance(config, dict) or config.keys() - (BOUNDS.keys() | {"bold", "mix"}):
        raise ValueError("未知 post 后期配置")
    for key, (low, high) in BOUNDS.items():
        if key not in config:
            continue
        x = config[key]
        if type(x) not in (float, int) or not math.isfinite(x) or not low <= x <= high:
            raise ValueError(f"post.{key} 需在 {low}～{high} 之间")
    if type(config.get("bold", False)) is not bool or config.get("mix", "legacy") not in ("legacy", "speech"):
        raise ValueError("post.bold 须为布尔值，mix 只能选择 legacy 或 speech")
    if config.get("mix") != "speech" and config.keys() & {"duck_db", "target_lufs", "target_lra"}:
        raise ValueError("请启用 post.mix=speech 再设置闪避和响度")
    result = {"post": config} if config else {}
    if "bgm" in ep:
        name = ep["bgm"]
        if (not isinstance(name, str) or Path(name).name != name or not name.lower().endswith(".mp3")
                or any(x in name for x in "\\/:*?[]")):
            raise ValueError("bgm 需为素材目录内的单个 MP3 文件名")
        result["bgm"] = name
    return result


def style(data):
    from jy_rounds import preset
    return {**preset(data.get("edit_style")), **options(data).get("post", {})}
