"""Render the formal film from timeline.json with ffmpeg, then run the shared export check.

画面、对白、字幕都按时间线的绝对时间落位。叠化以剪辑点为中心，前后镜头各用定格帧补足，
成片不缩短，对白不移动。先出无字幕画面 clean.mp4（兼作字幕验收基线和精修素材），再烧字幕，
最后混音封装为 final.mp4，混音超标时只重做最后一步。
"""

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

import duration
import hybrid_1080
import quality
from ffmpeg_path import require_filters
from edit_plan import LINE_LIMIT
from ffmpeg_path import missing_features, require_ffmpeg
from jy_rounds import CHAR_PX, FONT_SIZE, SUB_CENTER
from orchestrator import read, save
from state import file_sha256
from subtitle_font import Font, load, locate
from verify_export import PEAK_MAX, music_window, volume

W, H, FPS = 720, 1280, 24
RATE = 48000
PER_FRAME = RATE // FPS   # 每帧整 2000 个采样，音画按帧对齐时没有累计误差
SAFE_WIDTH = 560          # 左右各留 80px
TAIL_CENTER = 0.80        # 两行字约在 72%–88%，避开中部门头和玻璃门海报
STEREO = "aformat=sample_fmts=fltp:channel_layouts=stereo"
SEAM = 0.02               # 镜头衔接处的极短淡入淡出，只消除爆音，不切尾字
LIMIT = 0.7               # 约 -3.1dB，给 AAC 编码后的峰值回弹留余量（验收上限 -1.5dB）
MIX_ATTEMPTS = 5
TIMEOUT = 1800

RENDER = Path("06_剪映工程/render")
CLEAN, FINAL, RECEIPT = "clean.mp4", "final.mp4", "render.json"
REQUEST, REPORT = "final_request.json", "final_verify.json"


class Clip(NamedTuple):
    file: str
    still: bool
    start: int     # 成片上的起始帧
    count: int
    dissolve: int  # 与上一段叠化的总帧数，0 为硬切


def frames(seconds: float) -> int:
    return round(seconds * FPS)


def _main(data: dict) -> list[dict]:
    return [v for v in data["video_tracks"] if v.get("mode") != "overlay"]


def layout(data: dict) -> list[Clip]:
    marks = {frames(t["time"]): t["duration"] for t in data["transitions"]}
    clips = []
    for v in _main(data):
        start, end = frames(v["start"]), frames(v["end"])
        seconds = v.get("dissolve") or marks.get(start, 0)
        dissolve = max(2, frames(seconds)) if clips and seconds else 0
        clips.append(Clip(v["file"], v["type"] == "still", start, end - start, dissolve))
    expected = 0
    for c in clips:
        if c.count <= 0 or c.start != expected:
            raise ValueError(f"时间线在 {c.file} 处不连续，请重新执行 edit")
        expected += c.count
    if not clips:
        raise ValueError("时间线没有画面")
    return clips


def _source(path: str, still: bool, count: int) -> list[str]:
    loop = ["-loop", "1", "-framerate", str(FPS), "-t", f"{count / FPS + 1:.3f}"] if still else []
    return [*loop, "-i", path]


def _fit(index: int) -> str:
    return (f"[{index}:v]setpts=PTS-STARTPTS,scale={W}:{H}:force_original_aspect_ratio=decrease:out_range=tv,"
            f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},format=yuv420p")


