# -*- coding: utf-8 -*-
"""核对隔离副本内的绝对路径：区分可写产物路径与历史日志中的记录性路径。"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(r"D:\video")
ACC = ROOT / "pipeline" / "_work" / "accept_20261223_103358"
ISO = ACC / "isolated"
PAT = re.compile(r"[A-Za-z]:[\\/][^\s\"',\}\]]+")

ACTIVE = ("timeline.json", "edit_plan.json", "inputs.json", "production.json",
          "r01_request.json", "r02_request.json", "r03_request.json", "r04_request.json",
          "session.json", "subtitles.srt")


def main():
    bad_active, historical = [], []
    for p in ISO.rglob("*.json"):
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for m in PAT.findall(text):
            raw = m.replace("\\\\", "\\").replace("\\\\", "\\")
            raw = raw.replace("/", "\\")
            if not raw.lower().startswith("d:\\video"):
                continue
            inside = raw.lower().startswith(str(ISO).lower().replace("/", "\\"))
            if not inside:
                rec = (str(p.relative_to(ROOT)), raw[:150])
                (bad_active if p.name in ACTIVE else historical).append(rec)
    print("== 可写产物中含隔离副本之外绝对路径 ==")
    if bad_active:
        for f, v in sorted(set(bad_active)):
            print("  %s -> %s" % (f, v))
    else:
        print("  无（全部指向本次隔离副本）")
    print("== 历史账本/日志中的记录性旧路径（只读记录，不作为写入目标） ==")
    files = sorted({f for f, _ in historical})
    print("  涉及文件 %d 个" % len(files))
    for f in files[:40]:
        print("  %s" % f)
    print("== 关键产物路径抽查 ==")
    for name in ("production.json", "06_剪映工程/timeline.json", "06_剪映工程/rounds/r01_request.json"):
        for p in ISO.rglob(name):
            if "probe" in str(p):
                continue
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if name == "production.json":
                print("  %s: timeline=%s" % (p.parent.name, d.get("timeline")))
            elif name.endswith("timeline.json"):
                print("  %s: assets=%s" % (p.parent.parent.name,
                                           list((d.get("assets") or {}).keys())[:6]))
            else:
                print("  %s: requestId=%s attachments=%d" % (
                    p.parent.parent.name, d.get("requestId"), len(d.get("attachments") or [])))


if __name__ == "__main__":
    main()
