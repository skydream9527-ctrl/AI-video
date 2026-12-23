# -*- coding: utf-8 -*-
"""静态核对独立草稿的规格、轨道、字幕、叠化、原声与 BGM 引用。"""
import json
from pathlib import Path

ROOT = Path(r"D:\video")
ACC = ROOT / "pipeline" / "_work" / "accept_20261223_103358"
DRAFTS = ACC / "drafts_output"


def main():
    for d in sorted(DRAFTS.iterdir()):
        if not d.is_dir():
            continue
        f = d / "draft_content.json"
        if not f.is_file():
            continue
        c = json.loads(f.read_text(encoding="utf-8"))
        tracks = c.get("tracks", [])
        summary = [{"type": t.get("type"), "name": t.get("name"),
                    "segments": len(t.get("segments", []))} for t in tracks]
        mats = c.get("materials", {})
        counts = {k: len(v) for k, v in mats.items() if isinstance(v, (list, dict))}
        paths = []
        for key in ("videos", "audios"):
            for m in mats.get(key, []) or []:
                p = m.get("path")
                if p:
                    paths.append((key, p, Path(p).is_file()))
        print("== %s ==" % d.name)
        print("  fps=%s canvas=%sx%s duration_us=%s" % (
            c.get("fps"), (c.get("canvas_config") or {}).get("width"),
            (c.get("canvas_config") or {}).get("height"), c.get("duration")))
        print("  tracks=%s" % summary)
        print("  materials=%s" % counts)
        for k, p, ok in paths:
            print("  %s path_exists=%s %s" % (k, ok, p))
        print("  missing=%d" % sum(1 for _, _, ok in paths if not ok))


if __name__ == "__main__":
    main()
