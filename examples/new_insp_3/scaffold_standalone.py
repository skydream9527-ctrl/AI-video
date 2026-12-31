"""Scaffold 3 standalone episodes adapted from insp_46 / insp_47 / insp_49, bound to the confirmed store.

Preview compiles into a temp dir by default; --apply writes under STORE/新灵感独立3条/.
"""
import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))

from flow import init_project
from script_v2 import compile_ready
from store_locator import write_project_file

STORE = ROOT / "视频项目" / "顺风顺水休闲洗浴"
OUT_PARENT = STORE / "新灵感独立3条"
SRC = ROOT / "examples" / "v3test20_batch3"

STYLE = (
    "Live-action vertical 9:16 footage, realistic proportions, natural skin and fabric textures, "
    "restrained contrast and practical warm indoor lighting. Keep the original room geometry and materials. "
    "No signage, no lettering, no posters, no price lists, no text, no watermark."
)

NEG_ALIEN = ["green skin", "bald head", "long antennae", "duplicate figures", "extra people", "caption text", "signage"]
NEG_HUMAN = ["extra people", "duplicate figures", "background staff", "antennae", "caption text", "signage", "watermark"]

TIMING_124 = [
    {"line": 1, "start_s": 0.4, "end_s": 1.85},
    {"line": 2, "start_s": 2.75, "end_s": 4.25},
]
TIMING_158 = [
    {"line": 1, "start_s": 0.4, "end_s": 2.2},
    {"line": 2, "start_s": 3.7, "end_s": 5.6},
]

# Avoid the green exit sign above photo_08 lockers: crop lower half (lockers, cubbies, benches).
LOCKER_CROP = {"x": 0.0, "y": 0.42, "w": 1.0, "h": 0.58}
# Avoid projector screen on photo_03 (0.40-0.62): safe right-side beds are 0.64-0.98, widen slightly left to 0.63.
LOUNGE_CROP = {"x": 0.63, "y": 0.03, "w": 0.35, "h": 0.94}


def tune_shot(s, idx, spec_frames, neg):
    out = json.loads(json.dumps(s, ensure_ascii=False))
    if out.get("mode") == "photo_crop" or not out.get("cast"):
        out["mode"] = "photo_crop"
        out["cast"] = []
        out["say"] = []
        out["point"] = out.get("point")
        out["h3_action"] = out.get("h3_action") or "The camera drifts slowly with small amplitude as light shifts softly across the surface."
        out["ambience"] = out.get("ambience") or "Soft indoor room tone and gentle water ambience"
        out["transition"] = out.get("transition") or "Soft cut"
    if out["photo"] == "photo_08":
        out["ref_crop"] = LOCKER_CROP
    if out["photo"] == "photo_03":
        out["ref_crop"] = LOUNGE_CROP
    if out.get("say"):
        out["overrides"] = [
            {
                "field": "dialogue_timing",
                "op": "set",
                "value": TIMING_158 if spec_frames == 158 else TIMING_124,
                "reason": f"{spec_frames}帧镜，2句锚点间隔0.9s（124帧）或1.5s（158帧），兼顾正常语速与防补念",
            },
            {
                "field": "negative_extra",
                "op": "append",
                "value": neg,
                "reason": "锁人数锚与零文字底线，避免多人和画内字幕",
            },
        ]
    return out


def build_episode(num, src_name, eid, overrides_meta):
    d = json.loads((SRC / src_name).read_text(encoding="utf-8"))
    spec_frames = d.get("spec", {}).get("frames", 243)
    shots = [tune_shot(s, i + 1, spec_frames, NEG_HUMAN) for i, s in enumerate(d["shots"])]
    doc = {
        "schema": "ai-video-episode/v2",
        "episode_id": eid,
        "title": d["title"],
        "pilot": True,
        "inspiration_id": d["inspiration_id"],
        "idea_id": f"cand_{d['inspiration_id'].split('_')[-1]}",
        "hook": d["hook"],
        "plot_summary": d["plot_summary"],
        "motivation": d["motivation"],
        "conflict": d["conflict"],
        "emotion": d["emotion"],
        "cta": d["cta"],
        "tail_subtitle": overrides_meta["tail_subtitle"],
        "cast_ids": ["regular_guest"],
        "primary_selling_point": d["primary_selling_point"],
        "secondary_selling_points": overrides_meta["secondary_selling_points"],
        "narrative_template": "hook_first",
        "pacing_preset": d["pacing_preset"],
        "edit_style": d["edit_style"],
        "planned_duration": d["planned_duration"],
        "fit_duration": True,
        "seed_base": 20263000 + num * 100,
        "spec": d.get("spec") or {"frames": 158, "seconds": 6.5833, "width": 544, "height": 960, "fps": 24, "steps": 6},
        "style_override": STYLE,
        "shots": shots,
    }
    return doc


METAS = [
    (1, "insp_46.json", "ep_01", "ep_01_同一晚两种耗法", {"tail_subtitle": "团购点左下角", "secondary_selling_points": ["sp_02", "sp_01", "sp_06", "sp_10", "sp_11"]}),
    (2, "insp_47.json", "ep_02", "ep_02_工牌还在外套先飞", {"tail_subtitle": "下班就能去", "secondary_selling_points": ["sp_02", "sp_01", "sp_10", "sp_11", "sp_13"]}),
    (3, "insp_49.json", "ep_03", "ep_03_肩峰抬到一半僵住", {"tail_subtitle": "专业技师手法", "secondary_selling_points": ["sp_02", "sp_01", "sp_05"]}),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    report = []
    for num, src_name, eid, dirname, meta in METAS:
        doc = build_episode(num, src_name, eid, meta)
        if args.apply:
            folder = OUT_PARENT / dirname
            init_project(folder, title=doc["title"], store=STORE)
            (folder / "episode.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            target = folder / "episode.json"
        else:
            with tempfile.TemporaryDirectory(dir=ROOT / "pipeline" / "_work") as tmp:
                folder = Path(tmp) / eid
                folder.mkdir(parents=True)
                write_project_file(folder, STORE, doc["title"])
                target = folder / "episode.json"
                target.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
                check = compile_ready(target)
                report.append({
                    "episode": eid, "title": doc["title"], "shots": len(doc["shots"]),
                    "frames": doc["spec"]["frames"],
                    "errors": check["errors"], "warnings": check["warnings"],
                    "duration": check.get("duration", {}).get("message"),
                })
                continue
        check = compile_ready(target)
        report.append({
            "episode": eid, "dir": str(folder), "shots": len(doc["shots"]), "frames": doc["spec"]["frames"],
            "errors": check["errors"], "warnings": check["warnings"],
            "duration": check.get("duration", {}).get("message"),
        })
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if any(r["errors"] for r in report) else 0


if __name__ == "__main__":
    sys.exit(main())
