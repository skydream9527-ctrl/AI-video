#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
本地收尾合成（全项目唯一版本，合并旧 local_finish.py / local_finish_v2.py）：

在剪映导出的「无字幕干净画面」上按字幕表 JSON 精确烧录字幕、做片尾淡出到黑
（并保持到最后一帧）、等比修正为 720x1280 标准 9:16、校准总线电平。

用法:
  python local_finish.py <干净画面.mp4> <字幕表.json> <输出.mp4> [选项]

字幕表 JSON 格式: [{"start": 0.7, "end": 3.6, "text": "第一行\\n第二行"}, ...]

注意: --gain 传负值时必须写等号形式 --gain=-2.5dB（argparse 会把 -2.5dB 误判为选项）。

设计前提：剪辑（拼接 / 叠化 / BGM / 原声）仍由剪映完成；本脚本只负责剪映 Agent
反复做不好的「字幕排版」与「片尾淡出」两项兜底。
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import tempfile

from ffmpeg_path import find_ffmpeg


def find_font(explicit: str | None = None) -> pathlib.Path | None:
    """字幕字体统一探测：--font 参数 → FONT 环境变量 → 系统常见中文字体 → 项目自带副本。

    与 ffmpeg_path 同一套「显式覆盖 → 探测」模式，消除硬编码 C:\\Windows\\Fonts。
    """
    candidates = [explicit, os.environ.get("FONT")]
    windir = os.environ.get("WINDIR", r"C:\Windows")
    fonts = pathlib.Path(windir) / "Fonts"
    candidates += [str(fonts / n) for n in ("simhei.ttf", "msyh.ttc", "simsun.ttc")]
    # 仓库/项目自带字体副本（换机或精简系统兜底）：脚本同级 fonts/ 目录
    candidates += [str(p) for p in sorted((pathlib.Path(__file__).parent / "fonts").glob("*.tt[fc]"))]
    for c in candidates:
        if c and pathlib.Path(c).is_file():
            return pathlib.Path(c)
    return None


def probe_has_audio(ffmpeg: str, src: pathlib.Path) -> bool:
    """用 ffmpeg -i 探测是否含音频流（不依赖独立 ffprobe）。"""
    p = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(src)],
        capture_output=True, text=True, timeout=30,
    )
    # 无输入文件时 ffmpeg 以非零退出，信息仍在 stderr
    return "Audio:" in (p.stderr or "")


def validate_subs(subs: object) -> list[dict]:
    if not isinstance(subs, list) or not subs:
        raise SystemExit("[local_finish] 字幕表必须是非空 JSON 数组")
    for i, s in enumerate(subs, 1):
        if not isinstance(s, dict):
            raise SystemExit(f"[local_finish] 第 {i} 条字幕不是对象: {s!r}")
        missing = [k for k in ("start", "end", "text") if k not in s]
        if missing:
            raise SystemExit(f"[local_finish] 第 {i} 条字幕缺字段 {missing}")
        if not isinstance(s["start"], (int, float)) or not isinstance(s["end"], (int, float)):
            raise SystemExit(f"[local_finish] 第 {i} 条字幕 start/end 必须是数字")
        if s["start"] >= s["end"]:
            raise SystemExit(f"[local_finish] 第 {i} 条字幕 start 必须小于 end")
        if not str(s["text"]).strip():
            raise SystemExit(f"[local_finish] 第 {i} 条字幕 text 为空")
    return subs


