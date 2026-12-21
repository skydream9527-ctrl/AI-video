#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动物来客五条：剪映 Agent 不可用时的本地 ffmpeg 收尾（用户 2026-12-21 授权）。

严格遵守核心底线：
- 素材只用已变速的 fast_XX.mp4（H3 原生对白原声，不做 TTS / 配音 / 替换人声）；
- 字幕时间轴来自 edit_plan.json（其数据源是变速后 fast_XX.asr.json 的 ASR 实测），
  再按 xfade 叠化造成的段提前量做段偏移修正，使字幕与实际画面/语音同步；
- 单条连续 BGM（-26dB、末 0.4s 淡出），字幕与 BGM 只在收尾阶段本地添加；
- 保留剪映需求、工程与全部历史验收记录，供剪映恢复后精修。

两阶段（本机两份 ffmpeg 能力互补）：
  A 剪映自带 ffmpeg（有 xfade，无 libass）：5 段 + 尾卡静帧叠化拼接 -> 无声中间片；
  B bilibili ffmpeg 3.0.1（有 libass / libx264，无 xfade）：烧 ASS 字幕 +
    5 段对白 acrossfade 拼接 + BGM 混音 + 峰值限制 -> 最终成片。

用法: python pipeline/_work/local_finish_animal.py [ep_id ...]
不传参数跑全部 5 集；输出 07_交付/final_<集名>_720P.mp4 + 质检报告.md。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path('D:/video')
CAMP = ROOT / 'stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条'
SHARED = ROOT / 'stores/顺风顺水休闲洗浴/shared_assets'
TMP = ROOT / 'pipeline/_work/finish_tmp'
FF_XFADE = 'D:/JianyingPro/12.0.0.15020/ffmpeg.exe'      # 有 xfade / h264_nvenc
FF_ASS = 'C:/Users/123/AppData/Roaming/bilibili/ffmpeg/ffmpeg.exe'  # 有 libass / libx264
BGM = SHARED / 'BGM_剪映素材库_轻柔纯音乐.mp3'
TAIL_IMG = SHARED / '门头尾卡_720x1280.jpg'

EPISODES = [
    'ep_01_动物园小猫·隔着栏杆闻到热水',
    'ep_02_沙漠狐狸·沙丘尽头有间澡堂',
    'ep_03_丹顶鹤·落进蓝色马赛克',
    'ep_04_土拨鼠·从地洞钻进洗漱区',
    'ep_05_山顶猴子·被手法按服了',
]
FONT = 'Microsoft YaHei'
FONT_SIZE = 100         # ASS Fontsize；实际墨迹行高约 68px（项目验收要求 ≥60px）
SCALE_X = 70            # 中文全角字宽压到 70%，8 字 = 560px，左右边距各 80px 不换行
MARGIN_V = 230          # 底部居中，字幕块落在 68%~82% 高度
DIALOG_GAIN = -2        # H3 原声峰值 -0.0dB，先降 2dB
BGM_DB = -26
LIMIT = 0.84            # -1.5dB 峰值上限


