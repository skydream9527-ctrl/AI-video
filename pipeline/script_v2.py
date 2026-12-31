"""Compact episode authoring and review documents. Never write over episode.json."""

from pathlib import Path

import shot_spec
from campaign_common import NARRATIVE_TEMPLATES, PACING_PRESETS, SKELETON_LINES

SCHEMA = "ai-video-episode/v2"


def preview_spans(row, seconds):
    lines = row.get("say", [])
    if (not row.get("h3_action") or not lines or seconds >= 8.5
            or any(o.get("field") == "dialogue_timing" for o in row.get("overrides", []))):
        return SKELETON_LINES
    # H3 receives dialogue tags. These timestamps are only used for editing estimates.
    start, end = 0.4, int((seconds - 0.9) * 10) / 10
    if end - start < (1.8 if len(lines) == 2 else 0.5):
        raise ValueError(f"{row.get('id', '分镜')} 过短，请减少台词或延长片段")
    if len(lines) == 1:
        return [(start, end)]
    a, b = (max(1, len(line[1])) for line in lines)
    gap = 1.5 if row.get("visual_check") and end - start >= 3.5 else 0.9
    budget = end - start - gap
    cut = round(start + max(0.5, min(budget - 0.5, budget * a / (a + b))), 1)
    return [(start, cut), (round(cut + gap, 1), end)]


def expand(ep: dict, profile: dict, seconds=10.125) -> dict:
    if ep.get("schema") != SCHEMA:
        return ep
    if (
        ep.get("narrative_template") not in NARRATIVE_TEMPLATES
        or ep.get("pacing_preset") not in PACING_PRESETS
    ):
        raise ValueError("未知叙事模板或节奏")
    shots = []
    photos = {p["id"]: p for p in profile["photos"]}
    for i, row in enumerate(ep["shots"], 1):
        ref = row.get("photo", "")
        lines = row.get("say", [])
        if len(lines) > 2:
            raise ValueError("精简格式每镜最多两句，更多台词请拆镜")
        if any(not isinstance(line, (list, tuple)) or not 2 <= len(line) <= 3
               or not isinstance(line[1], str) or not line[1].strip() for line in lines):
            raise ValueError("say 应为 [角色 ID, 台词, 可选语气]")
        cast = row.get("cast", ep.get("cast_ids", []))
        dialogue = []
        for line, (start, end) in zip(lines, preview_spans(row, row.get("seconds", seconds))):
            dialogue.append(
                {
                    "speaker_id": line[0],
                    "text": line[1],
                    "tone": line[2] if len(line) > 2 else "",
                    "start_s": start,
                    "end_s": end,
                }
            )
        if not row.get("action") or not row.get("scene"):
            raise ValueError(f"镜头 {i} 缺少 scene 或 action")
        director = {
            k: row.get(k, "")
            for k in (
                "purpose",
                "shot_type",
                "camera",
                "action",
                "gaze",
                "transition",
                "difficulty",
            )
        }
        action = row["action"] + (". " + row["gaze"] if row.get("gaze") else "")
        shots.append(
            {
                **row,
                "director": director,
                "id": row.get("id", f"shot_{i:02d}"),
                "cast_ids": cast,
                "dialogues": dialogue,
                "no_dialogue": not dialogue,
                "ref_photo_id": ref,
                "scene_name": photos.get(ref, {}).get("area") or row["scene"],
                "scene_lock": row["scene"],
                "visual_action": action,
                "camera_move": row.get("camera", "slow push in"),
                "first_frame_mode": row.get(
                    "mode", "comfy_i2i" if ref or row.get("cast_reference") else "comfy_t2i"
                ),
            }
        )
    return {**ep, "shots": shots}


def write_script(folder: Path, ep: dict):
    out = folder / "01_需求与脚本"
    out.mkdir(exist_ok=True)
    fields = {
        "hook": "开场",
        "plot_summary": "梗概",
        "motivation": "动机",
        "conflict": "冲突",
        "emotion": "情绪变化",
        "cta": "行动引导",
        "primary_selling_point": "主卖点",
    }
    card = [f"# {ep.get('title', '')}", ""] + [
        f"- {label}　{ep.get(k, '待补')}" for k, label in fields.items()
    ]
    (out / "创意卡.md").write_text("\n".join(card) + "\n", encoding="utf-8")
    body = ["# 剧本", ""]
    for s in ep["shots"]:
        body.extend(
            [
                f"## {s['id']}　{s.get('purpose', '')}　{s['scene_name']}",
                "",
                s["visual_action"],
                "",
            ]
        )
        body.append(" · ".join(str(v) for v in s["director"].values() if v))
        if s.get("cut_in"):
            body.append("- 切入方式　" + ("硬切" if s["cut_in"] == "hard" else "叠化"))
        if s.get("visual_check"):
            body.append(f"- 画面复核　{s['visual_check']}")
        body.extend(f"- {d['speaker_id']}　{d['text']}" for d in s["dialogues"])
        body.append("")
    (out / "剧本.md").write_text("\n".join(body), encoding="utf-8")


