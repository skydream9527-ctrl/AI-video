"""为第二批中实际出现 H3 自发中文字幕的镜头生成 subtitle_mask override（写 episode.json）。

依据：caption_all.json 的近白字幕带扫描 + review_20261226/caption_confirm.jpg 人工逐镜看图。
仅复用原片（clip_sha 绑定），重做变速与听写，不重新生成 H3。
"""
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, r"E:\video\pipeline")
import state as ledger  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
WORK = r"E:\video\pipeline\_work\perf_20261226"
BASE = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
D = json.load(open(os.path.join(WORK, "caption_all.json"), encoding="utf-8"))
FF = r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"

# 人工看图确认为「真实画内字幕」的 8 镜；ep_07_shot_03 / ep_09_shot_01 为亮床品与灯光的误检
CONFIRMED = ["ep_07_shot_02", "ep_08_shot_04", "ep_09_shot_02", "ep_09_shot_03",
             "ep_09_shot_05", "ep_10_shot_01", "ep_10_shot_03", "ep_10_shot_04"]
# ep_09_shot_03 字幕偏暗、自动扫描漏检，按 ep09_s03_band.jpg 手工指定
MANUAL = {"ep_09_shot_03": {"band": (648, 702), "spans": [[1.2, 3.5], [8.4, 9.8]]},
          "ep_07_shot_02": {"band": (706, 756), "spans": [[1.15, 3.85], [5.65, 9.35]]}}
DUR_MAX = 9.85


def clip_duration(path):
    p = subprocess.run([FF, "-hide_banner", "-i", path], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    for line in p.stderr.splitlines():
        if "Duration:" in line:
            h, m, s = line.split("Duration:")[1].split(",")[0].strip().split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    raise ValueError(path)


def group_times(ts, pad=0.35, gap=1.0, hi=DUR_MAX):
    groups = []
    for t in sorted(ts):
        if groups and t - groups[-1][1] <= gap:
            groups[-1][1] = t
        else:
            groups.append([t, t])
    return [[max(0.15, round(a - pad, 2)), min(hi, round(b + pad, 2))]
            for a, b in groups if min(hi, b + pad) - max(0.15, a - pad) > 0.2]


def build(key):
    rec = D[key]
    clip = rec["clip"]
    dur = clip_duration(clip)
    hi = min(DUR_MAX, dur - 0.25)
    if key in MANUAL:
        y0, y1 = MANUAL[key]["band"]
        spans = MANUAL[key]["spans"]
    else:
        cs = [c for c in rec["candidates"]
              if 620 <= c["y0"] <= 780 and c["y1"] <= 790 and c["h"] <= 60]
        if not cs:
            raise ValueError("无有效字幕带: " + key)
        y0 = min(c["y0"] for c in cs) - 8
        y1 = max(c["y1"] for c in cs) + 8
        spans = group_times([c["t"] for c in cs], hi=hi)
    mask = {"x": 0.14, "y": round(y0 / 960, 4), "w": 0.72,
            "h": round((y1 - y0) / 960, 4), "spans": spans,
            "clip_sha": ledger.file_sha256(clip)}
    return mask, dur


patches = {}
for key in CONFIRMED:
    ep, num = key.split("_shot_")
    sid = "shot_" + num
    mask, dur = build(key)
    patches[key] = {"ep": ep, "sid": sid, "mask": mask, "duration": dur}
    print(key, "dur=%.2f" % dur, "y=%.4f h=%.4f" % (mask["y"], mask["h"]),
          "spans=", mask["spans"], "sha=", mask["clip_sha"][:12])

json.dump(patches, open(os.path.join(WORK, "mask_patches.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)

# 写入 episode.json
for key, item in patches.items():
    p = glob.glob(os.path.join(BASE, item["ep"] + "_*", "episode.json"))[0]
    d = json.load(open(p, encoding="utf-8"))
    shot = next(s for s in d["shots"] if s["id"] == item["sid"])
    ovs = shot.setdefault("overrides", [])
    ovs[:] = [o for o in ovs if o.get("field") != "subtitle_mask"]
    ovs.append({"field": "subtitle_mask", "op": "set", "value": item["mask"],
                "reason": "2026-12-27 H3 自发在该区域渲染中文字幕，与后期字幕双行叠影；"
                          "依据 caption_confirm.jpg 逐镜看图定位，绑定原片仅重做变速与听写"})
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("patched", p, item["sid"])