def picture_args(data: dict) -> list[str]:
    """无字幕画面的输入与滤镜。"""
    paths = {k: v["path"] for k, v in data["assets"].items()}
    clips = layout(data)
    args, chains = [], []
    for i, c in enumerate(clips):
        head = c.dissolve // 2
        after = clips[i + 1].dissolve if i + 1 < len(clips) else 0
        hold = after - after // 2
        args += _source(paths[c.file], c.still, c.count)
        # 先裁到本段长度再定格补帧，叠化期间不会露出多余画面。
        chains.append(f"{_fit(i)},trim=end_frame={c.count},tpad=start={head}:start_mode=clone:stop=-1:"
                      f"stop_mode=clone,trim=end_frame={head + c.count + hold}[v{i}]")
    last = "v0"
    for i, c in enumerate(clips[1:], 1):
        if c.dissolve:
            offset = (c.start - c.dissolve // 2) / FPS
            chains.append(f"[{last}][v{i}]xfade=transition=fade:duration={c.dissolve / FPS:.6f}:"
                          f"offset={offset:.6f}[x{i}]")
        else:
            chains.append(f"[{last}][v{i}]concat=n=2:v=1:a=0,fps={FPS}[x{i}]")
        last = f"x{i}"
    for v in data["video_tracks"]:
        if v.get("mode") == "overlay":
            index, count = len(clips), frames(v["end"])
            args += _source(paths[v["file"]], v["type"] == "still", count)
            chains.append(f"{_fit(index)}[card]")
            chains.append(f"[{last}][card]overlay=enable='lt(n,{count})':eof_action=pass:repeatlast=0[film]")
            last = "film"
    total = sum(c.count for c in clips)
    return [*args, "-filter_complex", ";".join(chains), "-map", f"[{last}]", "-an", "-frames:v", str(total)]


def renderer_profile(subtitles):
    font = locate() if subtitles else None
    return {"version": 2, "ffmpeg_sha": file_sha256(Path(require_ffmpeg())),
            "font_sha": file_sha256(font) if font else None}


def ducking(data):
    # A closed envelope per spoken line. A title card has no voice to duck for.
    ramps = [f"clip(min((t-{float(s['start']):.4f}+0.10)/0.10,"
             f"({float(s['end']):.4f}+0.25-t)/0.25),0,1)"
             for s in data["subtitles"] if not s.get("tail")]
    depth = data["style"].get("duck_db", 5)
    if not ramps or not depth:
        return ""
    return f"volume='pow(10,-{depth}/20*min(1,{'+'.join(ramps)}))':eval=frame,"


def sound_args(data: dict, gain_db: float = 0.0) -> tuple[list[str], str]:
    """对白逐段放在本段起点，静帧处为静音，再叠一条连续配乐。音频输入从序号 1 开始，0 留给画面。"""
    paths = {k: v["path"] for k, v in data["assets"].items()}
    original, music = data["audio_tracks"]
    args, chains, labels = [], [], []
    clips = layout(data)
    total = sum(c.count for c in clips) / FPS
    for i, c in enumerate(clips):
        seconds = c.count / FPS
        if c.still:
            source = f"anullsrc=r={RATE}:cl=stereo"
        else:
            source = (f"[{1 + len(args) // 2}:a]aresample={RATE}:async=1:first_pts=0,"
                      f"{STEREO},volume={original['gain_db']}dB,apad")
            args += ["-i", paths[c.file]]
        chains.append(f"{source},atrim=end_sample={c.count * PER_FRAME},afade=t=in:d={SEAM},"
                      f"afade=t=out:st={seconds - SEAM:.6f}:d={SEAM}[a{i}]")
        labels.append(f"[a{i}]")
    chains.append(f"{''.join(labels)}concat=n={len(clips)}:v=0:a=1[voice]")
    style = data.get("style", {})
    speech = style.get("mix") == "speech"
    voice = "[voice]"
    if speech:
        chains.append("[voice]highpass=f=70,acompressor=threshold=0.15:ratio=2:attack=15:release=180[dialogue]")
        voice = "[dialogue]"
    if music.get("file"):
        index = 1 + len(args) // 2
        args += ["-stream_loop", "-1", "-i", paths[music["file"]]]
        fade = music.get("fade_out", 0.4)
        chains.append(f"[{index}:a]aresample={RATE},{STEREO},asetpts=PTS-STARTPTS,"
                      f"atrim=duration={total:.6f},volume={music['volume_db']}dB,"
                      f"{ducking(data) if speech else ''}afade=t=out:st={total - fade:.6f}:d={fade}[music]")
        chains.append(f"{voice}[music]amix=inputs=2:duration=first:normalize=0[both]")
        voice = "[both]"
    if speech:
        voice += (f"loudnorm=I={style.get('target_lufs', -16)}:LRA={style.get('target_lra', 7)}:"
                  f"TP=-2.5,aresample={RATE},")
    chains.append(f"{voice}alimiter=limit={LIMIT}:level=disabled,volume={gain_db:.2f}dB[sound]")
    return args, ";".join(chains)


def _clock(seconds: float) -> str:
    total = int(seconds * 100 + 1e-6)
    return f"{total // 360000}:{total // 6000 % 60:02d}:{total // 100 % 60:02d}.{total % 100:02d}"


def ass_text(data: dict, font: Font) -> str:
    """字号按字体度量换算，换字体或换机器时单字高不变。"""
    subs = data["subtitles"]
    style = data["style"]
    char = CHAR_PX * data["style"].get("font", FONT_SIZE) / FONT_SIZE
    longest = max([LINE_LIMIT, *(len(line) for s in subs for line in s["lines"])])
    squeeze = min(100.0, SAFE_WIDTH / (longest * char) * 100)
    rows = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{font.family},{char * font.cell:.2f},&H00FAF9F8,&H00FAF9F8,&H00000000,&H00000000,"
        f"{-1 if style.get('bold') else 0},0,0,0,{int(squeeze * 100) / 100},100,0,0,1,"
        f"{style.get('outline', 2)},{style.get('shadow', 0)},5,0,0,0,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    literal = str.maketrans({"{": "｛", "}": "｝", "\\": "＼"})
    for s in subs:
        center = data["style"].get("subtitle_center", SUB_CENTER)
        y = round(H * (style.get("tail_center", TAIL_CENTER) if s.get("tail") else center))
        text = r"\N".join(line.translate(literal) for line in s["lines"])
        rows.append(f"Dialogue: 0,{_clock(s['start'])},{_clock(s['end'])},Default,,0,0,0,,"
                    rf"{{\pos({W // 2},{y})}}{text}")
    return "\n".join(rows) + "\n"


def _run(ffmpeg: str, args: list[str], cwd: Path) -> None:
    result = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args], cwd=cwd,
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
    if result.returncode:
        raise ValueError(f"ffmpeg 渲染失败：{result.stderr.strip()[-1200:]}")


