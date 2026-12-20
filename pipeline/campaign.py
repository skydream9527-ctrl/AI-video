#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""战役级批量策划（10~20 条短视频）、单集编译与状态看板工具（Stage 1~3）。

核心思路：
  store_profile.json（门店资产与事实边界）
    + cast_bible.json（常驻角色库，跨集复用）
    + campaign_plan.json（10~20 条情节与卖点覆盖矩阵，多叙事模板防同质化）
    → episodes/ep_XX/episode.json（单集结构化剧本/对话/分镜/首帧策略）
    → 自动编译出：
        1. 05_ComfyUI工作流/shots.json（100% 兼容 check_shots / build_workflows / bridge / edit_plan）
        2. 02_剧情卡/story_cards.json（支持本地 ComfyUI 的 photo_crop / comfy_i2i / comfy_t2i 首帧路线）
        3. 审阅单.md（给人类快速确认台词、卖点与分镜）

用法：
  python pipeline/campaign.py init <store_dir> <campaign_id> --count 10 [--title 战役名]
  python pipeline/campaign.py validate <campaign_plan.json>
  python pipeline/campaign.py render-plan <campaign_plan.json>
  python pipeline/campaign.py scaffold-episodes <campaign_plan.json>
  python pipeline/campaign.py compile <episode.json>
  python pipeline/campaign.py compile-all <campaign_plan.json>
  python pipeline/campaign.py status <campaign_plan.json> [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from check_shots import check as check_shots, report as report_shots
from safe_crop import parse_safe_crop
from flow import init_project as init_episode_dirs
from storyboard import DEFAULT_H3_SPEC, DEFAULT_NEGATIVE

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


def _slug(text: str, limit: int = 40) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(text or "").strip()).strip("_")
    if len(cleaned) <= limit:
        return cleaned or "untitled"
    cut = cleaned[:limit].rstrip("_")
    pairs = (("（", "）"), ("(", ")"), ("【", "】"), ("[", "]"))
    changed = True
    while changed and cut:
        changed = False
        for left, right in pairs:
            if cut.count(left) > cut.count(right):
                cut = cut[: cut.rfind(left)].rstrip("_")
                changed = True
    return cut or "untitled"


def _locate_store_dir(path: Path) -> Path:
    """从 campaign_plan.json 或 episode.json 向上查找包含 store_profile.json 的门店目录。"""
    p = path.resolve()
    cur = p if p.is_dir() else p.parent
    for cand in (cur, *cur.parents):
        if (cand / "store_profile.json").is_file():
            return cand
    raise SystemExit(f"[campaign] 从 {path} 向上找不到 store_profile.json，请先用 store_intake.py init 建档")


def _episode_dir_name(ep: dict) -> str:
    eid = str(ep.get("id") or "ep_00").strip()
    title = _slug(ep.get("title") or "")
    return f"{eid}_{title}" if title and not eid.endswith(title) else eid


def _resolve_episode_dir(camp_dir: Path, ep: dict) -> Path:
    """优先用当前 slug 目录；旧目录（例如 24 字截断、括号未闭合）已存在时继续沿用。"""
    episodes = camp_dir / "episodes"
    canonical = episodes / _episode_dir_name(ep)
    if canonical.is_dir():
        return canonical
    eid = str(ep.get("id") or "").strip()
    if not eid or not episodes.is_dir():
        return canonical
    matches = [
        p for p in episodes.iterdir()
        if p.is_dir() and (p.name == eid or p.name.startswith(f"{eid}_"))
    ]
    if not matches:
        return canonical
    populated = [
        p for p in matches
        if (p / "episode.json").is_file()
        or (p / "05_ComfyUI工作流" / "shots.json").is_file()
    ]
    chosen = populated or matches
    chosen.sort(key=lambda p: p.name)
    return chosen[0]


# ---------- 1. 初始化战役 ----------

def init_campaign(store_dir: Path, campaign_id: str, count: int = 10, title: str | None = None) -> dict:
    store_dir = store_dir.resolve()
    profile = _load_json(store_dir / "store_profile.json")
    camp_dir = store_dir / "campaigns" / campaign_id
    (camp_dir / "episodes").mkdir(parents=True, exist_ok=True)
    plan_path = camp_dir / "campaign_plan.json"

    if not plan_path.is_file():
        plan = {
            "schema": CAMPAIGN_SCHEMA,
            "campaign_id": campaign_id,
            "title": title or f"{profile.get('store_name', store_dir.name)} · {count}条宣传视频战役",
            "store_name": profile.get("store_name", ""),
            "target_count": count,
            "created_at": _now(),
            "recommended_template_mix": {
                "storefront_progressive": "约 35-45%（经典门头递进种草）",
                "hook_first": "约 25-35%（痛点/反差前置钩子）",
                "ip_series": "约 15-25%（常驻角色连续剧）",
                "ambient_showcase": "约 10%（质感/单品沉浸氛围）",
            },
            "episodes": [],
        }
        _save_json(plan_path, plan)
    return {"campaign_dir": str(camp_dir), "plan": str(plan_path)}


# ---------- 2. 校验 10~20 条总企划 ----------

