#!/usr/bin/env python
"""preassemble.py — 把分镜切片预拼成一条确定性粗剪（绕开剪映附件/文本上限）。

为什么要预拼
------------
jianying-mcp 有两个硬限制：
  * attachmentSchema.maxItems = 10（每批附件最多 10 个）
  * TASK_TEXT_MAX_LENGTH = 2999（单次要求必须少于 3000 字符）
20 段切片 + 黑图 = 21 个附件，一次 new 必然失败。把 20 段先在本机拼成
一条粗剪，只把「1 条粗剪 + 1 张黑图」交给剪映，剪映只负责字幕 / BGM / 导出。

同时把最容易出错的部分交给 ffmpeg 精确控制：
  * 19 处 0.2s 叠化（xfade=fade，不经过黑场，不会被 Agent 换成闪黑/马赛克）
  * 片尾线性不透明度淡出（fade=out，绝不产生碎块/网格溶解）
  * 90.0s 总时长、720x1280 真 9:16 缩放铺满
  * 逐段音量归一化 + 19 处音频交叉淡化 + 总线限幅

用法
----
  python preassemble.py --slices-dir 04_切片视频 --count 20 \
         --out 06_剪映工程/粗剪_90s.mp4 --target 90.0
  python preassemble.py --slices-dir 04_切片视频 --count 10 \
         --out /tmp/验证_10段.mp4 --target 45.0 --dry-run   # 只打印命令

依赖：ffmpeg（自动用 _common.find_ffmpeg 定位）。

--volumes JSON 两种格式，推荐带 peak 的那种：
  {"shot_01": -20.2, ...}                          # 只给均值
  {"shot_01": {"mean": -20.2, "peak": -5.0}, ...}  # 均值 + 峰值，推荐
**必须带 peak**：有些片段均值极低却有短促脉冲（实测 shot_09 均值 -37.6dB、
峰值 -1.3dB），只按均值补增益会把脉冲推过 0dB 造成削波。脚本会再用
PEAK_CEILING 约束增益，并在链尾加 alimiter=0.794:level=false 硬顶。
批量生成方法见项目 `收尾执行清单.md`。

**带原生对白的项目请用 `--no-normalize`**：MiniMax H3 联合生成语音后，「有人说话的镜头响、空镜安静」本来就是自然动态；
按 mean 逐段拉平会把纯环境音镜头硬抬 +10dB 以上，底噪忽大忽小。`--no-normalize` 让各段 gain=0，
只保留 0.2s 音频交叉淡化、总线 alimiter 和片尾淡出。台词务必避开镜头首尾各 0.5 秒，
否则会被 acrossfade 的渐入/渐出吞掉首字（生成提示词里写「begins around 0.6s / finishes before 4.2s」）。
拼接后务必把粗剪音轨送 ASR 转写一次，确认 7+ 句台词逐字完整（实测 45s 小样 9 处叠化后全通过）。

**剪映还要叠 BGM 时用 `--headroom 3`**：`--no-normalize` 的粗剪峰值约 -1.6dB，
再叠一条 -24dB 的 BGM 总线必然逼近/超过 0dB。`--headroom N` 在 alimiter 之后整体降 N dB
（放在 limiter 之前会被自动补偿掉），给 BGM 留余量；对白随之变轻，但相对 BGM 仍有 5dB 优势。
带原生对白的完整命令：
  python preassemble.py --slices-dir 04_切片视频 --count 20 --target 90.0 \
         --no-normalize --headroom 3 --out 06_剪映工程/粗剪_90s_v2.mp4
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import find_ffmpeg, setup_stdout  # noqa: E402

CLIP = 4.7       # 每段取用长度（源切片 5.17s，留 0.47s 余量）
STEP = 4.5       # 时间线上相邻段的起点间隔
XFADE = 0.2      # 叠化时长
W, H = 720, 1280
FPS = 24
TARGET_LUMA = -18.0  # 目标逐段均值响度 dB
QUIET_GAIN_CAP = 3.0  # 近无声片段最多补 3dB，避免放大底噪
PEAK_CEILING = -3.0   # 单段增益后峰值不得超过此值，防短促脉冲削波


def parse_args():
    p = argparse.ArgumentParser(description="把切片预拼成确定性粗剪")
    p.add_argument("--slices-dir", required=True)
    p.add_argument("--count", type=int, required=True, help="拼接段数（从 shot_01 起连续编号）")
    p.add_argument("--out", required=True)
    a = p.add_argument
    a("--target", type=float, default=0.0, help="目标总时长；0 = 按段数自动算 count*4.5")
    a("--clip", type=float, default=CLIP)
    a("--xfade", type=float, default=XFADE)
    a("--step", type=float, default=STEP)
    a("--volumes", default="", help='JSON 文件：{"shot_01": -20.2, ...} 各段实测均值 dB')
    a("--no-normalize", action="store_true", help="不做逐段响度归一化（带原生对白的项目推荐，见文件头说明）")
    a("--headroom", type=float, default=0.0,
      help="总线在 alimiter 之后整体再降 N dB，给剪映叠加 BGM 留电平余量（带原生对白 + 剪映 BGM 的项目建议 3）")
    a("--crf", type=int, default=18)
    a("--preset", default="medium")
    a("--tail-fade", type=float, default=0.8, help="片尾线性淡出时长（秒）")
    a("--no-tail-fade", action="store_true", help="验证中间批次时关掉片尾淡出")
    a("--dry-run", action="store_true", help="只打印 filter_complex 与命令，不执行")
    return p.parse_args()


def main() -> None:
    setup_stdout()
    o = parse_args()
    d = Path(o.slices_dir)
    clips = [d / f"shot_{i:02d}.mp4" for i in range(1, o.count + 1)]
    missing = [str(c) for c in clips if not c.is_file()]
    if missing:
        raise SystemExit("缺少切片：" + ", ".join(missing))

    total = o.target or o.count * o.step
    # xfade 链：第 i 次（1-based）叠化的 offset = i * step，输出累积时长 = (i+1)*clip - i*xfade
    expected = o.count * o.clip - (o.count - 1) * o.xfade
    print(f"段数 {o.count}  每段 {o.clip}s  起点间隔 {o.step}s  叠化 {o.xfade}s × {o.count-1}")
    print(f"拼后理论时长 {expected:.2f}s → 裁到目标 {total:.2f}s")
    if expected < total - 0.05:
        raise SystemExit(f"素材不够：理论 {expected:.2f}s < 目标 {total:.2f}s")
    # xfade 要求 offset = 前段累计长 - 叠化时长，即 step 必须等于 clip - xfade，
    # 否则衔接处会出现跳帧/重复帧/黑帧（3 段情节模式改 --clip 时最容易忘改 --step）。
    if abs(o.step - (o.clip - o.xfade)) > 0.01:
        raise SystemExit(f"参数不自洽：--step {o.step} 应等于 --clip {o.clip} - --xfade {o.xfade} = {o.clip - o.xfade:.2f}。"
                         f"改 clip 时须同步改 step（例：clip 10.33 / xfade 0.2 → step 10.13）")

    vols = {}
    if o.volumes:
        vols = json.loads(Path(o.volumes).read_text(encoding="utf-8"))

    ff = find_ffmpeg()
    parts: list[str] = []
    for i, c in enumerate(clips):
        key = c.stem
        entry = vols.get(key)
        # 兼容两种格式：{"shot_01": -20.2} 或 {"shot_01": {"mean": -20.2, "peak": -5.0}}
        measured = peak = None
        if isinstance(entry, dict):
            measured, peak = entry.get("mean"), entry.get("peak")
        elif entry is not None:
            measured = entry
        if measured is None or o.no_normalize:
            gain = 0.0
        else:
            gain = TARGET_LUMA - float(measured)
            if float(measured) < -32:          # 近无声片段不硬拉
                gain = min(gain, QUIET_GAIN_CAP)
            gain = max(-12.0, min(12.0, gain))  # 单段增益限幅
            # 关键：均值很低的片段可能有短促脉冲（shot_09 均值 -37.6 但峰值 -1.3），
            # 只按均值补增益会把脉冲推到 0dB 以上。用峰值再约束一次。
            if peak is not None:
                gain = min(gain, PEAK_CEILING - float(peak))
        parts.append(
            f"[{i}:v]trim=0:{o.clip},setpts=PTS-STARTPTS,"
            f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"fps={FPS},format=yuv420p,setsar=1[v{i}]"
        )
        parts.append(
            f"[{i}:a]atrim=0:{o.clip},asetpts=PTS-STARTPTS,"
            f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={gain:.2f}dB[a{i}]"
        )

    vlabel, alabel = "v0", "a0"
    for i in range(1, o.count):
        off = i * o.step
        vl, al = f"x{i}", f"y{i}"
        parts.append(
            f"[{vlabel}][v{i}]xfade=transition=fade:duration={o.xfade}:offset={off:.3f}[{vl}]"
        )
        parts.append(
            f"[{alabel}][a{i}]acrossfade=d={o.xfade}:c1=tri:c2=tri[{al}]"
        )
        vlabel, alabel = vl, al

    tail_st = total - o.tail_fade
    # 让淡出在结束前 0.2s 就到达全黑，末尾 4-5 帧保持纯黑。
    # ffmpeg 的 fade 在时间线最后一帧才降到 0，实测末尾仍残留 luma≈20、
    # 倒数第 3 帧还有淡影，这正是东方墨兰项目「片尾淡出盖不住最后几帧」的根因。
    # 提前收尾后逐帧拼图确认末尾纯黑，且不与剪映叠加黑图冲突。
    tail_d = max(0.1, o.tail_fade - 0.2)
    vfilters = f"trim=0:{total:.3f},setpts=PTS-STARTPTS"
    afilters = f"atrim=0:{total:.3f},asetpts=PTS-STARTPTS"
    if not o.no_tail_fade:
        vfilters += f",fade=t=out:st={tail_st:.3f}:d={tail_d:.3f}"
        afilters += f",afade=t=out:st={tail_st:.3f}:d={tail_d:.3f}"
    # level=false 关闭自动电平提升（默认 true 会把整体抬回 limit，反而削波）。
    # limit=0.794 ≈ -2dB 硬顶，给 AAC 编码留余量，确保成片峰值 ≤ -1.5dB。
    afilters += ",alimiter=limit=0.794:level=false:attack=1:release=50"
    # headroom 放在 alimiter 之后：先硬顶到约 -2dB，再整体降低 N dB。
    # 若放在 limiter 之前会被自动补偿掉，等于没留余量。
    # 剪映还要在粗剪之上叠一条 BGM；粗剪本身峰值 -1.6dB 时叠完必削波，
    # 留 3dB 后 BGM(-24dB) 叠加仍有充足余量。
    if o.headroom > 0:
        afilters += f",volume=-{o.headroom:.2f}dB"
    parts.append(f"[{vlabel}]{vfilters}[vout]")
    parts.append(f"[{alabel}]{afilters}[aout]")

    graph = ";".join(parts)
    out = Path(o.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ff, "-hide_banner", "-y"]
    for c in clips:
        cmd += ["-i", str(c)]
    cmd += [
        "-filter_complex", graph,
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", o.preset, "-crf", str(o.crf),
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-t", f"{total:.3f}", "-movflags", "+faststart", str(out),
    ]
    print(f"\nfilter_complex 段数 {len(parts)}，ffmpeg = {ff}")
    if o.dry_run:
        print("\n=== filter_complex ===\n" + graph)
        print("\n=== 命令 ===")
        print(" ".join(f'"{x}"' if " " in x else x for x in cmd))
        return
    print(f"\n开始编码 → {out}")
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    # 完整 ffmpeg 日志留档（成功也留），排障不用再复现一次
    log = out.with_suffix(".ffmpeg.log")
    log.write_text("CMD: " + " ".join(cmd) + "\n\n" + (r.stderr or ""), encoding="utf-8")
    if r.returncode:
        print((r.stderr or "")[-4000:])
        raise SystemExit(f"ffmpeg 失败（{r.returncode}），完整日志：{log}")
    print(f"完成：{out}  {out.stat().st_size / 1024 / 1024:.1f} MB  （ffmpeg 日志：{log.name}）")


if __name__ == "__main__":
    main()