def _subtitle_filter(data: dict, ffmpeg: str, work: Path) -> tuple[str | None, str | None]:
    """滤镜只引用工作目录内的相对路径，避开 Windows 盘符和中文路径的转义。"""
    if not data["subtitles"]:
        return None, None
    if "ass" in missing_features(ffmpeg):
        raise ValueError(f"{ffmpeg} 不含 libass，无法烧录字幕。请用 FFMPEG 指向完整版")
    path = locate()
    if path is None:
        raise ValueError("没有找到中文字体，请用环境变量 FONT 指定 ttf/ttc")
    font = load(path)
    (work / "fonts").mkdir()
    shutil.copyfile(path, work / "fonts" / f"subtitle{path.suffix.lower()}")
    (work / "subs.ass").write_text(ass_text(data, font), encoding="utf-8")
    return "ass=subs.ass:fontsdir=fonts", font.family


def _mix(data: dict, ffmpeg: str, picture: str, work: Path) -> float:
    """混音并封装，返回整体增益。按编码后的实测峰值校准，超标时降增益重混，不重编画面。"""
    gain = 0.0
    for _ in range(MIX_ATTEMPTS):
        inputs, graph = sound_args(data, gain)
        _run(ffmpeg, ["-i", picture, *inputs, "-filter_complex", graph, "-map", "0:v", "-c:v", "copy",
                      "-map", "[sound]", "-c:a", "aac", "-b:a", "192k", "-ar", str(RATE),
                      "-movflags", "+faststart", FINAL], work)
        _, peak = volume(ffmpeg, work / FINAL)
        if peak is None:
            raise ValueError("混音后没有可用音轨，请检查变速素材")
        if data.get("style", {}).get("mix") == "speech":
            peak = max(peak, quality.analyze(ffmpeg, work / FINAL, True)["dbtp"])
        if peak <= PEAK_MAX:
            return gain
        gain -= peak - PEAK_MAX + 0.5
    raise ValueError(f"混音峰值 {peak}dB 仍高于 {PEAK_MAX}dB，请检查素材音量")


