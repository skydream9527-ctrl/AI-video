#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门店实拍图「安全裁切框」：把 safe_crop_note 的文字说明落成机器可执行的裁切区域。

背景（日志实证）：含招牌/价目表/标牌/亮屏的实拍直接当首帧或图生图底图，H3 会把文字区域
脑补成乱码招牌或伪 UI（12-09 白屏手机长出伪界面；v2 干跑中 photo_07 右墙标牌被居中裁进首帧）。
原先只有一段 safe_crop_note 备注，link 永远居中裁，备注从不生效。

格式：store_profile.json 的 photos[].safe_crop（或 episode 镜头级 crop 覆盖）
    {"x": 0.0, "y": 0.30, "w": 0.62, "h": 0.70}
按原图宽高的比例（0~1）表示「保证无字」的矩形区域。裁切顺序：先裁 safe_crop，
再按 cover 方式缩放并居中裁成目标画布（如 544x960）——后一步只会在安全区内部继续裁，
所以结果一定不含安全区外的文字。
"""
from __future__ import annotations

KEYS = ("x", "y", "w", "h")
_EPS = 1e-6


def parse_safe_crop(value) -> tuple[dict | None, str | None]:
    """返回 (规范化裁切框, 错误信息)。value 为空返回 (None, None)。"""
    if value in (None, "", {}):
        return None, None
    if not isinstance(value, dict):
        return None, f"safe_crop 必须是 {{x,y,w,h}} 对象，当前 {value!r}"
    missing = [k for k in KEYS if k not in value]
    if missing:
        return None, f"safe_crop 缺少字段 {missing}（按原图比例 0~1 填写 x/y/w/h）"
    try:
        crop = {k: float(value[k]) for k in KEYS}
    except (TypeError, ValueError):
        return None, f"safe_crop 的 x/y/w/h 必须是数字，当前 {value!r}"
    if any(not (0.0 <= crop[k] <= 1.0) for k in KEYS):
        return None, f"safe_crop 的 x/y/w/h 必须在 0~1 之间，当前 {crop}"
    if crop["w"] <= 0 or crop["h"] <= 0:
        return None, f"safe_crop 的 w/h 必须大于 0，当前 {crop}"
    if crop["x"] + crop["w"] > 1.0 + _EPS or crop["y"] + crop["h"] > 1.0 + _EPS:
        return None, f"safe_crop 超出原图范围（x+w 或 y+h > 1），当前 {crop}"
    return crop, None


def pre_crop_vf(crop: dict) -> str:
    """只裁安全区的 ffmpeg 滤镜（不缩放）。trunc(.../2)*2 保证偶数宽高，避免 yuv420 报错。"""
    return (f"crop=trunc(iw*{crop['w']:.4f}/2)*2:trunc(ih*{crop['h']:.4f}/2)*2:"
            f"iw*{crop['x']:.4f}:ih*{crop['y']:.4f}")


def crop_vf(crop: dict | None, width: int, height: int) -> str:
    """生成 ffmpeg -vf：可选先裁安全区，再 cover 缩放并居中裁成 width x height。"""
    cover = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
             f"crop={width}:{height}")
    return f"{pre_crop_vf(crop)},{cover}" if crop else cover


def photo_needs_crop(photo: dict) -> bool:
    """含文字（招牌/价目表/标牌/亮屏）的照片，用于生成画面前必须给出安全裁切框。"""
    return photo.get("has_text") is True
