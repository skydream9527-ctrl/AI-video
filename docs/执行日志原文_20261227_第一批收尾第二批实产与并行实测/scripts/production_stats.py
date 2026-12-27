"""汇总第二批 17 镜的真实生产数据：run.json + state.json + qa 回执。"""
import glob
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
BASE = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
OUT = r"E:\video\pipeline\_work\perf_20261226\production_stats.json"
EPS = ["ep_07", "ep_08", "ep_09", "ep_10"]
rows = []
for e in EPS:
    dirs = [d for d in os.listdir(BASE) if d.startswith(e + "_")]
    if not dirs:
        continue
    ep = os.path.join(BASE, dirs[0])
    runs = sorted(glob.glob(os.path.join(ep, "05_ComfyUI工作流", "runs", "*", "run.json")))
    state_path = os.path.join(ep, "state.json")
    state = json.load(open(state_path, encoding="utf-8")) if os.path.isfile(state_path) else {}
    for r in runs:
        j = json.load(open(r, encoding="utf-8"))
        for s in j.get("shots", []):
            sid = s["id"]
            h3 = state.get("shots", {}).get(sid, {}).get("h3", {})
            ats = [x.get("at") for x in h3.get("attempts", [])]
            qa = os.path.join(ep, "03_分镜", "qa")
            rows.append({
                "episode": e, "shot": sid, "run_id": j.get("run_id"),
                "run_started": j.get("started_at"), "run_finished": j.get("finished_at"),
                "run_elapsed_sec": j.get("elapsed_sec"),
                "attempt": s.get("attempt"), "seed": s.get("seed"),
                "generation_sec": s.get("generation_sec"), "verdict": s.get("verdict"),
                "reasons": s.get("reasons"), "duration": s.get("duration"),
                "attempt_at": ats,
                "speed_factor": next((x.get("factor") for x in j.get("speedup", [])
                                      if x.get("id").replace("shot_", "fast_") ==
                                      "fast_" + sid.split("_")[1]), None),
                "asr_raw": os.path.isfile(os.path.join(qa, sid + ".asr.json")),
                "asr_fast": os.path.isfile(os.path.join(qa, "fast_" + sid.split("_")[1] + ".asr.json")),
                "visual_receipt": os.path.isfile(os.path.join(qa, sid + ".visual.json")),
            })
json.dump(rows, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("shots", len(rows))
for e in EPS:
    xs = [r for r in rows if r["episode"] == e]
    g = [r["generation_sec"] for r in xs if r["generation_sec"]]
    print(e, "shots=%d" % len(xs), "attempt1=%d" % sum(r["attempt"] == 1 for r in xs),
          "pass=%d" % sum(r["verdict"] == "pass" for r in xs),
          "gen_sec_sum=%.1f" % sum(g), "gen_sec_mean=%.1f" % (sum(g) / len(g) if g else 0),
          "visual_receipts=%d" % sum(r["visual_receipt"] for r in xs))
print("overall gen_sec_sum=%.1f" % sum(r["generation_sec"] or 0 for r in rows))