def main():
    ap = argparse.ArgumentParser(
        description="干净画面 + 字幕表 -> 烧字幕/片尾淡出/720x1280/电平校准",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("src", help="剪映导出的无字幕干净画面 mp4")
    ap.add_argument("subs", help="字幕表 JSON（start/end/text）")
    ap.add_argument("dst", help="输出 mp4 路径")
    ap.add_argument("--fade-start", type=float, required=True,
                    help="片尾淡出开始的秒数，按成片实际时长填（约成片结尾前 1.0 秒）")
    ap.add_argument("--fade-duration", type=float, default=0.5)
    ap.add_argument(
        "--gain", default="-1.2dB",
        help="总线增益，负值必须写等号形式，如 --gain=-2.5dB",
    )
    ap.add_argument("--fontsize", type=int, default=36)
    ap.add_argument("--boxalpha", default="0.30", help="字幕底衬不透明度 0~1")
    ap.add_argument("--ffmpeg", default=None, help="显式指定 ffmpeg.exe，优先于 PATH/环境变量")
    ap.add_argument("--font", default=None,
                    help="字幕字体文件；缺省按 FONT 环境变量 → 系统 simhei/msyh/simsun → pipeline/fonts/ 探测")
    ap.add_argument("--keep-work", action="store_true", help="保留临时工作目录（默认成功后清理）")
    a = ap.parse_args()

    ffmpeg = a.ffmpeg or find_ffmpeg()
    if not ffmpeg:
        raise SystemExit(
            "[local_finish] 未找到 ffmpeg：用 --ffmpeg 指定，或设置环境变量 FFMPEG，或加入 PATH"
        )

    src = pathlib.Path(a.src).resolve()
    dst = pathlib.Path(a.dst).resolve()
    if not src.exists():
        raise SystemExit(f"[local_finish] input not found: {src}")
    # utf-8-sig 同时兼容带/不带 BOM 的文件（Windows 记事本默认可能写 BOM）
    subs = validate_subs(json.loads(pathlib.Path(a.subs).read_text(encoding="utf-8-sig")))
    font_src = find_font(a.font)
    if not font_src:
        raise SystemExit(
            "[local_finish] 未找到中文字体：用 --font 指定 ttf/ttc，或设置环境变量 FONT，"
            "或把字体放进 pipeline/fonts/"
        )
    dst.parent.mkdir(parents=True, exist_ok=True)

    has_audio = probe_has_audio(ffmpeg, src)
    work = pathlib.Path(tempfile.mkdtemp(prefix="finish_"))
    try:
        # drawtext 按扩展名识别字体格式，保留原后缀（ttc 也能被 freetype 读取）
        font_name = "subfont" + font_src.suffix.lower()
        shutil.copyfile(font_src, work / font_name)

        # 等比缩放到 720x1280 画布内，不足处黑边补齐，避免非 9:16 源被强行拉伸变形。
        # pad 偏移用 (目标-输入)/2 显式表达式而非 -1：旧版 ffmpeg（本机 bilibili 3.0.1）
        # 的 pad 不接受负值，而 decrease 保证输入尺寸不大于目标，偏移恒为非负。
        parts = [
            "[0:v]scale=720:1280:force_original_aspect_ratio=decrease,"
            "pad=720:1280:(720-iw)/2:(1280-ih)/2,setsar=1"
        ]
        for i, s in enumerate(subs, 1):
            # 本机 ffmpeg 的 drawtext 不解析 \n 转义，写成独立 UTF-8 文本文件用 textfile 读入真实换行
            tf = work / f"sub_{i}.txt"
            tf.write_text(str(s["text"]), encoding="utf-8")
            parts.append(
                f"drawtext=fontfile={font_name}"
                f":textfile=sub_{i}.txt"
                f":fontsize={a.fontsize}"
                ":fontcolor=white"
                f":box=1:boxcolor=black@{a.boxalpha}:boxborderw=10"
                ":x=(w-text_w)/2:y=h*0.70"
                f":enable='between(t,{s['start']},{s['end']})'"
            )
        parts.append(f"fade=t=out:st={a.fade_start}:d={a.fade_duration}:color=black")
        graph = ",".join(parts) + "[v]"
        if has_audio:
            graph += f";[0:a]volume={a.gain}[a]"

        graph_file = work / "finish_filter.txt"
        graph_file.write_text(graph, encoding="utf-8")

        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-filter_complex_script", str(graph_file),
            "-map", "[v]",
        ]
        if has_audio:
            cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
        else:
            print("[local_finish] 警告: 源片无音频流，仅处理画面，不写音轨")
        cmd += [
            "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-pix_fmt", "yuv420p", "-r", "24",
            "-movflags", "+faststart",
            str(dst),
        ]
        print(f"[local_finish] {len(subs)} 条字幕 / 字体 {font_src.name} / 淡出 {a.fade_start}s 起 {a.fade_duration}s / "
              f"增益 {a.gain if has_audio else 'N/A'} / 临时目录 {work}")
        subprocess.run(cmd, cwd=str(work), check=True)
        print("[local_finish] output:", dst, dst.stat().st_size, "bytes")
    finally:
        if a.keep_work:
            print(f"[local_finish] 已保留临时目录: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
