# -*- coding: utf-8 -*-
"""V3 交付/时长/角色复测：建立隔离副本（只复制，绝不改动原件）。

用法： python pipeline/_work/accept_20261223_103358/scripts/setup_isolated.py
"""
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(r"D:\video")
ACC = ROOT / "pipeline" / "_work" / "accept_20261223_103358"
ISO = ACC / "isolated"

SRC_STORE = ROOT / "pipeline" / "_work" / "v3test" / "stores" / "顺风顺水休闲洗浴"
DST_STORE = ISO / "stores" / "顺风顺水休闲洗浴"
OLD_T01 = ROOT / "视频项目" / "T01_回归样片_WindowsV3_20261222"
DST_T01 = ISO / "视频项目" / "T01_回归样片_WindowsV3_20261223_R1"

EXCLUDE_DIRS = {"06_剪映工程", "07_交付", ".aiv-claims"}
EXCLUDE_FILES = {"session.json"}


def excluded(name):
    low = name.lower()
    return name in EXCLUDE_DIRS or name in EXCLUDE_FILES or "lock" in low or "claim" in low or low.startswith("ownership")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_tree(src, dst):
    if dst.exists():
        raise SystemExit("目标已存在，拒绝覆盖: %s" % dst)
    skipped = []

    def ignore(directory, names):
        drop = [n for n in names if excluded(n)]
        for n in drop:
            skipped.append(str(Path(directory) / n))
        return drop

    shutil.copytree(src, dst, ignore=ignore)
    files = [p for p in dst.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files), skipped


def main():
    print("== 原件指纹（复制前） ==")
    for p in [OLD_T01 / "project.json", OLD_T01 / "episode.json", OLD_T01 / "baseline.json",
              SRC_STORE / "cast_bible.json", SRC_STORE / "approved_store.json",
              SRC_STORE / "campaigns" / "v3test20" / "approved_plan.json"]:
        print("  %s  %s" % (sha256(p)[:16], p.relative_to(ROOT)))

    ISO.mkdir(parents=True, exist_ok=True)
    n1, b1, s1 = copy_tree(SRC_STORE, DST_STORE)
    print("== 门店/企划副本 ==")
    print("  %s -> %s" % (SRC_STORE.relative_to(ROOT), DST_STORE))
    print("  文件 %d 个 / %.1f MB / 排除 %d 项" % (n1, b1 / 1048576, len(s1)))
    for x in s1:
        print("  排除: %s" % Path(x).relative_to(ROOT))

    n2, b2, s2 = copy_tree(OLD_T01, DST_T01)
    print("== T01 副本 ==")
    print("  %s -> %s" % (OLD_T01.relative_to(ROOT), DST_T01))
    print("  文件 %d 个 / %.1f MB / 排除 %d 项" % (n2, b2 / 1048576, len(s2)))
    for x in s2:
        print("  排除: %s" % Path(x).relative_to(ROOT))

    print("== 结构核对 ==")
    pj = json.loads((DST_T01 / "project.json").read_text(encoding="utf-8"))
    ref = (DST_T01 / pj["store_ref"]).resolve()
    print("  T01 store_ref = %s" % pj["store_ref"])
    print("  解析到 = %s" % ref)
    print("  与本次门店副本一致: %s" % (ref == DST_STORE.resolve()))
    print("  门店角色库存在: %s" % (ref / "cast_bible.json").exists())
    print("  两处 cast_bible sha256: 原 T01 门店=%s 隔离门店=%s" % (
        sha256((OLD_T01 / pj["store_ref"]).resolve() / "cast_bible.json")[:16],
        sha256(ref / "cast_bible.json")[:16]))
    for gate in ["approved_store.json", "campaigns/v3test20/approved_plan.json"]:
        src, dst = SRC_STORE / gate, DST_STORE / gate
        print("  Gate 回执 %s 复制一致: %s" % (gate, sha256(src) == sha256(dst)))
    print("== 原件指纹（复制后） ==")
    for p in [OLD_T01 / "project.json", OLD_T01 / "episode.json", OLD_T01 / "baseline.json",
              SRC_STORE / "cast_bible.json", SRC_STORE / "approved_store.json",
              SRC_STORE / "campaigns" / "v3test20" / "approved_plan.json"]:
        print("  %s  %s" % (sha256(p)[:16], p.relative_to(ROOT)))


if __name__ == "__main__":
    main()
