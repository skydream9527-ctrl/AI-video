"""Campaign brief, ranked ideas, portfolio selection and human-readable creative review."""

import math
import re
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path

import duration
from campaign_common import (
    NARRATIVE_TEMPLATES,
    _load_json,
    _locate_store_dir,
    _save_json,
)

WEIGHTS = {
    "hook": 20,
    "selling": 20,
    "originality": 15,
    "assets": 15,
    "feasibility": 15,
    "conversion": 10,
    "cost": 5,
}


def brief(count, points, batch_size=4):
    if not 1 <= count <= 20 or not points or len(set(points)) > count or batch_size < 1:
        raise ValueError("条数需在 1～20 之间，至少一个宣传重点，批次大小为正")
    return {
        "schema": "ai-video-brief/v1",
        "target_count": count,
        "duration_range": [25, 45],
        "duration_strict": False,
        "primary_selling_points": list(points),
        "audience": [],
        "preferred_styles": [],
        "platform": "",
        "pilot_count": min(2, count),
        "batch_size": batch_size,
        "attempt_limit": 3,
        "episode_budget": 18,
        "campaign_budget": count * 18,
        "minutes_per_attempt": None,
    }


def setup(folder: Path, count: int, points: list[str], batch_size=4, *, story_first=False):
    cfg = brief(count, points, batch_size)
    if story_first:
        cfg.update(story_first=True, duration_range=[30, 40])
    validate_points(_locate_store_dir(folder), points)
    for name, data in (
        ("brief.json", cfg),
        ("creative_pool.json", {"weights": WEIGHTS, "ideas": []}),
    ):
        path = folder / name
        if not path.exists():
            _save_json(path, data)
    return _load_json(folder / "brief.json")


def validate_points(store, points):
    profile = _load_json(store / "store_profile.json")
    allowed = {
        p["id"] for p in profile["selling_points"] if p.get("status") == "confirmed"
    }
    if set(points) - allowed:
        raise ValueError("宣传重点须绑定已确认的门店卖点")


def objective_audit(item: dict, profile: dict) -> dict:
    """用门店实拍档案与单卡制作常识校核主观评分，标出明显偏乐观的打分。"""
    import library
    from safe_crop import parse_safe_crop

    photo_map = {
        p["id"]: p for p in (profile.get("photos") or []) if isinstance(p, dict) and p.get("id")
    }
    refs = item.get("photo_refs") or []
    uncropped_text = [
        pid
        for pid in refs
        if (rec := photo_map.get(pid))
        and (rec.get("has_text") or rec.get("has_screen"))
        and parse_safe_crop(rec.get("safe_crop"))[0] is None
    ]
    est_shots = item.get("estimated_shots")
    cast_ids = item.get("cast_ids") or []
    scores = item.get("scores") or {}
    alerts = []

    if uncropped_text and scores.get("assets", 0) >= 14:
        alerts.append(
            f"assets 评 {scores['assets']}/15 偏乐观：引用了含文字/亮屏且无 safe_crop 的照片 {', '.join(uncropped_text)}"
        )
    if isinstance(est_shots, int) and est_shots >= 6 and len(cast_ids) >= 2 and scores.get("cost", 0) >= 5:
        alerts.append(f"cost 评 {scores['cost']}/5 偏乐观：{est_shots} 镜多人配置单卡耗时与重试风险较高")
    if item.get("difficulty") in ("高", "high") and scores.get("feasibility", 0) >= 14:
        alerts.append(f"feasibility 评 {scores['feasibility']}/15 与高难度标注矛盾")

    pattern = library.infer_pattern(item)
    track = item.get("track") or (
        "promo"
        if item.get("edit_style") == "promo"
        else "sensory"
        if item.get("edit_style") == "ambient"
        else "drama_comedy"
    )
    risk = "high" if (uncropped_text or item.get("difficulty") in ("高", "high")) else (
        "low" if (len(cast_ids) == 1 or item.get("difficulty") in ("低", "low")) else "medium"
    )
    return {
        "story_pattern": pattern,
        "track": track,
        "production_risk": risk,
        "uncropped_text_photos": uncropped_text,
        "score_alerts": alerts,
    }


