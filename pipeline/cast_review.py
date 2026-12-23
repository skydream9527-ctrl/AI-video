"""Build side-by-side review material. Speaker labels come from the script, not ASR."""

import subprocess
import tempfile
import wave
from pathlib import Path

import editing
import script_v2
from campaign_common import _locate_store_dir
from ffmpeg_path import probe_duration, require_ffmpeg
from orchestrator import SHOTS, read, save
from state import file_sha256


def collect(roots):
    store = _locate_store_dir(roots[0])
    cast = read(store / "cast_bible.json")["characters"]
    roles = {}
    for root in roots:
        if _locate_store_dir(root) != store:
            raise ValueError("只能对照同一门店角色库下的单集")
        editing.sources(root)
        ep = script_v2.expand(
            read(root / "episode.json"), read(store / "store_profile.json")
        )
        compiled = read(root / SHOTS)["shots"]
        for row, shot in zip(ep["shots"], compiled, strict=True):
            sid = shot["id"]
            actors = shot.get("cast_ids", ep.get("cast_ids", []))
            if not actors:
                continue
            clip = root / editing.CLIPS / (sid + ".mp4")
            qa = read(root / editing.QA / (sid + ".asr.json"))
            matches = qa.get("matches", [])
            for cid in actors:
                role = roles.setdefault(cid, {"shots": [], "lines": [], "warnings": []})
                role["shots"].append(
                    {
                        "project": str(root),
                        "shot": sid,
                        "scene": shot["scene"],
                        "cast": actors,
                        "cast_reference": shot.get("cast_reference"),
                        "position": shot.get("cast_positions", {}).get(cid),
                        "clip": str(clip),
                        "sha256": qa["clip_sha"],
                    }
                )
            lines = [d for d in row.get("dialogues", []) if d.get("text", "").strip()]
            for i, line in enumerate(lines):
                role = roles[line["speaker_id"]]
                match = matches[i] if i < len(matches) else {}
                start, end = match.get("start", 0), match.get("end", 0)
                if (
                    not match.get("matched")
                    or match.get("line") != line["text"].strip()
                    or not 0 <= start < end
                ):
                    role["warnings"].append(
                        f"{root.name}/{sid} 台词缺少可靠时间，需回听原片"
                    )
                    continue
                role["lines"].append(
                    {
                        "clip": str(clip),
                        "shot": sid,
                        "line": match["line"],
                        "start": start,
                        "end": end,
                    }
                )
    for actor in script_v2.cast_references(store, cast, list(roles)):
        role = roles[actor["id"]]
        role["actor"] = actor
        if len(role["shots"]) < 2:
            role["warnings"].append("仅一镜，无法判断跨镜外观")
        if len({line["clip"] for line in role["lines"]}) < 2:
            role["warnings"].append("不足两镜有效对白，无法判断跨镜音色")
        if not actor.get("voice_en") and role["lines"]:
            role["warnings"].append("角色缺少 voice_en 描述")
    return store, roles


def render_frames(ff, store, role, dest):
    # Same-sized thumbnails, without cropping off hair, antennae or wardrobe.
    images = [
        (store / ref["file"], 0, "参考图 " + view)
        for view, ref in role["actor"]["references"].items()
    ]
    for shot in role["shots"]:
        clip = Path(shot["clip"])
        length = probe_duration(ff, str(clip))
        label = Path(shot["project"]).name + "/" + shot["shot"]
        # A marker can migrate between actors well after the opening frame.
        times = {0}
        if length >= 2:
            times.update(range(1, int(length)))
            times.add(length - 0.25)
        else:
            times.add(length / 2)
        shot["samples_sec"] = sorted({round(t, 3) for t in times})
        images.extend((clip, t, f"{label} {t:g}s") for t in shot["samples_sec"])
    role["images"] = [label for _, _, label in images]
    role["sheets"] = []
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        for i, (path, at, _) in enumerate(images):
            seek = ["-ss", str(at)] if at else []
            subprocess.run(
                [
                    ff,
                    "-nostdin",
                    "-loglevel",
                    "error",
                    *seek,
                    "-i",
                    str(path),
                    "-vf",
                    "scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2,setsar=1",
                    "-frames:v",
                    "1",
                    "-q:v",
                    "2",
                    str(Path(tmp) / f"{i:04}.jpg"),
                ],
                check=True,
            )
            if not (Path(tmp) / f"{i:04}.jpg").is_file():
                raise ValueError(f"未取到角色对照帧 {path} @ {at}")
        for start in range(0, len(images), 8):
            n = min(len(images) - start, 8)
            name = f"sheet_{start // 8 + 1:02}.jpg"
            subprocess.run(
                [
                    ff,
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-start_number",
                    str(start),
                    "-i",
                    str(Path(tmp) / "%04d.jpg"),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"tile={min(4, n)}x{(n + 3) // 4}:padding=4",
                    "-q:v",
                    "2",
                    str(dest / name),
                ],
                check=True,
            )
            role["sheets"].append(name)


