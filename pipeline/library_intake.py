"""Append reviewed inspiration batches without editing existing work or campaigns."""

import re
import unicodedata
from contextlib import ExitStack
from pathlib import Path

import library
from creative import similarities

BATCH_SCHEMA = "ai-video-inspiration-batch/v1"


def _key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def _story(item):
    return (_key(item["hook"]), _key(item["plot_summary"]))


def _plan(path, folder, *, allow_partial=False):
    batch = library._read_json(path)
    if not isinstance(batch, dict) or batch.get("schema") != BATCH_SCHEMA:
        raise ValueError(f"{path.name} 须为 {BATCH_SCHEMA}")
    origin = {k: batch.get(k) for k in ("source", "batch_id")}
    rows = batch.get("items")
    if not isinstance(rows, list) or not rows:
        raise ValueError("items 需要至少一条灵感")

    current = library.load_items(folder)
    highest = max((int(i["id"][5:]) for i in current), default=0)
    titles = {_key(i["title"]): i for i in current}
    stories = {_story(i): i for i in current}
    existing_batch = [i for i in current if i.get("origin") == origin]
    new, skipped, rejected, warnings = [], [], [], []
    quality_map = {}

    def _fail(pos, message, title=""):
        if allow_partial:
            rejected.append({"position": pos, "title": title, "reason": message})
            return
        raise ValueError(message)

    for pos, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            _fail(pos, f"第 {pos} 条须为 JSON 对象")
            continue
        title_hint = str(row.get("title") or "")
        allowed = (
            library.SUBMIT_ALLOWED_V3
            if row.get("schema") == library.SCHEMA_V3
            else library.SUBMIT_ALLOWED_V2
        )
        forbidden_present = set(row) & {"id", "origin"}
        extra = (set(row) - allowed) | forbidden_present
        if extra:
            _fail(
                pos,
                f"第 {pos} 条只允许灵感字段，请移除 {sorted(extra)}",
                title_hint,
            )
            continue
        iid = f"insp_{highest + len(new) + 1:02d}"
        item = {**row, "id": iid, "origin": origin}
        try:
            library.validate_item(item, iid + ".json")
        except ValueError as exc:
            _fail(pos, f"第 {pos} 条 {exc}", title_hint)
            continue
        title, story = _key(item["title"]), _story(item)
        if not title or not all(story):
            _fail(pos, f"第 {pos} 条标题、钩子或情节无有效文字", title_hint)
            continue
        match = titles.get(title) or stories.get(story)
        if match:
            if all(row[k] == match.get(k) for k in row):
                skipped.append({"position": pos, "existing": match["id"]})
                continue
            _fail(
                pos,
                f"第 {pos} 条与 {match['id']} 同标题或同钩子和剧情，请核对改写",
                title_hint,
            )
            continue
        for prior in current + new:
            warnings.extend(similarities([prior, item]))
        qm = library.quality_metrics(item)
        if qm["warnings"]:
            quality_map[iid] = qm["warnings"]
        new.append(item)
        titles[title] = stories[story] = item

    if existing_batch and new:
        raise ValueError("该来源的批号已使用，请为新投稿另起批号")
    report = {
        **origin,
        "before": len(current),
        "after": len(current) + len(new),
        "proposed": [library.adapt(i) for i in new],
        "audit": library.audit(new),
        "skipped": skipped,
        "rejected": rejected,
        "similar": warnings,
        "quality_warnings": quality_map,
    }
    return current, new, report


def intake(path: Path, apply=False, folder=None, *, allow_partial=False):
    folder = Path(folder or library.LIBRARY_DIR)
    if not apply:
        return {**_plan(path, folder, allow_partial=allow_partial)[2], "written": 0}
    # Repeat validation under the writer lock. Never use a preview's suggested IDs.
    with library.writer(folder), ExitStack() as rollback:
        current, new, report = _plan(path, folder, allow_partial=allow_partial)
        if new:
            for item in new:
                dest = folder / "items" / (item["id"] + ".json")
                with dest.open("x", encoding="utf-8", newline="\n") as stream:
                    rollback.callback(dest.unlink, missing_ok=True)
                    stream.write(library.serialize(item))
            library.publish(folder, current + new)
        rollback.pop_all()
    return {**report, "written": len(new)}
