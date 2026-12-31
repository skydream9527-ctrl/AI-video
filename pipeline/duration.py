"""Compare an approved campaign's target with predicted and measured runtimes."""

import math

from campaign_common import _load_json as read


def seconds(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError("时长必须为有限正数（秒）")
    return value


def policy(cfg):
    if "duration_tolerance_sec" in cfg:
        seconds(cfg["duration_tolerance_sec"])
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


def settings(root):
    """Resolve old projects from the plan. Never trust an edited target over the plan."""
    source = root / "episode.json"
    if not source.is_file():
        return {}, None, {}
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
    return ep, target, cfg


def assess(root, actual, stage):
    ep, target, cfg = settings(root)
    bounds, strict = policy(cfg)
    tolerance = cfg.get("duration_tolerance_sec")
    if tolerance is not None and target is None:
        raise ValueError("已设置 duration_tolerance_sec，企划须指定该集目标时长")
    if target is None and not bounds:
        return None
    value = round(seconds(actual), 3)
    delta = round(value - seconds(target), 3) if target is not None else None
    outside = bool(bounds and not bounds[0] <= value <= bounds[1])
    missed = tolerance is not None and abs(delta) > tolerance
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
    if tolerance is not None:
        message += f"，目标允许偏差 ±{tolerance:g} 秒" + ("，已超差" if missed else "")
    if note.strip():
        message += f"，调整记录 {note.strip()}"
    if outside or missed or (delta is not None and abs(delta) > 0.05):
        message += "。请复核镜头数量、节奏档位及尾卡时长"
    return {
        "stage": stage,
        "target_sec": target,
        "actual_sec": value,
        "delta_sec": delta,
        "range_sec": bounds,
        "strict": strict,
        "tolerance_sec": tolerance,
        "note": note.strip(),
        "message": message,
        "status": "blocked"
        if (outside and strict) or missed
        else "warning"
        if outside or (delta is not None and abs(delta) > 0.05)
        else "ok",
    }


def enforce(result):
    if result and result["status"] == "blocked":
        raise ValueError(result["message"])


def fit(raw, fixed, target):
    """Use the pitch-preserving speed-up stage without padding or trimming speech."""
    body = seconds(target) - fixed
    if body <= 0 or raw <= 0:
        raise ValueError("目标时长须长于片头与尾卡之和，并保留正片")
    factor = round(min(2.0, max(1.0, raw / body)), 6)
    estimate = round(fixed + raw / factor, 3)
    return {
        "factor": factor,
        "seconds": estimate,
        "delta_sec": round(estimate - target, 3),
    }


def fitted_speed(root, ep, spec, default):
    from check_shots import _shot_seconds
    from edit_plan import _find_in_assets
    from jy_rounds import preset

    enabled = ep.get("fit_duration", False)
    if type(enabled) is not bool:
        raise ValueError("fit_duration 必须为布尔值")
    if not enabled:
        return default
    _, target, _ = settings(root)
    if target is None:
        raise ValueError("fit_duration 需要企划 duration 或独立单集 planned_duration")
    opening = ep.get("opening_card") or {}
    fixed = 0
    if (
        opening.get("file")
        and str(opening.get("mode", "")).strip().lower() == "prepend"
    ):
        fixed += seconds(opening.get("duration", 0.8))
    if _find_in_assets(root, "门头尾卡*.jpg"):
        fixed += preset(ep.get("edit_style"))["tail"]
    fixed += sum(s["seconds"] for s in ep["shots"] if s.get("broll"))
    raw = sum(s.get("seconds", _shot_seconds(spec)) for s in ep["shots"] if not s.get("broll"))
    if not raw:
        return 1.0
    return fit(raw, fixed, target)["factor"]


def preflight(root, plan):
    """Estimate whole shots for each supported pacing preset, keeping both cards."""
    from campaign_common import PACING_PRESETS

    result = assess(root, plan["total"], "预演")
    if not result or result["status"] == "ok" or not result["target_sec"]:
        return result
    segments = [s for s in plan["segments"] if not s.get("broll")]
    extra = len(plan["segments"]) - len(segments)
    if not segments:
        return result
    body = sum(s["duration"] for s in segments)
    fixed = plan["total"] - body
    raw = body * plan["speedup_factor"] / len(segments)
    # The storyboard grid supports 16 shots. Jianying's attachment limit is advisory.
    budget = 16 - extra
    if result["target_sec"] > fixed:
        proposal = fit(raw * len(segments), fixed, result["target_sec"])
        result["same_shots"] = proposal
        result["message"] += (
            f"。保留现有 {len(segments) + extra} 镜，fit_duration 可用 "
            f"{proposal['factor']:g} 倍，约 {proposal['seconds']:g} 秒"
        )
    choices = []
    for preset, cfg in PACING_PRESETS.items():
        variants = [
            (n, round(fixed + n * raw / cfg["factor"], 2)) for n in range(1, budget + 1)
        ]
        if result["range_sec"]:
            low, high = result["range_sec"]
            variants = [(n, t) for n, t in variants if low <= t <= high]
        if result["tolerance_sec"] is not None:
            variants = [
                (n, t)
                for n, t in variants
                if abs(t - result["target_sec"]) <= result["tolerance_sec"]
            ]
        if variants:
            n, t = min(variants, key=lambda pair: abs(pair[1] - result["target_sec"]))
            choices.append({"pacing": preset, "shots": n + extra, "seconds": t})
    result["options"] = choices
    if choices:
        result["message"] += "。保持片头尾卡可选 " + "、".join(
            f"{row['pacing']} {row['shots']} 镜约 {row['seconds']} 秒"
            for row in choices
        )
    elif result["strict"] or result["tolerance_sec"] is not None:
        result["message"] += (
            "。固定节奏档位无匹配组合，请核对同镜数变速方案、片头尾卡或镜头原长后重新预演"
        )
    return result