def render_voices(ff, role, dest):
    if not role["lines"]:
        return
    role["audio"] = "voice.wav"
    with wave.open(str(dest / role["audio"]), "wb") as audio:
        audio.setparams((1, 2, 24000, 0, "NONE", ""))
        for line in role["lines"]:
            line["offset"] = round(audio.tell() / 24000, 3)
            raw = subprocess.check_output(
                [
                    ff,
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-ss",
                    str(line["start"]),
                    "-i",
                    line["clip"],
                    "-t",
                    str(line["end"] - line["start"]),
                    "-map",
                    "0:a:0",
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    "-f",
                    "s16le",
                    "pipe:1",
                ]
            )
            if not raw:
                raise ValueError(f"角色对白片段为空 {line['clip']}")
            audio.writeframes(raw + bytes(24000))  # half a second of silence


def build(roots, output=None):
    roots = list(dict.fromkeys(p.resolve() for p in roots))
    store, roles = collect(roots)
    if not roles:
        raise ValueError("本组镜头未声明出镜角色")
    ff = require_ffmpeg()
    parent = output or Path(__file__).resolve().parent / "_work/cast_reviews"
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=parent, prefix="review_"))
    text = [
        "# 角色一致性复核",
        "",
        "声道按剧本角色和原速听写时间截取，需听辨实际说话人、口型和音色。",
        "",
    ]
    for n, (cid, role) in enumerate(roles.items(), 1):
        dest = folder / f"role_{n:02}"
        dest.mkdir()
        role["folder"] = dest.name
        actor = role["actor"]
        render_frames(ff, store, role, dest)
        render_voices(ff, role, dest)
        text += [f"## {actor.get('name', cid)}（{cid}）", ""]
        text += [
            str(actor[k])
            for k in ("lock", "identity_en", "wardrobe", "voice_en")
            if actor.get(k)
        ]
        text += ["", *[f"- 需复核　{w}" for w in role["warnings"]], ""]
        text += [
            "| 单集 / 镜号 | 站位 | 脸、服装与标志物归属 | 画内字幕及时间段 | 说话人与口型 |",
            "|---|---|---|---|---|",
        ]
        for shot in role["shots"]:
            text.append(
                f"| {Path(shot['project']).name} / {shot['shot']} | {shot['position'] or '未指定'} | 待核对 | 待核对 | 待核对 |"
            )
        text.append("")
        for i, name in enumerate(role["sheets"]):
            text += [
                f"![原片分时对照]({dest.name}/{name})",
                "",
                " · ".join(role["images"][i * 8 : i * 8 + 8]),
                "",
            ]
        if role["lines"]:
            text += [f"[原速对白对照]({dest.name}/voice.wav)", ""]
            text += [
                f"- {line['offset']:.2f}s　{Path(line['clip']).parents[1].name}/{line['shot']}　{line['line']}"
                for line in role["lines"]
            ]
        text += ["", "画面复核　待填写", "", "声音复核　待填写", ""]
        role["files"] = {p.name: file_sha256(p) for p in dest.iterdir()}
    save(folder / "review.json", {"roles": roles})
    report = folder / "角色复核.md"
    report.write_text("\n".join(text), encoding="utf-8")
    return {
        "report": str(report),
        "manifest": str(folder / "review.json"),
        "roles": list(roles),
        "waiting": "review_cast",
    }
