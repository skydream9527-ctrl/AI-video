#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
剪映成片本地片尾收尾：线性淡出到纯黑 + 总线电平校准（不改字幕、不改 BGM 内容）。

剪映 Agent 的「不透明度淡出出场动画」常导出球形收缩 / 水平细带 / 末尾回亮，
故片尾画面淡出由本地做；字幕与 BGM 仍是剪映出的（画面像素与音轨内容原样保留）。

用法:
  python local_tail_v2.py <剪映导出.mp4> <输出.mp4> [--fade-start 29.5]
         [--fade-duration 0.5] [--gain=-2dB] [--freeze]

--freeze: 画面末尾若仍带剪映动画残影，用 29.5s 那一帧克隆成静帧再淡出（覆盖残影）。
"""
import argparse
import pathlib
import subprocess
import tempfile

from ffmpeg_path import require_ffmpeg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--fade-start", type=float, required=True, help="片尾淡出开始的秒数，按成片实际时长填")
    ap.add_argument("--fade-duration", type=float, default=0.5)
    ap.add_argument("--gain", default="-2dB")
    ap.add_argument("--freeze", action="store_true")
    a = ap.parse_args()

    ffmpeg = require_ffmpeg()
    src, dst = pathlib.Path(a.src).resolve(), pathlib.Path(a.dst).resolve()
    if not src.exists():
        raise SystemExit(f"input not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src)]
    if a.freeze:
        # 本机 ffmpeg 3.0.1 无 tpad / loop 滤镜，改为抽一帧静图 + 双输入 concat
        st, d = a.fade_start, a.fade_duration
        # 独立临时目录：避免固定文件名在并发/多项目时互相覆盖（同 local_finish 的 P2-1 修复）
        work = pathlib.Path(tempfile.mkdtemp(prefix="tail_"))
        frame = work / "_tail_frame.png"
        subprocess.run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{st + 0.04}", "-i", str(src), "-frames:v", "1", str(frame),
        ], check=True)
        # 静帧段比淡出多留 0.1s，保证最后几帧是纯黑（不回亮）
        freeze_len = max(d, 0.6)
        graph = (
            f"[0:v]trim=0:{st},setpts=PTS-STARTPTS[a];"
            f"[1:v]scale=720:1280,setsar=1,trim=0:{freeze_len},setpts=PTS-STARTPTS,"
            f"fade=t=out:st=0:d={d}:color=black[b];"
            "[a][b]concat=n=2:v=1:a=0[v]"
        )
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
               "-loop", "1", "-framerate", "24", "-t", f"{freeze_len + 0.1}", "-i", str(frame)]
        cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "0:a"]
    else:
        cmd += ["-vf", f"scale=720:1280,setsar=1,fade=t=out:st={a.fade_start}:d={a.fade_duration}:color=black",
                "-map", "0:v:0", "-map", "0:a:0"]
    cmd += [
        "-af", f"volume={a.gain}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-r", "24",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(dst),
    ]
    print(f"[local_tail_v2] fade {a.fade_start}+{a.fade_duration}s / gain {a.gain} / freeze={a.freeze}")
    try:
        subprocess.run(cmd, check=True)
    finally:
        if a.freeze:
            import shutil
            shutil.rmtree(work, ignore_errors=True)
    print("[local_tail_v2] output:", dst, dst.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
