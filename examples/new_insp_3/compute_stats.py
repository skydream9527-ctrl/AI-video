import json
from pathlib import Path

B = Path(r"E:/video/视频项目/顺风顺水休闲洗浴/新灵感独立3条")
OUT = Path(r"E:/video/examples/new_insp_3/_collected")
stats = {
    "machine": "WIN-4090D",
    "gpu": "NVIDIA GeForce RTX 4090 D 24GB",
    "asr": "faster-whisper small (cpu)",
    "episodes": {},
}

for idx, ep in enumerate(sorted(B.iterdir()), 1):
    if not ep.is_dir():
        continue
    e = {"dir": ep.name, "runs": [], "shots": []}
    total_gen_sec = 0.0
    total_attempts = 0
    for r in sorted((ep / "05_ComfyUI工作流/runs").iterdir()):
        rj = json.loads((r / "run.json").read_text(encoding="utf-8"))
        e["runs"].append({
            "run_id": rj["run_id"],
            "commit": rj["commit"],
            "started_at": rj["started_at"],
            "finished_at": rj["finished_at"],
            "elapsed_sec": rj["elapsed_sec"],
            "status": rj["status"],
        })
        for s in rj.get("shots", []):
            e["shots"].append(s)
            total_gen_sec += s.get("generation_sec") or 0
            total_attempts += 1

    raw_pass = fast_pass = 0
    for i in range(1, 20):
        f1 = ep / f"03_分镜/qa/shot_{i:02d}.asr.json"
        f2 = ep / f"03_分镜/qa/fast_{i:02d}.asr.json"
        if f1.exists() and json.loads(f1.read_text(encoding="utf-8")).get("verdict") == "pass":
            raw_pass += 1
        if f2.exists() and json.loads(f2.read_text(encoding="utf-8")).get("verdict") == "pass":
            fast_pass += 1

    vf = json.loads((ep / "06_剪映工程/render/final_verify.json").read_text(encoding="utf-8"))
    warns = [{"item": r["item"], "verdict": r["verdict"], "detail": r["detail"]} for r in vf["results"] if r["verdict"] != "OK"]
    cards = json.loads((ep / "02_剧情卡/story_cards.json").read_text(encoding="utf-8"))
    dm = json.loads((ep / "07_交付/delivery.json").read_text(encoding="utf-8"))
    st = json.loads((ep / "state.json").read_text(encoding="utf-8"))
    factor = st["shots"]["shot_01"]["speed"]["factor"]
    vr = len(list((ep / "03_分镜/qa").glob("*.visual.json")))

    e["summary"] = {
        "beats": len(cards["beats"]),
        "total_attempts": total_attempts,
        "gen_sec_sum": round(total_gen_sec, 2),
        "gen_sec_mean": round(total_gen_sec / max(1, total_attempts), 2),
        "raw_asr_pass": raw_pass,
        "fast_asr_pass": fast_pass,
        "visual_review_pass": vr,
        "factor": round(factor, 6),
        "final_duration_s": vf["info"]["duration"],
        "final_resolution": f"{vf['info']['width']}x{vf['info']['height']}",
        "final_verify": vf["verdict"],
        "verify_non_ok": warns,
        "delivery": dm["verdict"],
    }
    stats["episodes"][ep.name] = e
    print(ep.name, json.dumps(e["summary"], ensure_ascii=False))

(OUT / "json" / "production_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
