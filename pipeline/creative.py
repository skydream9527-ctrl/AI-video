"""Campaign brief, ranked ideas and human-readable creative review."""

import math
import re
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


def setup(folder: Path, count: int, points: list[str], batch_size=4):
    cfg = brief(count, points, batch_size)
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


def rank(ideas, cfg, profile):
    count = cfg["target_count"]
    lower, upper = duration.policy(cfg)[0] or (0, 0)
    if not math.ceil(1.5 * count) <= len(ideas) <= 2 * count:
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
        if "inspiration_id" in item:
            if sources is None:
                import library

                sources = {row["id"] for row in library.load_items()}
            ref = item["inspiration_id"]
            if not isinstance(ref, str) or ref not in sources:
                raise ValueError(f"{key} 引用的灵感不存在，请核对 inspiration_id")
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
        ranked.append({**item, "score": sum(item["scores"][k] for k in WEIGHTS)})
    return sorted(ranked, key=lambda x: (-x["score"], x["id"]))


def select(ranked, cfg, ids=None):
    by_id = {row["id"]: row for row in ranked}
    picked = list(ids or [])
    count = cfg["target_count"]
    if not picked:
        for point in cfg["primary_selling_points"]:
            key = next(
                (c["id"] for c in ranked if c["primary_selling_point"] == point), None
            )
            if key and key not in picked:
                picked.append(key)
        for row in ranked:
            if len(picked) >= count:
                break
            if row["id"] not in picked:
                picked.append(row["id"])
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
    return (
        [
            {
                **row,
                "id": f"ep_{i:02d}",
                "idea_id": row["id"],
                "pilot": row["id"] in pilots,
            }
            for i, row in enumerate(chosen, 1)
        ],
        [r for r in ranked if r["id"] not in picked],
    )


def similarities(ideas):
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
        shared = a.get("inspiration_id") and a["inspiration_id"] == b.get("inspiration_id")
        if shared:
            reasons.append(f"同源 {a['inspiration_id']}")
        if not series and similar(a.get("relationship"), b.get("relationship")):
            reasons.append("relationship")
        if (
            a.get("photo_refs")
            and a["photo_refs"][0] == (b.get("photo_refs") or [None])[0]
        ):
            reasons.append("首图")
        if shared or len(reasons) > 1 or set(reasons).intersection(
            ("hook", "plot_summary", "dialogue_preview")
        ):
            hits.append(f"{a['id']} ↔ {b['id']} 同近项 {'、'.join(reasons)}")
    return hits


def plan_campaign(folder: Path, ids=None):
    from collections import Counter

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
    review = [
        "# 候选排序",
        "",
        "| 编号 | 灵感编号 | 标题 | 分数 | 状态 | 理由 |",
        "|---|---|---|---|---|---|",
    ]
    for r in ranked:
        review.append(
            f"| {r['id']} | {r.get('inspiration_id', '—')} | {r['title']} | {r['score']} | {'备用' if r in backup else '正式'} | {r.get('rationale', '')} |"
        )
    review.extend(["", "## 需人工复核的相似项", "", *similarities(selected)])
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
            f"| {r['id']} | {r['audience']} | {r['duration']}s | {r['difficulty']} | {r['relationship']} | {r['idea_id']} | {r.get('inspiration_id', '—')} |"
        )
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