def render(data: dict, out: Path) -> dict:
    """全部成功后才替换旧成片。返回并保存与文件哈希绑定的回执。"""
    ffmpeg = require_ffmpeg()
    if data.get("style", {}).get("mix") == "speech":
        require_filters(ffmpeg, ["highpass", "acompressor", "volume", "loudnorm", "alimiter",
                                 "ebur128", "silencedetect", "aresample"])
    out.mkdir(parents=True, exist_ok=True)
    x264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS)]
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp).resolve()
        burn, family = _subtitle_filter(data, ffmpeg, work)
        profile = renderer_profile(bool(burn))
        hybrid = data.get("hybrid_1080")
        source = "source720.mp4" if hybrid else CLEAN
        _run(ffmpeg, [*picture_args(data), *x264, "-preset", "veryfast", "-crf", "14", source], work)
        if hybrid:
            enhancement = hybrid_1080.enhance(data, layout(data), ffmpeg, work, out, _run)
        picture = CLEAN
        if burn:
            picture = "burned.mp4"
            _run(ffmpeg, ["-i", CLEAN, "-vf", burn, *x264, "-preset", "medium", "-crf", "18", picture], work)
        gain = _mix(data, ffmpeg, picture, work)
        receipt = {"renderer": "ffmpeg", "ffmpeg": ffmpeg, "font": family, "profile": profile,
                   "music": data["audio_tracks"][1].get("file"), "mix_gain_db": round(gain, 2),
                   "video_sha": file_sha256(work / FINAL), "clean_sha": file_sha256(work / CLEAN)}
        if hybrid:
            receipt["enhancement"] = enhancement
            hybrid_1080.archive_legacy(out)
        try:
            for name in (FINAL, CLEAN):  # 成片可能正被播放，先换它，换不掉时旧成片和基线都不动
                (work / name).replace(out / name)
        except PermissionError as exc:
            raise ValueError(f"{out / name} 正被其他程序占用，请关闭播放器后重新执行 render") from exc
    save(out / RECEIPT, receipt)
    return receipt


def music_target(data: dict, tail: dict | None, gain_db: float) -> float | None:
    """尾卡区间配乐应有的平均音量，取源音乐同一时段的音量加混音增益。无尾卡、尾卡太短或素材不够长时无法核对。"""
    music = data["audio_tracks"][1]
    window = music_window(tail)
    if not music.get("file") or not window:
        return None
    start, seconds = window
    # 单声道转双声道会降 3dB，须经过与混音相同的转换再量
    mean, _ = volume(require_ffmpeg(), Path(data["assets"][music["file"]]["path"]), start, seconds,
                     before=f"{STEREO},")
    return None if mean is None else round(mean + music["volume_db"] + gain_db, 1)