def rank(ideas, cfg, profile):
    import library

    count = cfg["target_count"]
    lower, upper = duration.policy(cfg)[0] or (0, 0)
    min_candidates = count if count <= 2 else math.ceil(1.5 * count)
    max_candidates = max(4, 2 * count) if count <= 2 else 2 * count
    if not min_candidates <= len(ideas) <= max_candidates:
        raise ValueError("候选数量应为目标的 1.5～2 倍")
    if not 1 <= cfg["pilot_count"] <= count or not 0 < lower <= upper:
        raise ValueError("检查样片数量和时长范围")
    photos = {
        p["id"] for p in profile["photos"] if "exclude" not in p.get("usable_as", [])
    }
    confirmed = {
        p["id"] for p in profile["selling_points"] if p.get("status") == "confirmed"
    }
    seen = set()
    ranked = []
    sources = None
    for item in ideas:
        if cfg.get("story_first"):
            item = {**item, "story_first": True}
        for k in (
            "id",
            "title",
            "template",
            "hook",
            "plot_summary",
            "primary_selling_point",
            "audience",
            "structure",
            "relationship",
            "ending",
            "difficulty",
            "photo_refs",
            "scores",
        ):
            if not item.get(k):
                raise ValueError(f"{item.get('id')} 缺少 {k}")
        key = item["id"]
        if not re.fullmatch(r"[\w-]+", key) or key in seen:
            raise ValueError(f"重复或不合法的创意 ID {key}")
        seen.add(key)
        if "story_id" in item or item.get("story_first"):
            import story_flow

            story_flow.require(item, story_flow.TEXT, key)
            if "story_id" in item:
                story_flow.source(item["story_id"])
        if "inspiration_id" in item:
            if sources is None:
                sources = {row["id"] for row in library.load_items()}
            ref = item["inspiration_id"]
            if not isinstance(ref, str) or ref not in sources:
                raise ValueError(f"{key} 引用的灵感不存在，请核对 inspiration_id")
        if "track" in item and item["track"] not in library.TRACKS:
            raise ValueError(f"{key} 赛道 track 无效")
        if "story_pattern" in item and item["story_pattern"] not in library.STORY_PATTERNS:
            raise ValueError(f"{key} 母题 story_pattern 无效")
        if "selling_point_kind" in item and item["selling_point_kind"] not in library.SELLING_KINDS:
            raise ValueError(f"{key} 卖点类型 selling_point_kind 无效")
        if item.get("edit_style"):
            from jy_rounds import preset

            preset(item["edit_style"])
        if (
            item["template"] not in NARRATIVE_TEMPLATES
            or set(item["photo_refs"]) - photos
        ):
            raise ValueError(f"{key} 模板或照片无效")
        if item["primary_selling_point"] not in cfg["primary_selling_points"] or (
            {item["primary_selling_point"], *item.get("secondary_selling_points", [])}
            - confirmed
        ):
            raise ValueError(f"{key} 使用未确认或非目标卖点")
        if not lower <= duration.seconds(item.get("duration")) <= upper:
            raise ValueError(f"{key} 时长超范围")
        if any(
            type(item["scores"].get(k)) not in (float, int)
            or not 0 <= item["scores"][k] <= w
            for k, w in WEIGHTS.items()
        ):
            raise ValueError(f"{key} 评分不完整或超过分值")
        audit = objective_audit(item, profile)
        ranked.append(
            {
                **item,
                "score": sum(item["scores"][k] for k in WEIGHTS),
                "_audit": audit,
            }
        )
    return sorted(ranked, key=lambda x: (-x["score"], x["id"]))


