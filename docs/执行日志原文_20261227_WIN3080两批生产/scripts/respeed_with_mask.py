# -*- coding: utf-8 -*-
"""对已出完 H3、已释放单集锁的镜头加分时 subtitle_mask 并复用源片重变速+变速 ASR。
用法: python respeed_with_mask.py <ep_dir> <shot_id> <x> <y> <w> <h> <t0,t1;t2,t3>
"""
import json, os, pathlib, sys

os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0, r"E:\video\_sync\AI-video\pipeline")

import bridge
from production_guard import episode as episode_lock
from script_v2 import compile_ready


def main():
    ep_dir = pathlib.Path(sys.argv[1]).resolve()
    sid = sys.argv[2]
    x, y, w, h = (float(v) for v in sys.argv[3:7])
    spans = []
    for seg in sys.argv[7].split(";"):
        if seg.strip():
            a, b = seg.split(",")
            spans.append([round(float(a), 2), round(float(b), 2)])
    val = {"x": x, "y": y, "w": w, "h": h}
    if spans:
        val["spans"] = spans

    with episode_lock(ep_dir):
        ep_path = ep_dir / "episode.json"
        ej = json.loads(ep_path.read_text(encoding="utf-8"))
        found = False
        for sh in ej["shots"]:
            if sh["id"] == sid:
                found = True
                ovs = [ov for ov in (sh.get("overrides") or []) if ov.get("field") != "subtitle_mask"]
                ovs.append({
                    "field": "subtitle_mask", "op": "set", "value": val,
                    "reason": f"3080 H3 自带字幕 4fps 像素扫描定位（时段 {spans}），分时 delogo 避免全片压画面，复用已合格 H3 源片仅重变速",
                })
                sh["overrides"] = ovs
        assert found, f"{sid} not found"
        ep_path.write_text(json.dumps(ej, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        chk = compile_ready(ep_path)
        assert not chk.get("errors"), f"compile errors: {chk}"
        shots_path = ep_dir / "05_ComfyUI工作流/shots.json"
        res = bridge.run_project(str(shots_path), None, 5400, True, [sid], False, 2, "small", "cpu")
        print("RESPEED_RESULT", json.dumps(res, ensure_ascii=False, default=str)[:800], flush=True)

        n = int(sid.split("_")[1])
        fast_asr = ep_dir / f"03_分镜/qa/fast_{n:02d}.asr.json"
        print("FAST_ASR", fast_asr.read_text(encoding="utf-8")[:600], flush=True)


if __name__ == "__main__":
    main()
