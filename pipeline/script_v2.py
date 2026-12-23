"""Compact episode authoring and review documents. Never write over episode.json."""

from pathlib import Path

from campaign_common import NARRATIVE_TEMPLATES, PACING_PRESETS, SKELETON_LINES

SCHEMA = "ai-video-episode/v2"


def expand(ep: dict, profile: dict) -> dict:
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
        cast = row.get("cast", ep.get("cast_ids", []))
        dialogue = []
        for line, (start, end) in zip(lines, SKELETON_LINES):
            if not 2 <= len(line) <= 3 or not line[1].strip():
                raise ValueError("say 应为 [角色 ID, 台词, 可选语气]")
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
    offset = float(op.get("duration", 0)) if op.get("mode") == "prepend" else 0
    times = {"门店": 0 if op else None, "主卖点": None}
    for row in ep["shots"]:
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
        offset += seconds / factor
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
    check = preflight(Path(result["shots_json"]))
    result["errors"].extend(check["errors"])
    result["warnings"].extend(
        w for w in check["warnings"] if w not in result["warnings"]
    )
    ep = _load_json(path)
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
