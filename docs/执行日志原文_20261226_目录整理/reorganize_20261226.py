#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-12-26 根目录文本归档归并：git mv + 重写受影响 Markdown 相对链接。不碰任何媒体与代码。"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(r"E:\video").resolve()

moves: dict[Path, Path] = {}  # old_rel (posix) -> new_rel (posix)

# 1. 根目录历次 Windows 执行提示词 -> archive/执行提示词/
for p in sorted(ROOT.glob("Windows执行提示词_*.md")):
    moves[p.relative_to(ROOT)] = Path("archive/执行提示词") / p.name

# 2. 项目检查报告 -> archive/检查报告/
for p in sorted(ROOT.glob("项目检查报告_*.md")):
    moves[p.relative_to(ROOT)] = Path("archive/检查报告") / p.name

# 3. 全流程汇总 -> archive/
moves[Path("全流程汇总_流程_日志_提示词.md")] = Path("archive/全流程汇总_流程_日志_提示词.md")

# 4. 本地归档_E-video 目录 -> archive/本地归档_E-video
moves[Path("本地归档_E-video")] = Path("archive/本地归档_E-video")


def map_rel(rel: Path) -> Path:
    """把移动前的仓库相对路径映射到移动后的路径（支持目录前缀）。"""
    rel_posix = rel.as_posix()
    best = None
    for old, new in moves.items():
        o = old.as_posix()
        if rel_posix == o or rel_posix.startswith(o + "/"):
            if best is None or len(o) > len(best[0].as_posix()):
                best = (old, new)
    if best is None:
        return rel
    old, new = best
    suffix = rel.relative_to(old)
    return new / suffix if str(suffix) != "." else new


LINK_RE = re.compile(r"(!?\[[^\]]*\]\()([^)\n]+)(\))")
BT_RE = re.compile(r"`([^`\n]+)`")


def is_external(t: str) -> bool:
    return t.startswith(("http://", "https://", "mailto:", "data:", "//", "#"))


def split_target(raw: str) -> tuple[str, str, str]:
    """返回 (url_part, suffix_with_space_and_title_or_anchor, wrapped_style)。"""
    s = raw.strip()
    title = ""
    m = re.match(r"^(.*?)(\s+[\"'].*[\"']\s*)$", s)
    if m:
        s, title = m.group(1), m.group(2)
    if s.startswith("<") and s.endswith(">"):
        s = s[1:-1]
    if "#" in s:
        url, anchor = s.split("#", 1)
        url_part = url
        suffix = "#" + anchor
    else:
        url_part = s
        suffix = ""
    return url_part, suffix + title, "angle" if raw.strip().startswith("<") else "plain"


def collect_md_files() -> list[Path]:
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        d = Path(dirpath)
        dirnames[:] = [x for x in dirnames if x not in (".git", ".workbuddy", "node_modules", "__pycache__")]
        for fn in filenames:
            if fn.lower().endswith(".md"):
                out.append((d / fn).relative_to(ROOT))
    return out


def main() -> None:
    apply = "--apply" in sys.argv
    md_rels = collect_md_files()

    # 映射：old_md_rel -> new_md_rel
    md_map = {r: map_rel(r) for r in md_rels}

    changes: dict[Path, str] = {}
    n_links = 0
    n_files = 0

    for old_rel, new_rel in md_map.items():
        text = (ROOT / old_rel).read_text(encoding="utf-8-sig", errors="replace")
        had_bom = (ROOT / old_rel).read_bytes().startswith(b"\xef\xbb\xbf")

        def repl_link(m: re.Match) -> str:
            nonlocal n_links
            pre, raw, post = m.group(1), m.group(2), m.group(3)
            url_part, suffix, style = split_target(raw)
            if not url_part or is_external(url_part):
                return m.group(0)
            url_dec = unquote(url_part)
            # 只处理仓库内相对链接（不以 / 开头的磁盘绝对路径不动）
            if re.match(r"^[A-Za-z]:", url_dec) or url_dec.startswith("/"):
                return m.group(0)
            cand_old_abs = (ROOT / old_rel.parent / url_dec).resolve()
            try:
                cand_old_rel = cand_old_abs.relative_to(ROOT)
            except ValueError:
                return m.group(0)
            # 目标必须真实存在（或映射后存在）才改，避免把原本就失效的链接越改越乱
            if not cand_old_abs.exists():
                return m.group(0)
            new_target_rel = map_rel(cand_old_rel)
            # 若源文件和目标文件都未移动，则相对链接不变，无需重写
            if old_rel == new_rel and cand_old_rel == new_target_rel:
                return m.group(0)
            new_src_abs = (ROOT / new_rel).parent
            new_target_abs = ROOT / new_target_rel
            rel_new = os.path.relpath(new_target_abs, new_src_abs).replace(os.sep, "/")
            if style == "angle":
                rel_new = f"<{rel_new}>"
            n_links += 1
            return f"{pre}{rel_new}{suffix}{post}"

        new_text = LINK_RE.sub(repl_link, text)

        # 处理反引号中的裸路径引用（仅精确命中本次搬动的文件/目录前缀）
        def repl_bt(m: re.Match) -> str:
            nonlocal n_links
            inner = m.group(1).strip()
            for prefix_old, prefix_new in [
                ("本地归档_E-video/", "archive/本地归档_E-video/"),
                ("项目检查报告_", "archive/检查报告/项目检查报告_"),
                ("Windows执行提示词_", "archive/执行提示词/Windows执行提示词_"),
                ("全流程汇总_流程_日志_提示词.md", "archive/全流程汇总_流程_日志_提示词.md"),
            ]:
                if inner.startswith(prefix_old) or inner == prefix_old.rstrip("/"):
                    cand = (ROOT / old_rel.parent / inner).resolve()
                    try:
                        rel = cand.relative_to(ROOT)
                    except ValueError:
                        continue
                    if cand.exists():
                        mapped = map_rel(rel).as_posix()
                        n_links += 1
                        return f"`{mapped}`"
            return m.group(0)

        if new_rel == old_rel:
            new_text = BT_RE.sub(repl_bt, new_text)
        else:
            # 移动后的文件里，反引号裸路径以仓库根相对写法出现的（不含 ../ 和 ./）
            new_text = BT_RE.sub(repl_bt, new_text)

        if new_text != text:
            out = ("\ufeff" if had_bom else "") + new_text
            changes[new_rel] = out
            n_files += 1

    print(f"Moves ({len(moves)}):")
    for o, n in moves.items():
        print(f"  {o.as_posix()} -> {n.as_posix()}")
    print(f"\nMarkdown files to update links: {n_files}, total link replacements: {n_links}")
    for p in sorted(changes)[:40]:
        print("  link-fix:", p.as_posix())

    if not apply:
        print("\n[DRY RUN] pass --apply to execute.")
        return

    # 执行 git mv（同一父目录移动冲突不存在）
    for old, new in sorted(moves.items(), key=lambda kv: -len(kv[0].parts)):
        dst = ROOT / new
        dst.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "mv", old.as_posix(), new.as_posix()], cwd=ROOT, check=True)

    # 写入链接修正（注意：搬动后的文件路径为 new_rel）
    for new_rel, content in changes.items():
        (ROOT / new_rel).write_text(content, encoding="utf-8", newline="\n")

    print("\n[APPLIED] git mv and link rewrite complete.")


if __name__ == "__main__":
    main()
