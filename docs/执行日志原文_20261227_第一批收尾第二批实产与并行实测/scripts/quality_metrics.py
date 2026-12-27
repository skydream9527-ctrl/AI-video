"""第二批成片质量量化：复用对比分析_20261226/analyze.py 的同一套客观指标，不改原报告。"""
import importlib.util
import json
import os
import sys

BASE = r"E:\video\pipeline\_work\perf_20261226"
OUT = os.path.join(BASE, "quality")
os.makedirs(OUT, exist_ok=True)
spec = importlib.util.spec_from_file_location("an", r"E:\video\对比分析_20261226\analyze.py")
an = importlib.util.module_from_spec(spec)
spec.loader.exec_module(an)
an.OUT = OUT
an.TMP = os.path.join(OUT, "_tmp")
os.makedirs(an.TMP, exist_ok=True)

from faster_whisper import WhisperModel

model = WhisperModel("small", device="cpu", compute_type="int8")
cam = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
items = []
for e in ("ep_02", "ep_03", "ep_04", "ep_06", "ep_07", "ep_08", "ep_09", "ep_10"):
    dirs = [d for d in os.listdir(cam) if d.startswith(e + "_")]
    if not dirs:
        continue
    p = os.path.join(cam, dirs[0], "06_剪映工程", "render", "final.mp4")
    if os.path.isfile(p):
        items.append((p, e))
promo = (r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\卖点宣传_优化版\episodes"
         r"\ep_01_顺风顺水·下班就能去（全卖点高密度宣传）\07_交付\成片.mp4")
if os.path.isfile(promo):
    items.append((promo, "promo_8shots"))

results = []
for path, tag in items:
    print("analyzing", tag, file=sys.stderr, flush=True)
    r = an.analyze(model, path, tag)
    results.append(r)
    json.dump(r, open(os.path.join(OUT, tag + ".json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
json.dump(results, open(os.path.join(OUT, "quality_all.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print("=== SUMMARY ===")
hdr = f"{'tag':<14}{'dur':>7}{'chars':>7}{'c/s':>7}{'cov':>7}{'1st':>7}{'maxgap':>8}{'mot':>7}{'cuts':>6}{'LUFS':>7}{'LRA':>6}{'sil_s':>7}"
print(hdr)
for r in results:
    p, l, s, f = r["probe"], r["loudness"], r["speech"], r["framediff"]
    sil = sum((b - a) for a, b in r["silences_-40dB_0.35s"] if b is not None)
    print(f"{r['tag']:<14}{p['duration'] or 0:>7.1f}{s['chars']:>7}{s['chars_per_sec_total'] or 0:>7.2f}"
          f"{s['speech_coverage'] or 0:>7.2f}{s['first_speech_start'] if s['first_speech_start'] is not None else -1:>7.2f}"
          f"{s['max_gap'] or 0:>8.2f}{f['motion_mean'] or 0:>7.2f}{len(f['cuts']):>6}"
          f"{l['integrated_lufs'] or 0:>7.1f}{l['lra_lu'] or 0:>6.1f}{sil:>7.2f}")
