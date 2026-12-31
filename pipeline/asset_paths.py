"""Portable, hash-bound media paths. Legacy files are resolved in memory only."""

from pathlib import Path, PureWindowsPath

import media
from state import file_sha256
from store_locator import find_store_dir


def bases(root):
    root = root.resolve()
    yield "episode", root
    store = find_store_dir(root)
    if store:
        yield "shared", store / "shared_assets"
    yield "series", root.parent / "_系列共享"


def reference(root, path):
    path = Path(path).absolute()
    if path.is_relative_to(root.absolute()):
        path = root.resolve() / path.relative_to(root.absolute())
    for scope, base in bases(root):
        if path.is_relative_to(base):
            key = path.relative_to(base).as_posix()
            target = media.safe(base, key)
            return {"scope": scope, "path": key, "sha256": file_sha256(target)}
    raise ValueError(f"{path.name} 请先放入本集素材目录或门店 shared_assets")


def legacy(root, value):
    """Never fall back to the old machine's copy of a known project file."""
    parts = PureWindowsPath(value).parts
    for scope, base in bases(root):
        keys = {"episode": ("02_素材", "04_切片视频", "06_剪映工程", "07_交付"),
                "shared": ("shared_assets",), "series": ("_系列共享",)}[scope]
        for key in keys:
            if key in parts:
                start = parts.index(key) + int(scope != "episode")
                return media.safe(base, "/".join(parts[start:]))
    return Path(value)


def resolve(root, ref):
    if "scope" in ref:
        base = dict(bases(root)).get(ref["scope"])
        if base is None:
            raise ValueError(f"找不到媒体作用域 {ref['scope']}")
        return media.safe(base, ref["path"])
    return legacy(root, ref["path"])


def checked(root, ref):
    path = resolve(root, ref)
    if not path.is_file() or file_sha256(path) != ref["sha256"]:
        raise ValueError(f"{path.name} 已变更或缺失，请核对媒体")
    return path


def report_path(root, report, key="video"):
    value = report.get(key) or ""
    if report.get(key + "_scope"):
        return resolve(root, {"scope": report[key + "_scope"], "path": value})
    return legacy(root, value)


def baseline_matches(root, report):
    """Reports predating the baseline hash rely on the original render receipt."""
    if not report.get("baseline_sha"):
        return True
    path = report_path(root, report, "baseline")
    return path.is_file() and file_sha256(path) == report["baseline_sha"]


def report_fields(root, key, path):
    if not path:
        return {key: None}
    path = path.resolve()
    if path.is_relative_to(root.resolve()):
        ref = reference(root, path)
        return {key: ref["path"], key + "_scope": ref["scope"], key + "_sha": ref["sha256"]}
    # Explicit external Jianying exports still require their original location.
    return {key: str(path), key + "_sha": file_sha256(path)}
