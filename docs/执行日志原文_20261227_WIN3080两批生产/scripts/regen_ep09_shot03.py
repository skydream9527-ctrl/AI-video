# -*- coding: utf-8 -*-
"""ep_09 shot_03 单镜 H3 重出：改 h3_action 促紧凑清晰发音 + seed_start 换 seed，触发重出并自动变速+ASR。"""
import json, os, pathlib, sys
os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0, r"E:\video\_sync\AI-video\pipeline")
import bridge
import production_guard
from script_v2 import compile_ready

ep_dir = pathlib.Path(r"E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_09_两百多，泡得舒服")
sid = "shot_03"

with production_guard.episode(ep_dir):
    ep_path = ep_dir / "episode.json"
    ej = json.loads(ep_path.read_text(encoding="utf-8"))
    for sh in ej["shots"]:
        if sh["id"] == sid:
            sh["h3_action"] = (
                "A-Xing raises his chin and asks a short crisp question in one brisk continuous breath "
                "with sharp consonants and short syllables. {1} He checks his friend's expression, "
                "then asks the second short question clearly and briskly, every syllable distinct and crisp. "
                "{2} His face goes still."
            )
            ovs = [ov for ov in (sh.get("overrides") or []) if ov.get("field") != "seed_start"]
            ovs.append({
                "field": "seed_start", "op": "set", "value": 20263903,
                "reason": "shot_03 原片音节拖长，1.776x变速atempo后『开头』被听成『系统』致变速ASR缺句；改紧凑语速动作与新seed重出",
            })
            sh["overrides"] = ovs
    ep_path.write_text(json.dumps(ej, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    chk = compile_ready(ep_path)
    assert not chk.get("errors"), f"compile errors: {chk}"
    print("compiled ok, new shot_03 prompt check:", flush=True)
    sj = json.loads((ep_dir / "05_ComfyUI工作流/shots.json").read_text(encoding="utf-8"))
    for s in sj["shots"]:
        if s["id"] == sid:
            print("seed=", s["seed"], "h3_prompt tail=", s["h3_prompt"][-520:], flush=True)

    with production_guard.gpu():
        bridge.run_project(str(ep_dir / "05_ComfyUI工作流/shots.json"), None, 5400, True, [sid], False, 2, "small", "cpu")
    print("SHOT03_REGEN_DONE", flush=True)
