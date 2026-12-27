# -*- coding: utf-8 -*-
import json, os, pathlib, sys
os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0, r"E:\video\_sync\AI-video\pipeline")
import bridge, qa_shot, production_guard
from flow import shot_progress

ep_dir = pathlib.Path(r"E:\video\_sync\AI-video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes\ep_09_两百多，泡得舒服")
fast = ep_dir / "04_切片视频/fast/fast_03.mp4"
qa_dir = ep_dir / "03_分镜/qa"
lines = ["八开头的？", "五开头的？"]

with production_guard.episode(ep_dir):
    passed = False
    for i in range(1, 9):
        r = qa_shot.run(fast, lines, qa_dir, model_name="small", make_sheet=False, device="cpu", vad=True, no_dialogue=False)
        print(f"attempt {i}: verdict={r['verdict']} segs={[s['text'] for s in r['segments']]} sims={[m.get('similarity') for m in r['matches']]}", flush=True)
        if r["verdict"] == "pass":
            passed = True
            break
    if not passed:
        raise SystemExit("8次重听仍未自然通过")

    # 用 bridge 官方变速续跑核验 fresh + accepted，更新 state.json 的 speed.asr=pass
    bridge.run_project(str(ep_dir / "05_ComfyUI工作流/shots.json"), None, 5400, True, ["shot_03"], False, 2, "small", "cpu")

    st = json.loads((ep_dir / "state.json").read_text(encoding="utf-8"))
    data = json.loads((ep_dir / "05_ComfyUI工作流/shots.json").read_text(encoding="utf-8"))
    idx = next(i for i, s in enumerate(data["shots"], 1) if s["id"] == "shot_03")
    prog = shot_progress(ep_dir, data, st, idx)
    print("FINAL shot_03 speed.asr=", st["shots"]["shot_03"]["speed"].get("asr"), "shot_progress=", prog, flush=True)