def inspect_script(ep, seconds, factor):
    issues = [
        f"待补 {k}"
        for k in ("hook", "motivation", "conflict", "emotion", "cta")
        if not ep.get(k)
    ]
    op = ep.get("opening_card") or {}
    offset = float(op.get("duration", .8)) if op.get("file") and str(op.get("mode")).strip().lower() == "prepend" else 0
    times = {"门店": 0 if op.get("file") else None, "主卖点": None}
    spoken = [s for s in ep["shots"] if s.get("dialogues")]
    if len(spoken) >= 4 and all(len(s["dialogues"]) == 2 for s in spoken):
        issues.append("每个对白镜头都是两句，检查能否用动作反应替掉重复解说")
    if len(ep["shots"]) >= 4 and len({shot_spec.seconds(s, seconds, factor) for s in ep["shots"]}) == 1:
        issues.append("全片等长镜头，复核动作落点及换场节奏，可逐镜设置 length")
    for row in ep["shots"]:
        if not row.get("cast_ids") and shot_spec.seconds(row, seconds, factor) > 3:
            issues.append(f"{row['id']} 空镜超过 3 秒，确认有信息变化或缩短至 micro")
        if (
            times["门店"] is None
            and row.get("ref_photo_id")
            and row["first_frame_mode"] != "comfy_t2i"
        ):
            times["门店"] = round(offset, 2)
        if (
            times["主卖点"] is None
            and row.get("point")
            and row["point"] == ep.get("primary_selling_point")
        ):
            times["主卖点"] = round(offset, 2)
        offset += shot_spec.seconds(row, seconds, factor)
    for key, t in times.items():
        if t is None or t > (5 if key == "门店" else 10):
            issues.append(
                f"复核{key}首次露出（预计 {t} 秒）"
                if t is not None
                else f"未标注{key}镜头"
            )
    return times, issues


def cast_references(store: Path, characters: list, used: list):
    from state import file_sha256

    result = []
    for char in characters:
        if char["id"] not in used:
            continue
        views = {}
        for view, relative in char.get("references", {}).items():
            path = (store / relative).resolve()
            if (Path(relative).is_absolute() or not path.is_relative_to(store.resolve())
                    or not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}):
                raise ValueError(f"角色 {char['id']} 缺少参考图 {view}")
            views[view] = {"file": relative, "sha256": file_sha256(path)}
        result.append({**char, "references": views})
    return result


def compile_ready(path: Path):
    """Compile then check the actual editing limits before allocating GPU time."""
    import json

    from campaign_common import _load_json
    from episode_compiler import compile_episode
    from preflight import preflight

    result = compile_episode(path)
    if not result["written"]:
        return result
    check = preflight(Path(result["shots_json"]), include_rounds=False)
    result["errors"].extend(check["errors"])
    result["warnings"].extend(
        w for w in check["warnings"] if w not in result["warnings"]
    )
    ep = _load_json(path)
    if check.get("plan"):
        result["workload"] = check["workload"]
    if check.get("duration"):
        result["duration"] = check["duration"]
        with Path(result["review_md"]).open("a", encoding="utf-8") as review:
            review.write("\n## 企划时长核对\n\n" + check["duration"]["message"] + "\n")
    if ep.get("schema") == SCHEMA:
        expanded = expand(ep, {"photos": []})

        def size(rows):
            return len(
                json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
            )

        # Compare the editable compact fields with matching v1 shot fields.
        short = {
            "cast",
            "photo",
            "scene",
            "action",
            "say",
            "camera",
            "mode",
            "director",
        }
        equivalent = [
            {k: v for k, v in s.items() if k not in short} for s in expanded["shots"]
        ]
        result["shot_savings_pct"] = round(
            100 * (1 - size(ep["shots"]) / size(equivalent)), 1
        )
    return result
