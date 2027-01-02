"""Local interprocess lock and cumulative generation budgets."""

import hashlib
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

from campaign_common import _load_json
from state import load

GPU_LOCK = Path(tempfile.gettempdir()) / "ai-video-comfy.lock"


_owner = threading.local()


@contextmanager
def gpu():
    with _exclusive(GPU_LOCK, "本机 GPU 已由另一批次占用"):
        _owner.active = True
        try:
            yield
        finally:
            _owner.active = False


@contextmanager
def gpu_stage():
    """Only a stage in the same thread may share the enclosing batch lock."""
    if getattr(_owner, "active", False):
        yield
    else:
        with gpu():
            yield


def episode(root):
    # 同机另一个终端也可能同时 resume 这一集。锁文件留在本机临时目录。
    key = hashlib.sha256(os.fsencode(os.path.normcase(root.resolve()))).hexdigest()
    return _exclusive(GPU_LOCK.with_name(f"ai-video-{key}.lock"), "本机已有任务在写入该集")


@contextmanager
def _exclusive(path, message):
    with path.open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt

                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError(message) from exc
        yield


def count(book):
    return sum(
        len(row.get("h3", {}).get("attempts", [])) for row in book["shots"].values()
    )


def check(root, book, sid, key):
    folder = root.parent.parent
    config = folder / "brief.json"
    if not config.exists():
        return
    cfg = _load_json(config)
    attempts = book["shots"].get(sid, {}).get("h3", {}).get("attempts", [])
    if sum(a.get("generation_key") == key for a in attempts) >= cfg["attempt_limit"]:
        return "本镜当前输入重试用尽，请检查台词、首帧或 overrides"
    if count(book) >= cfg["episode_budget"]:
        return "单集生成预算已用尽"
    other = sum(
        count(load(p, "")) for p in root.parent.glob("*/state.json") if p.parent != root
    )
    if other + count(book) >= cfg["campaign_budget"]:
        return "批次生成预算已用尽"


def guidance(message):
    for issue, action in (
        ("h3_action", "检查实际听写，调整 episode.json 中 h3_action 的台词前后动作，重编译后仅重跑该镜"),
        ("单句后静默", "调整 episode.json 中的台词锚点或补自然短句，重编译并仅重跑该镜"),
        ("多出人声", "检查重复台词和静默"),
        ("缺句", "缩短对白并调整时间"),
        ("首帧", "复核首帧和人物"),
        ("超时", "按已提交 ID 查队列，避免重复提交"),
        ("变速", "重做变速和听写"),
        ("libass", "用 FFMPEG 指向带 libass 的完整版后重跑 edit"),
        ("成片验收", "看 06_剪映工程/render/final_verify.md，修正对应项后重跑 edit"),
        ("预算", "检查失败原因和已用成本"),
    ):
        if issue in message:
            return action
    return "查阅该集 state.json、production.json 与 runs"
