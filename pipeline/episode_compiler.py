#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单集编译（L2 编译层）：episode.json → shots.json + story_cards.json + 审阅单.md + 对话设计.md。

顺序：应用镜头 overrides（overrides.py）→ 拼提示词（自动补人数锚 R-H3-05）→ 跑全部规则
（episode 级 R-H3-02 + check_shots，其中含 rules.run("shots")）→ 无 error 才写文件；
覆盖旧 shots.json 前做防手改检查并把旧运行字段搬进 state.json（provenance.py），产物带 compiled_from。
命令行入口仍是 python pipeline/campaign.py compile / compile-all。
"""
from __future__ import annotations

import json
from pathlib import Path

import duration
import shot_spec
import h3_prompt
import script_v2
import story_flow
import overrides
import provenance
import rules
import state as ledger
from campaign_common import (
    FIRST_FRAME_MODES,
    NARRATIVE_TEMPLATES,
    PACING_PRESETS,
    _load_json,
    _locate_store_dir,
    _save_json,
)
from check_shots import check as check_shots, report as report_shots
from qa_shot import SILENCE_BOOST
from rules import count_anchor_numbers, count_anchor_text
from safe_crop import parse_safe_crop
from storyboard import DEFAULT_H3_SPEC, DEFAULT_NEGATIVE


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
        if shot.get("cast_positions"):
            cname = f"{cname.split(',')[0]} ({shot['cast_positions'][cid].split(',')[0]})"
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


def _build_motion_prompt(shot: dict, char_map: dict[str, dict], seconds: float | None = None) -> str:
    action = str(shot.get("visual_action") or "").strip()
    camera = str(shot.get("camera_move") or "steady natural handheld follow").strip()
    forbidden = str(shot.get("forbidden_visuals") or "").strip()
    shot_cids = shot.get("cast_ids") or []
    char_locks = [char_map[cid]["lock"] for cid in shot_cids if cid in char_map and char_map[cid].get("lock")]

    # 默认 10.125s 沿用历史措辞 "10-second"，避免既有项目编译结果漂移；短镜才写实测秒数
    length = f"{seconds:.1f}-second" if seconds and abs(seconds - 10.125) > 0.1 else "10-second"
    parts = [f"One single continuous {length} take, no cuts, no dissolves."]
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
    if mode in PHOTO_FRAME_MODES and photo is None:
        raise SystemExit(f"[compile] {where}: {mode} 必须指定 ref_photo_id（实拍首帧来源）")
    if photo is None or mode not in PHOTO_FRAME_MODES:
        return None
    raw = sh.get("ref_crop") if sh.get("ref_crop") not in (None, "", {}) else photo.get("safe_crop")
    crop, err = parse_safe_crop(raw)
    if err:
        raise SystemExit(f"[compile] {where}: 照片 {photo.get('id')} 裁切框无效：{err}")
    if "exclude" in (photo.get("usable_as") or []) or photo.get("image_info", {}).get("decode") == "invalid":
        raise SystemExit(f"[compile] {where}: 不可用照片 {photo['id']}")
    if crop is None and (photo.get("has_text") or photo.get("has_screen")):
        raise SystemExit(
            f"[compile] {where}: 照片 {photo.get('id')} 含文字/亮屏（has_text=true），"
            f"不能直接用于 {mode}。请在 store_profile.json 给该照片填 safe_crop {{x,y,w,h}}"
            "（0~1 比例框，框内无字无亮屏），或在本镜填 ref_crop，或换一张无字照片"
        )
    return crop


def _kf_prompt(style: str, locks: list[str], scene_lock: str) -> str:
    """kf_prompt 严格以 style 开头，逐字拼接本镜角色 lock、场景，最后无字约束。"""
    parts = [style.rstrip(".") + "."] + [lock for lock in locks if lock]
    if scene_lock:
        parts.append(scene_lock)
    if "no text" not in style.lower():
        parts.append("no signage, no lettering, no posters, no price lists, no text, no watermark.")
    return " ".join(parts)


def _shot_anchor(prompt_text: str, shot_cids: list[str], char_map: dict, explicit: bool) -> str:
    """R-H3-05：本镜显式声明了 cast_ids 且 kf+motion 里还没有人数锚时，按角色英文名补一条（补进 motion）。"""
    if not explicit or not shot_cids or count_anchor_numbers(prompt_text):
        return ""
    return count_anchor_text([str(char_map[c].get("name_en") or c) for c in shot_cids])


def _compile_shot(sh: dict, idx: int, ctx: dict) -> dict:
    """编译单镜：返回 {"shot", "beat", "scene", "timed"}（timed 是应用 dialogue_timing 后的创意源镜头）。"""
    ep_id, char_map, photo_map = ctx["episode_id"], ctx["char_map"], ctx["photo_map"]
    sid = str(sh.get("id") or f"shot_{idx:02d}")
    if sid in (".", "..") or any(c in sid for c in '/\\:*?"<>|') or not sid.strip():
        raise SystemExit(f"[compile] 非法镜头编号 {sid}")
    where = f"{ep_id}/{sid}"
    ovs = overrides.validate(sh, where)
    timed = {**sh, "dialogues": overrides.apply_dialogue_timing(sh.get("dialogues") or [], ovs, where)}
    explicit_cast = isinstance(sh.get("cast_ids"), list) and bool(sh.get("cast_ids"))
    shot_cids = sh.get("cast_ids", ctx["used_cids"])
    if not isinstance(shot_cids, list) or len(set(shot_cids)) != len(shot_cids):
        raise SystemExit(f"[compile] {where} cast_ids 必须是不重复的数组")
    for cid in shot_cids:
        if cid not in char_map:
            raise SystemExit(f"[compile] {where} 未定义角色 {cid}")
    for line in timed["dialogues"]:
        if line.get("text", "").strip() and line.get("speaker_id") not in shot_cids:
            raise SystemExit(f"[compile] {where} 说话人未出镜 {line.get('speaker_id')}")
    if not shot_cids and not sh.get("no_dialogue"):
        raise SystemExit(f"[compile] {where} 无人空镜须声明 no_dialogue")
    scene_lock = str(sh.get("scene_lock") or "").strip()
    locks = [str(char_map[cid].get("lock") or "").strip() for cid in shot_cids]
    positions = sh.get("cast_positions", {})
    # 首帧已选定后，可单独按实图修正 H3 景别和站位，不能改动首帧候选的输入。
    if ("h3_shot_type" in sh or "h3_cast_positions" in sh) and "h3_action" not in sh:
        raise ValueError(f"{where} 独立 H3 景别、站位须配合 h3_action 使用")
    if "h3_shot_type" in sh:
        view = sh["h3_shot_type"]
        if not isinstance(view, str) or not view.isascii() or not any(c.isalpha() for c in view):
            raise ValueError(f"{where} h3_shot_type 须为英文景别")
    for field in ("cast_positions", "h3_cast_positions"):
        if field not in sh:
            continue
        layout = sh[field]
        if (not isinstance(layout, dict) or not explicit_cast or set(layout) != set(shot_cids)
                or any(not isinstance(v, str) or not v.strip() or not v.isascii()
                       or not any(c.isalpha() for c in v) for v in layout.values())
                or len({v.strip().casefold() for v in layout.values()}) != len(layout)):
            raise ValueError(f"{where} {field} 须给每个出镜角色指定不同的英文站位")
    identifiers = []
    for cid in shot_cids:
        char = char_map[cid]
        anchor = char.get("identity_en")
        if anchor is not None or positions:
            name = char.get("name_en") or cid
            if ((anchor is not None and (not isinstance(anchor, str) or not anchor.strip()))
                    or rules.CJK_RUN_RE.search(f"{name} {anchor}")):
                raise ValueError(f"{where} 角色 {cid} 的 identity_en 和英文名须为英文")
            if positions:
                identifiers.append(f"{name.split(',')[0]}: {positions[cid].strip()}. {anchor or ''}".strip())
            else:
                identifiers.append(f"{name}: {anchor.strip()}")
    identity = " ".join(identifiers)
    if positions:
        identity = ("Keep each person's features and wardrobe on the same person throughout. "
                    + identity)
    if identity:
        locks.append(identity)

    kf_prompt = overrides.apply_extra(_kf_prompt(ctx["style"], locks, scene_lock), ovs, "kf_extra_en")

    motion_prompt = str(sh.get("motion_prompt") or "").strip() or _build_motion_prompt(
        sh, char_map, ctx["spec"]["seconds"])
    motion_anchor = _shot_anchor(f"{kf_prompt} {motion_prompt}", shot_cids, char_map, explicit_cast)
    if motion_anchor:
        motion_prompt = f"{motion_prompt.rstrip()} {motion_anchor}"
    motion_prompt = overrides.apply_extra(motion_prompt, ovs, "motion_extra_en")
    if identity:
        motion_prompt = (identity + " " + motion_prompt) if positions else (motion_prompt + " " + identity)

    audio_prompt, lines = _build_audio_prompt(timed, char_map, ctx["pacing_meta"])
    if str(sh.get("audio_prompt") or "").strip():
        audio_prompt = str(sh["audio_prompt"]).strip()
    audio_prompt = overrides.apply_audio(audio_prompt, ovs)
    if sh.get("broll") and (shot_cids or lines or not sh.get("no_dialogue")
                            or any(o["field"] in ("subtitle_timing", "subtitle_mask") for o in ovs)):
        raise ValueError(f"{where} broll 需显式无人、无对白，不接受字幕修补")
    official = (h3_prompt.compose(timed, shot_cids, char_map, [ov["field"] for ov in ovs], where)
                if "h3_action" in sh and not sh.get("broll") else "")

    mode = str(sh.get("first_frame_mode") or "comfy_i2i").strip().lower()
    review = {}
    card = ctx.get("cards", {}).get(sh.get("beat_id"))
    fantasy = bool(card and card["kind"] == "fantasy")
    if card:
        subjects = " / ".join(
            f"{char_map[c]['name']} {char_map[c]['lock']} {char_map[c].get('wardrobe', '')} {ctx['roles'][c]}"
            for c in shot_cids)
        review.update(beat_id=card["id"], story_kind=card["kind"], change=card["change"],
                      review_subject=subjects or "空镜，无角色")
        scene_type = photo_map.get(card.get("photo"), {}).get("scene_type")
        place = {"indoor_pool": "泳池", "locker_and_vanity": "更衣柜", "rest_lounge": "休息床"}.get(scene_type)
        if place:
            review["review_place"] = place
    if "visual_check" in sh:
        check = sh["visual_check"]
        real_scene = (str(sh.get("ref_photo_id") or "").strip()
                      and (mode == "comfy_i2i" or (not shot_cids and mode == "photo_crop")))
        if not (isinstance(check, str) and check.strip() and official and
                (real_scene or (fantasy and mode == "comfy_t2i" and not sh.get("ref_photo_id")))):
            raise ValueError(f"{where} visual_check 需写明观察点，使用 h3_action，人物须同景图生图")
        if sh.get("first_frame", f"{sid}_firstframe.jpg") != f"{sid}_firstframe.jpg":
            raise ValueError(f"{where} 需使用本镜审核锁定的首帧")
        review["visual_check"] = check.strip()
    if mode not in FIRST_FRAME_MODES:
        raise SystemExit(f"[compile] {where}: 未知 first_frame_mode={mode!r}")
    ref_photo_id = str(sh.get("ref_photo_id") or "").strip()
    ref_file = ""
    if ref_photo_id:
        if ref_photo_id not in photo_map:
            raise SystemExit(f"[compile] {where}: 找不到门店照片 {ref_photo_id!r}")
        ref_file = str(photo_map[ref_photo_id]["file"])
    role_ref = sh.get("cast_reference")
    ref_meta = {}
    if role_ref is not None:
        if (not isinstance(role_ref, dict) or shot_cids != [role_ref.get("id")]
                or not isinstance(role_ref.get("view"), str)
                or ref_photo_id or sh.get("ref_crop") or mode != "comfy_i2i"):
            raise ValueError(f"{where} cast_reference 仅供同一角色的单人图生图，不能混用门店底图或裁切")
        view = role_ref["view"]
        source = ctx["references"].get(shot_cids[0], {}).get(view)
        if not source:
            raise ValueError(f"{where} 找不到角色参考图 {view}，请检查 v2 角色库")
        ref_file = source["file"]
        ref_meta = {"cast_reference": {"id": shot_cids[0], "view": view, **source}}
        ref_crop = None
    else:
        ref_crop = _shot_ref_crop(sh, photo_map.get(ref_photo_id), mode, where)

    seed_override = overrides.last_set(ovs, "seed_start")
    denoise_override = overrides.last_set(ovs, "denoise")
    negative_extra = overrides.negative_extra(ovs)
    frame_extra = overrides.apply_extra("", ovs, "kf_extra_en").strip()
    if identity:
        frame_extra = (identity + " " + frame_extra).strip()
    denoise = denoise_override if denoise_override is not None else sh.get(
        "denoise", 0.65 if mode == "comfy_i2i" else 1.0)
    if (role_ref is not None or (review and mode == "comfy_i2i")) and (
            type(denoise) not in (int, float) or not 0 < denoise < 1):
        raise ValueError(f"{where} 角色参考图或同景图生图要求 0 < denoise < 1")
    subtitle_mask = overrides.last_set(ovs, "subtitle_mask")
    subtitle_timing = overrides.last_set(ovs, "subtitle_timing")
    if subtitle_timing and len(subtitle_timing["spans"]) != len(lines):
        raise SystemExit(f"[compile] {where} 的 subtitle_timing 必须逐句对应台词")
    roles = sh.get("fact_roles")
    if roles is not None and (not isinstance(roles, list) or len(roles) != len(lines)
                              or any(v not in ("疑问", "猜价", "纠正", "承诺", "普通") for v in roles)):
        raise ValueError(f"{where} fact_roles 应逐句指定疑问、猜价、纠正、承诺或普通")
    spec = ctx["spec"]
    slot = shot_spec.slot(sid, idx)
    shot = {
        "id": sid,
        "title": str(sh.get("title") or sid),
        **review,
        **({"cut_in": sh["cut_in"]} if "cut_in" in sh else {}),
        **({"director":sh["director"]} if "director" in sh else {}),
        "seconds": spec["seconds"],
        "frames": spec["frames"],
        **({"broll": True, "motion": sh.get("motion", "push_in"), "fps": spec["fps"]}
           if sh.get("broll") else ({"fast_slot": slot} if slot != idx else {})),
        "seed": int(seed_override if seed_override is not None
                    else sh.get("seed") or (ctx["seed_base"] + slot)),
        "speaker": " + ".join(char_map[c].get("name") or c for c in shot_cids),
        **({"cast_positions": positions} if positions else {}),
        **({"cast_ids": shot_cids} if "cast_ids" in sh else {}),
        **({"no_dialogue": True} if sh.get("no_dialogue") else {}),
        "first_frame": str(sh.get("first_frame") or f"{sid}_firstframe.jpg"),
        "first_frame_mode": mode,
        "ref_photo_id": ref_photo_id,
        **ref_meta,
        **({"ref_crop": ref_crop} if ref_crop else {}),
        "scene": str(sh.get("scene_name") or ""),
        "lines": lines,
        **({"fact_roles": roles} if roles else {}),
        **({"point": sh["point"]} if sh.get("point") else {}),
        "subtitle": [{"time": "TODO-按ASR实测", "text": t} for t in lines],
        "kf_prompt": kf_prompt,
        "motion_prompt": motion_prompt,
        "audio_prompt": audio_prompt,
        **({"h3_prompt": official} if official else {}),
        **({"subtitle_mask": subtitle_mask} if subtitle_mask else {}),
        **({"subtitle_timing": subtitle_timing} if subtitle_timing else {}),
        **({"overrides": overrides.summary(ovs)} if ovs else {}),
    }
    scene_id = f"scene_{idx:02d}"
    beat = {
        **review,
        "cell": idx,
        "shot": sid,
        "is_first_frame": True,
        "first_frame_mode": mode,
        "ref_image": ref_file,
        **ref_meta,
        **({"ref_crop": ref_crop} if ref_crop else {}),
        "denoise": float(denoise),
        "scene": scene_id,
        "characters": shot_cids,
        **({"cast_positions": positions} if positions else {}),
        "shot_type": str(sh.get("shot_type") or "medium shot"),
        "composition": str(sh.get("composition") or sh.get("scene_name") or "vertical 9:16 composition"),
        "action": str(sh.get("visual_action") or "natural standing pose"),
        "dialogue": " / ".join(lines),
        **({"image_prompt_extra": frame_extra} if frame_extra else {}),
        **({"negative_extra": negative_extra} if negative_extra else {}),
    }
    scene = {"id": scene_id, "name": str(sh.get("scene_name") or f"场景{idx}"),
             "lock": scene_lock, "ref_photo": ref_file}
    return {"shot": shot, "beat": beat, "scene": scene, "timed": timed}


def _collect_cast(ep: dict, char_map: dict) -> list[str]:
    """收集本集全部出场角色，写入顶层 characters（保证 check_shots 逐字校验通过）。"""
    used: list[str] = []
    candidates = list(ep.get("cast_ids") or [])
    for sh in ep.get("shots") or []:
        candidates += list(sh.get("cast_ids") or [])
        candidates += [str(d.get("speaker_id") or "").strip() for d in sh.get("dialogues") or []]
    for cid in candidates:
        if cid in char_map and cid not in used:
            used.append(cid)
    return used


def _resolve_spec(ep: dict, ep_dir: Path) -> dict:
    spec = dict(DEFAULT_H3_SPEC)
    prev_shots = ep_dir / "05_ComfyUI工作流" / "shots.json"
    if ep.get("schema") != script_v2.SCHEMA and prev_shots.is_file():
        try:
            prev = json.loads(prev_shots.read_text(encoding="utf-8-sig"))
            if isinstance(prev.get("spec"), dict) and prev["spec"]:
                spec = dict(prev["spec"])
        except (OSError, ValueError):
            pass  # 旧文件坏了不影响取默认规格；覆盖前 provenance.read_previous 会再报
    if isinstance(ep.get("spec"), dict) and ep["spec"]:
        spec.update(ep["spec"])
    fps, frames = spec.get("fps"), spec.get("frames")
    if type(fps) is not int or fps <= 0 or type(frames) is not int or frames <= 0 or frames % 17 != 5:
        raise ValueError("检查帧率与帧数，H3 需要正整数 fps 和 17k+5 帧")
    # Preserve equivalent historical rounding, including the generation key.
    declared = (ep.get("spec") or {}).get("seconds")
    if declared is not None and (type(declared) not in (int, float)
                                 or not abs(declared - frames / fps) <= 0.0005):
        raise ValueError("spec.seconds 与 frames/fps 冲突，请移除 seconds 或修正帧数")
    if declared is None:
        spec["seconds"] = round(frames / fps, 6)
    return spec


def compile_episode(episode_path: Path, force: bool = False) -> dict:
    """episode.json → shots.json + story_cards.json + 审阅单.md。

    先应用 overrides、跑全部规则（episode 级 R-H3-02 + shots 级检查），有 error 就不写任何文件；
    覆盖旧 shots.json 前做防手改检查（provenance 模块），并把旧运行字段搬进 state.json。
    """
    episode_path = episode_path.resolve()
    ep = _load_json(episode_path)
    ep_dir = episode_path.parent
    store_dir = _locate_store_dir(episode_path)
    profile = _load_json(store_dir / "store_profile.json")
    spec = _resolve_spec(ep, ep_dir)
    points = {p["id"]: p for p in profile.get("selling_points", [])}
    audited = any("status" in p for p in points.values())

    def check_point(label, key):
        if key and "selling_points" in profile and (
            key not in points or (audited and points[key].get("status") != "confirmed")
        ):
            raise ValueError(f"{label} 卖点不存在或待确认 {key}")

    if audited and ep.get("schema") == script_v2.SCHEMA:
        check_point("主卖点", ep.get("primary_selling_point"))
        for key in ep.get("secondary_selling_points") or []:
            check_point("辅助卖点", key)
    shot_specs = []
    for row in ep.get("shots", []):
        resolved = shot_spec.resolve(row, spec)
        shot_specs.append(resolved)
        row["seconds"] = resolved["seconds"]
        check_point(row.get("id", "分镜"), row.get("point"))
    cast_bible = _load_json(store_dir / "cast_bible.json")
    story = {}
    if story_flow.enabled(ep):
        actors = {a["id"]: a for a in cast_bible["characters"]}
        if story_flow.validate(ep, profile, actors) != 3:
            raise ValueError("请先完成剧情卡、角色卡与分镜，再编译")
        story = ep["story"]
    ep = script_v2.expand(ep, profile, spec["seconds"])

    style = str(ep.get("style_override") or profile.get("style_lock") or "").strip()
    if not style:
        raise SystemExit(f"[compile] 门店 {profile.get('store_name')} 缺少 style_lock，请先完成 Stage 0 建档")

    char_map = {}
    for actor in cast_bible.get("characters") or []:
        if not isinstance(actor, dict) or not actor.get("id"):
            continue
        if actor["id"] in char_map:
            raise ValueError(f"角色库中 ID 重复 {actor['id']}，请先核实角色")
        char_map[actor["id"]] = actor
    photo_map = {p["id"]: p for p in (profile.get("photos") or []) if isinstance(p, dict) and p.get("id")}
    tpl = str(ep.get("narrative_template") or "storefront_progressive").strip()
    tpl_meta = NARRATIVE_TEMPLATES.get(tpl, NARRATIVE_TEMPLATES["storefront_progressive"])
    pacing_key = str(ep.get("pacing_preset") or tpl_meta["default_pacing"]).strip()
    pacing_meta = PACING_PRESETS.get(pacing_key, PACING_PRESETS["comedy_fast"])
    for cid in ep.get("cast_ids") or []:
        if cid not in char_map:
            raise SystemExit(f"[compile] 未定义角色 {cid}")
    used_cids = _collect_cast(ep, char_map)
    review = (script_v2.cast_references(store_dir, list(char_map.values()), used_cids)
              if ep.get("schema") == script_v2.SCHEMA else [])
    seed_base = int(ep.get("seed_base") or 20262000)
    factor = duration.fitted_speed(ep_dir, ep, spec, pacing_meta["factor"])

    ctx = {"episode_id": ep.get("episode_id"), "char_map": char_map, "photo_map": photo_map,
           "cards": {b["id"]: b for b in story.get("beats", [])}, "roles": story.get("roles"),
           "used_cids": used_cids, "style": style, "pacing_meta": pacing_meta, "spec": spec,
           "seed_base": seed_base, "references": {c["id"]: c["references"] for c in review}}
    compiled = [
        _compile_shot(sh, idx, {**ctx, "spec": shot_specs[idx - 1]})
        for idx, sh in enumerate(ep.get("shots") or [], 1)
    ]
    ep_timed = {**ep, "shots": [c["timed"] for c in compiled]}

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
        "speedup": {"factor": factor, "tool": "pipeline/local_speedup.py", "method": method_str},
        "style": style,
        "characters": {cid: str(char_map[cid].get("lock") or "").strip()
                       for cid in used_cids if char_map[cid].get("lock")},
        "dialogue_style": pacing_meta["dialogue_style"],
        "shots": [c["shot"] for c in compiled],
    }
    if "post" in ep or "bgm" in ep:
        import post
        shots_data.update(post.options(ep))
    if ep.get("edit_style"):
        from jy_rounds import preset
        shots_data["edit_style"] = preset(ep["edit_style"])["name"]
    if isinstance(ep.get("opening_card"), dict) and ep["opening_card"].get("file"):
        shots_data["opening_card"] = ep["opening_card"]
    if str(ep.get("tail_subtitle") or "").strip():
        shots_data["tail_subtitle"] = str(ep["tail_subtitle"]).strip()

    n_beats = len(compiled)
    if not (1 <= n_beats <= 16):
        raise SystemExit(f"[compile] 本集 {n_beats} 镜，storyboard 网格只支持 1~16 镜")
    cards_data = {

        "project": shots_data["project"],
        "grid": n_beats,
        "seed_base": seed_base,
        "narrative_template": tpl,
        "speedup": shots_data["speedup"],
        "style": style,
        "negative": DEFAULT_NEGATIVE,
        "characters": [
            {"id": cid, "name": char_map[cid].get("name", cid), "name_en": char_map[cid].get("name_en", ""),
             "lock": char_map[cid].get("lock", ""), "wardrobe": char_map[cid].get("wardrobe", "")}
            for cid in used_cids
        ],
        "scenes": _unique_scenes([c["scene"] for c in compiled]),
        "beats": [c["beat"] for c in compiled],
    }

    if story:
        cards_data["story"] = story
        cards_data["plot_summary"] = ep["plot_summary"]
        cards_data["ending"] = ep["ending"]
    if ep.get("schema") == script_v2.SCHEMA:
        cards_data["cast_review"] = review
    ep_errors, ep_warnings = rules.run("episode", ep_timed)
    errors, warnings = check_shots(shots_data, i2v=True)
    errors, warnings = ep_errors + errors, ep_warnings + warnings
    if ep.get("schema") == script_v2.SCHEMA:
        timing, notes = script_v2.inspect_script(ep_timed,spec["seconds"],factor)
        shots_data["planned_exposure_s"] = timing
        warnings.extend(notes)
    shots_out = ep_dir / "05_ComfyUI工作流" / "shots.json"
    cards_out = ep_dir / "02_剧情卡" / "story_cards.json"
    review_out = ep_dir / "审阅单.md"
    result = {
        "episode_id": ep.get("episode_id"),
        "shots_json": str(shots_out),
        "story_cards": str(cards_out),
        "review_md": str(review_out),
        "errors": errors,
        "warnings": warnings,
        "written": False,
        "notes": [],
    }
    if errors:
        return result  # 有 error 不覆盖任何旧文件，旧产物保持可用

    notes = _guard_and_migrate(shots_out, shots_data, ep_dir, str(ep.get("episode_id") or ep_dir.name), force)
    notes += _backup_legacy_cards(cards_out, force)
    sources = (episode_path, store_dir / "cast_bible.json", store_dir / "store_profile.json")
    _save_json(shots_out, provenance.stamp(shots_data, *sources))
    _save_json(cards_out, provenance.stamp(cards_data, *sources))
    review_out.write_text(render_episode_review(ep_timed, shots_data, profile), encoding="utf-8")
    _write_dialogue_sheet(ep_dir, ep_timed, shots_data)
    if story:
        story_flow.sheets(ep_dir, ep_timed, profile, char_map, 3, factor)
    if ep.get("schema") == script_v2.SCHEMA:
        script_v2.write_script(ep_dir, ep_timed)
    return {**result, "written": True, "notes": notes}


def _unique_scenes(scenes: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for sc in scenes:
        if sc["id"] not in seen:
            seen.add(sc["id"])
            out.append(sc)
    return out


def _guard_and_migrate(shots_out: Path, shots_data: dict, ep_dir: Path, episode_id: str,
                       force: bool) -> list[str]:
    """覆盖前：拒绝手改过的 shots.json（--force 先备份）；旧运行字段搬进 state.json。返回提示。"""
    prev = provenance.read_previous(shots_out)
    if prev is None:
        return []
    notes = []
    edits = provenance.hand_edits(prev, shots_data, SILENCE_BOOST)
    if edits and not force:
        shown = "、".join(edits[:8]) + (f" 等 {len(edits)} 处" if len(edits) > 8 else "")
        raise SystemExit(
            f"[compile] {shots_out} 有不在 episode.json 里的改动：{shown}。\n"
            "  修复要写进 episode.json 对应镜头的 overrides（见 pipeline/overrides.py）再编译；"
            "确认可丢弃时加 --force（会先备份旧文件）"
        )
    if edits:
        notes.append(f"已备份手改过的旧 shots.json -> {provenance.backup(shots_out).name}")
    moved = provenance.migrate_runtime(prev, ledger.path_for(shots_out), episode_id, SILENCE_BOOST)
    if moved:
        notes.append(f"旧 shots.json 的坏 seed / 修改记录 / 静默加强已记入 state.json: {moved}")
    return notes


def _backup_legacy_cards(cards_out: Path, force: bool) -> list[str]:
    """story_cards.json 也可能被修复脚本改过：有来源哈希的按哈希判断，老文件一律先备份再覆盖。"""
    prev = provenance.read_previous(cards_out)
    if prev is None:
        return []
    meta = prev.get("compiled_from")
    if isinstance(meta, dict) and meta.get("content_sha") == provenance.content_sha(prev):
        return []
    if isinstance(meta, dict) and not force:
        raise SystemExit(f"[compile] {cards_out} 在编译后被改过；改动请写进 episode.json 的 overrides，"
                         "确认可丢弃时加 --force（会先备份旧文件）")
    return [f"已备份旧 story_cards.json -> {provenance.backup(cards_out).name}"]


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
        f"计划首次露出（秒） {shots_data.get('planned_exposure_s', '旧格式未估算')}",
        "## 分镜与台词表",
        "| 镜头 | 场景 | 首帧方式 | 实拍参考 | 片源与预计时长 | 台词（逐句） |",
        "|---|---|---|---|---|---|",
    ]
    for sh in shots_data["shots"]:
        source = (f"实拍动效 {sh['motion']} 静音" if sh.get("broll") else f"H3 {sh['frames']} 帧")
        estimate = shot_spec.seconds(sh, sh["seconds"], factor)
        dl = " / ".join(sh.get("lines") or []) or "（纯画面无台词）"
        lines.append(
            f"| {sh['id']} ({sh.get('title')}) | {sh.get('scene') or '—'} | "
            f"`{sh.get('first_frame_mode', 'comfy_i2i')}` | `{sh.get('ref_photo_id') or '—'}`"
            f"{'（安全框裁切）' if sh.get('ref_crop') else ''} | {source} · {estimate:.2f}s | {dl} |"
        )
    if any(sh.get("visual_check") for sh in shots_data["shots"]):
        lines += ["", "## 原速和变速片复核", ""]
        for sh in shots_data["shots"]:
            if sh.get("visual_check"):
                cut = {"hard": "硬切", "dissolve": "叠化"}.get(sh.get("cut_in"), "默认")
                lines.append(f"- {sh['id']}（{cut}）　{sh['visual_check']}")
    return "\n".join(lines) + "\n"


def _print_compile_result(res: dict) -> None:
    report_shots(res["errors"], res["warnings"], f"[compile:{res['episode_id']}]")
    for note in res.get("notes") or []:
        print(f"[compile] {note}")
    if res["written"]:
        print(f"[compile] 已输出:\n  - {res['shots_json']}\n  - {res['story_cards']}\n  - {res['review_md']}")
    else:
        print("[compile] 有规则错误，未写出任何文件（旧产物保持不变）；按上面的 [R-xx] 提示改 episode.json 后重跑")