def _portfolio_score(row, chosen, count):
    import library

    score = float(row["score"])
    if count < 4:
        return score
    pattern = row.get("_audit", {}).get("story_pattern") or library.infer_pattern(row)
    if pattern != "general":
        same_pat = sum(
            1
            for c in chosen
            if (c.get("_audit", {}).get("story_pattern") or library.infer_pattern(c)) == pattern
            and not (row.get("series") and row["series"] == c.get("series"))
        )
        if same_pat:
            score -= 6.0 * same_pat

    tpl_counts = Counter(c["template"] for c in chosen)
    if tpl_counts[row["template"]] == 0:
        score += 4.0
    elif tpl_counts[row["template"]] >= max(2, count // 2):
        score -= 3.0

    if row.get("selling_point_kind") == "decision_reason":
        dec_count = sum(1 for c in chosen if c.get("selling_point_kind") == "decision_reason")
        if dec_count < max(1, count // 4):
            score += 3.0

    risk = row.get("_audit", {}).get("production_risk")
    if risk == "low":
        low_count = sum(1 for c in chosen if c.get("_audit", {}).get("production_risk") == "low")
        if low_count < max(1, int(count * 0.35)):
            score += 2.0
    elif risk == "high":
        score -= 2.0

    # 避免把同一条灵感连续改写多遍占满正式名额
    insp = row.get("inspiration_id")
    if insp and any(c.get("inspiration_id") == insp for c in chosen):
        score -= 10.0

    return score


def select(ranked, cfg, ids=None):
    by_id = {row["id"]: row for row in ranked}
    picked = list(ids or [])
    count = cfg["target_count"]
    if not picked:
        # 第一步：保证每个主卖点先占住至少 1 个名额
        for point in cfg["primary_selling_points"]:
            key = next(
                (c["id"] for c in ranked if c["primary_selling_point"] == point), None
            )
            if key and key not in picked:
                picked.append(key)
        # 第二步：按“质量分 + 组合多样性（母题/模板/转化/低风险）”动态补齐剩余名额
        chosen_rows = [by_id[k] for k in picked]
        remaining = [row for row in ranked if row["id"] not in picked]
        while len(picked) < count and remaining:
            best = max(
                remaining,
                key=lambda r: (_portfolio_score(r, chosen_rows, count), r["score"], -ord(r["id"][0]) if r["id"] else 0, r["id"] == ""),
            )
            # 当所有动态分并列时，严格沿用 ranked 里的 (-score, id) 顺序
            top_eff = _portfolio_score(best, chosen_rows, count)
            best = next(
                r for r in remaining if abs(_portfolio_score(r, chosen_rows, count) - top_eff) <= 1e-9
            )
            picked.append(best["id"])
            chosen_rows.append(best)
            remaining.remove(best)

    if len(picked) != count or len(set(picked)) != count or set(picked) - by_id.keys():
        raise ValueError("正式创意数量、编号或去重检查失败")
    chosen = [by_id[k] for k in picked]
    if set(cfg["primary_selling_points"]) - {
        row["primary_selling_point"] for row in chosen
    }:
        raise ValueError("正式创意未覆盖宣传重点")
    pilots = [r["id"] for r in chosen if r.get("pilot")]
    if not pilots:
        pilots = picked[: cfg["pilot_count"]]
    if len(pilots) != cfg["pilot_count"]:
        raise ValueError("Pilot 数量与 brief 不符")
    clean_selected = [
        {
            **{k: v for k, v in row.items() if k != "_audit"},
            "id": f"ep_{i:02d}",
            "idea_id": row["id"],
            "pilot": row["id"] in pilots,
        }
        for i, row in enumerate(chosen, 1)
    ]
    clean_backup = [
        {k: v for k, v in r.items() if k != "_audit"}
        for r in ranked
        if r["id"] not in picked
    ]
    return clean_selected, clean_backup


def similarities(ideas):
    import library

    def clean(text):
        return re.sub(r"[\W_]+", "", str(text or "").lower())

    def similar(a, b):
        a, b = clean(a), clean(b)
        return a and b and SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.75

    hits = []
    for a, b in combinations(ideas, 2):
        series = a.get("series") and a["series"] == b.get("series")
        fields = ("hook", "plot_summary", "dialogue_preview", "structure", "ending")
        reasons = [k for k in fields if similar(a.get(k), b.get(k))]
        if a.get("story_id") and a["story_id"] == b.get("story_id"):
            reasons.append(f"同源 {a['story_id']}")
        shared = a.get("inspiration_id") and a["inspiration_id"] == b.get("inspiration_id")
        if shared:
            reasons.append(f"同源 {a['inspiration_id']}")
        pat_a = a.get("_audit", {}).get("story_pattern") or library.infer_pattern(a)
        pat_b = b.get("_audit", {}).get("story_pattern") or library.infer_pattern(b)
        same_pattern = not series and pat_a != "general" and pat_a == pat_b
        if same_pattern:
            reasons.append(f"同母题 {pat_a}")
        if not series and similar(a.get("relationship"), b.get("relationship")):
            reasons.append("relationship")
        if (
            a.get("photo_refs")
            and a["photo_refs"][0] == (b.get("photo_refs") or [None])[0]
        ):
            reasons.append("首图")
        if shared or same_pattern or len(reasons) > 1 or set(reasons).intersection(
            ("hook", "plot_summary", "dialogue_preview")
        ):
            hits.append(f"{a['id']} ↔ {b['id']} 同近项 {'、'.join(reasons)}")
    return hits


def plan_campaign(folder: Path, ids=None):
    import library
    from campaign import render_campaign_markdown, validate_campaign

    store = _load_json(_locate_store_dir(folder) / "store_profile.json")
    cfg = _load_json(folder / "brief.json")
    ranked = rank(_load_json(folder / "creative_pool.json")["ideas"], cfg, store)
    selected, backup = select(ranked, cfg, ids)
    target = folder / "campaign_plan.json"
    old = _load_json(target)
    if (
        list((folder / "episodes").glob("*/episode.json"))
        and selected != old["episodes"]
    ):
        raise ValueError("已有单集，禁止改变编号及覆盖企划。请另建批次或手工核对变更")
    data = {
        **old,
        "episodes": selected,
        "target_count": cfg["target_count"],
        "reserve": [r["id"] for r in backup],
    }
    errors, warnings = validate_campaign(data, store)
    if errors:
        raise ValueError("，".join(errors))
    photos = Counter(pid for row in selected for pid in row["photo_refs"])
    attempts = sum(r.get("estimated_shots", 5) for r in selected)
    minutes = cfg.get("minutes_per_attempt")
    cost = (
        f"预计 {attempts} 镜（缺省按 5 镜），每镜一次约 {attempts * minutes:.1f} 分钟"
        if minutes
        else f"预计 {attempts} 镜（缺省按 5 镜），暂无单镜计时"
    )
    selected_idea_ids = {r["idea_id"] for r in selected}
    tpl_dist = Counter(r["template"] for r in selected)
    pat_dist = Counter(library.infer_pattern(r) for r in selected)
    kind_dist = Counter(r.get("selling_point_kind", "未标注") for r in selected)
    audit_by_id = {r["id"]: r.get("_audit", {}) for r in ranked}
    score_alerts = [
        f"- `{r['id']}` ({r['title']})：{'；'.join(alerts)}"
        for r in ranked
        if r["id"] in selected_idea_ids
        for alerts in [audit_by_id[r["id"]].get("score_alerts") or []]
        if alerts
    ]
    health_lines = [
        "## 组合健康度总览",
        "",
        f"- 模板分布：{'、'.join(f'{k} ×{v}' for k, v in tpl_dist.items())}",
        f"- 母题分布：{'、'.join(f'{k} ×{v}' for k, v in pat_dist.items())}",
        f"- 卖点类型：{'、'.join(f'{k} ×{v}' for k, v in kind_dist.items())}",
    ]
    hot_patterns = [f"{k}({v}条)" for k, v in pat_dist.items() if k != "general" and v >= 3]
    if hot_patterns:
        health_lines.append(f"- ⚠️ 高频重复母题预警：{'、'.join(hot_patterns)}，建议换用不同母题避免审美疲劳")
    if len(selected) >= 4 and kind_dist.get("decision_reason", 0) == 0 and kind_dist.get("未标注", 0) == 0:
        health_lines.append("- ⚠️ 缺少 decision_reason（决策理由/团购转化）型创意，建议补充")
    if score_alerts:
        health_lines.extend(["", "### 主观评分客观校核提醒", "", *score_alerts])

    review = [
        "# 候选排序",
        "",
        "| 编号 | 灵感编号 | 标题 | 赛道 / 母题 | 分数 | 状态 | 理由 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in ranked:
        a = r.get("_audit", {})
        tag = f"{a.get('track', '-')} / {a.get('story_pattern', '-')}"
        review.append(
            f"| {r['id']} | {r.get('story_id') or r.get('inspiration_id', '—')} | {r['title']} | {tag} | {r['score']} | {'备用' if r['id'] not in selected_idea_ids else '正式'} | {r.get('rationale', '')} |"
        )
    review.extend(["", *health_lines, "", "## 需人工复核的相似项", "", *similarities(selected)])
    md = [
        render_campaign_markdown(data, store),
        "## 制作安排",
        "",
        cost,
        "",
        "照片拟用次数 " + "、".join(f"{k} ×{v}" for k, v in photos.items()),
        "",
        "| 集 | 受众 | 时长 | 难度 | 角色关系 | 创意 | 灵感编号 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in selected:
        md.append(
            f"| {r['id']} | {r['audience']} | {r['duration']}s | {r['difficulty']} | {r['relationship']} | {r['idea_id']} | {r.get('story_id') or r.get('inspiration_id', '—')} |"
        )
    for r in selected:
        if r.get("story_id") or r.get("story_first"):
            md.extend(["", f"### {r['id']}　{r['title']}", "", r["plot_summary"], "", r["ending"],
                       "", f"动机　{r['motivation']}", "", f"冲突　{r['conflict']}"])
    _save_json(target, data)
    (folder / "creative_review.md").write_text(
        "\n".join(review) + "\n", encoding="utf-8"
    )
    (folder / "总企划表.md").write_text(
        "\n".join(md + ["", *warnings]) + "\n", encoding="utf-8"
    )
    return {
        "selected": len(selected),
        "backup": len(backup),
        "warnings": warnings,
        "review": str(folder / "creative_review.md"),
    }
