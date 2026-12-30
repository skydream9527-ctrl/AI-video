"""Build or check the distributable from the maintained skill only."""

import argparse
import re
import zipfile
from pathlib import Path

from rules import render_markdown

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "skills" / "ai-video-production"
ZIP = SRC.with_suffix(".zip")
RULES = ROOT / "docs" / "执行规则.md"


def package(check=False):
    for link in re.findall(
        r"\]\((references/[^)]+)\)", (SRC / "SKILL.md").read_text(encoding="utf-8")
    ):
        if not (SRC / link).is_file():
            raise SystemExit(f"缺少 {link}")
    # Match the same LF archive after a Windows checkout with core.autocrlf.
    contents = {
        p.relative_to(SRC.parent).as_posix(): p.read_text(encoding="utf-8").encode("utf-8")
        for p in sorted(SRC.rglob("*.md"))
    }
    rules = render_markdown().encode("utf-8")
    if not check:
        RULES.write_bytes(rules)
        with zipfile.ZipFile(ZIP, "w") as z:
            for name, content in contents.items():
                z.writestr(
                    zipfile.ZipInfo(name), content, compress_type=zipfile.ZIP_DEFLATED
                )
    with zipfile.ZipFile(ZIP) as z:
        if {
            n: z.read(n) for n in z.namelist()
        } != contents or RULES.read_text(encoding="utf-8").encode("utf-8") != rules:
            raise SystemExit(
                "分发包或规则清单过期。运行 python pipeline/package_skill.py"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    package(parser.parse_args().check)
