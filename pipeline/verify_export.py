#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剪映每轮导出成片的本地验收（只依赖标准库 + ffmpeg）。

「回执说加了 ≠ 像素在位 ≠ 用户看得见」：剪映回执一律只作参考，本脚本按该轮 rNN_request.json 的
expect（累计应有的状态）逐项核对导出文件本身，任一 FAIL 退出码 1，不进下一轮。

检查项（阈值来自 E-video / 004 实测）：
  spec       自动成片 1080x1920 或剪映计划指定尺寸 / 24fps / 有音轨；总时长与计划差 ≤0.5s（≤1.5s 记 WARN）
  cuts       每个叠化点：经过黑场 = FAIL；单帧突变无过渡 = 疑似硬切 FAIL（剪映漏做叠化）
  tail       尾卡区间画面稳定：出现淡出/闪黑/球形收缩/回亮（亮度偏离中位数 >25%）= FAIL
  subtitles  每条字幕中点取帧：字色 #F8F9FA 像素 ≥2000 且行高 ≥60px（字号 ≥18）= OK；
             在位但行高不足 = TOO-SMALL；像素不足 = MISSING。有上一轮导出作基线时只数「新出现的」字色像素，
             排除白墙/灯光误判；每条输出 2 倍放大条带图供人工复核
  bgm        尾卡区间（无对白）平均音量 > -50dB 视为 BGM 在位
  peak       全片峰值 ≤ -1.5dB（BGM 轮为 FAIL，其余轮 WARN；超标可本地 -c:v copy 降增益校准）

用法：
  python pipeline/verify_export.py <rounds/rNN_request.json> [--video <导出.mp4>] [--against <基线.mp4>]
默认取 session.json 里该轮最新导出；字幕轮默认以 r01 最新导出作基线。
产物：rounds/rNN_verify.json、rNN_verify.md、rNN_verify/strip_XX.jpg
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

import asset_paths
from ffmpeg_path import probe_duration, require_ffmpeg

DUR_OK, DUR_WARN = 0.5, 1.5
PEAK_MAX = -1.5
BGM_MIN_DB = -50.0
MUSIC_MIN_S = 0.3
SUB_COLOR = (248, 249, 250)
SUB_TOL = 15
SUB_MIN_PX = 2000
SUB_MIN_LINE_H = 60
SUB_BAND = (0.55, 0.92)
BASE_DIFF = 30
TAIL_DEVIATION = 0.25

VIDEO_RE = re.compile(r"Video: [^,]+.*?, (\d{2,5})x(\d{2,5})[ ,].*?([\d.]+) fps")
FRAME_RE = re.compile(r"pts_time:([\d.]+)")
LEGACY_FRAME_RE = re.compile(r"frame\s+\d+\s+pts\s+(\d+)")
KEY_RE = re.compile(r"lavfi\.signalstats\.(YAVG|YDIF)=([\d.]+)")


