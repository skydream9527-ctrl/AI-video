"""Content-addressed frame candidates and explicit visual selection."""

import json
import subprocess
import tempfile
from pathlib import Path

import bridge
from shot_spec import slot
import storyboard as sb
from build_workflows import set_first_frame
from ffmpeg_path import require_ffmpeg
from orchestrator import CARDS, read, save
from safe_crop import crop_vf
from state import file_sha256, text_sha


def jobs(root, only=None):
    cards = sb.load_cards(root / CARDS)
    dirs = sb.ref_search_dirs(root / CARDS, root)
    beats = {b["shot"]: b for b in cards["beats"]}
    if only and set(only) - beats.keys():
        raise ValueError("镜头编号不存在")
    for sid, b in beats.items():
        if only and sid not in only:
            continue
        mode = b["first_frame_mode"]
        raw = None
        seed = cards["seed_base"] + slot(sid, b["cell"])
        if mode != "comfy_t2i":
            raw = sb.reference_path(b, dirs)
            if raw is None:
                raise ValueError(f"{sid} 实拍图缺失")
        wf = (
            None
            if mode == "photo_crop"
            else sb.build_comfy_image_workflow(cards, {**b, "cell": slot(sid, b["cell"])}, seed)[0]
        )
        key = text_sha(
            json.dumps([wf, b.get("ref_crop"), mode], sort_keys=True),
            file_sha256(raw) if raw else "",
        )
        folder = root / "02_剧情卡" / "候选" / sid / key
        yield sid, b, raw, dirs, wf, folder


def frame_path(root, sid):
    return root / "02_素材/first_frames" / f"{sid}_firstframe.jpg"


def ready(root, sid, folder):
    choice = folder / "pick.json"
    frame = frame_path(root, sid)
    return (
        choice.exists()
        and frame.is_file()
        and read(choice)["sha256"] == file_sha256(frame)
    )


def render(src, dest, crop=None):
    subprocess.run(
        [
            require_ffmpeg(),
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src),
            "-vf",
            crop_vf(crop, 544, 960),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(dest),
        ],
        check=True,
    )


def candidates(root, only=None, n=1):
    if not 1 <= n <= 8:
        raise ValueError("每镜候选上限 8")
    reviews = {}
    for sid, b, raw, dirs, wf, folder in jobs(root, only):
        total = n if wf else 1
        if ready(root, sid, folder) and (
            total == 1 or all((folder / f"{i:02d}.jpg").is_file() for i in range(1, total + 1))
        ):
            continue
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(1, total + 1):
            dest = folder / f"{i:02d}.jpg"
            if dest.exists():
                continue
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                work = Path(temp)
                if not wf:
                    render(raw, work / "crop.jpg", sb.beat_crop(b))
                else:
                    stage = sb._prepare_i2i_ref(b, dirs, work, sid)
                    if stage:
                        info = bridge.stage(str(stage))
                        wf = set_first_frame(
                            wf,
                            "/".join(
                                filter(None, [info.get("subfolder"), info["name"]])
                            ),
                        )
                    sampler = next(
                        x["inputs"]
                        for x in wf.values()
                        if x["class_type"] == "KSampler"
                    )
                    sampler["seed"] = (
                        read(root / CARDS)["seed_base"] + slot(sid, b["cell"]) + 1000 * (i - 1)
                    )
                    path = folder / f"{i:02d}.json"
                    save(path, wf)
                    paths = bridge.run_workflow(
                        str(path),
                        str(work),
                        600,
                        meta={"input_sha": folder.name + str(i)},
                    )
                    images = [
                        p for p in paths if Path(p).suffix.lower() in sb.IMAGE_EXTS
                    ]
                    if len(images) != 1:
                        raise ValueError(f"{sid} 应返回一张首帧")
                    render(images[0], work / "crop.jpg")
                (work / "crop.jpg").replace(dest)
        sheet = folder / "sheet.jpg"
        subprocess.run(
            [
                require_ffmpeg(),
                "-y",
                "-loglevel",
                "error",
                "-start_number",
                "1",
                "-i",
                str(folder / "%02d.jpg"),
                "-vf",
                f"scale=270:-2,tile={min(4, total)}x{(total + 3) // 4}:padding=4",
                "-frames:v",
                "1",
                str(sheet),
            ],
            check=True,
        )
        reviews[sid] = str(sheet)
    return reviews


def pick(root, sid, number):
    _, _, _, _, _, folder = next(jobs(root, [sid]))
    path = folder / f"{number:02d}.jpg"
    if not path.is_file():
        raise ValueError("没有当前版本的候选图")
    dest = frame_path(root, sid)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(path.read_bytes())
    receipt = {"candidate": number, "sha256": file_sha256(dest)}
    save(folder / "pick.json", receipt)
    return receipt
