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
  python pipeline/campaign.py compile <episode.json> [--force]
  python pipeline/campaign.py compile-all <campaign_plan.json> [--force]
  python pipeline/campaign.py status <campaign_plan.json> [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from campaign_common import (  # noqa: F401  CAMPAIGN_SCHEMA 等保留 campaign.X 旧引用
    CAMPAIGN_SCHEMA,
    EPISODE_SCHEMA,
    FIRST_FRAME_MODES,
    NARRATIVE_TEMPLATES,
    PACING_PRESETS,
    _load_json,
    _locate_store_dir,
    _now,
    _save_json,
    episode_skeleton,
)
from episode_compiler import _print_compile_result, compile_episode, render_episode_review  # noqa: F401
from flow import generation_book, init_project as init_episode_dirs, shot_progress
from safe_crop import parse_safe_crop
import visual_review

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


def _episode_dir_name(ep: dict) -> str:
    eid = str(ep.get("id") or "ep_00").strip()
    if not eid or eid in (".","..") or any(c in eid for c in '/\\:*?"<>|'):
        raise ValueError(f"非法剧集 ID {eid}")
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

        ep_doc = episode_skeleton(
            ep["id"], title=ep.get("title", ""), template=tpl, pacing=pacing_key,
            cast_ids=ep.get("cast_ids") or [], seed_base=20262000 + idx * 100,
            photo_refs=ep.get("photo_refs") or [], pilot=ep.get("pilot", False),
            primary_selling_point=ep.get("primary_selling_point", ""),
            secondary_selling_points=ep.get("secondary_selling_points") or [],
            hook=ep.get("hook", ""), plot_summary=ep.get("plot_summary", ""),
            opening_card=opening_card, tail_subtitle=ep.get("tail_subtitle", ""),
        )
        _save_json(ep_json_path, ep_doc)
        created.append({"id": ep["id"], "dir": str(ep_dir), "skipped": False})
    return created


# ---------- 6. 战役全局进度看板 ----------

def _legacy_verdict(path: Path, shot: dict) -> str | None:
    if not path.is_file():
        return None
    try:
        result = _load_json(path)
        if "expected" in result and "lines" in shot and result["expected"] != shot["lines"]:
            return "fail"
        return str(result.get("verdict") or "")
    except (AttributeError, OSError, TypeError, ValueError):
        return "fail"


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


def _legacy_progress(ep_dir: Path, shot: dict, sid: str, idx: int) -> tuple[bool, bool]:
    """无编译指纹和账本的旧工程仍可跨机查阅历史记录。"""
    qa_dir = ep_dir / "03_分镜/qa"
    verdict = _legacy_verdict(qa_dir / f"{sid}.asr.json", shot) or _latest_run_verdict(ep_dir, sid)
    source = verdict == "pass" if verdict else (qa_dir / f"{sid}_sheet.jpg").is_file()
    return source, source and _legacy_verdict(qa_dir / f"fast_{idx:02d}.asr.json", shot) == "pass"


def delivery_status(ep_dir: Path) -> str:
    from state import evidence_matches, file_sha256
    deliver = ep_dir / "07_交付"
    manifest = deliver / "delivery.json"
    if manifest.is_file():
        data = _load_json(manifest)
        artifact = deliver / Path(data.get("file", "")).name
        if not artifact.is_file():
            return "media_missing"
        if data.get("sha256") != file_sha256(artifact):
            return "stale"
        for name, digest in data.get("dependencies", {}).items():
            path = ep_dir / name
            if not path.resolve().is_relative_to(ep_dir.resolve()):
                return "stale"
            if not path.is_file():
                return "media_missing" if path.suffix.lower() == ".mp4" else "stale"
            if not evidence_matches(path, digest):
                return "stale"
        if data.get("verdict") == "PASS" and data.get("report_sha"):
            report = deliver / "质检报告.md"
            if evidence_matches(report, data["report_sha"]):
                return "delivered"
        return "exported"
    from delivery import missing_export, verified
    if missing_export(ep_dir):
        return "media_missing"
    if verified(ep_dir):
        return "verified"
    if any(deliver.glob("*.mp4")):
        return "exported"
    return "legacy_report" if (deliver / "质检报告.md").is_file() else "pending"


def _episode_delivered(ep_dir: Path) -> bool:
    return delivery_status(ep_dir) == "delivered"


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
        local = local_ready = 0
        fast_pass = 0
        visual = {}
        if compiled:
            sdata = _load_json(shots_path)
            shots = sdata.get("shots") or []
            shot_total = len(shots)
            book = generation_book(ep_dir, sdata)
            ready = set()
            clips = ep_dir / "04_切片视频"
            reports_only = not any(clips.glob("*.mp4")) and not any((clips / "fast").glob("*.mp4"))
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
                if book is None:
                    source_ok, fast_ok = _legacy_progress(ep_dir, s, sid, idx)
                else:
                    source_ok, fast_ok = shot_progress(ep_dir, sdata, book, idx, reports_only=reports_only)
                if s.get("broll"):
                    local += 1
                    local_ready += fast_ok
                else:
                    src_pass += source_ok
                fast_pass += fast_ok
                if book is not None and fast_ok:
                    ready.add(sid)
            visual = visual_review.summary(ep_dir, sdata, book, ready)
            if visual and reports_only and ready:
                visual["reports_only"] = True

        rounds = ep_dir / "06_剪映工程" / "rounds"
        jy_req = (
            (ep_dir / "06_剪映工程" / "jianying_request.json").is_file()
            or (rounds / "r01_request.json").is_file()
            or (rounds / "r04_verify.json").is_file()
        )
        delivery = delivery_status(ep_dir)
        delivered = delivery == "delivered"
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
            "h3_pass": f"{src_pass}/{shot_total - local}",
            **({"broll_ready": f"{local_ready}/{local}"} if local else {}),
            "fast_pass": f"{fast_pass}/{shot_total}" if shot_total else "0/0",
            **visual,
            "jianying_ready": jy_req,
            "delivered": delivered, "delivery": delivery,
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
    p_cmp.add_argument("--force", action="store_true",
                       help="旧 shots.json 有不在 episode.json 里的改动时仍覆盖（先备份为 *_时间.bak.json）")

    p_cmp_all = sub.add_parser("compile-all", help="批量编译战役下全部 episode.json")
    p_cmp_all.add_argument("plan")
    p_cmp_all.add_argument("--force", action="store_true", help="同 compile --force")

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
        res = compile_episode(Path(a.episode), force=a.force)
        _print_compile_result(res)
        sys.exit(1 if res["errors"] else 0)
    elif a.cmd == "compile-all":
        pp = Path(a.plan).resolve()
        plan = _load_json(pp)
        camp_dir = pp.parent
        failed = int(not plan.get("episodes") or len(plan["episodes"]) != plan.get("target_count", len(plan["episodes"])))
        for ep in plan.get("episodes") or []:
            ep_file = _resolve_episode_dir(camp_dir, ep) / "episode.json"
            if not ep_file.is_file():
                print(f"[compile-all] 跳过 {ep['id']}：缺少 episode.json")
                failed += 1
                continue
            try:
                res = compile_episode(ep_file, force=a.force)
            except (SystemExit, ValueError, OSError, KeyError) as exc:
                print(f"[compile-all] {ep['id']}: {exc}")
                failed += 1
                continue
            _print_compile_result(res)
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
                    f"首帧 {r['first_frames']} | 原速听写 {r['h3_pass']} | 实拍动效 {r.get('broll_ready', '-')} | 剪辑片就绪 {r['fast_pass']} | "
                    f"画面 {r.get('visual_pass', '-')} | "
                    f"剪映请求 {'✅' if r['jianying_ready'] else '⬜'} | 成片 {'✅' if r['delivered'] else '⬜'}"
                )
            print("=" * 100)


if __name__ == "__main__":
    main()
