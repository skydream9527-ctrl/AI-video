"""Quality-check a video with ffmpeg: specs, contact sheet, cut luminance, frame grabs.

Never trust an editor's "done" reply alone — verify the exported file.

Usage:
  python video_qa.py info  <video>                         # duration, resolution, fps, audio, loudness
  python video_qa.py sheet <video> --out sheet.png [--every 1.5] [--cols 4] [--width 300]
                                                           # contact sheet, one tile every N seconds -> view with the image tool
  python video_qa.py cuts  <video> --at 3,7,11 [--window 0.8] [--tail 1.0]
                                                           # luminance around each cut: flags dip-to-black transitions
  python video_qa.py frames <video> --at 1.5,5,9,13 --out <文件夹>
                                                           # full-resolution stills (check subtitles, logos)
  python video_qa.py tail  <video> --out tail.png [--tail 1.0]
                                                           # EVERY frame of the last N seconds as a contact sheet.
                                                           # Luminance alone cannot see mosaic/shatter/flash effects:
                                                           # ALWAYS look at this sheet before passing a fade-out.
  python video_qa.py diff <video> --against <上一版导出> [--until 15.0]
                                                           # per-frame PSNR vs the previous export -> lists time ranges that changed
"""
import argparse
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import find_ffmpeg, setup_stdout  # noqa: E402

DUR = re.compile(r"Duration: (\d+):(\d+):([\d.]+)")
VIDEO = re.compile(r"Stream #\d+:\d+.*?Video: ([^,]+),.*?, (\d+)x(\d+).*?([\d.]+) fps")
AUDIO = re.compile(r"Stream #\d+:\d+.*?Audio: ([^,]+), ([^,]+), ([^,]+)")
PTS = re.compile(r"pts_time:([\d.]+)")
YAVG = re.compile(r"YAVG=([\d.]+)")


