"""check_shots.py — shots.json 落地前的静态自检（stdlib only）。

在写关键帧/切片工作流之前跑，拦住最常见的返工源：
  * 字段缺失 / id 不连续 / 重复
  * kf_prompt 没有 no text / no watermark 收尾
  * audio_prompt 缺失、没有 no background music / no on-screen text 收尾
  * 有台词的镜头字幕原文没进 audio_prompt（H3 会自由胡编人声）
  * 空镜 audio_prompt 没写禁语音
  * 时长口径混用：short 模式 seconds<=4.5；dialogue 模式 seconds<=切片长-0.5
  * 角色串一致性：--cast/--outfit 给定时逐字检查每个 kf/motion prompt
  * 跨 clip 一致性声明（in all three clips 等）与加速表述（faster/brisk）

用法：
  python check_shots.py --project <项目文件夹> --frames 124 --mode short
  python check_shots.py --project <项目文件夹> --frames 260 --mode dialogue \
         --cast "two male colleagues after overtime" --outfit "NO trousers"
  python check_shots.py --shots <shots.json 路径> ...      # 直接给文件

--cast/--outfit/--staff 可多次给；每个串必须逐字出现在**每个**镜头的
kf_prompt 与 motion_prompt 里（OUTFIT 按场景分层时给「本批镜头共用的串」，
分批检查；不要一次给全部场景的服装串）。
--allow-cross-clip 关闭跨 clip 声明检查（默认开）。

退出码：0 全部通过（可有警告），1 有错误。
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import setup_stdout  # noqa: E402

REQUIRED = ("id", "seconds", "kf_prompt", "motion_prompt", "audio_prompt", "subtitle")
CROSS_CLIP = re.compile(r"in all (three|3|two|2|four|4|\w+) clips", re.I)
SPEEDUP = re.compile(r"\b(faster|brisk|speed up|speeded|quick pace|rapid speech)\b", re.I)
CJK = re.compile(r"[\u4e00-\u9fff]")


def norm(s: str) -> str:
    """去掉空白差异后比较（提示词换行排版不算不一致）。"""
    return re.sub(r"\s+", " ", s).strip()


def check(shots, args, errors, warns):
    if not isinstance(shots, list) or not shots:
        errors.append("shots.json 应为非空列表")
        return
    ids = [s.get("id", "") for s in shots]
    if len(set(ids)) != len(ids):
        errors.append(f"id 重复：{ids}")
    expect = [f"shot_{i:02d}" for i in range(1, len(shots) + 1)]
    if ids != expect:
        warns.append(f"id 不是从 shot_01 起连续编号：{ids}（预拼/附件按文件名排序，乱序会错位）")

    clip_len = args.frames / args.fps
    max_sec = 4.5 if args.mode == "short" else round(clip_len - 0.5, 2)
    total = 0.0
    for s in shots:
        sid = s.get("id", "?")
        for k in REQUIRED:
            if not s.get(k):
                errors.append(f"{sid}: 缺少字段 {k}")
        sec = s.get("seconds")
        if isinstance(sec, (int, float)):
            total += sec
            if sec > max_sec + 1e-6:
                errors.append(f"{sid}: seconds={sec} 超过 {args.mode} 模式上限 {max_sec}"
                              f"（切片 {args.frames} 帧 ≈{clip_len:.2f}s，须留 ≥0.5s 余量）")
        else:
            errors.append(f"{sid}: seconds 不是数字")

        kf, mo, ap = s.get("kf_prompt", ""), s.get("motion_prompt", ""), s.get("audio_prompt", "")
        subtitle = s.get("subtitle", "")
        kf_l, ap_l = kf.lower(), ap.lower()
        if "no text" not in kf_l or "no watermark" not in kf_l:
            errors.append(f"{sid}: kf_prompt 须以 no text, no watermark 收尾（当前缺失）")
        if "no background music" not in ap_l:
            errors.append(f"{sid}: audio_prompt 缺 no background music")
        if "no on-screen text" not in ap_l:
            errors.append(f"{sid}: audio_prompt 缺 no on-screen text")

        # audio_prompt 明确声明无人声的镜头按空镜处理（字幕可以是纯上屏文案，不配音）
        silent = bool(re.search(r"absolutely no speech|no speech, no voice", ap, re.I))
        has_dialogue = bool(CJK.search(subtitle)) and not silent and not args.no_dialogue_shot(sid)
        if has_dialogue:
            # subtitle 支持多句（；分隔）与换行排版（/ 表示同条字幕内换行）。
            # 逐句去掉标点/空白后必须出现在 audio_prompt 里。
            ap_flat = re.sub(r"[\s，。！？、：；“”‘’…—,.!?;:\"'()（）/]", "", ap)
            for piece in re.split(r"[；;]", subtitle):
                line = re.sub(r"[\s，。！？、：；“”‘’…—,.!?;:\"'()（）/]", "", piece)
                if line and line not in ap_flat:
                    errors.append(f"{sid}: 字幕台词「{piece.strip()[:20]}」没逐字写进 audio_prompt（H3 会胡编人声，口型对不上）")
            if "no other speech" not in ap_l and "no third voice" not in ap_l and "no second voice" not in ap_l:
                warns.append(f"{sid}: audio_prompt 建议写明 no other speech / no second voice")
        elif not silent:
            warns.append(f"{sid}: 无人声镜头建议写 Absolutely no speech, no voice")

        for label, text in (("kf_prompt", kf), ("motion_prompt", mo), ("audio_prompt", ap)):
            if not args.allow_cross_clip:
                for m in CROSS_CLIP.finditer(text):
                    ctx = text[max(0, m.start() - 80):m.end() + 60]
                    # 配角固定串跨镜头不变是规范要求的（the same attendant appears in all three clips），
                    # 只拦主角服装/外貌的全片锁定声明（那会堵死按场景换装）。
                    if re.search(r"attendant|staff|server|receptionist", ctx, re.I):
                        warns.append(f"{sid}: {label} 配角串使用跨 clip 声明（配角允许；主角服装禁止）")
                    else:
                        errors.append(f"{sid}: {label} 主角出现跨 clip 一致性声明（服装/外貌应写 within this clip）")
            if SPEEDUP.search(text):
                errors.append(f"{sid}: {label} 出现加速表述（快节奏只由后期 setpts/atempo 实现）")
        for name, needles in (("cast", args.cast), ("outfit", args.outfit), ("staff", args.staff)):
            for needle in needles:
                n = norm(needle)
                if n not in norm(kf):
                    errors.append(f"{sid}: kf_prompt 缺 {name} 固定串片段「{needle[:40]}…」")
                if n not in norm(mo):
                    errors.append(f"{sid}: motion_prompt 缺 {name} 固定串片段「{needle[:40]}…」")
    print(f"镜头数 {len(shots)}  sum(seconds)={total:.2f}s  模式 {args.mode}"
          f"（切片 {args.frames} 帧 ≈{clip_len:.2f}s，单镜上限 {max_sec}s）")
    if args.target and abs(total - args.target) > 0.3:
        warns.append(f"sum(seconds)={total:.2f}s 与 --target {args.target}s 不符（3 段情节模式 target 是变速前总长）")


def main():
    setup_stdout()
    p = argparse.ArgumentParser(description="shots.json 静态自检")
    p.add_argument("--project", help="项目文件夹（读 05_ComfyUI工作流/shots.json）")
    p.add_argument("--shots", help="直接指定 shots.json 路径")
    p.add_argument("--frames", type=int, default=124, help="切片帧数（124 或 260 等 17k+5 值）")
    p.add_argument("--fps", type=float, default=24)
    p.add_argument("--mode", choices=("short", "dialogue"), default="short",
                   help="short=长片 124 帧模式 seconds<=4.5；dialogue=260 帧情节模式 seconds<=切片-0.5")
    p.add_argument("--target", type=float, default=0, help="目标 sum(seconds)（变速前）")
    p.add_argument("--cast", action="append", default=[], help="CAST 串片段，可多次；须逐字在每个 kf/motion prompt")
    p.add_argument("--outfit", action="append", default=[], help="本批镜头共用 OUTFIT 串片段，可多次")
    p.add_argument("--staff", action="append", default=[], help="配角固定串片段，可多次")
    p.add_argument("--no-dialogue", default="", help="逗号分隔的空镜 id（这些镜头不查台词入 audio_prompt）")
    p.add_argument("--allow-cross-clip", action="store_true")
    a = p.parse_args()
    if (a.frames - 5) % 17 != 0 or not 124 <= a.frames <= 362:
        raise SystemExit(f"--frames {a.frames} 不在 17k+5 网格（124–362）")
    if a.shots:
        path = Path(a.shots)
    elif a.project:
        path = Path(a.project) / "05_ComfyUI工作流" / "shots.json"
    else:
        path = Path.cwd() / "05_ComfyUI工作流" / "shots.json"
    if not path.is_file():
        raise SystemExit(f"找不到 {path}")
    no_dialogue = {x.strip() for x in a.no_dialogue.split(",") if x.strip()}
    a.no_dialogue_shot = lambda sid: sid in no_dialogue
    shots = json.loads(path.read_text(encoding="utf-8"))
    errors, warns = [], []
    check(shots, a, errors, warns)
    for w in warns:
        print(f"[警告] {w}")
    for e in errors:
        print(f"[错误] {e}")
    if errors:
        print(f"未通过：{len(errors)} 个错误，{len(warns)} 个警告。修完再 build_workflows。")
        sys.exit(1)
    print(f"通过（{len(warns)} 个警告）。下一步：build_workflows.py --kf-only，逐张看图。")


if __name__ == "__main__":
    main()