# -*- coding: utf-8 -*-
"""批量写入多镜 travel_px 遮罩（一次 compile），并只对这些镜重变速+变速ASR。
用法: python neighbor_apply_generic.py <ep_dir> <sid1=plan1.json> <sid2=plan2.json> ...
"""
import json, os, pathlib, subprocess, sys
os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0, r"E:\video\_sync\AI-video\pipeline")
import bridge
from ffmpeg_path import require_ffmpeg
from production_guard import episode as episode_lock
from script_v2 import compile_ready

ep_dir = pathlib.Path(sys.argv[1]).resolve()
pairs = []
for arg in sys.argv[2:]:
    sid, pfile = arg.split("=", 1)
    pairs.append((sid, json.loads(pathlib.Path(pfile).read_text(encoding="utf-8"))))

only = [sid for sid, _ in pairs]
with episode_lock(ep_dir):
    ep_path = ep_dir / "episode.json"
    ej = json.loads(ep_path.read_text(encoding="utf-8"))
    val_by_id = dict(pairs)
    for sh in ej["shots"]:
        if sh["id"] in val_by_id:
            val = val_by_id[sh["id"]]
            ovs = [ov for ov in (sh.get("overrides") or []) if ov.get("field") != "subtitle_mask"]
            ovs.append({
                "field": "subtitle_mask", "op": "set", "value": val,
                "reason": f"{sh['id']} H3自带字幕/黑底白字，用travel_px邻帧羽化修补（参考帧实测干净无字、低MAD），替代delogo避免边缘异色渗色",
            })
            sh["overrides"] = ovs
    ep_path.write_text(json.dumps(ej, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    chk = compile_ready(ep_path)
    assert not chk.get("errors"), f"compile errors: {chk}"
    print("compiled ok", flush=True)
    bridge.run_project(str(ep_dir / "05_ComfyUI工作流/shots.json"), None, 5400, True, only, False, 2, "small", "cpu")
    print("RESPEED DONE", flush=True)

ff = require_ffmpeg()
for sid, _ in pairs:
    fast = ep_dir / "04_切片视频/fast" / f"fast_{sid.split('_')[1]}.mp4"
    # 等距抽 12 帧平铺 4x3 全览（含修补窗口内外）
    subprocess.run([ff, "-nostdin", "-y", "-v", "error", "-i", str(fast), "-vf",
                    "fps=2,scale=300:533,tile=4x3", "-frames:v", "1",
                    rf"E:\video\_qa_temp\{ep_dir.name[:5]}_{sid}_after_np.jpg"], check=True)
    out = subprocess.check_output([sys.executable, r"E:\video\_qa_temp\scan_baked_text.py", str(fast)], text=True).strip()
    print("SCAN", out, flush=True)
