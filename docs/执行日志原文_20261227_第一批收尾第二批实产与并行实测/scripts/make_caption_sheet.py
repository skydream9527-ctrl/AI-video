"""为检测到的字幕带生成可视核对拼图（只读，输出到 review 目录）。"""
import json
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")
FF = r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
WORK = r"E:\video\pipeline\_work\perf_20261226"
REV = r"E:\video\pipeline\_work\review_20261226"
D = json.load(open(os.path.join(WORK, "caption_all.json"), encoding="utf-8"))
tmp = os.path.join(WORK, "_capframes")
os.makedirs(tmp, exist_ok=True)
# 只核对有稳定 y 带（>=3 次命中且集中在 ~640-760）的镜头
BANDS = {
    "ep_07_shot_02": (706, 756), "ep_07_shot_03": (690, 766),
    "ep_08_shot_04": (690, 730), "ep_09_shot_01": (470, 530),
    "ep_09_shot_02": (668, 722), "ep_09_shot_05": (676, 728),
    "ep_10_shot_01": (682, 730), "ep_10_shot_03": (652, 706),
    "ep_10_shot_04": (644, 696),
}
rows = []
for key, (y0, y1) in BANDS.items():
    rec = D[key]
    times = [c["t"] for c in rec["candidates"]]
    pick = sorted(set([times[0], times[len(times) // 3], times[len(times) // 2],
                       times[2 * len(times) // 3], times[-1]]))[:5]
    while len(pick) < 5:
        pick.append(pick[-1])
    cells = []
    for i, t in enumerate(pick):
        o = os.path.join(tmp, "%s_%d.jpg" % (key, i))
        subprocess.run([FF, "-y", "-v", "error", "-ss", str(t), "-i", rec["clip"],
                        "-frames:v", "1",
                        "-vf", "crop=544:%d:0:%d,scale=340:-1" % (y1 - y0, y0),
                        o], check=True)
        cells.append(o)
    row = os.path.join(REV, "cap_%s.jpg" % key)
    subprocess.run([FF, "-y", "-v", "error"] +
                   sum([["-i", c] for c in cells], []) +
                   ["-filter_complex", "hstack=inputs=5", "-frames:v", "1", row], check=True)
    rows.append(row)
    print(key, pick, row)
allrow = os.path.join(REV, "caption_confirm.jpg")
subprocess.run([FF, "-y", "-v", "error"] + sum([["-i", r] for r in rows], []) +
               ["-filter_complex", "vstack=inputs=%d" % len(rows), "-frames:v", "1", allrow],
               check=True)
print("ALL", allrow)
