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
        if b.get("visual_check"):
            # 隔离老目录中直接拷入的候选，沿用相同生成参数时只需重新审片。
            key = text_sha(key, "native-candidate-v1")
        folder = root / "02_剧情卡" / "候选" / sid / key
        yield sid, b, raw, dirs, wf, folder


def frame_path(root, sid):
    return root / "02_素材/first_frames" / f"{sid}_firstframe.jpg"


def native_candidate(folder, number, digest):
    source = folder / f"{number:02d}.source.json"
    try:
        return json.loads(source.read_text(encoding="utf-8-sig")) == {"input": folder.name, "sha256": digest}
    except (OSError, ValueError):
        return False


def ready(root, sid, folder, *, native=False):
    choice = folder / "pick.json"
    frame = frame_path(root, sid)
    if not choice.is_file() or not frame.is_file():
        return False
    receipt = read(choice)
    digest = file_sha256(frame)
    if receipt.get("sha256") != digest:
        return False
    if native or receipt.get("native"):
        number = receipt.get("candidate")
        return type(number) is int and native_candidate(folder, number, digest)
    return True


def require_native(root, shot):
    sid = shot["id"]
    _, beat, _, _, _, folder = next(jobs(root, [sid]))
    if (shot["visual_check"] != beat.get("visual_check")
            or shot["first_frame_mode"] != beat.get("first_frame_mode")
            or shot["first_frame"] != frame_path(root, sid).name
            or not ready(root, sid, folder, native=True)):
        raise ValueError(f"{sid} 首帧与原始候选不符，请核对剧情卡并重新选帧")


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
        native = bool(b.get("visual_check"))
        if ready(root, sid, folder, native=native) and (
            total == 1 or all((folder / f"{i:02d}.jpg").is_file() for i in range(1, total + 1))
        ):
            continue
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(1, total + 1):
            dest = folder / f"{i:02d}.jpg"
            if dest.exists():
                if native and not native_candidate(folder, i, file_sha256(dest)):
                    raise ValueError(f"{sid} 候选 {i} 来源缺失或已改动，请隔离该图后重出候选")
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
                if native:
                    save(folder / f"{i:02d}.source.json",
                         {"input": folder.name, "sha256": file_sha256(work / "crop.jpg")})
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


def pick(root, sid, number, *, reviewer=None):
    _, beat, _, _, _, folder = next(jobs(root, [sid]))
    path = folder / f"{number:02d}.jpg"
    if not path.is_file():
        raise ValueError("没有当前版本的候选图")
    native = bool(beat.get("visual_check"))
    if native and not native_candidate(folder, number, file_sha256(path)):
        raise ValueError(f"{sid} 未通过原始候选校验，不能覆盖候选图后选帧")
    dest = frame_path(root, sid)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(path.read_bytes())
    receipt = {"candidate": number, "sha256": file_sha256(dest)}
    if native:
        receipt["native"] = True
    if reviewer is not None:
        receipt["reviewer"] = reviewer
    save(folder / "pick.json", receipt)
    return receipt
