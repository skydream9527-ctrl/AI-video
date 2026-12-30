"""Approval receipts for user-confirmed versions of a store, plan and pilots."""

from campaign import _resolve_episode_dir, delivery_status, validate_campaign
from campaign_common import _load_json as read
from campaign_common import _locate_store_dir, _now
from orchestrator import save
from state import file_sha256, text_sha
from store_review import review_store, shared_manifest

ORDER = ("store", "plan", "pilot")


def _fingerprint(root, gate):
    """缺少 Git 忽略的 MP4 时仍可对照原审批版本，但不能据此放行。"""
    missing = []
    store = _locate_store_dir(root)
    parts = [store / "store_profile.json"]
    source = read(parts[0])
    parts.extend(
        store / "raw_photos" / p["file"]
        for p in source["photos"]
        if "exclude" not in p.get("usable_as", [])
    )
    if gate != "store":
        parts += [root / "brief.json", root / "campaign_plan.json"]
    if gate == "pilot":
        parts.append(store / "cast_bible.json")
        for row in read(root / "campaign_plan.json")["episodes"]:
            if row.get("pilot"):
                ep = _resolve_episode_dir(root, row)
                status = delivery_status(ep)
                if status == "media_missing":
                    missing.append(row["id"])
                elif status != "delivered":
                    raise ValueError(f"{row['id']} 试片未验收交付")
                parts.extend([ep / "episode.json", ep / "07_交付/delivery.json"])
    return text_sha(*(file_sha256(p) for p in parts)), missing


def digest(root, gate):
    value, missing = _fingerprint(root, gate)
    if missing:
        raise ValueError(f"{'、'.join(missing)} 试片缺少媒体，请先恢复并核对交付文件")
    return value


def receipt(root, gate):
    return (_locate_store_dir(root) if gate == "store" else root) / (
        "approved_" + gate + ".json"
    )


def waiting(root, gate):
    """返回下一步操作。原审批仍对应当前版本但缺片时先恢复媒体，禁止重签和建批。"""
    for name in ORDER[: ORDER.index(gate) + 1]:
        path = receipt(root, name)
        try:
            approval = read(path)
            recorded = approval["digest"]
            if name == "store" and "shared_assets" in approval:
                if approval["shared_assets"] != shared_manifest(path.parent):
                    return "approve_store"
            current, missing = _fingerprint(root, name)
            if recorded != current:
                return "approve_" + name
            if missing:
                return "verify_media"
        except (ValueError, OSError, KeyError, SystemExit):
            return "approve_" + name
    return None


def needed(root, gate):
    """兼容按审批阶段判断是否放行的调用方，媒体未核实也要阻止通过试片关。"""
    action = waiting(root, gate)
    if action == "verify_media":
        return "pilot"
    return action.removeprefix("approve_") if action else None


def approve(root, gate, note):
    if not note.strip():
        raise ValueError("须记录用户确认内容")
    i = ORDER.index(gate)
    if i and needed(root, ORDER[i - 1]):
        raise ValueError("上游审批缺失或过期")
    if gate == "store":
        pending = review_store(root)
        if pending:
            raise ValueError("，".join(pending))
    else:
        plan = read(root / "campaign_plan.json")
        cfg = read(root / "brief.json")
        from creative import brief, validate_points
        from duration import policy, seconds

        brief(cfg["target_count"], cfg["primary_selling_points"], cfg["batch_size"])
        validate_points(_locate_store_dir(root), cfg["primary_selling_points"])
        bounds, _ = policy(cfg)
        if bounds and any(not bounds[0] <= seconds(r.get("duration")) <= bounds[1]
                          for r in plan["episodes"]):
            raise ValueError("正式企划包含超出需求范围的时长")
        if any(
            type(cfg[k]) is not int or cfg[k] < 1
            for k in (
                "attempt_limit",
                "episode_budget",
                "campaign_budget",
                "pilot_count",
            )
        ):
            raise ValueError("预算、尝试次数及试片数必须为正整数")
        actual = {r.get("primary_selling_point") for r in plan["episodes"]}
        if set(cfg["primary_selling_points"]) != actual:
            raise ValueError("请核对正式企划的宣传重点与 brief")
        errors, _ = validate_campaign(
            plan, read(_locate_store_dir(root) / "store_profile.json")
        )
        if (
            errors
            or len(plan["episodes"]) != cfg["target_count"]
            or sum(bool(r.get("pilot")) for r in plan["episodes"]) != cfg["pilot_count"]
        ):
            raise ValueError(f"计划、目标或试片数量不符 {errors}")
    data = {"gate": gate, "at": _now(), "note": note, "digest": digest(root, gate)}
    if gate == "store":
        data["shared_assets"] = shared_manifest(root)
    if gate == "pilot":
        data["settings"] = cfg
        data["pilots"] = [r["id"] for r in plan["episodes"] if r.get("pilot")]
    save(receipt(root, gate), data)
    return data
