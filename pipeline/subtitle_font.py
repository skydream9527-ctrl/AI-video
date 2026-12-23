"""Find the subtitle font and read the metrics libass sizes text by. Standard library only."""

import os
import struct
from pathlib import Path
from typing import NamedTuple

# 微软雅黑为动物来客成片实际用过的字体，排在最前。
WINDOWS = ("msyh.ttc", "simhei.ttf", "simsun.ttc")
OTHERS = (
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
)


class Font(NamedTuple):
    path: Path
    family: str
    cell: float  # (winAscent + winDescent) / unitsPerEm，ASS 字号按这个高度计，不是单字高


def locate() -> Path | None:
    """FONT 环境变量 → 系统中文字体 → pipeline/fonts/ 自带副本。"""
    system = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    bundled = sorted((Path(__file__).parent / "fonts").glob("*.tt[fc]"))
    candidates = [os.environ.get("FONT"), *(system / n for n in WINDOWS), *OTHERS, *bundled]
    return next((Path(p) for p in candidates if p and Path(p).is_file()), None)


def _tables(data: bytes) -> dict[bytes, int]:
    start = struct.unpack_from(">I", data, 12)[0] if data[:4] == b"ttcf" else 0
    count = struct.unpack_from(">H", data, start + 4)[0]
    rows = (struct.unpack_from(">4sIII", data, start + 12 + 16 * i) for i in range(count))
    return {tag: offset for tag, _, offset, _ in rows}


def _family(data: bytes, table: int) -> str:
    """优先 Windows 平台的英文字体族名，与 libass 的匹配方式一致。"""
    _, count, strings = struct.unpack_from(">HHH", data, table)
    found = {}
    for i in range(count):
        platform, _, lang, kind, size, at = struct.unpack_from(">HHHHHH", data, table + 6 + 12 * i)
        if kind != 1:
            continue
        raw = data[table + strings + at:][:size]
        rank = 0 if (platform, lang) == (3, 0x409) else 1 if platform == 3 else 2
        found.setdefault(rank, raw.decode("utf-16-be" if platform in (0, 3) else "mac-roman"))
    return found[min(found)]


def load(path: Path) -> Font:
    data = path.read_bytes()
    try:
        tables = _tables(data)
        upem = struct.unpack_from(">H", data, tables[b"head"] + 18)[0]
        ascent, descent = struct.unpack_from(">HH", data, tables[b"OS/2"] + 74)
        family = _family(data, tables[b"name"])
        cell = (ascent + descent) / upem
    except (struct.error, KeyError, ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"无法读取字体 {path}，请用 FONT 指定其他 ttf/ttc（{exc!r}）") from exc
    if not family or cell <= 0:
        raise ValueError(f"字体 {path} 缺少名称或高度信息，请用 FONT 指定其他 ttf/ttc")
    return Font(path, family, cell)