def _ff(ff: str, args: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run([ff, "-hide_banner", "-nostdin"] + args, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def probe(ff: str, video: Path) -> dict:
    text = _ff(ff, ["-i", str(video)]).stderr
    m = VIDEO_RE.search(text)
    info = {"width": int(m[1]), "height": int(m[2]), "fps": float(m[3])} if m else {}
    info["has_audio"] = "Audio:" in text
    info["duration"] = probe_duration(ff, str(video))
    return info


def volume(ff: str, video: Path, start: float | None = None, dur: float | None = None, before: str = "") -> tuple:
    args = (["-ss", f"{start:.3f}", "-t", f"{dur:.3f}"] if start is not None else []) + [
        "-i", str(video), "-vn", "-af", f"{before}volumedetect", "-f", "null", "-"]
    text = _ff(ff, args).stderr
    mean = re.search(r"mean_volume: ([-\d.]+) dB", text)
    peak = re.search(r"max_volume: ([-\d.]+) dB", text)
    return (float(mean[1]) if mean else None, float(peak[1]) if peak else None)


def frame_stats(ff: str, video: Path, start: float, dur: float) -> list[dict]:
    """逐帧平均亮度 YAVG 与帧间差 YDIF（缩到 64x36 算，快）。"""
    r = _ff(ff, ["-ss", f"{max(start, 0):.3f}", "-t", f"{dur:.3f}", "-i", str(video), "-an",
                 "-vf", "scale=64:36,signalstats,metadata=print:file=-", "-f", "null", "-"], timeout=300)
    rows: list[dict] = []
    fps = probe(ff, video).get("fps", 24.0)
    for line in r.stdout.splitlines():
        pm = FRAME_RE.search(line)
        legacy = LEGACY_FRAME_RE.search(line)
        if pm:
            rows.append({"t": float(pm[1])})
            continue
        if legacy:
            rows.append({"t": int(legacy[1]) / fps})
            continue
        km = KEY_RE.search(line)
        if km and rows:
            rows[-1][km[1]] = float(km[2])
    return [x for x in rows if "YAVG" in x]


def judge_cut(rows: list[dict], offset: float) -> tuple[str, dict]:
    """offset = 窗口起点到叠化点的秒数。黑场判据沿用 video_qa（近点 <45 且基线 ≥70）。"""
    if not rows:
        return "NO-DATA", {}
    ys = [x["YAVG"] for x in rows]
    edge_n = max(2, len(ys) // 5)
    edges = sorted(ys[:edge_n] + ys[-edge_n:])
    baseline = edges[len(edges) // 2]
    near = [x["YAVG"] for x in rows if abs(x["t"] - offset) <= 0.25]
    near_min = min(near) if near else min(ys)
    difs = [x.get("YDIF", 0.0) for x in rows[1:]]
    peak = max(difs) if difs else 0.0
    elevated = sum(1 for d in difs if d > 0.25 * peak) if peak else 0
    stats = {"baseline_luma": round(baseline, 1), "min_near_cut": round(near_min, 1),
             "ydif_peak": round(peak, 1), "elevated_frames": elevated}
    if near_min < 45 and baseline >= 70:
        return "DIP-TO-BLACK", stats
    if peak >= 10 and elevated <= 1:
        return "HARD-CUT", stats
    if peak < 10:
        return "UNSURE", stats
    return "OK", stats


def judge_tail(rows: list[dict]) -> tuple[str, dict]:
    ys = [x["YAVG"] for x in rows]
    if len(ys) < 3:
        return "NO-DATA", {}
    med = statistics.median(ys)
    worst = max(abs(y - med) for y in ys)
    stats = {"median_luma": round(med, 1), "min": round(min(ys), 1), "max": round(max(ys), 1)}
    if med > 0 and worst / med > TAIL_DEVIATION:
        return "UNSTABLE", stats
    return "OK", stats


def grab_rgb(ff: str, video: Path, t: float, w: int, h: int) -> bytes | None:
    r = subprocess.run([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
                        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, timeout=120)
    return r.stdout if len(r.stdout) == w * h * 3 else None


def subtitle_pixels(frame: bytes, base: bytes | None, w: int, h: int) -> tuple[int, list[tuple]]:
    """字幕带内字色像素数与行结构 [(起行, 止行, 高)]；有基线时只数相对基线新出现的像素。"""
    y0, y1 = int(h * SUB_BAND[0]), int(h * SUB_BAND[1])
    cr, cg, cb = SUB_COLOR
    total, counts = 0, []
    for y in range(y0, y1):
        row = frame[y * w * 3:(y + 1) * w * 3]
        brow = base[y * w * 3:(y + 1) * w * 3] if base else None
        n = 0
        for x in range(0, w * 3, 3):
            r, g, b = row[x], row[x + 1], row[x + 2]
            if abs(r - cr) < SUB_TOL and abs(g - cg) < SUB_TOL and abs(b - cb) < SUB_TOL:
                if brow is None or max(abs(r - brow[x]), abs(g - brow[x + 1]), abs(b - brow[x + 2])) > BASE_DIFF:
                    n += 1
        counts.append(n)
        total += n
    return total, _line_bands(counts, y0)


def _line_bands(counts: list[int], y0: int, min_px: int = 15, min_h: int = 10) -> list[tuple]:
    raw, start = [], None
    for i, c in enumerate(counts + [0]):
        if c > min_px and start is None:
            start = i
        elif c <= min_px and start is not None:
            raw.append((start, i))
            start = None
    # 汉字内部笔画间距（≤4px 低像素行）不把同一行字幕劈成两段
    bands = []
    for s, e in raw:
        if bands and s - bands[-1][1] <= 5:
            bands[-1] = (bands[-1][0], e)
        else:
            bands.append((s, e))
    return [(s + y0, e + y0, e - s) for s, e in bands if e - s > min_h]


def save_strip(ff: str, video: Path, t: float, w: int, h: int, out: Path) -> None:
    y0, y1 = int(h * SUB_BAND[0]), int(h * SUB_BAND[1])
    _ff(ff, ["-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
             "-vf", f"crop={w}:{y1 - y0}:0:{y0}", "-q:v", "4", str(out)], timeout=120)


# ---------- 检查项 ----------

def check_spec(info: dict, exp: dict) -> list[dict]:
    res = []
    ok = (info.get("width"), info.get("height")) == (exp["width"], exp["height"]) \
        and abs(info.get("fps", 0) - exp["fps"]) < 0.05 and info["has_audio"]
    res.append({"item": "spec", "verdict": "OK" if ok else "FAIL",
                "detail": f"{info.get('width')}x{info.get('height')} {info.get('fps')}fps 音轨={'有' if info['has_audio'] else '无'}"})
    diff = info["duration"] - exp["duration"]
    v = "OK" if abs(diff) <= DUR_OK else ("WARN" if abs(diff) <= DUR_WARN else "FAIL")
    res.append({"item": "duration", "verdict": v,
                "detail": f"实测 {info['duration']:.2f}s，计划 {exp['duration']:.2f}s（差 {diff:+.2f}s）"})
    return res


def check_cuts(ff: str, video: Path, exp: dict) -> list[dict]:
    out = []
    note = {"DIP-TO-BLACK": "经过黑场，须改为叠化", "HARD-CUT": "单帧突变，疑似漏做叠化（看导出确认）",
            "UNSURE": "前后画面太像，无法自动判定，请人工看", "NO-DATA": "取帧失败"}
    for t in exp["transitions"]:
        verdict, stats = judge_cut(frame_stats(ff, video, t - 0.4, 0.8), min(t, 0.4))
        level = {"OK": "OK", "UNSURE": "WARN"}.get(verdict, "FAIL")
        out.append({"item": f"cut@{t:.2f}s", "verdict": level,
                    "detail": f"{verdict} {note.get(verdict, '')} {stats}".strip()})
    return out


def check_tail(ff: str, video: Path, exp: dict, duration: float) -> list[dict]:
    tail = exp.get("tail")
    if not tail:
        return []
    start = tail["start"] + 0.4  # 跳过入场叠化
    end = min(tail["end"], duration) - 0.04
    verdict, stats = judge_tail(frame_stats(ff, video, start, max(end - start, 0.2)))
    level = {"OK": "OK", "NO-DATA": "WARN"}.get(verdict, "FAIL")
    return [{"item": "tail", "verdict": level,
             "detail": f"{verdict}{'（尾卡出现淡出/闪黑/回亮）' if verdict == 'UNSTABLE' else ''} {stats}"}]


def source_text_band(rgb: bytes, w: int, h: int):
    """Flag clusters of small, light strokes against dark edges on the clean plate.

    This is only a review hint. Never erase an image region based on this heuristic.
    """
    step = max(2, round(w / 120))
    hits = []
    for y in range(round(h * 0.66), round(h * 0.88)):
        row = rgb[(y * w) * 3 + 1:((y + 1) * w) * 3:3]
        edges = sum(
            row[x] > 190 and row[x-1] <= 190 and min(row[x-step:x]) < 85
            for x in range(max(step, w // 8), w * 7 // 8)
        )
        if edges >= 7:
            hits.append(y)
    if any(b - a <= h * 0.045 for a, b in zip(hits, hits[7:])):
        return hits[0], hits[-1]
    return None


def check_subtitles(ff: str, video: Path, base: Path | None, exp: dict, info: dict, strip_dir: Path) -> list[dict]:
    items = list(exp.get("subtitles") or [])
    if exp.get("tail_subtitle"):
        items.append(dict(exp["tail_subtitle"], tail=True))
    w, h = info.get("width", 720), info.get("height", 1280)
    out = []
    for i, s in enumerate(items, 1):
        t = (s["start"] + s["end"]) / 2
        frame = grab_rgb(ff, video, t, w, h)
        base_frame = grab_rgb(ff, base, t, w, h) if base else None
        if frame is None:
            out.append({"item": f"sub{i:02d}@{t:.2f}s", "verdict": "FAIL", "detail": "取帧失败"})
            continue
        n, bands = subtitle_pixels(frame, base_frame, w, h)
        max_h = max((b[2] for b in bands), default=0)
        if n >= SUB_MIN_PX and max_h >= SUB_MIN_LINE_H:
            verdict, level = "OK", "OK"
        elif n >= SUB_MIN_PX:
            verdict, level = "TOO-SMALL（在位但字号过小，需放大到 20）", "FAIL"
        else:
            verdict, level = "MISSING（未渲染或位置不在下方字幕带）", "FAIL"
        center = exp.get("tail_center" if s.get("tail") else "subtitle_center")
        if center is not None and level == "OK":
            measured = (bands[0][0] + bands[-1][1]) / (2*h)
            if abs(measured - center) > 0.055:
                level, verdict = "WARN", f"字幕中心 {measured:.1%} 偏离预设 {center:.1%}，请检查平台遮挡"
        strip = strip_dir / f"strip_{i:02d}_t{t:06.2f}.jpg"
        save_strip(ff, video, t, w, h, strip)
        if base and base_frame is None:
            out.append({"item": f"baseline{i:02d}@{t:.2f}s", "verdict": "FAIL",
                        "detail": "验收基线取帧失败，无法判断新增字幕"})
        elif base_frame and not s.get("tail"):
            region = source_text_band(base_frame, w, h)
            if region:
                out.append({"item": f"source_text{i:02d}@{t:.2f}s", "verdict": "WARN",
                            "detail": f"基线在高度 {region[0]/h:.1%}–{region[1]/h:.1%} 疑似已有文字，"
                                      f"复核 {strip.name} 与原片是否重影，按需分时修补 subtitle_mask"})
        out.append({"item": f"{'tail_sub' if s.get('tail') else 'sub'}{i:02d}@{t:.2f}s", "verdict": level,
                    "detail": f"{verdict} 字色像素={n} 行结构={bands} 期望「{s['text']}」 条带图 {strip.name}"})
    return out


def music_window(tail: dict | None) -> tuple[float, float] | None:
    """尾卡里既无对白、又避开入场叠化的一段，返回起点和时长。太短时音量多半落在淡出里，量不准，返回 None。"""
    seconds = round(tail["end"] - tail["start"] - 0.6, 3) if tail else 0
    return (tail["start"] + 0.4, seconds) if seconds >= MUSIC_MIN_S else None


def check_audio(ff: str, video: Path, exp: dict) -> list[dict]:
    out = []
    _, peak = volume(ff, video)
    if peak is None:
        return [{"item": "peak", "verdict": "FAIL", "detail": "没有音轨（原声丢失）"}]
    over = peak > PEAK_MAX
    final = exp["bgm"] or exp.get("final")
    out.append({"item": "peak", "verdict": ("FAIL" if final else "WARN") if over else "OK",
                "detail": f"峰值 {peak}dB（上限 {PEAK_MAX}dB）" + (
                    "；可本地校准：ffmpeg -i 成片 -c:v copy -af volume=-2dB 新文件（画面不重编码）" if over else "")})
    tail = exp.get("tail")
    if exp.get("final") and not exp["bgm"]:
        out.append({"item": "bgm", "verdict": "WARN",
                    "detail": "未配背景音乐。需要时把 BGM_*.mp3 放入门店 shared_assets 后重新渲染"})
    if exp["bgm"]:
        window = music_window(tail)
        if not window:
            out.append({"item": "bgm", "verdict": "WARN", "detail": "无尾卡或尾卡太短，没有可测的无对白区间，BGM 是否在位需人工听"})
        else:
            mean, _ = volume(ff, video, *window)
            target = exp.get("bgm_target_mean_db")
            if target is None:
                ok = mean is not None and mean > BGM_MIN_DB
                detail = f"尾卡区间平均音量 {mean}dB（> {BGM_MIN_DB}dB 视为 BGM 在位）；是否好听需人工听"
            else:
                tolerance = exp.get("bgm_tolerance_db", 2.0)
                ok = mean is not None and abs(mean - target) <= tolerance
                detail = f"尾卡区间平均音量 {mean}dB，源音乐目标 {target}±{tolerance}dB；是否好听需人工听"
            faint = ok and target is not None and mean <= BGM_MIN_DB
            if exp.get("mix") == "speech" and mean is not None and -85 < mean <= BGM_MIN_DB:
                faint = True
                detail += "。动态混音偏弱，请复听"
            if faint:
                detail += "。配乐在位但偏轻，手机外放可能听不见"
            out.append({"item": "bgm", "verdict": "WARN" if faint else "OK" if ok else "FAIL", "detail": detail})
    return out


# ---------- 汇总 ----------

def pick_video(req_path: Path, round_id: str, explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    session = json.loads((req_path.parent / "session.json").read_text(encoding="utf-8-sig"))
    exports = [e for e in session.get("exports") or [] if e.get("round") == round_id]
    if not exports:
        raise SystemExit(f"[verify] session.json 里没有 {round_id} 的导出记录；先 jy_flow.py export 或用 --video 指定")
    root = req_path.resolve().parents[2]
    latest = exports[-1]
    return asset_paths.checked(root, latest) if "sha256" in latest else asset_paths.resolve(root, latest)


def pick_baseline(req_path: Path, round_id: str, exp: dict, explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit)
    if round_id == "r01" or not (exp.get("subtitles") or exp.get("tail_subtitle")):
        return None
    session_file = req_path.parent / "session.json"
    if not session_file.is_file():
        return None
    session = json.loads(session_file.read_text(encoding="utf-8-sig"))
    root = req_path.resolve().parents[2]
    for entry in reversed(session.get("exports") or []):
        if entry.get("round") == "r01":
            if "sha256" in entry:
                return asset_paths.checked(root, entry)
            path = asset_paths.resolve(root, entry)
            if path.is_file():
                return path
    return None


def render_md(round_id: str, video: str | Path, base: str | Path | None, results: list[dict]) -> str:
    fails = [r for r in results if r["verdict"] == "FAIL"]
    lines = [f"# {round_id} 导出验收：{'FAIL' if fails else 'PASS'}", "",
             f"- 成片：`{video}`", f"- 字幕基线：`{base}`" if base else "- 字幕基线：无（只按字色判，白墙/灯光可能误判）", "",
             "| 检查项 | 结论 | 说明 |", "|---|---|---|"]
    lines += [f"| {r['item']} | {r['verdict']} | {r['detail']} |" for r in results]
    lines += ["", "FAIL 项须针对性补一轮再导出验收，不进下一轮；音乐是否好听无法自动判断，交付时如实说明。"]
    return "\n".join(lines) + "\n"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="成片验收，ffmpeg 渲染与剪映导出共用")
    ap.add_argument("request", help="rounds/rNN_request.json")
    ap.add_argument("--video", default=None, help="导出成片；默认取 session.json 中该轮最新导出")
    ap.add_argument("--against", default=None, help="字幕基线视频；默认取 r01 最新导出")
    a = ap.parse_args()
    req_path = Path(a.request).resolve()
    req = json.loads(req_path.read_text(encoding="utf-8-sig"))
    rid, exp = req["round"], req["expect"]
    video = pick_video(req_path, rid, a.video)
    if not video.is_file():
        raise SystemExit(f"[verify] 成片不存在: {video}")
    base = pick_baseline(req_path, rid, exp, a.against)
    ff = require_ffmpeg()
    strip_dir = req_path.parent / f"{rid}_verify"
    strip_dir.mkdir(exist_ok=True)

    info = probe(ff, video)
    results = check_spec(info, exp) + check_cuts(ff, video, exp) + check_tail(ff, video, exp, info["duration"])
    if (rid, req_path.parent.name) in (("r04", "rounds"), ("r04", "manual"), ("final", "render")) and info["duration"] > 0:
        import duration

        assessment = duration.assess(req_path.parents[2], info["duration"], "导出")
        if assessment:
            level = {"blocked": "FAIL", "warning": "WARN", "ok": "OK"}[assessment["status"]]
            results.append({"item": "企划时长", "verdict": level, "detail": assessment["message"]})
    results += check_subtitles(ff, video, base, exp, info, strip_dir) + check_audio(ff, video, exp)
    if rid == "final":
        import quality
        dynamic = exp.get("mix") == "speech"
        try:
            info["audio"] = m = quality.analyze(ff, video, True)
            over = m["dbtp"] > PEAK_MAX
            off = dynamic and abs(m["lufs"] - exp.get("target_lufs", -16)) > 2
            results.append({"item": "loudness",
                            "verdict": "FAIL" if over and dynamic else "WARN" if over or off else "OK",
                            "detail": f"{m['lufs']} LUFS，LRA {m['lra']} LU，真峰值 {m['dbtp']} dBTP，"
                                      f"低于 -40 dB 且持续至少 0.35 秒的部分共 {m['quiet_sec']} 秒"})
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            results.append({"item": "loudness", "verdict": "FAIL" if dynamic else "WARN",
                            "detail": f"无法复测响度和真峰值 {exc}"})
    for r in results:
        print(f"[verify] {r['verdict']:<4} {r['item']:<16} {r['detail']}")
    verdict = "FAIL" if any(r["verdict"] == "FAIL" for r in results) else "PASS"
    root = req_path.resolve().parents[2]
    report = {"round": rid, **asset_paths.report_fields(root, "video", video),
              **asset_paths.report_fields(root, "baseline", base),
              "verdict": verdict, "info": info, "results": results}
    session_path = req_path.parent / "session.json"
    if session_path.is_file():
        session = json.loads(session_path.read_text(encoding="utf-8-sig"))
        export = next((e for e in reversed(session.get("exports", [])) if e.get("round") == rid), None)
        if export and export.get("requestId") and asset_paths.resolve(root, export).resolve() == video.resolve():
            report["export_request_id"] = export["requestId"]
    (req_path.parent / f"{rid}_verify.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (req_path.parent / f"{rid}_verify.md").write_text(render_md(rid, report["video"], report["baseline"], results), encoding="utf-8")
    print(f"[verify] {rid} 结论 {verdict} -> {req_path.parent / (rid + '_verify.md')}")
    sys.exit(0 if verdict == "PASS" else 1)


if __name__ == "__main__":
    main()
