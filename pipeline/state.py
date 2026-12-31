#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""执行账本 state.json（设计稿 §4.3）：运行过程中产生的 seed、质检结论、静默加强、变速记录都记在这里。

取代过去往 shots.json 回写 seed / failed_seeds / revision / 静默约束的做法：
shots.json 只由编译产出，运行只写本文件。位置：<集或单条项目>/state.json。

约定：
  * 所有更新函数都返回新的 state，不改入参；
  * 写盘先写临时文件再 os.replace，中途被杀也不会留下半个 JSON；
  * 新 seed = 编译给的 seed，若已试过则取「已试过的最大 seed + 1」，永不重用；
  * 新旧判断用内容哈希（clip_sha / src_sha），不用 mtime。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

SCHEMA = "ai-video-state/v1"
STATE_NAME = "state.json"
_HASH_CHUNK = 1 << 20


def path_for(shots_path: Path) -> Path:
    """shots.json 在 <项目>/05_ComfyUI工作流/ 下，账本放项目根。"""
    return Path(shots_path).resolve().parent.parent / STATE_NAME


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(_HASH_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def evidence_matches(path: Path, expected: str, actual: str | None = None) -> bool:
    """Git can convert an entire text file between LF and CRLF on checkout.

    Reconstruct only that alternate byte stream. No decoding, stripping,
    whitespace normalisation or alternate hash is allowed for binary media.
    """
    if not path.is_file():
        return False
    if (actual or file_sha256(path)) == expected:
        return True
    if path.suffix.lower() not in (".json", ".md", ".srt"):
        return False
    data = path.read_bytes()
    lf = data.replace(b"\r\n", b"\n")
    if b"\r" in lf or b"\0" in data:
        return False
    crlf = lf.replace(b"\n", b"\r\n")
    if data not in (lf, crlf):
        return False
    return hashlib.sha256(crlf if data == lf else lf).hexdigest() == expected


def text_sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def empty_state(episode_id: str) -> dict:
    return {"schema": SCHEMA, "episode_id": episode_id, "shots": {}}


def load(path: Path, episode_id: str) -> dict:
    """读账本；不存在返回空账本。损坏或不是本格式时停下，不覆盖（可能是人工误改）。"""
    path = Path(path)
    if not path.is_file():
        return empty_state(episode_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"[state] {path} 无法读取（{e}）；请修复或改名备份后重跑") from e
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise SystemExit(f"[state] {path} 不是 {SCHEMA} 账本；请确认路径或改名备份后重跑")
    data.setdefault("shots", {})
    return data


def save(path: Path, state: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {**state, "updated_at": _now()}
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _section(state: dict, sid: str, key: str) -> dict:
    return copy.deepcopy(state.get("shots", {}).get(sid, {}).get(key, {}))


def _with_section(state: dict, sid: str, key: str, section: dict) -> dict:
    new_state = copy.deepcopy(state)
    shots = new_state.setdefault("shots", {})
    shots[sid] = {**shots.get(sid, {}), key: section}
    return new_state


def record_broll(book: dict, sid: str, receipt: dict) -> dict:
    """Preserve the H3 history when switching sources."""
    return _with_section(book, sid, "broll", receipt)


def h3_of(state: dict, sid: str) -> dict:
    """该镜头 H3 出片记录的副本（改它不影响账本）。"""
    return _section(state, sid, "h3")


def tried_seeds(h3: dict) -> set[int]:
    return {int(a["seed"]) for a in h3.get("attempts") or [] if a.get("seed") is not None}


def next_seed(h3: dict, base_seed: int) -> int:
    tried = tried_seeds(h3)
    if int(base_seed) not in tried:
        return int(base_seed)
    return max(tried) + 1


def record_attempt(state: dict, sid: str, *, seed: int, input_sha: str, verdict: str,
                   reasons: list[str], run: str, boost: bool) -> dict:
    h3 = h3_of(state, sid)
    attempt = {"seed": int(seed), "input_sha": input_sha, "verdict": verdict,
               "reasons": list(reasons), "run": run, "boost": bool(boost), "at": _now()}
    h3 = {**h3, "status": "running", "attempts": [*(h3.get("attempts") or []), attempt]}
    return _with_section(state, sid, "h3", h3)


def bind_generation(state: dict, sid: str, key: str | None) -> dict:
    h3 = h3_of(state, sid)
    h3["attempts"][-1]["generation_key"] = key
    return _with_section(state, sid, "h3", {**h3, "generation_key": key})


def rebind(book, sid, key):
    """Change only the current link. Keep historical attempts intact."""
    return _with_section(book, sid, "h3", {**h3_of(book, sid), "generation_key": key})


def downloaded(book, sid, key, *, clip_sha, prompt_id, generation_sec, **args):
    """Charge the attempt before ASR, including interrupted attempts."""
    book = record_attempt(book, sid, verdict="pending", reasons=[], **args)
    book = bind_generation(book, sid, key)
    h3 = h3_of(book, sid)
    h3["attempts"][-1].update(prompt_id=prompt_id, generation_sec=generation_sec)
    return _with_section(book, sid, "h3", {**h3, "status": "downloaded", "clip_sha": clip_sha})


def judged(book, sid, result):
    h3 = h3_of(book, sid)
    h3["attempts"][-1].update(verdict=result["verdict"], reasons=result.get("reasons") or [])
    return _with_section(book, sid, "h3", {**h3, "status": "running"})


def mark_passed(state: dict, sid: str, seed: int | None, clip_sha: str) -> dict:
    h3 = {k: v for k, v in h3_of(state, sid).items() if k != "error"}
    h3 = {**h3, "status": "passed", "selected_seed": int(seed) if seed is not None else None, "clip_sha": clip_sha}
    return _with_section(state, sid, "h3", h3)


def mark_failed(state: dict, sid: str, error: str) -> dict:
    h3 = {**h3_of(state, sid), "status": "failed", "error": error}
    return _with_section(state, sid, "h3", h3)


def set_boost(state: dict, sid: str) -> dict:
    """多出人声后对该镜头追加静默强约束；只记标记，提示词在生成时拼上。"""
    return _with_section(state, sid, "h3", {**h3_of(state, sid), "boost": True})


def is_boosted(state: dict, sid: str) -> bool:
    return bool(h3_of(state, sid).get("boost"))


def record_speed(state: dict, sid: str, *, factor: float, src_sha: str, dst: str,
                 asr: str, dst_sha: str | None = None, subtitle_mask: dict | None = None) -> dict:
    speed = {"status": "done", "factor": factor, "src_sha": src_sha, "dst": dst, "asr": asr, "dst_sha": dst_sha,
             "at": _now()}
    if subtitle_mask is not None:
        speed["subtitle_mask"] = subtitle_mask
    return _with_section(state, sid, "speed", speed)


def speed_fresh(state: dict, sid: str, factor: float, src_sha: str,
                subtitle_mask: dict | None = None) -> bool | None:
    """变速段须对应当前源片、倍率和画内字幕修补框。"""
    speed = _section(state, sid, "speed")
    if not speed:
        return None
    return (speed.get("src_sha") == src_sha and speed.get("factor") == factor
            and speed.get("subtitle_mask") == subtitle_mask)


def migrate_from_shots(state: dict, data: dict,
                       boost_marker: str | None = None) -> tuple[dict, list[str]]:
    """把旧 shots.json 里的 failed_seeds / revision / 已追加的静默加强搬进账本（幂等；不改 shots.json）。

    boost_marker 传 qa_shot.SILENCE_BOOST：老流程把它直接拼在 audio_prompt 末尾，迁移后改记 boost 标记，
    重编译去掉它之后，生成时仍会拼回去。
    """
    new_state = copy.deepcopy(state)
    migrated: list[str] = []
    for shot in data.get("shots") or []:
        sid = shot.get("id")
        legacy_seeds = [int(x) for x in shot.get("failed_seeds") or []]
        revision = shot.get("revision")
        h3 = h3_of(new_state, sid)
        fresh = [s for s in legacy_seeds if s not in tried_seeds(h3)]
        needs_revision = bool(revision) and "legacy_revision" not in h3
        needs_boost = (bool(boost_marker) and boost_marker in str(shot.get("audio_prompt") or "")
                       and not h3.get("boost"))
        if not (fresh or needs_revision or needs_boost):
            continue
        attempts = [*(h3.get("attempts") or []),
                    *({"seed": s, "verdict": "fail", "legacy": True} for s in fresh)]
        h3 = {**h3, "attempts": attempts}
        if needs_revision:
            h3["legacy_revision"] = revision
        if needs_boost:
            h3["boost"] = True
        new_state = _with_section(new_state, sid, "h3", h3)
        migrated.append(sid)
    return new_state, migrated
