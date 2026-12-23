# -*- coding: utf-8 -*-
"""记录实验副本逐镜候选指纹与首帧就绪状态，用于验证仅相关镜头失效。"""
import json
import sys
from pathlib import Path

ROOT = Path(r"D:\video")
ACC = ROOT / "pipeline" / "_work" / "accept_20261223_103358"
LAB = ACC / "lab"
sys.path.insert(0, str(ROOT / "pipeline"))
import frames  # noqa: E402

EPISODES = sorted((LAB / "stores" / "顺风顺水休闲洗浴" / "campaigns" / "v3test20" / "episodes").iterdir())


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "snapshot"
    out = {}
    for ep in EPISODES:
        if not ep.is_dir():
            continue
        for sid, b, raw, dirs, wf, folder in frames.jobs(ep):
            out["%s/%s" % (ep.name[:5], sid)] = {
                "key": folder.name,
                "ready": frames.ready(ep, sid, folder),
                "mode": b.get("first_frame_mode"),
                "ref_image": b.get("ref_image"),
                "seed": (b["cell"] + 20262100),
            }
    dest = ACC / "reports" / "角色对照" / ("lab_jobs_%s.json" % tag)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for k, v in out.items():
        print("%-16s key=%s ready=%s mode=%s ref=%s" %
              (k, v["key"][:12], v["ready"], v["mode"], v["ref_image"]))
    print("写出: %s" % dest)


if __name__ == "__main__":
    main()
