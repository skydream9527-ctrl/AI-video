# -*- coding: utf-8 -*-
import os, pathlib, sys, json
os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0, r"E:\video\_sync\AI-video\pipeline")
import local_speedup, qa_shot
from ffmpeg_path import require_ffmpeg

clip = pathlib.Path(r"E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_09_两百多，泡得舒服\04_切片视频\shot_03.mp4")
ff = require_ffmpeg()
outdir = pathlib.Path(r"E:\video\_qa_temp\shot03_factor_test")
outdir.mkdir(exist_ok=True)
lines = ["八开头的？", "五开头的？"]

for f in (1.3, 1.45, 1.55, 1.65, 1.776316):
    dst = outdir / f"test_{f}.mp4"
    local_speedup.speed_up(clip, dst, f, ff)
    res = qa_shot.run(dst, lines, outdir, model_name="small", device="cpu")
    if isinstance(res, tuple):
        res = res[0]
    segs = [s.get("text") for s in res.get("segments", [])]
    sims = [m.get("similarity") for m in res.get("matches", [])]
    print(f"FACTOR {f}: dur={res.get('duration')} verdict={res.get('verdict')} segs={segs} sims={sims}", flush=True)
