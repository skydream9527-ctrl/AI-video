# -*- coding: utf-8 -*-
import json, os, pathlib, subprocess, sys
os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0, r"E:\video\_sync\AI-video\pipeline")
import bridge
import production_guard
from script_v2 import compile_ready

ep_dir = pathlib.Path(r"E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_09_两百多，泡得舒服")
with production_guard.episode(ep_dir):
    ep_p = ep_dir / "episode.json"
    ej = json.loads(ep_p.read_text(encoding="utf-8"))
    ej["fit_duration"] = False
    ej["pacing_preset"] = "vlog_standard"
    ej["duration_note"] = "为保猜价短句『八开头的/五开头的』变速后清晰可辨（原fit_duration拟合1.776x，实测1.32x-1.45x Whisper small变速听写均产生误听，1.3x相似度1.0），改用官方vlog_standard 1.3x口播预设，片长相应由30s调整至约40.4s（在25-45s参考范围内），不改动企划原文件"
    ep_p.write_text(json.dumps(ej, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    chk = compile_ready(ep_p)
    assert not chk.get("errors"), f"compile errors: {chk}"
    print("compiled factor check:", json.loads((ep_dir / "05_ComfyUI工作流/shots.json").read_text(encoding="utf-8"))["speedup"]["factor"], flush=True)
    bridge.run_project(str(ep_dir / "05_ComfyUI工作流/shots.json"), None, 5400, True,
                       ["shot_01", "shot_02", "shot_03", "shot_04", "shot_05"], False, 2, "small", "cpu")
    print("RESPEED_ALL_DONE", flush=True)

for i in range(1, 6):
    mp4 = ep_dir / "04_切片视频/fast" / f"fast_0{i}.mp4"
    out = subprocess.check_output([sys.executable, r"E:\video\_qa_temp\scan_baked_text.py", str(mp4)], text=True).strip()
    print(out, flush=True)
