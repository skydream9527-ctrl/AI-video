import json
import shutil
from pathlib import Path

B = Path(r"E:/video/视频项目/顺风顺水休闲洗浴/新灵感独立3条")
OUT = Path(r"E:/video/examples/new_insp_3/_collected")
(OUT / "logs").mkdir(parents=True, exist_ok=True)
(OUT / "json").mkdir(parents=True, exist_ok=True)
(OUT / "frames").mkdir(parents=True, exist_ok=True)

summary = {}
for ep_idx, ep in enumerate(sorted(B.iterdir()), 1):
    if not ep.is_dir():
        continue
    tag = f"ep_{ep_idx:02d}"
    ep_info = {"title_dir": ep.name}
    runs = []
    for r in sorted((ep / "05_ComfyUI工作流/runs").iterdir()):
        rj = json.loads((r / "run.json").read_text(encoding="utf-8"))
        console = (r / "console.log").read_text(encoding="utf-8") if (r / "console.log").exists() else ""
        shutil.copy2(r / "console.log", OUT / "logs" / f"{tag}_{r.name}_console.log")
        shutil.copy2(r / "run.json", OUT / "json" / f"{tag}_{r.name}_run.json")
        runs.append({
            "dir": r.name,
            "status": rj.get("status"),
            "started_at": rj.get("started_at"),
            "finished_at": rj.get("finished_at"),
            "duration_s": rj.get("duration_s"),
            "error": rj.get("error"),
            "console_lines": len(console.splitlines()),
        })
    ep_info["runs"] = runs

    st = json.loads((ep / "state.json").read_text(encoding="utf-8"))
    shots_st = st.get("shots", {})
    shots_state = {}
    for k, v in shots_st.items():
        if isinstance(v, dict) and k.startswith("shot_"):
            shots_state[k] = {
                kk: v.get(kk)
                for kk in ("seed", "attempts", "failed_seeds", "last_error", "error", "history", "revisions")
                if kk in v
            }
    ep_info["state_shots"] = shots_state
    shutil.copy2(ep / "state.json", OUT / "json" / f"{tag}_state.json")

    # QA ASR & visual receipts
    asr = {}
    for sid_dir in sorted((ep / "03_分镜/qa").glob("*.visual.json")):
        shutil.copy2(sid_dir, OUT / "json" / f"{tag}_{sid_dir.name}")
    for f in sorted((ep / "03_分镜/qa").glob("*.asr.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        asr[f.stem] = {
            "verdict": d.get("verdict"),
            "clip_sha": str(d.get("clip_sha", ""))[:12],
            "segments": [(s.get("start"), s.get("end"), s.get("text")) for s in d.get("segments", [])],
            "missing": d.get("missing"),
            "extra": d.get("extra"),
        }
        shutil.copy2(f, OUT / "json" / f"{tag}_{f.name}")
    ep_info["asr"] = asr

    # QA sheets (allowed by .gitignore exception *_sheet.jpg)
    for s in sorted((ep / "03_分镜/qa").glob("shot_*_sheet.jpg")):
        sid = s.name.split("_sheet")[0]
        shutil.copy2(s, OUT / "frames" / f"{tag}_{sid}_sheet.jpg")

    # Verify + delivery
    vf = json.loads((ep / "06_剪映工程/render/final_verify.json").read_text(encoding="utf-8"))
    ep_info["verify_verdict"] = vf.get("verdict")
    ep_info["verify_results"] = [
        {"item": r["item"], "verdict": r["verdict"], "detail": r["detail"]} for r in vf.get("results", [])
    ]
    shutil.copy2(ep / "06_剪映工程/render/final_verify.md", OUT / "json" / f"{tag}_final_verify.md")
    dm = json.loads((ep / "07_交付/delivery.json").read_text(encoding="utf-8"))
    ep_info["delivery_verdict"] = dm.get("verdict")
    for fname in ("质检报告.md", "字幕.srt"):
        shutil.copy2(ep / "07_交付" / fname, OUT / "json" / f"{tag}_{fname}")

    # story cards & episode snapshot (text-only small config)
    shutil.copy2(ep / "episode.json", OUT / "json" / f"{tag}_episode.json")

    summary[ep.name] = ep_info
    print(tag, ep.name, "runs:", [(x["status"], x["duration_s"]) for x in runs])

# Copy key composite preview sheets as evidence (small compressed jpgs)
prev_dir = Path(r"E:/video/examples/new_insp_3")
for name, dest_name in [
    ("locked_9.jpg", "locked_9_initial_picks.jpg"),
    ("previews/sheet_9.jpg", "composite_preview_round1.jpg"),
    ("previews2/sheet_9.jpg", "composite_preview_round2.jpg"),
    ("ep_01_final_check.jpg", "final_timeline_ep_01.jpg"),
    ("ep_02_final_check.jpg", "final_timeline_ep_02.jpg"),
    ("ep_03_final_check.jpg", "final_timeline_ep_03.jpg"),
]:
    src = prev_dir / name
    if src.exists():
        shutil.copy2(src, OUT / "frames" / dest_name)

(OUT / "summary_raw.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print("saved summary_raw.json")
