"""Run only materialized episodes, keeping errors and review stops local."""

import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from campaign import _resolve_episode_dir
from campaign_common import NARRATIVE_TEMPLATES, _locate_store_dir
from campaign_common import _load_json as read
from flow import init_project
from script_v2 import SCHEMA, compile_ready

SHOTS = Path("05_ComfyUI工作流/shots.json")
CARDS = Path("02_剧情卡/story_cards.json")


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(tmp, path)


def batches(episodes, size):
    if size < 1:
        raise ValueError("批次大小须为正数")
    pilot = [e for e in episodes if e.get("pilot")]
    rest = [e for e in episodes if not e.get("pilot")]
    groups = [rest[i : i + size] for i in range(0, len(rest), size)]
    # Share a small final remainder between the last two groups.
    if size >= 4 and len(groups) >= 3 and len(groups[-1]) <= 2:
        merged = [episode for group in groups[-3:] for episode in group]
        groups[-3:] = [merged[: len(merged) // 2], merged[len(merged) // 2 :]]
    return [pilot, *groups]


def select(folder, batch, ids):
    plan = read(folder / "campaign_plan.json")
    cfg = read(folder / "brief.json")
    groups = batches(plan["episodes"], cfg["batch_size"])
    if batch is not None and not 0 <= batch < len(groups):
        raise ValueError("不存在的批次，0 为试片")
    rows = groups[batch] if batch is not None else plan["episodes"]
    if ids and set(ids) - {r["id"] for r in rows}:
        raise ValueError("集编号不属于本批")
    return [r for r in rows if not ids or r["id"] in ids]


def scaffold(folder, item):
    target = _resolve_episode_dir(folder, item)
    path = target / "episode.json"
    if path.exists():
        return target
    profile = read(_locate_store_dir(folder) / "store_profile.json")
    init_project(target, title=item["title"])
    template = item["template"]
    meta = NARRATIVE_TEMPLATES[template]
    opening = profile.get("shared_assets", {}).get("opening_card")
    data = {
        k: item[k]
        for k in (
            "title",
            "pilot",
            "idea_id",
            "inspiration_id",
            "hook",
            "plot_summary",
            "cast_ids",
            "primary_selling_point",
            "secondary_selling_points",
            "emotion",
            "motivation",
            "conflict",
            "cta",
            "tail_subtitle",
            "edit_style",
        )
        if k in item
    }
    if opening and meta["require_storefront_opening"]:
        data["opening_card"] = {"file": opening, "mode": "overlay", "duration": 0.8}
    data.update(
        schema=SCHEMA,
        **({"planned_duration": item["duration"]} if "duration" in item else {}),
        episode_id=item["id"],
        narrative_template=template,
        seed_base=20262000 + int(item["id"].split("_")[-1]) * 100,
        pacing_preset=item.get("pacing_preset") or meta["default_pacing"],
        shots=[],
    )
    save(path, data)
    return target


def tool(script, *args):
    subprocess.run(
        [sys.executable, str(Path(__file__).with_name(script)), *map(str, args)],
        check=True,
        stdout=sys.stderr,
    )


def advance(folder, item, a):
    root = _resolve_episode_dir(folder, item)
    if a.cmd == "batch":
        return {"project": str(scaffold(folder, item))}
    if not (root / "episode.json").exists():
        return {"waiting": "create_batch"}
    if a.cmd == "resume" and not a.shots:
        from campaign import delivery_status

        if delivery_status(root) == "delivered":
            return {"ready": "delivered"}
    ep = read(root / "episode.json")
    if ep.get("episode_id") != item["id"] or ep.get(
        "primary_selling_point"
    ) != item.get("primary_selling_point"):
        raise ValueError("单集编号或主卖点偏离已审批企划")
    if not ep.get("shots"):
        return {"waiting": "write_script"}
    check = compile_ready(root / "episode.json")
    if check["errors"]:
        return {**check, "error": " / ".join(check["errors"]), "action": "调整剧本并重新编译"}
    if a.stage == "compile":
        return check
    result = execute_stage(root, folder, a)
    if check.get("duration"):
        result["estimated_duration"] = check["duration"]
    return result


def execute_stage(root, folder, a):
    import frames

    if a.stage in ("firstframe", "all"):
        pending = frames.candidates(root, a.shots, a.candidates)
        if pending:
            return {"waiting": "review_frames", "sheets": pending}
    if a.stage == "firstframe":
        return {"ready": "frames"}
    for sid, _, _, _, _, directory in frames.jobs(root, a.shots):
        if not frames.ready(root, sid, directory):
            return {"waiting": "review_frames", "shot": sid}
    if a.stage in ("video", "all"):
        import bridge

        cfg = read(folder / "brief.json")
        bridge.run_project(
            str(root / SHOTS),
            None,
            5400,
            True,
            a.shots,
            False,
            cfg["attempt_limit"] - 1,
            cfg.get("asr_model", "small"),
            "cpu",
        )
        if a.stage == "video" or a.shots:
            return {"ready": "video"}
    from render_ffmpeg import produce

    return produce(root, reuse=True)


def run(folder, a):
    from contextlib import nullcontext

    if a.cmd == "batch" and a.shots:
        raise ValueError("batch 按集创建目录，请用 run 或 resume 选择镜头")
    if a.cmd == "batch" and a.batch is None and not a.episodes:
        raise ValueError("创建项目须选择 --batch 0 或其他指定批次或集")
    import gates

    gate = gates.needed(folder, "plan")
    if gate:
        return {"exit_code": 6, "waiting": "approve_" + gate}
    rows = select(folder, a.batch, a.episodes)
    if any(not row.get("pilot") for row in rows) and gates.needed(folder, "pilot"):
        if a.cmd == "batch" or a.batch is not None or a.episodes:
            return {"exit_code": 6, "waiting": "approve_pilot"}
        rows = [row for row in rows if row.get("pilot")]
    results = {}
    for item in rows:
        root = _resolve_episode_dir(folder, item)
        receipt = root / "production.json"
        if (
            a.cmd == "resume"
            and a.failed
            and (not receipt.exists() or not read(receipt).get("error"))
        ):
            continue
        try:
            import ownership

            if root.exists():
                ownership.check(
                    root, required=a.cmd != "batch" and bool(ownership.mount())
                )
        except (OSError, ValueError, KeyError) as exc:
            results[item["id"]] = {"error": str(exc), "action": "核对机器认领记录"}
            continue
        try:
            from production_guard import gpu

            with (
                gpu()
                if a.cmd != "batch" and a.stage in ("firstframe", "video", "all")
                else nullcontext()
            ):
                data = advance(folder, item, a)
        except (
            ValueError,
            KeyError,
            SystemExit,
            OSError,
            subprocess.SubprocessError,
            TypeError,
        ) as exc:
            from production_guard import guidance

            data = {"error": str(exc), "action": guidance(str(exc))}
        results[item["id"]] = data
        if root.is_dir():
            save(receipt, {"stage": a.stage, **data})
    code = (
        5
        if any("error" in r for r in results.values())
        else 6
        if any("waiting" in r for r in results.values())
        else 0
    )
    return {"episodes": results, "exit_code": code}


def status(folder):
    import gates
    import jy_progress
    import state
    from campaign import campaign_status
    from production_guard import count

    rows = campaign_status(folder / "campaign_plan.json")
    cfg = read(folder / "brief.json") if (folder / "brief.json").is_file() else {}
    gate = gates.needed(folder, "pilot") if cfg else None
    legacy_attempts = {}
    if not cfg:
        from production_stats import summarize

        legacy_attempts = {
            r["episode"]: r["attempts"] for r in summarize(folder)["episodes"]
        }
    grouped = batches(rows, cfg.get("batch_size", 4))
    group = {item["id"]: n for n, items in enumerate(grouped) for item in items}
    for r in rows:
        root = Path(r["dir"])
        book = state.load(root / "state.json", r["id"])
        receipt = (
            read(root / "production.json")
            if (root / "production.json").exists()
            else {}
        )
        r["attempts"] = max(count(book), legacy_attempts.get(r["id"], 0))
        r["batch"] = group[r["id"]]
        r["failed_shots"] = {
            sid: v["h3"].get("error", "")
            for sid, v in book["shots"].items()
            if v.get("h3", {}).get("status") == "failed"
        }
        r["failed_shots"].update(
            {
                sid: "变速后质检未通过"
                for sid, v in book["shots"].items()
                if v.get("speed", {}).get("asr") in ("fail", "unchecked")
                and sid not in r["failed_shots"]
            }
        )
        for sid, reason in r.get("visual_failed", {}).items():
            r["failed_shots"][sid] = "画面复核未通过：" + reason
        session_file = root / "06_剪映工程/rounds/session.json"
        session = read(session_file) if session_file.is_file() else {}
        pending = session.get("pending_switch")
        jy = jy_progress.progress(root, r["delivery"]) if jy_progress.started(session) else None
        if jy:
            r["jianying"] = jy
        for field in ("duration", "estimated_duration", "timeline_duration"):
            if receipt.get(field):
                r[field] = receipt[field]
        # Standalone render/verify do not update the batch production receipt.
        if r["delivery"] in ("verified", "delivered"):
            from delivery import EVIDENCE

            path = root / ("07_交付/delivery.json" if r["delivered"] else EVIDENCE)
            evidence = read(path) if path.is_file() else {}
            if evidence.get("duration"):
                r["duration"] = evidence["duration"]
        if r["delivered"]:
            action = "done"
        elif (r.get("reports_only") or r["delivery"] in ("media_missing", "legacy_report")
              or (r["delivery"] == "stale" and not (r.get("visual_failed") or r.get("visual_pending")))):
            action = "verify_media"
        elif gate and (gate != "pilot" or not r["pilot"]):
            action = "approve_" + gate
        elif not r["episode_json"]:
            action = "batch"
        elif r.get("visual_failed") and not (jy and jy["next"] == "poll"):
            action = "repair_visual"
        elif (r.get("visual_pending") and r["fast_pass"] == f"{r['shots']}/{r['shots']}"
              and not (jy and jy["next"] == "poll")):
            action = "review_visual"
        elif r["delivery"] == "verified":
            action = "review_delivery"
        elif receipt.get("error") and not (jy and jy["next"] == "poll"):
            action = "repair"
            r["error"] = receipt["error"]
        elif receipt.get("waiting") in ("review_frames", "write_script") and not pending:
            action = receipt["waiting"]
        elif jy:
            action = jy["next"]
            if pending and action in ("confirm_switch", "manual_switch"):
                r["pending_switch"] = {k: v for k, v in jy.items() if k != "next"}
            if session.get("pending_export"):
                r["pending_export"] = session["pending_export"]["round"]
            if action.startswith("repair_"):
                r["error"] = jy.get("error") or action
        elif r["delivery"] == "exported":
            action = "verify_delivery"
        elif receipt.get("waiting") not in (None, "edit_in_jianying", "review_delivery", "review_visual", "repair_visual"):
            action = receipt["waiting"]
        elif not r["compiled"]:
            action = "write_script"
        elif r["first_frames"].split("/")[0] != str(r["shots"]):
            action = "firstframe"
        elif r["fast_pass"].split("/")[0] != str(r["shots"]):
            action = "video"
        else:
            action = "edit"
        r["next_actions"] = [action]
    return {
        "approval_due": gate,
        "budget": cfg.get("campaign_budget"),
        "total": len(rows),
        "delivered": sum(r["delivered"] for r in rows),
        "shots": sum(r["shots"] for r in rows),
        "attempts": sum(r["attempts"] for r in rows),
        "errors": sum("error" in r or bool(r.get("visual_failed")) for r in rows),
        "episodes": rows,
    }


def status_text(report):
    head = [
        f"交付 {report['delivered']}/{report['total']}　镜头 {report['shots']}　尝试 {report['attempts']}/{report['budget'] or '未设'}　异常 {report['errors']}　待审批 {report['approval_due'] or '无'}",
        "批次　集号　首帧　原速听写　变速听写　画面　交付状态　下一步　轮号　任务　失败镜头",
    ]
    for r in report["episodes"]:
        head.append(
            "　".join(
                [
                    str(r["batch"]),
                    r["id"],
                    r["first_frames"],
                    r["h3_pass"],
                    r["fast_pass"],
                    r.get("visual_pass", "-"),
                    r["delivery"],
                    *r["next_actions"],
                    r.get("jianying", {}).get("round", ""),
                    r.get("jianying", {}).get("task_id") or r.get("jianying", {}).get("request_id") or "",
                    ",".join(r["failed_shots"]) or "-",
                    r["title"],
                ]
            )
        )
        if r.get("visual_pending"):
            head.append("  待看画面　" + "、".join(r["visual_pending"]))
        for sid, reason in r.get("visual_failed", {}).items():
            head.append(f"  {sid} 画面未通过　{reason}")
        step = r.get("jianying", {})
        if r["next_actions"] == ["review_delivery"] and step.get("next") not in (None, "review_delivery"):
            head.append(f"  剪映精修　{step.get('round', '')}　{step['next']}")
        for field in ("estimated_duration", "timeline_duration", "duration"):
            result = r.get(field)
            if isinstance(result, dict) and result.get("message"):
                head.append("  " + result["message"])
    return "\n".join(head)
