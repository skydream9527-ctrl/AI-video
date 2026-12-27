import json
import statistics as st
d = json.load(open(r"E:\video\pipeline\_work\perf_20261226\production_stats.json", encoding="utf-8"))
print("rows", len(d), "keys", list(d[0].keys()))
for r in d:
    print(r.get("episode"), r.get("shot"), "attempt", r.get("attempt"),
          "gen", r.get("generation_sec"), "run", r.get("run_elapsed_sec"),
          "verdict", r.get("verdict"), "factor", r.get("speed_factor"),
          "asr", r.get("asr_raw"), r.get("asr_fast"), "visual", r.get("visual_receipt"))
by = {}
for r in d:
    by.setdefault(r["episode"], []).append(r)
for ep, g in by.items():
    gs = [r["generation_sec"] for r in g if r.get("generation_sec")]
    print(ep, "shots", len(g), "gen_sum", round(sum(gs), 1), "mean", round(st.mean(gs), 1),
          "min/max", round(min(gs), 1), round(max(gs), 1),
          "attempt1", sum(1 for r in g if r.get("attempt") == 1),
          "pass", sum(1 for r in g if r.get("verdict") == "pass"))
allg = [r["generation_sec"] for r in d if r.get("generation_sec")]
print("ALL gen_sum", round(sum(allg), 1), "mean", round(st.mean(allg), 1),
      "median", round(st.median(allg), 1), "min/max", round(min(allg), 1), round(max(allg), 1))
