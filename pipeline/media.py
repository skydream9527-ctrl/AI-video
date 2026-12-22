"""Explicit hash-checked transfer. Keep manifest and small project files in Git."""

import os
import shutil
from pathlib import Path, PurePosixPath, PureWindowsPath
from uuid import uuid4

import ownership
from campaign_common import _locate_store_dir
from orchestrator import read, save
from state import file_sha256

MEDIA = {
    ".mp4",
    ".wav",
    ".mp3",
    ".mov",
    ".m4v",
    ".webm",
    ".avi",
    ".mkv",
    ".m4a",
    ".aac",
    ".flac",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".heic",
    ".avif",
    ".bmp",
    ".tif",
    ".tiff",
}
MANIFEST = "media_manifest.json"


def safe(base, key):
    path = PurePosixPath(key)
    if (
        not path.parts
        or path.is_absolute()
        or PureWindowsPath(key).drive
        or ".." in path.parts
        or "\\" in key
        or ":" in key
        or path.suffix.lower() not in MEDIA
    ):
        raise ValueError(f"不安全的媒体路径 {key}")
    target = base.joinpath(*path.parts)
    if not target.resolve().is_relative_to(base) or any(
        p.is_symlink() for p in (target, *target.parents) if p.is_relative_to(base)
    ):
        raise ValueError(f"不允许越界或链接 {key}")
    return target


def identify(path):
    return {"size": path.stat().st_size, "sha256": file_sha256(path)}


def copy(src, dst, expected):
    if not src.is_file() or identify(src) != expected:
        return "source_changed"
    if dst.exists():
        if dst.is_file() and identify(dst) == expected:
            return "same"
        dst = dst.with_name(f"{dst.name}.{expected['sha256'][:12]}.conflict")
        if dst.exists():
            return "conflict"
        result = "conflict"
    else:
        result = "copied"
    dst.parent.mkdir(parents=True, exist_ok=True)
    temp = dst.with_name(f".{uuid4().hex}.part")
    try:
        shutil.copyfile(src, temp)
        if identify(temp) != expected:
            raise ValueError(f"{src.name} 传输校验失败")
        try:
            os.link(temp, dst)
        except FileExistsError:
            return "conflict"
        except OSError:
            # Some SMB shares have no hardlinks. Exclusive create still protects existing files.
            with dst.open("xb") as stream:
                try:
                    with temp.open("rb") as source:
                        shutil.copyfileobj(source, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                except BaseException:
                    stream.close()
                    dst.unlink(missing_ok=True)
                    raise
        if identify(dst) != expected:
            raise ValueError(f"{dst.name} 目标校验失败")
        return result
    finally:
        temp.unlink(missing_ok=True)


def sync(root, action, candidates=False):
    root = root.resolve()
    nas = ownership.mount()
    if nas is None:
        raise ValueError("请配置 AIVIDEO_MEDIA 指向共享盘")
    if action != "verify":
        ownership.check(root, required=True)
    store = _locate_store_dir(root).resolve()
    if not root.is_relative_to(store) or not (root / "episode.json").is_file():
        raise ValueError("须指定门店下的单集项目")
    if nas.is_relative_to(store) or store.is_relative_to(nas / "stores" / store.name):
        raise ValueError("本地和共享目录不能重叠")
    remote = nas / "stores" / store.name
    if remote.is_symlink() or not remote.resolve().is_relative_to(nas):
        raise ValueError("共享目录不能重定向")
    dirs = [Path("raw_photos"), Path("shared_assets"), root.relative_to(store)]
    manifest = root / MANIFEST
    files = read(manifest)["files"] if manifest.is_file() else {}
    if action == "push":
        for directory in dirs:
            for p in sorted((store / directory).rglob("*")):
                if not p.is_file() or p.suffix.lower() not in MEDIA:
                    continue
                relative = p.relative_to(store)
                if (
                    "素材包" in relative.parts
                    or "历史" in relative.parts
                    or ("候选" in relative.parts and not candidates)
                ):
                    continue
                key = relative.as_posix()
                files[key] = identify(safe(store, key))
    if not files:
        raise ValueError("没有待同步的媒体清单")
    changes = {}
    for key, info in files.items():
        if not any(
            PurePosixPath(key).is_relative_to(folder.as_posix()) for folder in dirs
        ):
            raise ValueError("文件不属于本集或门店共享素材")
        local = safe(store, key)
        shared = safe(remote, key)
        if action == "verify":
            changes[key] = (
                "same"
                if all(p.is_file() and identify(p) == info for p in (shared, local))
                else "mismatch"
            )
        elif action == "push":
            changes[key] = copy(local, shared, info)
        elif action == "pull":
            changes[key] = copy(shared, local, info)
        else:
            raise ValueError("未知同步操作")
    issues = {k: v for k, v in changes.items() if v not in ("same", "copied")}
    if action == "push" and not issues:
        save(
            manifest,
            {"schema": "ai-video-media/v1", "store": store.name, "files": files},
        )
    return {
        "total": len(files),
        "copied": list(changes.values()).count("copied"),
        "issues": issues,
        "exit_code": 5 if issues else 0,
    }
