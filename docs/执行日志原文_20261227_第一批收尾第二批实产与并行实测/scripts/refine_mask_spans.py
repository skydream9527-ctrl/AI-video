"""用 8fps 精扫得到的真实字幕时间窗收紧 8 镜 subtitle_mask.spans。"""
import glob
import json
import os
import sys
sys.stdout.reconfigure(encoding="utf-8")
WORK = r"E:\video\pipeline\_work\perf_20261226"
BASE = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
W = json.load(open(os.path.join(WORK, "caption_windows.json"), encoding="utf-8"))
P = json.load(open(os.path.join(WORK, "mask_patches.json"), encoding="utf-8"))
PAD, GAP, HI = 0.22, 0.45, 9.85
for key, rec in W.items():
    spans = []
    for a, b in rec["spans"]:
        if b - a < 0.25:  # 单帧亮点，非字幕
            continue
        a, b = max(0.15, round(a - PAD, 3)), min(HI, round(b + PAD, 3))
        if spans and a - spans[-1][1] <= GAP:
            spans[-1][1] = b
        else:
            spans.append([a, b])
    old = P[key]["mask"]["spans"]
    P[key]["mask"]["spans"] = spans
    print(key, "old=", old, "new=", spans)
json.dump(P, open(os.path.join(WORK, "mask_patches.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
for key, item in P.items():
    p = glob.glob(os.path.join(BASE, item["ep"] + "_*", "episode.json"))[0]
    d = json.load(open(p, encoding="utf-8"))
    shot = next(s for s in d["shots"] if s["id"] == item["sid"])
    ov = next(o for o in shot["overrides"] if o.get("field") == "subtitle_mask")
    ov["value"] = item["mask"]
    ov["reason"] = ("2026-12-27 H3 自发在该区域渲染中文字幕，与后期字幕双行叠影；"
                    "按 8fps 近白字幕带精扫定位时间窗，绑定原片仅重做变速与听写")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
print("written", len(P))
