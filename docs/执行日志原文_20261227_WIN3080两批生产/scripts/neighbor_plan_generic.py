# -*- coding: utf-8 -*-
"""通用邻帧修补参数预计算 + 边界参考帧条带输出。
用法: python neighbor_plan_generic.py <ep_dir> <shot_id> <x> <y> <w> <h> <t0,t1;t2,t3> <tag>
"""
import json, pathlib, subprocess, sys
sys.path.insert(0, r"E:\video\_sync\AI-video\pipeline")
import numpy as np
from ffmpeg_path import require_ffmpeg
from local_speedup import _box, _windows
from state import file_sha256

ff = require_ffmpeg()
ep_dir = pathlib.Path(sys.argv[1]).resolve()
sid = sys.argv[2]
x0n, y0n, w0n, h0n = (float(v) for v in sys.argv[3:7])
spans = [[float(a), float(b)] for a, b in (seg.split(",") for seg in sys.argv[7].split(";"))]
tag = sys.argv[8]

clip = ep_dir / "04_切片视频" / f"{sid}.mp4"
st = json.loads((ep_dir / "state.json").read_text(encoding="utf-8"))
factor = float(st["shots"][sid]["speed"]["factor"])
box = _box({"x": x0n, "y": y0n, "w": w0n, "h": h0n})
x, y, w, h = box

timing = f"setpts=PTS/{factor},fps=24:start_time=0"
windows = _windows(clip, ff, spans, timing)

vf = (f"setpts=PTS/{factor},fps=24:start_time=0,"
      "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1,format=gray")
raw = subprocess.check_output([ff, "-nostdin", "-v", "error", "-i", str(clip), "-vf", vf, "-an", "-f", "rawvideo", "pipe:1"])
nfr = len(raw) // (720 * 1280)
frames = np.frombuffer(raw, np.uint8).reshape(nfr, 1280, 720)

travel, ref_indices = [], []
for (start, end) in windows:
    f0_idx, f1_idx = start - 1, end + 1
    ref_indices.extend([f0_idx, f1_idx])
    f0, f1 = frames[f0_idx].astype(np.float32), frames[f1_idx].astype(np.float32)
    # 用框上方条带 + 框左右两侧条带共同估计位移
    bands = [(max(0, y - 75), max(1, y - 14), max(0, x - 20), min(720, x + w + 20))]
    best, best_cost = (0, 0), 1e18
    ty0, ty1, sx0, sx1 = bands[0]
    for dy in range(-20, 21):
        for dx in range(-25, 26):
            if ty0 + dy < 0 or ty1 + dy > 1280 or sx0 + dx < 0 or sx1 + dx > 720:
                continue
            diff = float(np.abs(f1[ty0 + dy:ty1 + dy, sx0 + dx:sx1 + dx] - f0[ty0:ty1, sx0:sx1]).mean())
            if diff < best_cost:
                best_cost, best = diff, (dx, dy)
    lim_x = min(x, 720 - x - w)
    lim_y = min(y, 1280 - y - h)
    dx = max(-lim_x, min(lim_x, int(best[0])))
    dy = max(-lim_y, min(lim_y, int(best[1])))
    print(f"span ({start},{end}) refs ({f0_idx},{f1_idx}) box={box} D=({dx},{dy}) mad={best_cost:.2f}", flush=True)
    travel.append([dx, dy])

ref_set = sorted({i for r in ref_indices for i in range(max(0, r - 2), min(nfr, r + 3))})
sel = "+".join(f"eq(n\\,{i})" for i in ref_set)
subprocess.run([
    ff, "-nostdin", "-y", "-v", "error", "-i", str(clip), "-vf",
    f"setpts=PTS/{factor},fps=24:start_time=0,scale=300:533:force_original_aspect_ratio=increase,crop=300:533,select='{sel}',tile=5x{(len(ref_set)+4)//5}",
    "-frames:v", "1", rf"E:\video\_qa_temp\{tag}_refs.jpg",
], check=True)

plan = {
    "x": x0n, "y": y0n, "w": w0n, "h": h0n,
    "spans": spans, "clip_sha": file_sha256(clip), "travel_px": travel,
}
pathlib.Path(rf"E:\video\_qa_temp\{tag}_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
print("PLAN_SAVED", rf"E:\video\_qa_temp\{tag}_plan.json", flush=True)