def validate_campaign(plan: dict, store_profile: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    episodes = plan.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        return ["episodes 不能为空：请先为本战役设计情节与卖点矩阵"], warnings

    target = plan.get("target_count")
    if isinstance(target, int) and target > 0 and len(episodes) != target:
        warnings.append(f"计划条数 target_count={target}，当前 episodes 实际 {len(episodes)} 条")

    sp_ids = {s["id"] for s in (store_profile.get("selling_points") or []) if isinstance(s, dict) and s.get("id")}
    photos = {p["id"]: p for p in (store_profile.get("photos") or []) if isinstance(p, dict) and p.get("id")}

    seen_ids: set[str] = set()
    seen_hooks: dict[str, str] = {}
    template_counts: Counter = Counter()
    sp_counts: Counter = Counter()
    opening_photo_seq: list[tuple[str, str]] = []
    pilot_count = 0

    for idx, ep in enumerate(episodes, 1):
        eid = str(ep.get("id") or "").strip()
        if not eid:
            errors.append(f"第 {idx} 条缺少 id")
            continue
        if eid in seen_ids:
            errors.append(f"集编号重复: {eid}")
        seen_ids.add(eid)

        if not str(ep.get("title") or "").strip():
            errors.append(f"{eid}: 缺少 title")
        if not str(ep.get("plot_summary") or "").strip():
            errors.append(f"{eid}: 缺少 plot_summary（情节梗概）")

        tpl = str(ep.get("template") or "").strip()
        if tpl not in NARRATIVE_TEMPLATES:
            errors.append(f"{eid}: 未知 template {tpl!r}，可选 {sorted(NARRATIVE_TEMPLATES)}")
        else:
            template_counts[tpl] += 1

        pacing = str(ep.get("pacing_preset") or "").strip()
        if pacing and pacing not in PACING_PRESETS:
            errors.append(f"{eid}: 未知 pacing_preset {pacing!r}，可选 {sorted(PACING_PRESETS)}")

        primary_sp = str(ep.get("primary_selling_point") or "").strip()
        if not primary_sp:
            errors.append(f"{eid}: 缺少 primary_selling_point（主卖点）")
        elif sp_ids and primary_sp not in sp_ids:
            errors.append(f"{eid}: primary_selling_point {primary_sp!r} 不在 store_profile.json 中")
        else:
            sp_counts[primary_sp] += 1

        for sec in ep.get("secondary_selling_points") or []:
            if sp_ids and sec not in sp_ids:
                errors.append(f"{eid}: secondary_selling_points {sec!r} 不在 store_profile.json 中")
            elif sec:
                sp_counts[sec] += 1

        hook = re.sub(r"\s+", "", str(ep.get("hook") or ""))
        if not hook:
            warnings.append(f"{eid}: 缺少 hook（开头前 2 秒钩子）")
        elif hook in seen_hooks:
            warnings.append(f"{eid}: 开头钩子与 {seen_hooks[hook]} 重复（易疲劳）")
        else:
            seen_hooks[hook] = eid

        p_refs = ep.get("photo_refs") or []
        if not p_refs:
            warnings.append(f"{eid}: 未指定 photo_refs（拟用门店实拍照片）")
        for pid in p_refs:
            if photos and pid not in photos:
                errors.append(f"{eid}: 引用了不存在的照片 {pid!r}")
        if p_refs:
            opening_photo_seq.append((eid, str(p_refs[0])))

        # photo_refs 会按镜头顺序成为首帧/图生图底图；含文字/亮屏又没安全裁切框的，compile 时会被拒绝
        for pid in p_refs:
            p_rec = photos.get(pid)
            if p_rec and p_rec.get("has_text") is True and parse_safe_crop(p_rec.get("safe_crop"))[0] is None:
                warnings.append(
                    f"{eid}: 照片 {pid} 含文字/亮屏且无 safe_crop，用作首帧/图生图底图会在 compile 被拒；"
                    "请补 safe_crop 或换无字照片"
                )

        if ep.get("pilot"):
            pilot_count += 1

    # 全局卖点覆盖与多样性检查
    uncovered = [sid for sid in sorted(sp_ids) if sp_counts[sid] == 0]
    if uncovered:
        warnings.append(f"以下门店卖点在整批企划中尚未覆盖: {uncovered}")

    if len(episodes) >= 6 and len(template_counts) == 1:
        only_tpl = next(iter(template_counts))
        warnings.append(
            f"全部 {len(episodes)} 条都使用同一模板 {only_tpl!r}，批量发布易同质化；建议混合使用 hook_first / ip_series / ambient_showcase"
        )

    if len(episodes) >= 4 and pilot_count == 0:
        warnings.append("尚未标记试播条（pilot: true）：批量 >=4 条时建议先圈 1~2 条 Pilot 跑通校准，再全量渲染")

    # 连续 3 条首图相同提醒
    streak = 1
    for i in range(1, len(opening_photo_seq)):
        if opening_photo_seq[i][1] == opening_photo_seq[i - 1][1]:
            streak += 1
            if streak == 3:
                warnings.append(
                    f"连续 3 条（至 {opening_photo_seq[i][0]}）首图均为 {opening_photo_seq[i][1]}，建议轮换门店素材避免审美疲劳"
                )
        else:
            streak = 1

    return errors, warnings


# ---------- 3. 渲染人类审批用的《总企划表.md》 ----------

def render_campaign_markdown(plan: dict, store_profile: dict) -> str:
    episodes = plan.get("episodes") or []
    sp_map = {s["id"]: s for s in (store_profile.get("selling_points") or []) if isinstance(s, dict) and s.get("id")}

    tpl_counter = Counter(ep.get("template", "?") for ep in episodes)
    sp_counter: Counter = Counter()
    pilots = [ep["id"] for ep in episodes if ep.get("pilot")]
    for ep in episodes:
        if ep.get("primary_selling_point"):
            sp_counter[ep["primary_selling_point"]] += 1
        for sec in ep.get("secondary_selling_points") or []:
            sp_counter[sec] += 1

    lines = [
        f"# {plan.get('title') or plan.get('campaign_id', '宣传战役')} · 总企划表",
        "",
        f"- 门店：{store_profile.get('store_name', plan.get('store_name', ''))}",
        f"- 规划条数：{len(episodes)} 条（目标 {plan.get('target_count', len(episodes))} 条）",
        f"- 试播样片（Pilot）：{', '.join(pilots) if pilots else '⚠️ 待圈选 1~2 条'}",
        "- 模板配比：" + " ｜ ".join(
            f"{NARRATIVE_TEMPLATES.get(k, {}).get('name', k)} ×{v}" for k, v in tpl_counter.items()
        ),
        "",
        "## 1. 卖点覆盖矩阵",
        "| 卖点 ID | 类型 | 卖点内容 | 覆盖条数 |",
        "|---|---|---|---|",
    ]
    for sid, s in sp_map.items():
        t_label = "商品特点" if s.get("type") == "product_feature" else "决策理由"
        cnt = sp_counter[sid]
        flag = " ⚠️未覆盖" if cnt == 0 else ""
        lines.append(f"| {sid} | {t_label} | {s.get('label')} | {cnt}{flag} |")

    lines.extend([
        "",
        "## 2. 逐条情节与卖点总表（Gate 2 审批）",
        "| 编号 | Pilot | 标题 | 叙事模板 | 节奏 | 主卖点 | 辅助卖点 | 前 2 秒钩子 | 情节梗概 | 拟用门店图 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ])
    for ep in episodes:
        tpl_name = NARRATIVE_TEMPLATES.get(ep.get("template", ""), {}).get("name", ep.get("template", ""))
        pacing_key = ep.get("pacing_preset") or NARRATIVE_TEMPLATES.get(ep.get("template", ""), {}).get("default_pacing", "comedy_fast")
        pacing_name = PACING_PRESETS.get(pacing_key, {}).get("name", pacing_key)
        p_sp = sp_map.get(ep.get("primary_selling_point", ""), {}).get("label", ep.get("primary_selling_point", ""))
        s_sps = "、".join(sp_map.get(x, {}).get("label", x) for x in (ep.get("secondary_selling_points") or [])) or "—"
        photos_txt = ", ".join(ep.get("photo_refs") or []) or "—"
        lines.append(
            f"| {ep.get('id')} | {'⭐' if ep.get('pilot') else ''} | {ep.get('title')} | {tpl_name} | "
            f"{pacing_name} | {p_sp} | {s_sps} | {ep.get('hook') or '—'} | {ep.get('plot_summary') or '—'} | {photos_txt} |"
        )
    return "\n".join(lines) + "\n"


# ---------- 4. 批量初始化单集骨架 ----------

def scaffold_episodes(plan_path: Path) -> list[dict]:
    plan_path = plan_path.resolve()
    plan = _load_json(plan_path)
    store_dir = _locate_store_dir(plan_path)
    profile = _load_json(store_dir / "store_profile.json")
    shared = profile.get("shared_assets") or {}
    camp_dir = plan_path.parent
    created: list[dict] = []

    for idx, ep in enumerate(plan.get("episodes") or [], 1):
        ep_dir = _resolve_episode_dir(camp_dir, ep)
        init_episode_dirs(ep_dir, title=ep.get("title"))
        ep_json_path = ep_dir / "episode.json"
        if ep_json_path.is_file():
            created.append({"id": ep["id"], "dir": str(ep_dir), "skipped": True})
            continue

        tpl = ep.get("template") or "storefront_progressive"
        tpl_meta = NARRATIVE_TEMPLATES.get(tpl, NARRATIVE_TEMPLATES["storefront_progressive"])
        pacing_key = ep.get("pacing_preset") or tpl_meta["default_pacing"]
        opening_card = None
        if tpl_meta["require_storefront_opening"] and shared.get("opening_card"):
            opening_card = {"file": shared["opening_card"], "duration": 0.8, "mode": "overlay"}

        ep_doc = {
            "schema": EPISODE_SCHEMA,
            "episode_id": ep["id"],
            "title": ep.get("title", ""),
            "pilot": bool(ep.get("pilot", False)),
            "narrative_template": tpl,
            "pacing_preset": pacing_key,
            "primary_selling_point": ep.get("primary_selling_point", ""),
            "secondary_selling_points": ep.get("secondary_selling_points") or [],
            "hook": ep.get("hook", ""),
            "plot_summary": ep.get("plot_summary", ""),
            "cast_ids": ep.get("cast_ids") or [],
            "opening_card": opening_card,
            "tail_subtitle": ep.get("tail_subtitle", ""),
            "seed_base": 20262000 + idx * 100,
            "shots": [
                {
                    "id": f"shot_{s:02d}",
                    "title": "",
                    "scene_name": "",
                    "scene_lock": "",
                    "first_frame_mode": "comfy_i2i",
                    "ref_photo_id": (ep.get("photo_refs") or [""])[min(s - 1, len(ep.get("photo_refs") or [""]) - 1)],
                    "denoise": 0.65,
                    "cast_ids": ep.get("cast_ids") or [],
                    "composition": "",
                    "visual_action": "",
                    "camera_move": "",
                    "ambience": "quiet indoor room tone",
                    "forbidden_visuals": "",
                    "dialogues": [
                        {"speaker_id": "", "text": "", "start_s": 0.4, "end_s": 2.6, "tone": ""},
                        {"speaker_id": "", "text": "", "start_s": 2.9, "end_s": 8.6, "tone": ""},
                    ],
                }
                for s in range(1, 4)
            ],
        }
        _save_json(ep_json_path, ep_doc)
        created.append({"id": ep["id"], "dir": str(ep_dir), "skipped": False})
    return created


# ---------- 5. 单集编译：episode.json → shots.json + story_cards.json + 审阅单.md ----------

def _build_audio_prompt(shot: dict, char_map: dict[str, dict], pacing_meta: dict) -> tuple[str, list[str]]:
    dialogues = [d for d in (shot.get("dialogues") or []) if str(d.get("text") or "").strip()]
    lines = [str(d["text"]).strip() for d in dialogues]
    ambience = str(shot.get("ambience") or "quiet natural indoor room tone").strip()
    no_extras = (
        "No on-screen text, no subtitles, no captions, no logos, no watermark, no signage. "
        "No background music, no score, no singing."
    )
    if not dialogues:
        prompt = (
            f"Audio: No spoken dialogue, no voice-over, no whispering, no mumbling. "
            f"Only natural low-level ambience: {ambience}. {no_extras}"
        )
        return prompt, []

    parts = ["Audio:"]
    for idx, d in enumerate(dialogues):
        cid = str(d.get("speaker_id") or "").strip()
        c_rec = char_map.get(cid, {})
        cname = c_rec.get("name_en") or c_rec.get("name") or cid or f"Speaker {idx + 1}"
        voice = str(d.get("voice") or c_rec.get("voice_en") or "natural Mandarin voice").strip()
        tone = str(d.get("tone") or "").strip()
        voice_desc = f"{voice}, {tone}" if tone else voice
        start_s = float(d.get("start_s", 0.4 if idx == 0 else 2.9))
        end_s = float(d.get("end_s", 2.6 if idx == 0 else 8.6))
        lead = "" if idx == 0 else "Then "
        parts.append(
            f"{lead}{cname} ({voice_desc}) speaks exactly one short line in Mandarin Chinese, "
            f"clearly and naturally, only once, at a normal conversational pace with crisp articulation, "
            f"beginning around {start_s:.1f}s and finishing before {end_s:.1f}s: {d['text'].strip()}"
        )
    parts.append(
        "Every Chinese syllable pronounced clearly, no slurring, no long pauses. "
        "Lips move in sync with the words, natural mouth articulation. "
        "COMPLETE SILENCE between and after spoken lines: no other speech, no mumbling, "
        "no gibberish, no third voice, no whispering, no voice-over. "
        "After the last line, every speaker closes their mouth and stays silent until the clip ends; "
        "the remaining seconds are ambience only."
    )
    parts.append(f"Only very low-level ambience underneath: {ambience}.")
    parts.append(no_extras)
    return " ".join(parts), lines


def _build_motion_prompt(shot: dict, char_map: dict[str, dict]) -> str:
    action = str(shot.get("visual_action") or "").strip()
    camera = str(shot.get("camera_move") or "steady natural handheld follow").strip()
    forbidden = str(shot.get("forbidden_visuals") or "").strip()
    shot_cids = shot.get("cast_ids") or []
    char_locks = [char_map[cid]["lock"] for cid in shot_cids if cid in char_map and char_map[cid].get("lock")]

    parts = ["One single continuous 10-second take, no cuts, no dissolves."]
    if shot.get("scene_lock"):
        parts.append(str(shot["scene_lock"]).strip().rstrip(".") + ".")
    if action:
        parts.append(action.rstrip(".") + ".")
    if camera:
        parts.append(f"Camera: {camera.rstrip('.')}.")
    if char_locks:
        parts.append(" ".join(char_locks))
    if forbidden:
        parts.append(forbidden.rstrip(".") + ".")
    parts.append(
        "Only the speaking character moves lips naturally in sync with the Mandarin dialogue. "
        "No signage, no shop name lettering, no price lists, no posters, no calligraphy, "
        "no phones, no visible screens, no subtitles, no watermark, no on-screen text of any kind."
    )
    return " ".join(parts)


PHOTO_FRAME_MODES = {"photo_crop", "comfy_i2i"}  # 会把门店实拍图送进首帧/生图的模式


def _shot_ref_crop(sh: dict, photo: dict | None, mode: str, where: str) -> dict | None:
    """解析本镜实拍图的安全裁切框：镜头级 ref_crop 优先，其次照片级 safe_crop。

    含文字/亮屏的照片（has_text=true）要用于 photo_crop / comfy_i2i 时必须有裁切框，
    否则生成模型会把招牌、价目表、屏幕重绘成乱码或假 UI（12-18 E-video 复盘）。
    """
    if mode == "photo_crop" and photo is None:
        raise SystemExit(f"[compile] {where}: photo_crop 必须指定 ref_photo_id（实拍首帧来源）")
    if photo is None or mode not in PHOTO_FRAME_MODES:
        return None
    raw = sh.get("ref_crop") if sh.get("ref_crop") not in (None, "", {}) else photo.get("safe_crop")
    crop, err = parse_safe_crop(raw)
    if err:
        raise SystemExit(f"[compile] {where}: 照片 {photo.get('id')} 裁切框无效：{err}")
    if crop is None and photo.get("has_text") is True:
        raise SystemExit(
            f"[compile] {where}: 照片 {photo.get('id')} 含文字/亮屏（has_text=true），"
            f"不能直接用于 {mode}。请在 store_profile.json 给该照片填 safe_crop {{x,y,w,h}}"
            "（0~1 比例框，框内无字无亮屏），或在本镜填 ref_crop，或换一张无字照片"
        )
    return crop


def compile_episode(episode_path: Path) -> dict:
    episode_path = episode_path.resolve()
    ep = _load_json(episode_path)
    ep_dir = episode_path.parent
    store_dir = _locate_store_dir(episode_path)
    profile = _load_json(store_dir / "store_profile.json")
    cast_bible = _load_json(store_dir / "cast_bible.json")

    style = str(ep.get("style_override") or profile.get("style_lock") or "").strip()
    if not style:
        raise SystemExit(f"[compile] 门店 {profile.get('store_name')} 缺少 style_lock，请先完成 Stage 0 建档")

    char_map = {
        c["id"]: c for c in (cast_bible.get("characters") or [])
        if isinstance(c, dict) and c.get("id")
    }
    photo_map = {
        p["id"]: p for p in (profile.get("photos") or [])
        if isinstance(p, dict) and p.get("id")
    }

    tpl = str(ep.get("narrative_template") or "storefront_progressive").strip()
    tpl_meta = NARRATIVE_TEMPLATES.get(tpl, NARRATIVE_TEMPLATES["storefront_progressive"])
    pacing_key = str(ep.get("pacing_preset") or tpl_meta["default_pacing"]).strip()
    pacing_meta = PACING_PRESETS.get(pacing_key, PACING_PRESETS["comedy_fast"])
    factor = pacing_meta["factor"]

    # 收集本集全部出场角色，写入顶层 characters（保证 check_shots 逐字校验通过）
    used_cids: list[str] = []
    for cid in ep.get("cast_ids") or []:
        if cid in char_map and cid not in used_cids:
            used_cids.append(cid)
    for sh in ep.get("shots") or []:
        for cid in sh.get("cast_ids") or []:
            if cid in char_map and cid not in used_cids:
                used_cids.append(cid)
        for d in sh.get("dialogues") or []:
            cid = str(d.get("speaker_id") or "").strip()
            if cid in char_map and cid not in used_cids:
                used_cids.append(cid)

    characters_dict = {cid: str(char_map[cid].get("lock") or "").strip() for cid in used_cids if char_map[cid].get("lock")}
    seed_base = int(ep.get("seed_base") or 20262000)
    spec = dict(DEFAULT_H3_SPEC)
    prev_shots = ep_dir / "05_ComfyUI工作流" / "shots.json"
    if prev_shots.is_file():
        try:
            prev = json.loads(prev_shots.read_text(encoding="utf-8-sig"))
            if isinstance(prev.get("spec"), dict) and prev["spec"]:
                spec = dict(prev["spec"])
        except Exception:
            pass
    if isinstance(ep.get("spec"), dict) and ep["spec"]:
        spec.update(ep["spec"])

    compiled_shots: list[dict] = []
    story_scenes: list[dict] = []
    seen_scenes: set[str] = set()
    story_beats: list[dict] = []

    for idx, sh in enumerate(ep.get("shots") or [], 1):
        sid = str(sh.get("id") or f"shot_{idx:02d}")
        shot_cids = [c for c in (sh.get("cast_ids") or used_cids) if c in char_map]
        # kf_prompt 严格以 style 开头，逐字拼接本镜角色 lock（含可选服装与无字约束）
        kf_parts = [style.rstrip(".") + "."]
        for cid in shot_cids:
            lock = str(char_map[cid].get("lock") or "").strip()
            if lock:
                kf_parts.append(lock)
        if sh.get("scene_lock"):
            kf_parts.append(str(sh["scene_lock"]).strip())
        if "no text" not in style.lower():
            kf_parts.append("no signage, no lettering, no posters, no price lists, no text, no watermark.")
        kf_prompt = " ".join(kf_parts)

        motion_prompt = str(sh.get("motion_prompt") or "").strip() or _build_motion_prompt(sh, char_map)
        audio_prompt, lines = _build_audio_prompt(sh, char_map, pacing_meta)
        if str(sh.get("audio_prompt") or "").strip():
            audio_prompt = str(sh["audio_prompt"]).strip()

        mode = str(sh.get("first_frame_mode") or "comfy_i2i").strip().lower()
        if mode not in FIRST_FRAME_MODES:
            raise SystemExit(f"[compile] {ep.get('episode_id')}/{sid}: 未知 first_frame_mode={mode!r}")

        ref_photo_id = str(sh.get("ref_photo_id") or "").strip()
        ref_file = ""
        if ref_photo_id:
            if ref_photo_id not in photo_map:
                raise SystemExit(f"[compile] {ep.get('episode_id')}/{sid}: 找不到门店照片 {ref_photo_id!r}")
            ref_file = str(photo_map[ref_photo_id]["file"])
        ref_crop = _shot_ref_crop(sh, photo_map.get(ref_photo_id), mode, f"{ep.get('episode_id')}/{sid}")

        first_frame_name = str(sh.get("first_frame") or f"{sid}_firstframe.jpg")
        speakers = [char_map[c].get("name") or c for c in shot_cids]

        compiled_shots.append({
            "id": sid,
            "title": str(sh.get("title") or sid),
            "seconds": spec["seconds"],
            "frames": spec["frames"],
            "seed": int(sh.get("seed") or (seed_base + idx)),
            "speaker": " + ".join(speakers),
            "first_frame": first_frame_name,
            "first_frame_mode": mode,
            "ref_photo_id": ref_photo_id,
            **({"ref_crop": ref_crop} if ref_crop else {}),
            "scene": str(sh.get("scene_name") or ""),
            "lines": lines,
            "subtitle": [{"time": "TODO-按ASR实测", "text": t} for t in lines],
            "kf_prompt": kf_prompt,
            "motion_prompt": motion_prompt,
            "audio_prompt": audio_prompt,
        })

        scene_id = f"scene_{idx:02d}"
        if scene_id not in seen_scenes:
            story_scenes.append({
                "id": scene_id,
                "name": str(sh.get("scene_name") or f"场景{idx}"),
                "lock": str(sh.get("scene_lock") or ""),
                "ref_photo": ref_file,
            })
            seen_scenes.add(scene_id)

        story_beats.append({
            "cell": idx,
            "shot": sid,
            "is_first_frame": True,
            "first_frame_mode": mode,
            "ref_image": ref_file,
            **({"ref_crop": ref_crop} if ref_crop else {}),
            "denoise": float(sh.get("denoise", 0.65 if mode == "comfy_i2i" else 1.0)),
            "scene": scene_id,
            "characters": shot_cids,
            "shot_type": str(sh.get("shot_type") or "medium shot"),
            "composition": str(sh.get("composition") or sh.get("scene_name") or "vertical 9:16 composition"),
            "action": str(sh.get("visual_action") or "natural standing pose"),
            "dialogue": " / ".join(lines),
        })

    method_str = (
        "original 1.0x speed + scale to 720x1280"
        if abs(factor - 1.0) <= 1e-6
        else f"setpts=PTS/{factor} + atempo={factor} (pitch-preserving) + scale to 720x1280"
    )
    shots_data: dict = {
        "project": f"{profile.get('store_name', '')} · {ep.get('episode_id', '')} {ep.get('title', '')}".strip(),
        "version": "compiled-from-episode/v1",
        "episode_id": ep.get("episode_id", ""),
        "narrative_template": tpl,
        "require_storefront_opening": tpl_meta["require_storefront_opening"],
        "fact_guardrails": profile.get("fact_guardrails") or {},
        "spec": spec,
        "speedup": {
            "factor": factor,
            "tool": "pipeline/local_speedup.py",
            "method": method_str,
        },
        "style": style,
        "characters": characters_dict,
        "dialogue_style": pacing_meta["dialogue_style"],
        "shots": compiled_shots,
    }
    if isinstance(ep.get("opening_card"), dict) and ep["opening_card"].get("file"):
        shots_data["opening_card"] = ep["opening_card"]
    if str(ep.get("tail_subtitle") or "").strip():
        shots_data["tail_subtitle"] = str(ep["tail_subtitle"]).strip()

    # 写入 shots.json
    shots_out = ep_dir / "05_ComfyUI工作流" / "shots.json"
    _save_json(shots_out, shots_data)

    # 写入 story_cards.json（适配本地 ComfyUI 生图与 link；3/4/6 镜直接用紧凑网格，避免多生无用格）
    n_beats = len(story_beats)
    if not (1 <= n_beats <= 16):
        raise SystemExit(f"[compile] 本集 {n_beats} 镜，storyboard 网格只支持 1~16 镜")
    grid_size = n_beats
    cards_out = ep_dir / "02_剧情卡" / "story_cards.json"
    cards_data = {
        "project": shots_data["project"],
        "grid": grid_size,
        "seed_base": seed_base,
        "narrative_template": tpl,
        "speedup": shots_data["speedup"],
        "style": style,
        "negative": DEFAULT_NEGATIVE,
        "characters": [
            {
                "id": cid,
                "name": char_map[cid].get("name", cid),
                "lock": char_map[cid].get("lock", ""),
                "wardrobe": char_map[cid].get("wardrobe", ""),
            }
            for cid in used_cids
        ],
        "scenes": story_scenes,
        "beats": story_beats,
    }
    _save_json(cards_out, cards_data)

    # 写入人类可读的《审阅单.md》（Gate 3）
    review_out = ep_dir / "审阅单.md"
    review_md = render_episode_review(ep, shots_data, profile)
    review_out.write_text(review_md, encoding="utf-8")
    _write_dialogue_sheet(ep_dir, ep, shots_data)

    errors, warnings = check_shots(shots_data, i2v=True)
    return {
        "episode_id": ep.get("episode_id"),
        "shots_json": str(shots_out),
        "story_cards": str(cards_out),
        "review_md": str(review_out),
        "errors": errors,
        "warnings": warnings,
    }


def _write_dialogue_sheet(ep_dir: Path, ep: dict, shots_data: dict) -> None:
    """把编译后的台词同步到 01_需求与脚本/对话设计.md，避免审阅单与执行数据源漂移。"""
    rows = [
        "# 对话设计",
        "",
        "| 镜头 | 说话人 | 台词 | 情绪/语速 | 预计时间 | 备注 |",
        "|---|---|---|---|---|---|",
    ]
    ep_shots = {str(s.get("id")): s for s in (ep.get("shots") or []) if isinstance(s, dict)}
    for sh in shots_data.get("shots") or []:
        src = ep_shots.get(str(sh.get("id")), {})
        dialogues = src.get("dialogues") or []
        if not dialogues and not (sh.get("lines") or []):
            rows.append(f"| {sh['id']} |  | （纯画面无台词） |  |  |  |")
            continue
        if dialogues:
            for d in dialogues:
                rows.append(
                    f"| {sh['id']} | {d.get('speaker_id') or ''} | {d.get('text') or ''} | "
                    f"{d.get('tone') or ''} | {d.get('start_s', '')}–{d.get('end_s', '')}s |  |"
                )
        else:
            for line in sh.get("lines") or []:
                rows.append(f"| {sh['id']} | {sh.get('speaker') or ''} | {line} |  |  |  |")
    rows += [
        "",
        "## 台词约束",
        "",
        "- 单句尽量不超过 12–14 个汉字；快节奏由后期变速完成，生成提示词不要求模型“加速念”。",
        "- 每句必须能对应明确说话人、口型动作和镜头时间。",
        "- 不写无法由当前素材/模型稳定生成的复杂动作、文字或多人交互。",
        "- 最终台词同步到 `05_ComfyUI工作流/shots.json` 的 `shots[].lines` 与 `audio_prompt`。",
        "",
    ]
    out = ep_dir / "01_需求与脚本" / "对话设计.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(rows), encoding="utf-8")


def render_episode_review(ep: dict, shots_data: dict, profile: dict) -> str:
    sp_map = {s["id"]: s.get("label", s["id"]) for s in (profile.get("selling_points") or []) if isinstance(s, dict) and s.get("id")}
    tpl = ep.get("narrative_template", "storefront_progressive")
    tpl_name = NARRATIVE_TEMPLATES.get(tpl, {}).get("name", tpl)
    factor = shots_data["speedup"]["factor"]
    lines = [
        f"# 单集审阅单：{ep.get('episode_id')} · {ep.get('title')}",
        "",
        f"- 门店：{profile.get('store_name', '')}",
        f"- 叙事模板：{tpl_name}（`{tpl}`）",
        f"- 节奏倍率：{factor}x",
        f"- 主卖点：{sp_map.get(ep.get('primary_selling_point', ''), ep.get('primary_selling_point', ''))}",
        f"- 辅助卖点：{'、'.join(sp_map.get(x, x) for x in (ep.get('secondary_selling_points') or [])) or '—'}",
        f"- 前 2 秒钩子：{ep.get('hook') or '—'}",
        f"- 情节梗概：{ep.get('plot_summary') or '—'}",
        f"- 片头门头静帧：{shots_data.get('opening_card') or '无'}",
        f"- 尾卡字幕：{shots_data.get('tail_subtitle') or '无'}",
        "",
        "## 分镜与台词表",
        "| 镜头 | 场景 | 首帧方式 | 实拍参考 | 台词（逐句） |",
        "|---|---|---|---|---|",
    ]
    for sh in shots_data["shots"]:
        dl = " / ".join(sh.get("lines") or []) or "（纯画面无台词）"
        lines.append(
            f"| {sh['id']} ({sh.get('title')}) | {sh.get('scene') or '—'} | "
            f"`{sh.get('first_frame_mode', 'comfy_i2i')}` | `{sh.get('ref_photo_id') or '—'}`"
            f"{'（安全框裁切）' if sh.get('ref_crop') else ''} | {dl} |"
        )
    return "\n".join(lines) + "\n"


# ---------- 6. 战役全局进度看板 ----------

def _qa_verdict(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        return str(_load_json(path).get("verdict") or "")
    except Exception:
        return None


def _latest_run_verdict(ep_dir: Path, shot_id: str) -> str | None:
    runs = ep_dir / "05_ComfyUI工作流" / "runs"
    if not runs.is_dir():
        return None
    latest = None
    for run_json in sorted(runs.glob("*/run.json")):
        try:
            data = _load_json(run_json)
        except Exception:
            continue
        for item in data.get("shots") or []:
            if item.get("id") == shot_id and item.get("verdict"):
                latest = str(item["verdict"])
    return latest


def _shot_qa_passed(ep_dir: Path, shot_id: str, idx: int, fast: bool) -> bool:
    """Windows 看 mp4+asr；媒体不进 git 时回退 run.json / 通过版 sheet.jpg。"""
    if fast:
        qa = ep_dir / "03_分镜" / "qa" / f"fast_{idx:02d}.asr.json"
        sheet = ep_dir / "03_分镜" / "qa" / f"fast_{idx:02d}_sheet.jpg"
    else:
        qa = ep_dir / "03_分镜" / "qa" / f"{shot_id}.asr.json"
        sheet = ep_dir / "03_分镜" / "qa" / f"{shot_id}_sheet.jpg"
    if _qa_verdict(qa) == "pass":
        return True
    if sheet.is_file() and not fast:
        return True
    return (not fast) and _latest_run_verdict(ep_dir, shot_id) == "pass"


def _episode_delivered(ep_dir: Path) -> bool:
    deliver = ep_dir / "07_交付"
    if deliver.is_dir() and (any(deliver.glob("*.mp4")) or (deliver / "质检报告.md").is_file()
                             or (deliver / "README.md").is_file()):
        return True
    verify = ep_dir / "06_剪映工程" / "rounds" / "r04_verify.md"
    if verify.is_file() and "PASS" in verify.read_text(encoding="utf-8"):
        return True
    return False


def campaign_status(plan_path: Path) -> list[dict]:
    plan_path = plan_path.resolve()
    plan = _load_json(plan_path)
    camp_dir = plan_path.parent
    rows: list[dict] = []

    for ep in plan.get("episodes") or []:
        ep_dir = _resolve_episode_dir(camp_dir, ep)
        shots_path = ep_dir / "05_ComfyUI工作流" / "shots.json"
        has_episode = (ep_dir / "episode.json").is_file()
        compiled = shots_path.is_file()
        shot_total = 0
        ff_ready = 0
        src_pass = 0
        fast_pass = 0
        if compiled:
            sdata = _load_json(shots_path)
            shots = sdata.get("shots") or []
            shot_total = len(shots)
            for idx, s in enumerate(shots, 1):
                sid = s.get("id") or f"shot_{idx:02d}"
                ff = s.get("first_frame") or ""
                ff_candidates = [
                    ep_dir / "02_素材" / "first_frames" / ff,
                    ep_dir / "02_素材" / ff,
                    ep_dir / "02_素材" / "first_frames" / f"{sid}_firstframe.jpg",
                ]
                if any(p.is_file() for p in ff_candidates if p.name):
                    ff_ready += 1
                if _shot_qa_passed(ep_dir, sid, idx, fast=False):
                    src_pass += 1
                if _shot_qa_passed(ep_dir, sid, idx, fast=True):
                    fast_pass += 1

        rounds = ep_dir / "06_剪映工程" / "rounds"
        jy_req = (
            (ep_dir / "06_剪映工程" / "jianying_request.json").is_file()
            or (rounds / "r01_request.json").is_file()
            or (rounds / "r04_verify.json").is_file()
        )
        delivered = _episode_delivered(ep_dir)
        rows.append({
            "id": ep["id"],
            "title": ep.get("title", ""),
            "pilot": bool(ep.get("pilot", False)),
            "template": ep.get("template", ""),
            "dir": str(ep_dir),
            "episode_json": has_episode,
            "compiled": compiled,
            "shots": shot_total,
            "first_frames": f"{ff_ready}/{shot_total}" if shot_total else "0/0",
            "h3_pass": f"{src_pass}/{shot_total}" if shot_total else "0/0",
            "fast_pass": f"{fast_pass}/{shot_total}" if shot_total else "0/0",
            "jianying_ready": jy_req,
            "delivered": delivered,
        })
    return rows


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="10~20 条短视频战役策划与编译工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="初始化战役目录与 campaign_plan.json")
    p_init.add_argument("store_dir")
    p_init.add_argument("campaign_id")
    p_init.add_argument("--count", type=int, default=10)
    p_init.add_argument("--title", default=None)

    p_val = sub.add_parser("validate", help="校验战役总企划（卖点覆盖/防撞车/素材安全）")
    p_val.add_argument("plan")

    p_ren = sub.add_parser("render-plan", help="生成人类审批用的 总企划表.md")
    p_ren.add_argument("plan")
    p_ren.add_argument("--out", default=None)

    p_scf = sub.add_parser("scaffold-episodes", help="按总企划批量初始化每集目录与 episode.json")
    p_scf.add_argument("plan")

    p_cmp = sub.add_parser("compile", help="把单集 episode.json 编译为 shots.json + story_cards.json + 审阅单.md")
    p_cmp.add_argument("episode")

    p_cmp_all = sub.add_parser("compile-all", help="批量编译战役下全部 episode.json")
    p_cmp_all.add_argument("plan")

    p_st = sub.add_parser("status", help="查看战役全部集数的生产进度看板")
    p_st.add_argument("plan")
    p_st.add_argument("--json", action="store_true", dest="as_json")

    a = ap.parse_args()
    if a.cmd == "init":
        print(json.dumps(init_campaign(Path(a.store_dir), a.campaign_id, a.count, a.title), ensure_ascii=False, indent=2))
    elif a.cmd == "validate":
        pp = Path(a.plan).resolve()
        store_dir = _locate_store_dir(pp)
        errors, warnings = validate_campaign(_load_json(pp), _load_json(store_dir / "store_profile.json"))
        for w in warnings:
            print(f"[campaign] 提示: {w}")
        for e in errors:
            print(f"[campaign] 错误: {e}")
        if not errors:
            print(f"[campaign] 战役总企划校验通过（{len(warnings)} 条提示）")
        sys.exit(1 if errors else 0)
    elif a.cmd == "render-plan":
        pp = Path(a.plan).resolve()
        store_dir = _locate_store_dir(pp)
        md = render_campaign_markdown(_load_json(pp), _load_json(store_dir / "store_profile.json"))
        out = Path(a.out).resolve() if a.out else pp.parent / "总企划表.md"
        out.write_text(md, encoding="utf-8")
        print(f"[campaign] 总企划表 -> {out}")
    elif a.cmd == "scaffold-episodes":
        res = scaffold_episodes(Path(a.plan))
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif a.cmd == "compile":
        res = compile_episode(Path(a.episode))
        report_shots(res["errors"], res["warnings"], f"[compile:{res['episode_id']}]")
        print(f"[compile] 已输出:\n  - {res['shots_json']}\n  - {res['story_cards']}\n  - {res['review_md']}")
        sys.exit(1 if res["errors"] else 0)
    elif a.cmd == "compile-all":
        pp = Path(a.plan).resolve()
        plan = _load_json(pp)
        camp_dir = pp.parent
        failed = 0
        for ep in plan.get("episodes") or []:
            ep_file = _resolve_episode_dir(camp_dir, ep) / "episode.json"
            if not ep_file.is_file():
                print(f"[compile-all] 跳过 {ep['id']}：缺少 episode.json")
                continue
            res = compile_episode(ep_file)
            report_shots(res["errors"], res["warnings"], f"[compile:{res['episode_id']}]")
            if res["errors"]:
                failed += 1
        sys.exit(1 if failed else 0)
    elif a.cmd == "status":
        rows = campaign_status(Path(a.plan))
        if a.as_json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            print(f"\n战役进度看板（共 {len(rows)} 条）")
            print("=" * 100)
            for r in rows:
                star = "⭐" if r["pilot"] else "  "
                done = "✅" if r["delivered"] else ("🟡" if r["compiled"] else "⬜")
                print(
                    f"{done} {star} {r['id']} {r['title']} [{r['template']}] | "
                    f"首帧 {r['first_frames']} | H3 {r['h3_pass']} | 变速 {r['fast_pass']} | "
                    f"剪映请求 {'✅' if r['jianying_ready'] else '⬜'} | 成片 {'✅' if r['delivered'] else '⬜'}"
                )
            print("=" * 100)


if __name__ == "__main__":
    main()
