# -*- coding: utf-8 -*-
"""T01 编译签名失效排查：在独立探针副本按原参数重编译，比对内容哈希与提示词。

不触碰 T01 交付副本与历史工程，不提交 GPU 任务。
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\video")
ACC = ROOT / "pipeline" / "_work" / "accept_20261223_103358"
ISO = ACC / "isolated"
sys.path.insert(0, str(ROOT / "pipeline"))
import provenance  # noqa: E402

T01 = ISO / "视频项目" / "T01_回归样片_WindowsV3_20261223_R1"
PROBE = ISO / "视频项目" / "T01_回归样片_WindowsV3_20261223_probe"
SHOTS = Path("05_ComfyUI工作流") / "shots.json"


def show(tag, data):
    meta = data.get("compiled_from") or {}
    print("%s content_sha=%s" % (tag, provenance.content_sha(data)))
    for k in ("episode_sha", "cast_sha", "store_sha", "compiler", "rules", "content_sha"):
        print("  %-12s %s" % (k, str(meta.get(k, ""))[:16]))


def main():
    if PROBE.exists():
        raise SystemExit("探针已存在，拒绝覆盖: %s" % PROBE)
    shutil.copytree(T01, PROBE)
    print("探针副本: %s" % PROBE)
    before = json.loads((T01 / SHOTS).read_text(encoding="utf-8"))
    show("BEFORE", before)

    cmd = [sys.executable, "pipeline/campaign.py", "compile", str(PROBE / "episode.json")]
    print("编译命令: %s" % " ".join(cmd))
    rc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("编译 stdout: %s" % rc.stdout.strip())
    print("编译 stderr: %s" % rc.stderr.strip())
    print("编译 exit=%d" % rc.returncode)
    if rc.returncode != 0:
        raise SystemExit("探针编译失败，停止比对")

    after = json.loads((PROBE / SHOTS).read_text(encoding="utf-8"))
    show("AFTER ", after)
    print("提示词/台词内容一致（不含 compiled_from）: %s" %
          (provenance.content_sha(before) == provenance.content_sha(after)))
    diffs = []
    for x, y in zip(before["shots"], after["shots"]):
        for k in ("kf_prompt", "motion_prompt", "audio_prompt", "lines", "first_frame",
                  "ref_crop", "generation_key", "mode", "ref_photo_id"):
            if x.get(k) != y.get(k):
                diffs.append("%s.%s" % (x["id"], k))
    print("逐镜差异字段: %s" % (diffs or "无"))
    print("结论: %s" % ("仅来源门店档案哈希变化，可安全重编译复用全部旧素材" if not diffs
                       else "编译内容发生变化，需评估 Generation Key 与 H3 复用"))


if __name__ == "__main__":
    main()
