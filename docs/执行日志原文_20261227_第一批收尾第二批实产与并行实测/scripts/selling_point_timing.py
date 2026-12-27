"""卖点首次出现时间（按成片字幕 SRT 与已确认卖点关键词匹配）。"""
import glob
import json
import os
import re
BASE = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
KW = {
 "ep_07": ["山", "山水画", "歇脚"], "ep_08": ["柜子", "洗漱", "过期"],
 "ep_09": ["两百", "团购", "随时退"], "ep_10": ["随时退", "退券", "过期"],
}
for ep in ("ep_02", "ep_03", "ep_04", "ep_06", "ep_07", "ep_08", "ep_09", "ep_10"):
    d = glob.glob(os.path.join(BASE, ep + "_*"))[0]
    srt = os.path.join(d, "06_剪映工程", "subtitles.srt")
    if not os.path.isfile(srt):
        print(ep, "no srt"); continue
    txt = open(srt, encoding="utf-8-sig").read()
    blocks = re.split(r"\n\s*\n", txt.strip())
    items = []
    for b in blocks:
        m = re.search(r"(\d\d):(\d\d):(\d\d)[,.](\d\d\d) -->", b)
        if not m: continue
        t = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4]) / 1000
        line = "".join(x for x in b.splitlines()[2:] if x.strip())
        items.append((round(t, 2), line))
    kws = KW.get(ep, [])
    first = next(((t, l, k) for t, l in items for k in kws if k in l), None)
    print(ep, "subs=", len(items), "first=", first, "all=", items[:3], "...")