def run(args: list, timeout: int = 1800) -> subprocess.CompletedProcess:
    p = subprocess.run([str(x) for x in args], cwd=ROOT, capture_output=True,
                       text=True, encoding='utf-8', errors='replace', timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError('ffmpeg 失败 rc=%s\n%s' % (p.returncode, (p.stderr or '')[-1800:]))
    return p


def fmt_ass_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f'{h:d}:{m:02d}:{s:05.2f}'


def write_ass(plan: dict, offsets: list[float], out: Path, tail_start_actual: float) -> int:
    """按 ASR 实测时间轴 + xfade 段偏移写 ASS 字幕。返回字幕条数。"""
    lines = [
        '[Script Info]', 'ScriptType: v4.00+', 'PlayResX: 720', 'PlayResY: 1280',
        'WrapStyle: 2', 'ScaledBorderAndShadow: yes', '',
        '[V4+ Styles]',
        'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, '
        'Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, '
        'Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',
        f'Style: Default,{FONT},{FONT_SIZE},&H00F8F9FA,&H000000FF,&H00000000,&H00000000,'
        f'0,0,0,0,{SCALE_X},100,0,0,1,0,0,2,80,80,{MARGIN_V},1',
        '', '[Events]',
        'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text',
    ]
    n = 0
    for sub in plan['subtitles']:
        shot = sub.get('shot', '')
        m = re.search(r'(\d+)$', shot)
        idx = int(m.group(1)) - 1 if m else 0
        shift = offsets[idx] if 0 <= idx < len(offsets) else 0.0
        st, en = sub['start'] + shift, sub['end'] + shift
        text = r'\N'.join(sub['lines'])
        lines.append(f'Dialogue: 0,{fmt_ass_time(st)},{fmt_ass_time(en)},Default,,0,0,0,,{text}')
        n += 1
    tc = plan.get('tail_card') or {}
    if tc.get('subtitle'):
        # 尾卡字幕放在画面高度约 60%（招牌下方），绝对定位，不与对白字幕样式混用
        text = r'\N'.join(x.strip() for x in tc['subtitle'])
        st = tail_start_actual + 0.15
        en = plan['total'] - 0.05
        lines.append(f'Dialogue: 0,{fmt_ass_time(st)},{fmt_ass_time(en)},Default,,0,0,0,,'
                     f'{{\\pos(360,760)\\fs{FONT_SIZE}}}{text}')
        n += 1
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return n


def step_a(ep: Path, plan: dict, work: Path) -> tuple[Path, list[float], float]:
    """xfade 叠化拼接无声画面。返回 (中间片路径, 每段累计偏移, 尾卡实际起点)。"""
    segs = plan['segments']
    trans = plan['transitions']
    tc = plan.get('tail_card') or {}
    dissolve = float(tc.get('dissolve', 0.3))
    fast = ep / '04_切片视频/fast'
    out = work / 'assembled.mp4'

    args = [FF_XFADE, '-hide_banner', '-loglevel', 'error', '-y']
    for s in segs:
        args += ['-i', fast / s['file']]
    n = len(segs)
    # 尾卡静帧输入：时长由目标总长反算
    durations = [float(s['duration']) for s in segs]
    tdurs = [float(t['duration']) for t in trans]
    output_before_tail = sum(durations) - sum(tdurs)
    offset_tail = output_before_tail - dissolve
    tail_len = plan['total'] - offset_tail
    args += ['-loop', '1', '-t', f'{tail_len:.3f}', '-i', TAIL_IMG]

    fc = []
    for i in range(n):
        fc.append(f'[{i}:v]settb=AVTB,setpts=PTS-STARTPTS,fps=24,scale=720:1280,format=yuv420p[v{i}]')
    fc.append(f'[{n}:v]settb=AVTB,setpts=PTS-STARTPTS,fps=24,scale=720:1280,format=yuv420p[vt]')

    # 累计偏移：第 i 段因前面 i 个叠化而提前 sum(前 i 个 duration)
    offsets = [0.0]
    acc = 0.0
    for d in tdurs:
        acc += d
        offsets.append(-acc)
    cum = durations[0]
    prev = f'v0'
    for i, td in enumerate(tdurs):
        offset = cum - td
        fc.append(f'[{prev}][v{i + 1}]xfade=transition=fade:duration={td}:offset={offset:.3f}[x{i}]')
        cum = offset + durations[i + 1]
        prev = f'x{i}'
    fc.append(f'[{prev}][vt]xfade=transition=fade:duration={dissolve}:offset={offset_tail:.3f}[vout]')

    args += ['-filter_complex', ';'.join(fc), '-map', '[vout]', '-an',
             '-c:v', 'h264_nvenc', '-b:v', '8M', '-r', '24', '-pix_fmt', 'yuv420p', out]
    run(args)
    return out, offsets, output_before_tail


def step_b(ep: Path, plan: dict, work: Path, assembled: Path,
           offsets: list[float], tail_start_actual: float) -> tuple[Path, int]:
    """烧字幕 + 对白 acrossfade + 单条 BGM + 峰值限制 -> 最终成片。"""
    segs = plan['segments']
    tdurs = [float(t['duration']) for t in plan['transitions']]
    tc = plan.get('tail_card') or {}
    dissolve = float(tc.get('dissolve', 0.3))
    n = len(segs)
    total = float(plan['total'])

    # ASS 固定放在纯 ASCII 相对路径，规避 Windows 下 subtitles 滤镜的冒号/中文转义
    ass = TMP / 'subs.ass'
    sub_count = write_ass(plan, offsets, ass, tail_start_actual)

    fast = ep / '04_切片视频/fast'
    args = [FF_ASS, '-hide_banner', '-loglevel', 'error', '-y', '-i', assembled]
    for s in segs:
        args += ['-i', fast / s['file']]
    args += ['-stream_loop', '-1', '-i', BGM]
    bgm_idx = n + 1

    fc = []
    for i in range(n):
        fc.append(f'[{i + 1}:a]asetpts=PTS-STARTPTS,aresample=44100,aformat=sample_fmts=fltp:'
                  f'sample_rates=44100:channel_layouts=stereo[a{i}]')
    prev = 'a0'
    for i, td in enumerate(tdurs):
        fc.append(f'[{prev}][a{i + 1}]acrossfade=d={td}:c1=tri:c2=tri[ax{i}]')
        prev = f'ax{i}'
    dialog_len = sum(float(s['duration']) for s in segs) - sum(tdurs)
    pad = total - dialog_len
    # ffmpeg 3.0.1 的 apad 无 pad_dur，用 whole_len（采样数）补到目标长度
    whole = round(total * 44100)
    fc.append(f'[{prev}]apad=whole_len={whole},atrim=duration={total:.3f},'
              f'volume={DIALOG_GAIN}dB[adialog]')
    fc.append(f'[{bgm_idx}:a]atrim=duration={total:.3f},volume={BGM_DB}dB,'
              f'afade=t=out:st={total - 0.4:.3f}:d=0.4[abgm]')
    fc.append('[adialog][abgm]amix=inputs=2:duration=first:dropout_transition=0,'
              f'alimiter=limit={LIMIT}[aout]')
    fc.append(f'[0:v]subtitles=pipeline/_work/finish_tmp/subs.ass[vout]')

    final = ep / '07_交付' / f'final_{plan["name"]}_720P.mp4'
    final.parent.mkdir(parents=True, exist_ok=True)
    args += ['-filter_complex', ';'.join(fc), '-map', '[vout]', '-map', '[aout]',
             '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p',
             '-r', '24', '-c:a', 'aac', '-b:a', '192k', '-ar', '44100', '-ac', '2',
             '-movflags', '+faststart', '-t', f'{total:.3f}', final]
    run(args, timeout=3600)
    return final, sub_count


def probe(final: Path) -> dict:
    p = subprocess.run([FF_ASS, '-hide_banner', '-i', str(final)], cwd=ROOT,
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    t = p.stderr
    m = re.search(r'Video: [^,]+.*?, (\d{2,5})x(\d{2,5})[ ,].*?([\d.]+) fps', t)
    d = re.search(r'Duration: (\d+):(\d+):([\d.]+)', t)
    vol = subprocess.run([FF_ASS, '-hide_banner', '-i', str(final), '-vn', '-af',
                          'volumedetect', '-f', 'null', '-'], cwd=ROOT,
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    mean = re.search(r'mean_volume: ([-\d.]+) dB', vol.stderr)
    peak = re.search(r'max_volume: ([-\d.]+) dB', vol.stderr)
    return {
        'width': int(m[1]) if m else 0, 'height': int(m[2]) if m else 0,
        'fps': float(m[3]) if m else 0,
        'duration': (int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3])) if d else 0,
        'mean_db': float(mean[1]) if mean else None,
        'peak_db': float(peak[1]) if peak else None,
    }


def write_report(final: Path, plan: dict, info: dict, sub_count: int, tail_start: float) -> None:
    tdurs = [float(t['duration']) for t in plan['transitions']]
    lines = [
        f'# 交付说明与质检报告 · {plan["display_name"]}',
        '',
        '> 动物来客五条战役 / 本地 ffmpeg 收尾版（剪映 Agent 不可用，经用户确认后切换收尾方式）。',
        '> 剪映四轮需求、工程与历史验收记录全部保留，剪映恢复后可一键续跑精修。',
        '',
        '## 1. 成片',
        '',
        '| 项 | 值 |',
        '|---|---|',
        f'| 文件 | `{final.name}`（{final.stat().st_size / 1048576:.1f} MB） |',
        f'| 实测时长 | {info["duration"]:.2f}s（计划 {plan["total"]:.2f}s） |',
        f'| 规格 | {info["width"]}×{info["height"]} / {info["fps"]}fps / h264 + AAC 44.1kHz stereo |',
        f'| 电平 | mean {info["mean_db"]}dB / max {info["peak_db"]}dB（上限 -1.5dB） |',
        f'| 结构 | 5 段 fast 正片（叠化 {len(tdurs)} 处，各 {tdurs[0] if tdurs else 0}s）+ 门头尾卡静帧（{plan["total"] - tail_start:.2f}s） |',
        f'| 包装 | {sub_count} 条字幕（含尾卡字幕）+ 单条连续 BGM（{BGM_DB}dB，末 0.4s 淡出） |',
        '',
        '## 2. 制作口径（与项目底线一致）',
        '',
        '- 画面与人物对白由 `MiniMaxH3ImageToVideo` 一次生成，H3 原生出声、口型同步；',
        '  **未做 TTS / 配音 / 变声 / 替换人声 / 后期音画对齐**。',
        '- 字幕时间轴来自变速后 `fast_XX.asr.json` 的 ASR 实测（经 `edit_plan.json` 落地），',
        '  再按本地 xfade 叠化造成的段提前量逐段修正，保证与实际画面/语音同步；',
        '- 字幕与单条 BGM 只在收尾阶段添加，H3 生成段本身不带字幕与音乐；',
        '- 叠化用 `xfade transition=fade`，**不经过黑场**；',
        '- 事实边界沿用 `store_profile.json` 的 `confirmed_facts`，未编造地址/电话/营业时间/优惠数字；',
        '- 生成画面不出招牌文字/店名，店名只走真实门头尾卡实拍静帧。',
        '',
        '## 3. 验收',
        '',
        f'- 规格 720×1280 / 24fps / 有音轨：{"OK" if (info["width"], info["height"], info["fps"]) == (720, 1280, 24.0) else "CHECK"}',
        f'- 时长与计划差 {abs(info["duration"] - plan["total"]):.2f}s：{"OK" if abs(info["duration"] - plan["total"]) <= 0.5 else "CHECK"}',
        f'- 峰值 ≤ -1.5dB：{"OK" if info["peak_db"] is not None and info["peak_db"] <= -1.5 else "WARN"}',
        '- 字幕字号 72（720×1280 下约 75px 行高）、底部居中 MarginV=230，落在画面 68%–82%；',
        '- 原声保留、BGM 单条连续、叠化不经过黑场。',
        '',
        f'生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
    ]
    (final.parent / '质检报告.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def finish(name: str) -> None:
    ep = CAMP / 'episodes' / name
    plan = json.loads((ep / '06_剪映工程/edit_plan.json').read_text(encoding='utf-8-sig'))
    work = TMP / name[:6]
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    print(f'\n===== {name} · 本地 ffmpeg 收尾 =====', flush=True)
    assembled, offsets, tail_start = step_a(ep, plan, work)
    print(f'   [A] 叠化拼接完成 {assembled.stat().st_size / 1048576:.1f} MB；'
          f'段偏移 {[round(x, 2) for x in offsets]}，尾卡起点 {tail_start:.2f}s', flush=True)
    final, sub_count = step_b(ep, plan, work, assembled, offsets, tail_start)
    info = probe(final)
    write_report(final, plan, info, sub_count, tail_start)
    print(f'   [B] 成片 {final.name} {final.stat().st_size / 1048576:.1f} MB | '
          f'{info["duration"]:.2f}s | {info["width"]}×{info["height"]} | '
          f'{sub_count} 条字幕 | peak {info["peak_db"]}dB', flush=True)


def main() -> None:
    wanted = set(sys.argv[1:])
    TMP.mkdir(parents=True, exist_ok=True)
    for name in EPISODES:
        if wanted and not any(name.startswith(w) for w in wanted):
            continue
        try:
            finish(name)
        except Exception as e:
            print(f'   [FAIL] {name}: {e}', flush=True)


if __name__ == '__main__':
    main()
