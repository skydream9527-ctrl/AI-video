#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""战役 / 单集编译共用的常量与小工具：叙事模板、节奏档位、首帧方式、JSON 读写、门店目录定位。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from store_locator import require_store_dir

CAMPAIGN_SCHEMA = "ai-video-campaign/v1"
EPISODE_SCHEMA = "ai-video-episode/v1"

# 放开「每条必从门头开场」后的 4 类标准叙事模板
NARRATIVE_TEMPLATES = {
    "storefront_progressive": {
        "name": "经典门头递进探店",
        "require_storefront_opening": True,
        "default_pacing": "comedy_fast",
        "description": "片头真实门头静帧/推门进店 → 环境全景 → 情节体验 → 决策卖点与尾卡，最稳的冷启动种草款。",
    },
    "hook_first": {
        "name": "痛点/反差前置钩子",
        "require_storefront_opening": False,
        "default_pacing": "comedy_fast",
        "description": "前 2 秒直接抛职场/生活痛点或反差冲突抓留存，紧接切入店内体验解药与卖点收尾。",
    },
    "ip_series": {
        "name": "常驻 IP 连续剧",
        "require_storefront_opening": False,
        "default_pacing": "comedy_fast",
        "description": "固定一对反差角色连拍多集，每集攻克一个独立卖点或功能区，建立账号辨识度与追更感。",
    },
    "ambient_showcase": {
        "name": "沉浸环境/单品氛围",
        "require_storefront_opening": False,
        "default_pacing": "ambient_chill",
        "description": "强调真实环境质感、专业手法或单品细节，少台词或舒缓语速，拉高信任感与门店调性。",
    },
}

# 与题材匹配的变速/节奏档位（统一生成阶段正常语速，节奏由后期 local_speedup 决定）
PACING_PRESETS = {
    "comedy_fast": {
        "name": "快节奏段子 (1.7x)",
        "factor": 1.7,
        "recommended_line_chars": 12,
        "dialogue_style": "Natural conversational Mandarin pace with crisp articulation, clear comedic inflection, every Chinese syllable pronounced clearly, no slurring, no long pauses.",
    },
    "vlog_standard": {
        "name": "标准探店口播 (1.3x)",
        "factor": 1.3,
        "recommended_line_chars": 13,
        "dialogue_style": "Natural relaxed conversational Mandarin pace with crisp articulation, warm friendly tone, every Chinese syllable pronounced clearly, no slurring.",
    },
    "ambient_chill": {
        "name": "原速治愈氛围 (1.0x)",
        "factor": 1.0,
        "recommended_line_chars": 14,
        "dialogue_style": "Calm gentle natural Mandarin pace, clear warm articulation, unhurried soothing delivery, every Chinese syllable pronounced clearly.",
    },
}

FIRST_FRAME_MODES = {"photo_crop", "comfy_i2i", "comfy_t2i"}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _load_json(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"[campaign] 文件不存在: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _locate_store_dir(path: Path) -> Path:
    """门店目录：向上找 store_profile.json，或项目 project.json 的 store_ref（见 store_locator）。"""
    return require_store_dir(path)


# 骨架默认台词时间：两句之间留 1.4s（R-H3-02 建议值），避免照抄骨架就被编译拦截
SKELETON_LINES = ((0.4, 2.6), (4.0, 7.6))


def episode_skeleton(episode_id: str, *, title: str = "", template: str = "storefront_progressive",
                     pacing: str = "", cast_ids: list[str] | None = None, seed_base: int = 20262000,
                     photo_refs: list[str] | None = None, n_shots: int = 3, **meta) -> dict:
    """单集 episode.json 骨架（批量 scaffold-episodes 与单条 flow.py init --store 共用）。

    meta 可带 pilot / primary_selling_point / secondary_selling_points / hook / plot_summary /
    opening_card / tail_subtitle。
    """
    tpl_meta = NARRATIVE_TEMPLATES.get(template, NARRATIVE_TEMPLATES["storefront_progressive"])
    cast = list(cast_ids or [])
    refs = list(photo_refs or []) or [""]
    return {
        "schema": EPISODE_SCHEMA,
        "episode_id": episode_id,
        "title": title,
        "pilot": bool(meta.get("pilot", False)),
        "narrative_template": template,
        "pacing_preset": pacing or tpl_meta["default_pacing"],
        "primary_selling_point": meta.get("primary_selling_point", ""),
        "secondary_selling_points": list(meta.get("secondary_selling_points") or []),
        "hook": meta.get("hook", ""),
        "plot_summary": meta.get("plot_summary", ""),
        "cast_ids": cast,
        "opening_card": meta.get("opening_card"),
        "tail_subtitle": meta.get("tail_subtitle", ""),
        "seed_base": seed_base,
        "shots": [
            {
                "id": f"shot_{s:02d}",
                "title": "",
                "scene_name": "",
                "scene_lock": "",
                "first_frame_mode": "comfy_i2i",
                "ref_photo_id": refs[min(s - 1, len(refs) - 1)],
                "denoise": 0.65,
                "cast_ids": cast,
                "composition": "",
                "visual_action": "",
                "camera_move": "",
                "ambience": "quiet indoor room tone",
                "forbidden_visuals": "",
                "dialogues": [
                    {"speaker_id": "", "text": "", "start_s": start, "end_s": end, "tone": ""}
                    for start, end in SKELETON_LINES
                ],
            }
            for s in range(1, n_shots + 1)
        ],
    }