def run_ffmpeg(ff, args, timeout=300):
    r = subprocess.run([ff, "-hide_banner", "-nostdin"] + args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return r


def probe(ff, video):
    text = run_ffmpeg(ff, ["-i", video]).stderr
    m = DUR.search(text)
    duration = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None
    vm = VIDEO.search(text)
    audios = [f"{a[1].strip()} {a[2].strip()} {a[3].strip()}" for a in AUDIO.finditer(text)]
    return duration, vm, audios


def info(ff, video):
    duration, vm, audios = probe(ff, video)
    out = {"file": video, "duration_s": round(duration, 2) if duration else None}
    if vm:
        w, h = int(vm[2]), int(vm[3])
        out.update(codec=vm[1].strip(), width=w, height=h, fps=float(vm[4]),
                   aspect=round(w / h, 3))
        if h > w and abs(w / h - 9 / 16) > 0.003:
            out["aspect_warning"] = (
                f"非标准竖版 9:16（{w}x{h}）；竖版交付应为 9:16，"
                f"例如 720x1280 或 1080x1920。文件名若写 9x16 会误导。")
    out["audio_streams"] = audios
    vol = run_ffmpeg(ff, ["-i", video, "-af", "volumedetect", "-vn", "-f", "null", "-"]).stderr
    mean = re.search(r"mean_volume: ([-\d.]+) dB", vol)
    peak = re.search(r"max_volume: ([-\d.]+) dB", vol)
    out["mean_volume_db"] = float(mean[1]) if mean else None
    out["max_volume_db"] = float(peak[1]) if peak else None
    if out["max_volume_db"] is None and not audios:
        out["warning"] = "没有音轨"
    elif out["max_volume_db"] is not None and out["max_volume_db"] > -0.5:
        out["warning"] = "音频可能削波（峰值 ≥ -0.5 dB）"
    return out


def luminance(ff, video, start, dur):
    """Average luma (0-255) per frame of video[start : start+dur], as [(t_offset, y)]."""
    r = subprocess.run([ff, "-hide_banner", "-nostdin", "-loglevel", "info", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", video,
                        "-vf", "scale=64:36,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
                        "-an", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    vals, t = [], 0.0
    for line in r.stdout.splitlines():
        pm, ym = PTS.search(line), YAVG.search(line)
        if pm:
            t = float(pm[1])
        elif ym:
            vals.append((t, float(ym[1])))
    return vals


def judge(vals, cut_offset):
    """Classify one cut window. cut_offset = seconds from window start to the cut point."""
    if not vals:
        return "NO DATA", {}
    edge_n = max(2, len(vals) // 5)
    edges = sorted(v for _, v in vals[:edge_n] + vals[-edge_n:])
    baseline = edges[len(edges) // 2]
    dip_t, dip = min(vals, key=lambda x: x[1])
    near = [v for t, v in vals if abs(t - cut_offset) <= 0.25]
    near_min = min(near) if near else None
    stats = {"baseline_luma": round(baseline, 1), "min_luma": round(dip, 1), "min_at": round(dip_t, 2),
             "min_near_cut": round(near_min, 1) if near_min is not None else None}
    if near_min is not None and near_min < 45 and baseline >= 70:
        return "DIP-TO-BLACK", stats
    if dip >= 0.8 * baseline:
        return "OK", stats
    return "DIM", stats


def diff(ff, video, against, until, floor):
    """Per-frame PSNR between two exports of the same project; lists frames that differ."""
    graph = ("[0:v]trim=end_frame={n},setpts=PTS-STARTPTS[a];[1:v]trim=end_frame={n},setpts=PTS-STARTPTS[b];"
             "[a][b]psnr=stats_file=-").format(n=until)
    r = subprocess.run([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-i", video, "-i", against,
                        "-lavfi", graph, "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    rows = []
    for line in r.stdout.splitlines():
        d = dict(re.findall(r"(\w+):(\S+)", line))
        if "psnr_avg" in d:
            rows.append((int(d["n"]), float(d["psnr_avg"])))
    if not rows:
        raise SystemExit("没有拿到对比数据（两个视频分辨率/帧率是否一致？）\n" + r.stderr[-500:])
    low = [(n, v) for n, v in rows if v < floor]
    vals = [v for _, v in rows]
    print(f"对比帧数 {len(rows)}（0–{len(rows) / 24:.2f}s）  平均 PSNR {sum(vals) / len(vals):.1f} dB  最低 {min(vals):.1f} dB")
    if not low:
        print("结果：与参照版本逐帧一致（均 ≥ %.0f dB）" % floor)
        return 0
    groups, cur = [], [low[0]]
    for n, v in low[1:]:
        if n == cur[-1][0] + 1:
            cur.append((n, v))
        else:
            groups.append(cur)
            cur = [(n, v)]
    groups.append(cur)
    print("与参照版本不同的时间段（PSNR < %.0f dB，差异越大 dB 越低）：" % floor)
    for g in groups:
        print(f"  {g[0][0] / 24:.2f}–{(g[-1][0] + 1) / 24:.2f}s  {len(g)} 帧  最低 {min(v for _, v in g):.1f} dB")
    print("→ 核对这些时间段是否都是本轮要求修改的范围；范围外出现差异就是回归。")
    return 1


def main() -> None:
    setup_stdout()
    p = argparse.ArgumentParser(description="Video quality checks with ffmpeg")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("info", "sheet", "cuts", "frames", "tail", "diff"):
        s = sub.add_parser(name)
        s.add_argument("video")
        if name == "tail":
            s.add_argument("--out", default="tail_sheet.png")
            s.add_argument("--tail", type=float, default=1.0, help="取最后 N 秒逐帧")
            s.add_argument("--fps", type=float, default=24, help="源视频帧率")
            s.add_argument("--cols", type=int, default=6)
            s.add_argument("--width", type=int, default=180, help="每格宽度（像素）")
        if name == "sheet":
            s.add_argument("--out", default="contact_sheet.png")
            s.add_argument("--every", type=float, default=1.5, help="每 N 秒取一帧")
            s.add_argument("--cols", type=int, default=4)
            s.add_argument("--width", type=int, default=300, help="每格宽度（像素）")
        if name == "cuts":
            s.add_argument("--at", required=True, help="衔接点秒数，逗号分隔，如 3,7,11")
            s.add_argument("--window", type=float, default=0.8, help="每个衔接点前后总窗口秒数")
            s.add_argument("--tail", type=float, default=1.0, help="同时检查片尾淡出（0 关闭）")
        if name == "frames":
            s.add_argument("--at", required=True, help="抽帧时间点秒数，逗号分隔")
            s.add_argument("--out", default="", help="输出文件夹（默认 <video 所在目录>/_qa_frames）")
        if name == "diff":
            s.add_argument("--against", required=True, help="参照版本（上一版导出的成片）")
            s.add_argument("--until", type=float, default=0, help="只对比到这个秒数（0 = 整段）")
            s.add_argument("--floor", type=float, default=35, help="低于此 PSNR(dB) 视为有差异")
    a = p.parse_args()
    video = Path(a.video)
    if not video.is_file():
        raise SystemExit(f"文件不存在：{video}")
    ff = find_ffmpeg()

    if a.cmd == "diff":
        until = int(round(a.until * 24)) if a.until else 100000
        sys.exit(diff(ff, str(video), a.against, until, a.floor))

    if a.cmd == "info":
        out = info(ff, str(video))
        print(json_dump(out))
        return

    duration, _, _ = probe(ff, str(video))
    if not duration:
        raise SystemExit("读不到视频时长")
    if a.cmd == "sheet":
        n = max(1, int(math.ceil(duration / a.every)))
        rows = int(math.ceil(n / a.cols))
        out = Path(a.out)
        vf = f"fps=1/{a.every},scale={a.width}:-2,tile={a.cols}x{rows}"
        r = run_ffmpeg(ff, ["-loglevel", "error", "-y", "-i", str(video), "-vf", vf, "-frames:v", "1", str(out)])
        if r.returncode:
            raise SystemExit(r.stderr[-600:])
        print(f"已生成 {out}  （{n} 帧，每 {a.every}s 一帧，{a.cols} 列，按时间从左到右、从上到下）")
        return

    if a.cmd == "tail":
        # Every single frame of the tail, not a sampled subset: this is the only way to
        # catch shatter/mosaic fades and subtitles that vanish or sit on top of the black card.
        n = max(1, int(round(a.tail * a.fps)))
        rows = int(math.ceil(n / a.cols))
        start = max(0.0, duration - a.tail)
        out = Path(a.out)
        vf = f"fps={a.fps:g},scale={a.width}:-2,tile={a.cols}x{rows}:padding=2:margin=2:color=gray"
        r = run_ffmpeg(ff, ["-loglevel", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{a.tail:.3f}",
                            "-i", str(video), "-vf", vf, "-frames:v", "1", str(out)])
        if r.returncode:
            raise SystemExit(r.stderr[-600:])
        luma = luminance(ff, str(video), start, a.tail)
        seq = " ".join(f"{v:.0f}" for _, v in luma)
        print(f"已生成 {out}  （{start:.2f}s 起共 {n} 帧逐帧，{a.cols} 列，时间从左到右、从上到下）")
        print(f"逐帧亮度：{seq}")
        print("看图核对：① 是否有马赛克/碎块/黑块切割等特效（亮度查不出来）"
              " ② 字幕何时消失、是否被黑图盖住 ③ 变黑后是否再回亮 ④ 是否为线性压暗。")
        return

    if a.cmd == "cuts":
        flags = 0
        for t in [float(x) for x in a.at.split(",") if x.strip()]:
            start = max(0.0, t - a.window / 2)
            vals = luminance(ff, str(video), start, a.window)
            verdict, stats = judge(vals, t - start)
            flags += verdict != "OK"
            note = {"DIP-TO-BLACK": "经过黑场（闪黑转场），需要叠化时必须改", "DIM": "亮度明显下降但未到黑场，请看帧确认",
                    "OK": "无黑场", "NO DATA": "没有取到亮度数据"}[verdict]
            print(f"cut @{t:.2f}s  {verdict:<13} {json_dump(stats)}  {note}")
        if a.tail:
            vals = luminance(ff, str(video), max(0.0, duration - a.tail), a.tail)
            if vals:
                dark = [i for i, (_, v) in enumerate(vals) if v < 20]
                last = vals[-1][1]
                # Any bright frame AFTER the picture has first gone dark is a flash-back.
                first_dark = dark[0] if dark else None
                flashes = [t for i, (t, v) in enumerate(vals) if first_dark is not None and i > first_dark and v > 40]
                if last < 20 and not flashes:
                    state = "片尾淡出到黑 OK"
                elif flashes:
                    state = "淡出后又回亮！%.2f–%.2f 秒共 %d 帧重新出现画面——片尾淡出没有覆盖到最后一帧" % (
                        flashes[0] + max(0.0, duration - a.tail), flashes[-1] + max(0.0, duration - a.tail), len(flashes))
                    flags += 1
                else:
                    state = "片尾未淡出到黑（最后亮度 %.0f）" % last
                seq = " ".join(f"{v:.0f}" for _, v in vals[:: max(1, len(vals) // 8)])
                print(f"tail last {a.tail}s  luma {seq}  -> {state}")
            print("注意：亮度通过 ≠ 画面通过。碎块/马赛克溶解、字幕被黑图盖住等问题亮度查不出来，"
                  "必须再跑 `video_qa.py tail` 看逐帧拼图。")
        sys.exit(1 if flags else 0)

    if a.cmd == "frames":
        out_dir = Path(a.out) if a.out else video.parent / "_qa_frames"
        out_dir.mkdir(parents=True, exist_ok=True)
        for t in [float(x) for x in a.at.split(",") if x.strip()]:
            out = out_dir / f"{video.stem}_t{t:06.2f}.jpg"
            r = run_ffmpeg(ff, ["-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out)])
            if r.returncode:
                raise SystemExit(r.stderr[-600:])
            print(f"已抽出 {out}")


def json_dump(o) -> str:
    import json
    return json.dumps(o, ensure_ascii=False)


if __name__ == "__main__":
    main()
