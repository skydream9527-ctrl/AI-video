"""Compare an approved campaign's target with predicted and measured runtimes."""

import math

from campaign_common import _load_json as read


def seconds(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError("时长必须为有限正数（秒）")
    return value


def policy(cfg):
    bounds = cfg.get("duration_range")
    strict = cfg.get("duration_strict", False)
    if type(strict) is not bool:
        raise ValueError("duration_strict 必须为布尔值")
    if bounds is None and not strict:
        return None, False
    if (
        not isinstance(bounds, list)
        or len(bounds) != 2
        or seconds(bounds[0]) > seconds(bounds[1])
    ):
        raise ValueError("duration_range 须为 [最短秒数, 最长秒数]")
    return bounds, strict


def assess(root, actual, stage):
    """Resolve old projects from the plan. Never trust an edited target over the plan."""
    source = root / "episode.json"
    if not source.is_file():
        return None
    ep = read(source)
    target = ep.get("planned_duration")
    folder = root.parent.parent
    cfg = {}
    if root.parent.name == "episodes" and (folder / "brief.json").is_file():
        cfg = read(folder / "brief.json")
        items = read(folder / "campaign_plan.json")["episodes"]
        item = next((r for r in items if r["id"] == ep.get("episode_id")), None)
        if item is None:
            raise ValueError("企划中没有当前集的时长记录")
        target = item.get("duration", target)
    bounds, strict = policy(cfg)
    if target is None and not bounds:
        return None
    value = round(seconds(actual), 3)
    delta = round(value - seconds(target), 3) if target is not None else None
    outside = bool(bounds and not bounds[0] <= value <= bounds[1])
    note = ep.get("duration_note", "")
    if not isinstance(note, str) or (note and not note.strip()):
        raise ValueError("duration_note 应填写片长调整原因")
    message = f"{stage}片长 {value:g} 秒"
    if target is not None:
        message += f"，企划 {target:g} 秒，偏差 {delta:+g} 秒"
    if bounds:
        message += f"，{'硬性' if strict else '参考'}范围 {bounds[0]}～{bounds[1]} 秒"
    if outside:
        message += "，超出范围"
    if note.strip():
        message += f"，调整记录 {note.strip()}"
    if outside or (delta is not None and abs(delta) > 0.05):
        message += "。请复核镜头数量、节奏档位及尾卡时长"
    return {
        "stage": stage,
        "target_sec": target,
        "actual_sec": value,
        "delta_sec": delta,
        "range_sec": bounds,
        "strict": strict,
        "note": note.strip(),
        "message": message,
        "status": "blocked"
        if outside and strict
        else "warning"
        if outside or (delta is not None and abs(delta) > 0.05)
        else "ok",
    }


def enforce(result):
    if result and result["status"] == "blocked":
        raise ValueError(result["message"])


def preflight(root, plan):
    """Estimate whole shots for each supported pacing preset, keeping both cards."""
    from campaign_common import PACING_PRESETS
    from jy_rounds import ATTACH_LIMIT

    result = assess(root, plan["total"], "预演")
    if not result or result["status"] == "ok" or not result["target_sec"]:
        return result
    segments = plan["segments"]
    body = sum(s["duration"] for s in segments)
    fixed = plan["total"] - body
    raw = body * plan["speedup_factor"] / len(segments)
    # Same attachment budget as check_shots, including the reserved tail card.
    budget = ATTACH_LIMIT - 1 - int(bool(plan.get("opening_card")))
    choices = []
    for preset, cfg in PACING_PRESETS.items():
        variants = [
            (n, round(fixed + n * raw / cfg["factor"], 2)) for n in range(1, budget + 1)
        ]
        if result["range_sec"]:
            low, high = result["range_sec"]
            variants = [(n, t) for n, t in variants if low <= t <= high]
        if variants:
            n, t = min(variants, key=lambda pair: abs(pair[1] - result["target_sec"]))
            choices.append({"pacing": preset, "shots": n, "seconds": t})
    result["options"] = choices
    if choices:
        result["message"] += "。保持片头尾卡可选 " + "、".join(
            f"{row['pacing']} {row['shots']} 镜约 {row['seconds']} 秒"
            for row in choices
        )
    elif result["strict"]:
        result["message"] += (
            "。现有节奏和镜头预算无法满足范围，请调整片头尾卡或镜头原长后重新预演"
        )
    return result
