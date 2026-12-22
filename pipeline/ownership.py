"""One persistent claim per episode on a shared or local filesystem."""

import json
import os
import re
from pathlib import Path

from campaign_common import _load_json, _locate_store_dir, _now
from runlog import machine_id
from state import text_sha


def mount():
    raw = os.environ.get("AIVIDEO_MEDIA", "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("AIVIDEO_MEDIA 须指向已挂载的绝对目录")
    return path.resolve()


def location(root):
    folder = root.parent.parent
    base = mount() or folder
    store = (
        _locate_store_dir(root)
        if (folder / "brief.json").is_file() or (root.parent.name == "episodes")
        else root.parent
    )
    episode = root.name
    match = re.match(r"ep_\d+", episode)
    key = text_sha(store.name, folder.name, match[0] if match else episode)
    return base / ".aiv-claims" / (key + ".json")


def check(root, required=False):
    path = location(root)
    if path.exists():
        record = _load_json(path)
        if record["machine"] != machine_id():
            raise ValueError(f"该集已由 {record['machine']} 认领")
        return record
    if required:
        raise ValueError("该集尚未认领，先执行 claim")


def claim(root):
    if not (root / "episode.json").is_file():
        raise ValueError("请指定已建项目的单集目录")
    path = location(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"machine": machine_id(), "episode": root.name, "at": _now()}
    try:
        with path.open("x", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False)
    except FileExistsError:
        return check(root, True)
    return record


def release(root):
    record = check(root, True)
    location(root).unlink()
    return {"released": record}
