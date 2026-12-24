"""只读已交付的两集。用分镜帧号对已去字片段重新剪辑，独立输出，保留原始版本。"""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PIPE = HERE.parents[2] / "pipeline"
sys.path.insert(0, str(PIPE))
import editing
import jy_rounds
import qa_shot
import render_ffmpeg as rf
import timeline
from ffmpeg_path import require_ffmpeg
from orchestrator import read, save
from state import file_sha256


def prepare(dest):
    ep = read(dest / "episode.json")
    cfg = ep["retime"]
    source = HERE.parent / "campaigns/v3test20/episodes" / cfg["source"]
    if file_sha256(source / "07_交付/成片.mp4") != cfg["source_sha"]:
        raise ValueError("交付片已更换，需重新标定时间")
    original = editing.current(source)
    plan = read(source / "06_剪映工程/edit_plan.json")
    if cfg["fps"] != rf.FPS or plan.get("opening_card"):
        raise ValueError("需要 24 fps 且无独立片头的原片")
    ff = require_ffmpeg()
    shots = dest / "04_切片视频"
    shots.mkdir(exist_ok=True)
    assets, subtitles, cuts, parts = [], [], [], []
    cursor = 0
    for i, (row, seg) in enumerate(zip(ep["shots"], plan["segments"], strict=True), 1):
        sid = row["id"]
        asset = original["assets"][seg["file"]]
        timing, = [o["value"] for o in row["overrides"] if o["field"] == "subtitle_timing"]
        if sid != seg["id"] or timing["fast_sha"] != asset["sha256"]:
            raise ValueError("分镜或字幕校时依据不一致")
        spec = row["retime"]
        a, b, frames = spec["in_frame"], spec["end_frame_exclusive"], spec["out_frames"]
        if not (0 <= a < b <= round(seg["duration"] * 24) and 0 < frames <= b-a <= 2 * frames):
            raise ValueError(f"{sid} 剪辑范围或倍率错误")
        factor = (b - a) / frames
        cues = [s for s in plan["subtitles"] if s["shot"] == sid]
        for sub, (lo, hi) in zip(cues, timing["spans"], strict=True):
            if lo * 24 < a or hi * 24 > b:
                raise ValueError(f"{sid} 截掉了台词区间")
            start = round((cursor + (lo*24 - a)/factor) / 24, 3)
            end = round((cursor + (hi*24 - a)/factor) / 24, 3)
            subtitles.append(dict(sub, start=start, end=end))
        path = shots / f"clip_{i:02d}.mp4"
        # 音画使用同一输入帧区间。背景音乐不进入变速滤镜。
        vf = (f"trim=start_frame={a}:end_frame={b},settb=AVTB,setpts=(PTS-STARTPTS)/{factor},"
              f"fps=24:round=near,trim=end_frame={frames}")
        af = (f"aresample=48000,atrim=start_sample={a*2000}:end_sample={b*2000},"
              f"asetpts=PTS-STARTPTS,atempo={factor},apad,atrim=end_sample={frames*2000}")
        subprocess.run([ff, "-v", "error", "-nostdin", "-y", "-i", asset["path"], "-vf", vf,
                        "-af", af, "-c:v", "libx264", "-crf", "14", "-preset", "veryfast",
                        "-c:a", "aac", "-b:a", "192k", str(path)], check=True)
        lines = ["".join(s["lines"]) for s in cues]
        qa = qa_shot.run(path, lines, dest/"qa", "small", make_sheet=False, device="cpu")
        print(dest.parent.name, dest.name, sid, round(factor, 3), qa["segments"], qa["verdict"], flush=True)
        if qa["verdict"] != "pass" or round(qa["duration"]*24) != frames:
            raise ValueError(f"{sid} 需核对时长、听写和原声")
        if i > 1:
            cuts.append(dict(plan["transitions"][i-2], time=round(cursor/24, 3)))
        parts.append(dict(seg, file=path.name, start=round(cursor/24, 3), end=round((cursor+frames)/24, 3),
                          duration=round(frames/24, 3), relative_speed=round(factor, 6)))
        assets.append(path)
        cursor += frames
    tail = plan["tail_card"]
    if "".join(cfg["tail_lines"]) != "".join(tail["subtitle"]):
        raise ValueError("尾卡只能调整断行")
    total = round((cursor + cfg["tail_frames"])/24, 3)
    tail.update(start=round(cursor/24, 3), end=total, subtitle=cfg["tail_lines"])
    music = dict(plan["bgm"], end=total)
    assets.extend(Path(original["assets"][x["file"]]["path"]) for x in (music, tail))
    edit = dest / editing.EDIT
    edit.mkdir(exist_ok=True)
    revised = dict(project=plan["project"], segments=parts, subtitles=subtitles, transitions=cuts,
                   tail_card=tail, total=total, bgm=music, style=plan["style"], opening_card=None)
    save(edit/"edit_plan.json", revised)
    timeline.write(edit, revised, assets)


def finish(dest):
    plan = read(dest / editing.EDIT / "edit_plan.json")
    expect = jy_rounds._expect(plan, plan["subtitles"], True, True)
    data, mix = rf.balance_music(timeline.load(dest), expect["tail"])
    folder = dest / rf.RENDER
    receipt = rf.render(data, folder)
    target = rf.music_target(data, expect["tail"], receipt["mix_gain_db"])
    if target is not None:
        expect["bgm_target_mean_db"] = target
    expect["final"] = True
    save(folder / rf.REQUEST, {"round": "final", "expect": expect})
    save(folder / rf.RECEIPT, dict(receipt, bgm_mix=mix, episode_sha=file_sha256(dest/"episode.json")))
    subprocess.run([sys.executable, str(PIPE/"verify_export.py"), str(folder/rf.REQUEST),
                    "--video", str(folder/rf.FINAL), "--against", str(folder/rf.CLEAN)], check=True)


if __name__ == "__main__":
    for name in sys.argv[1:] or ["紧凑版/ep_01", "紧凑版/ep_05", "25秒版/ep_01", "25秒版/ep_05"]:
        dest = HERE / name
        prepare(dest)
        finish(dest)