def balance_music(data, tail, adjustment=None):
    """Only change the music bus. Never chase a quiet tail at the expense of speech."""
    voice, music = data["audio_tracks"]
    if not music.get("file"):
        return data, {}
    gain = music["volume_db"]
    target = music_target(data, tail, 0)
    if adjustment is not None:
        if type(adjustment) not in (int, float) or not -12 <= adjustment <= 12:
            raise ValueError("bgm_adjust_db 须在 -12 到 +12 dB 之间")
        delta = adjustment
    else:
        delta = 0
        if target is not None and -85 < target < -48:
            path = Path(data["assets"][music["file"]]["path"])
            mean, peak = volume(require_ffmpeg(), path, 0, data["duration"], before=f"{STEREO},")
            if mean is not None and peak is not None:
                # Aim for -44 dB in the tail. Bound the mean and peak of the whole bed.
                delta = round(max(0, min(12, -44 - target, -36 - mean - gain, -18 - peak - gain)), 1)
    info = {"source_target_db": target, "adjust_db": delta, "volume_db": gain + delta,
            "mode": "auto" if adjustment is None else "manual"}
    return {**data, "audio_tracks": [voice, {**music, "volume_db": gain + delta}]}, info


def _waiting(root: Path, record: dict) -> dict:
    import delivery

    path = delivery.check_path(root, record)
    return {"waiting": "review_delivery", "renderer": record.get("renderer", "jianying"),
            **({"duration": record["duration"]} if record.get("duration") else {}),
            "video": delivery.report(root)["video"], "report": str(path.with_suffix(".md")), "warnings": record["warnings"]}


def produce(root: Path, reuse: bool = False) -> dict:
    """备好时间线，渲染并验收。通过后停在画面、内容、宣传三项人工审阅。"""
    import delivery
    import editing

    prepared = editing.prepare(root)
    if prepared.get("exit_code") == 6:
        return prepared
    if prepared.get("error"):
        return {**prepared, "exit_code": 5}
    if prepared.get("ready"):
        return prepared
    if reuse and delivery.verified(root) and hybrid_1080.current(root / RENDER, read(root / delivery.EVIDENCE)):
        record = read(root / delivery.EVIDENCE)
        measured = duration.assess(root, delivery.report(root)["info"]["duration"], "导出")
        duration.enforce(measured)
        return {**_waiting(root, record), **({"duration": measured} if measured else {}),
                "timeline_duration": prepared.get("duration")}
    out, edit = root / RENDER, root / editing.EDIT
    # 渲染要几分钟，先记下依据。途中时间线被重排时，验收会拒绝这条旧成片
    inputs = file_sha256(edit / "inputs.json")
    plan = read(edit / "edit_plan.json")
    expect = plan["expect"] if "expect" in plan else plan["rounds"][-1]["expect"]
    data = editing.current(root)
    episode = root / "episode.json"
    options = read(episode) if episode.is_file() else {}
    data, mix = balance_music(data, expect.get("tail"), options.get("bgm_adjust_db"))
    receipt = render({**data, "hybrid_1080": True}, out)
    expect = {**expect, **hybrid_1080.SIZE, "bgm": bool(receipt["music"]), "final": True}
    speech = data["style"].get("mix") == "speech"
    if speech:
        expect.pop("bgm_target_mean_db", None)
        expect.update(mix="speech", target_lufs=data["style"].get("target_lufs", -16))
    target = None if speech else music_target(data, expect.get("tail"), receipt["mix_gain_db"])
    if target is not None:
        expect["bgm_target_mean_db"] = target
    save(out / REQUEST, {"round": "final", "expect": expect})
    save(out / RECEIPT, {**receipt, "inputs": inputs, "bgm_mix": mix,
                         "request_sha": file_sha256(out / REQUEST)})
    try:
        record = delivery.verify(root, out / FINAL)
    except subprocess.CalledProcessError as exc:
        report = read(out / REPORT) if (out / REPORT).is_file() else {"results": []}
        failed = "；".join(f"{r['item']} {r['detail']}" for r in report["results"] if r["verdict"] == "FAIL")
        raise ValueError(f"成片验收未通过：{failed or exc}。报告见 {out / 'final_verify.md'}") from exc
    return {**_waiting(root, record), "timeline_duration": prepared.get("duration")}


