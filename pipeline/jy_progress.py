"""Read-only Jianying recovery from persisted receipts, also used by batch status."""

from pathlib import Path

import asset_paths

from campaign_common import _load_json as read
from state import evidence_matches, file_sha256

ACTIVE = {"accepted", "queued", "pending", "running", "in_progress", "waiting_user"}
FAILED = {"failed", "error", "cancelled", "not_submitted", "blocked"}


def last_task(session, rid):
    return next(
        (
            t
            for t in reversed(session.get("tasks", []))
            if t["round"] == rid and t.get("kind") != "export"
        ),
        None,
    )


def started(session):
    """是否真正用过剪映。默认由 ffmpeg 出片，没有会话记录时不提示剪映步骤。"""
    keys = ("tasks", "exports", "pending_switch", "pending_edit", "pending_export")
    return any(session.get(k) for k in keys)


def pending(session):
    from jy_flow import switch_details

    if session.get("pending_export"):
        op = session["pending_export"]
        return {
            "next": "poll",
            "operation": "export",
            "round": op["round"],
            "request_id": op.get("requestId"),
        }
    if session.get("pending_edit"):
        op = session["pending_edit"]
        return {
            "next": "poll",
            "operation": "edit",
            "round": op["round"],
            "request_id": op["requestId"],
            "status": "awaiting_receipt",
        }
    if session.get("pending_switch"):
        switch = session["pending_switch"]
        return {
            "next": "manual_switch"
            if switch.get("manual_required")
            else "confirm_switch",
            **switch_details(switch),
        }
    seen = set()
    for t in reversed(session.get("tasks", [])):
        if t.get("kind") == "export" or t["round"] in seen:
            continue
        seen.add(t["round"])
        if t.get("status") in ACTIVE:
            return {
                "next": "poll",
                "operation": "edit",
                "round": t["round"],
                "task_id": t.get("taskId"),
                "request_id": t.get("requestId"),
                "status": t["status"],
            }
    return None


def checked(rounds, rid, session):
    """An earlier PASS cannot authorize a changed file or a newer export."""
    path = rounds / f"{rid}_verify.json"
    if not path.is_file():
        return False
    latest = next(
        (t for t in reversed(session.get("tasks", [])) if t["round"] == rid), {}
    )
    if latest.get("status") in FAILED | ACTIVE or latest.get("export_failed"):
        return False
    report = read(path)
    root = rounds.parent.parent
    video = asset_paths.report_path(root, report)
    exports = [e for e in session.get("exports", []) if e["round"] == rid]
    return (
        report.get("verdict") == "PASS"
        and video.is_file()
        and asset_paths.baseline_matches(root, report)
        and (not exports or video.resolve() == asset_paths.resolve(root, exports[-1]).resolve())
        and (
            not exports
            or exports[-1].get("requestId") == report.get("export_request_id")
        )
        and (not exports or exports[-1].get("sha256", report.get("video_sha")) == report.get("video_sha"))
        and file_sha256(video) == report.get("video_sha")
    )


def round_ids(edit, plan, *, validate=True):
    if "expect" not in plan:
        return [r["id"] for r in plan.get("rounds", [])]
    path = edit / "rounds/manifest.json"
    if not path.is_file():
        return []
    meta = read(path)
    if validate and (not evidence_matches(edit / "edit_plan.json", meta["plan_sha"]) or any(
            Path(name).name != name or not evidence_matches(path.parent / name, digest) for name, digest in meta["files"].items())):
        raise ValueError("剪映轮次与剪辑依据不一致，请先核对原轮次和会话")
    return meta["rounds"]


def progress(root, delivered=None):
    from campaign import delivery_status
    from delivery import EVIDENCE
    from delivery import report as final_report

    edit = root / "06_剪映工程"
    rounds = edit / "rounds"
    path = rounds / "session.json"
    session = read(path) if path.is_file() else {}
    waiting = pending(session)
    if waiting and waiting["next"] == "poll":
        return waiting
    plan = edit / "edit_plan.json"
    if not plan.is_file():
        return waiting
    if delivered is None:
        delivered = delivery_status(root)
    evidence = root / EVIDENCE
    film = read(evidence).get("renderer") if evidence.is_file() else None
    # ffmpeg 成片总是先于精修就绪，不能因此看不到剪映走到哪一步
    refining = film == "ffmpeg" and (started(session) or (rounds / "manifest.json").exists())
    if delivered == "delivered" and not refining:
        return {"next": "done"}
    if delivered == "verified" and not refining:
        return {
            "next": "review_delivery",
            "round": "r04",
            "video": final_report(root)["video"],
        }
    if waiting:
        return waiting
    for rid in round_ids(edit, read(plan)):
        latest = next(
            (t for t in reversed(session.get("tasks", [])) if t["round"] == rid), {}
        )
        detail = {
            "round": rid,
            "task_id": latest.get("taskId"),
            "request_id": latest.get("requestId"),
            "status": latest.get("status"),
        }
        if latest.get("status") in FAILED or latest.get("export_failed"):
            return {
                **detail,
                "next": "repair_export"
                if latest.get("kind") == "export"
                else "repair_edit",
                "error": latest.get("code") or latest.get("status"),
            }
        exported = next(
            (e for e in reversed(session.get("exports", [])) if e["round"] == rid), None
        )
        report = rounds / f"{rid}_verify.json"
        if checked(rounds, rid, session):
            if rid == "r04":
                return {
                    **detail,
                    "next": "verify_delivery",
                    "video": str(asset_paths.report_path(root, read(report))),
                }
            continue
        if exported:
            video = asset_paths.resolve(root, exported)
            action = "check" if video.is_file() else "repair_export"
            if report.is_file() and video.is_file():
                old = read(report)
                if old.get("verdict") == "FAIL" and old.get("video_sha") == file_sha256(
                    video
                ):
                    action = "repair_check"
            return {**detail, "next": action, "video": str(video)}
        if latest:
            return {
                **detail,
                "next": "export"
                if latest.get("status") == "completed"
                else "repair_edit",
            }
        return {"round": rid, "next": "submit"}
    return None
