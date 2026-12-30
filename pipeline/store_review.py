"""Prepare reports for the visual reviewer. Do not infer facts from file names."""

from pathlib import Path

from safe_crop import parse_safe_crop
from state import file_sha256
from store_intake import (
    GENERATION_ROLES,
    _load_json,
    _save_json,
    render_summary,
    validate_store,
)


def visual_issues(profile: dict, root: Path) -> list[str]:
    issues, _ = validate_store(profile, root)
    points = {p["id"] for p in profile["selling_points"]}
    if not any(
        p.get("kind", "image") == "image" and "exclude" not in p.get("usable_as", [])
        for p in profile["photos"]
    ):
        issues.append("尚无可使用的门店实拍图")
    if not profile.get("style_lock"):
        issues.append("补充 style_lock")
    for p in profile["photos"]:
        if "exclude" in p.get("usable_as", []):
            continue
        raw = root / "raw_photos" / p["file"]
        fields = (
            "area",
            "scene_type",
            "visible_objects",
            "visual_anchors",
            "camera_options",
            "usable_as",
            "generation_risk",
        )
        missing = [k for k in fields if not p.get(k)]
        missing += [k for k in ("has_text", "has_screen") if type(p.get(k)) is not bool]
        if missing:
            issues.append(f"{p['id']} 待看图补充 {', '.join(missing)}")
        if raw.is_file() and p.get("sha256") and p["sha256"] != file_sha256(raw):
            issues.append(f"{p['id']} 原图被替换，需重新建档")
        if p.get("image_info", {}).get("decode") == "invalid":
            issues.append(f"{p['id']} 文件无法解码")
        if set(p.get("selling_point_ids", [])) - points:
            issues.append(f"{p['id']} 未知卖点")
        if (
            (p.get("has_text") or p.get("has_screen"))
            and GENERATION_ROLES.intersection(p.get("usable_as", []))
            and not parse_safe_crop(p.get("safe_crop"))[0]
        ):
            issues.append(f"{p['id']} 待补安全裁切框")
    return issues


def scenes(profile: dict) -> dict:
    grouped = {}
    for p in profile["photos"]:
        if not p.get("area") or "exclude" in p.get("usable_as", []):
            continue
        view = {
            k: p.get(k)
            for k in (
                "id",
                "file",
                "scene_type",
                "visual_anchors",
                "camera_options",
                "visible_objects",
                "generation_risk",
                "safe_crop",
                "usable_as",
            )
        }
        grouped.setdefault(p["area"], []).append(view)
    return {
        "schema": "ai-video-scene/v1",
        "store": profile["store_name"],
        "scenes": grouped,
    }


def fact_issues(profile):
    issues = []
    photos = {
        p["id"] for p in profile["photos"] if "exclude" not in p.get("usable_as", [])
    }
    for point in profile["selling_points"]:
        evidence = set(point.get("evidence_photos") or [])
        source = point.get("source")
        if point.get("status") == "forbidden":
            continue
        if point.get("status") != "confirmed" or source not in (
            "user",
            "commercial",
            "photo",
        ):
            issues.append(f"{point['id']} {point['label']} 待核实来源或状态")
        if source == "photo" and (
            not evidence or point.get("type") == "decision_reason"
        ):
            issues.append(f"{point['id']} 需核对实拍依据，商业条款需明确确认")
        if evidence - photos:
            issues.append(f"{point['id']} 无效实拍依据")
        if source in ("commercial", "user") and not point.get("source_note"):
            issues.append(f"{point['id']} 需注明确认来源")
    return issues


def shared_manifest(root):
    """Track replaced files and changes to automatic selection independently of the names."""
    folder = root / "shared_assets"
    if not folder.is_dir():
        return {}
    return {p.name: file_sha256(p) for p in sorted(folder.iterdir())
            if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".mp3"}}


def review_store(root: Path):
    profile = _load_json(root / "store_profile.json")
    pending = visual_issues(profile, root) + fact_issues(profile)
    shared = shared_manifest(root)
    config = profile.get("shared_assets") or {}
    for name in [config.get("opening_card"), config.get("tail_card"), *config.get("bgm_files", [])]:
        if name and name not in shared:
            pending.append(f"待核对共享素材 {name}")
    _save_json(root / "共享素材清单.json", shared)
    _save_json(root / "scene_bible.json", scenes(profile))
    (root / "门店分析报告.md").write_text(render_summary(profile), encoding="utf-8")
    rows = ["# 卖点清单", ""]
    for p in profile["selling_points"]:
        rows.append(
            f"- {p['id']} {p['label']} · {p.get('status', 'pending')} · "
            f"{p.get('source', '待确认')} {p.get('source_note', '')} {', '.join(p.get('evidence_photos', []))}"
        )
    (root / "卖点清单.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (root / "待确认事项.md").write_text(
        "# 待确认事项\n\n" + "\n".join("- " + s for s in pending) + "\n",
        encoding="utf-8",
    )
    return pending


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("store", type=Path)
    problems = review_store(cli.parse_args().store)
    print("\n".join(problems) or "资料完整，待用户确认")
    raise SystemExit(1 if problems else 0)
