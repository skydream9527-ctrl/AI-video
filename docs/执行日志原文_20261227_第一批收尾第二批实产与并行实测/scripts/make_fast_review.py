"""为第二批 17 镜变速片（成片实际使用的素材）生成逐镜看帧拼图。"""
import json
import os
import subprocess
import sys
sys.stdout.reconfigure(encoding="utf-8")
FF = r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
BASE = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
REV = r"E:\video\pipeline\_work\review_20261226"
TMP = r"E:\video\pipeline\_work\perf_20261226\_fastframes"
os.makedirs(TMP, exist_ok=True)
for ep in ("ep_07", "ep_08", "ep_09", "ep_10"):
    d = [x for x in os.listdir(BASE) if x.startswith(ep + "_")][0]
    shots = json.load(open(os.path.join(BASE, d, "05_ComfyUI工作流", "shots.json"),
                           encoding="utf-8"))["shots"]
    rows = []
    for i, s in enumerate(shots, 1):
        clip = os.path.join(BASE, d, "04_切片视频", "fast", "fast_%02d.mp4" % i)
        o = os.path.join(TMP, "%s_%s.jpg" % (ep, s["id"]))
        subprocess.run([FF, "-y", "-v", "error", "-i", clip,
                        "-vf", "fps=1,scale=180:-2,tile=8x1", "-frames:v", "1", o], check=True)
        rows.append(o)
    out = os.path.join(REV, "%s_fast_review.jpg" % ep)
    subprocess.run([FF, "-y", "-v", "error"] + sum([["-i", r] for r in rows], []) +
                   ["-filter_complex", "vstack=inputs=%d" % len(rows), "-frames:v", "1", out],
                   check=True)
    print(ep, len(rows), out)
