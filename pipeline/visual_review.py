"""按镜记录原片和变速片的复核。自动审阅额外保存模型与观察证据。"""

import json
import re
from pathlib import Path

import state
from campaign_common import _load_json as read
from campaign_common import _now

SCHEMA = "ai-video-visual/v1"


def required(data):
    # 使用新首帧提示词的项目逐镜看完整集，包括同集里的旧格式镜头。
    return any(s.get("broll") or s.get("h3_prompt") for s in data.get("shots") or [])


def path(root: Path, sid: str) -> Path:
    if not sid or sid in (".", "..") or any(c in sid for c in "/\\:"):
        raise ValueError("非法镜头编号")
    return root / "03_分镜/qa" / f"{sid}.visual.json"


def _identity(book, shot):
    sid = shot["id"]
    row = book["shots"][sid]
    if shot.get("broll"):
        return {"schema": SCHEMA, "shot": sid, "broll": row["broll"]}
    h3, speed = row["h3"], row["speed"]
    return {
        "schema": SCHEMA, "shot": sid, "generation_key": h3["generation_key"],
        "clip_sha": h3["clip_sha"], "fast_sha": speed["dst_sha"],
        "factor": speed["factor"], "subtitle_mask": speed.get("subtitle_mask"),
        **({"visual_check": shot["visual_check"]} if shot.get("visual_check") else {}),
        **({"review_subject": shot["review_subject"], "change": shot["change"]} if shot.get("story_kind") else {}),
    }


def _observed(shot, note):
    if not shot.get("visual_check"):
        return True
    # 输入是原速片上的观察时间。动作是否真实仍由看过片子的人判断。
    stamps = re.findall(r"(?<![\d.\-])(\d+(?:\.\d+)?)\s*(?:秒|s)\s*[:：,，]?\s*[a-zA-Z\u4e00-\u9fff]", note)
    times = {float(t) for t in stamps if 0 <= float(t) < shot["seconds"]}
    return len(times) >= 2


def record(root, sid, verdict, note, *, reviewer=None):
    from editing import check_compilation
    from flow import shot_progress
    from orchestrator import SHOTS, save

    data = read(root / SHOTS)
    if verdict not in ("pass", "fail") or not note.strip():
        raise ValueError("请给出 pass 或 fail，并填写实际画面复核依据")
    if not required(data):
        raise ValueError("本集未启用 H3 首帧提示词，无需逐镜画面回执")
    indices = [i for i, s in enumerate(data["shots"], 1) if s["id"] == sid]
    if len(indices) != 1:
        raise ValueError("镜头编号不存在或重复")
    shot = data["shots"][indices[0] - 1]
    if verdict == "pass" and not _observed(shot, note):
        raise ValueError(f"{sid} 请记录两个不同的原速时间点及实际动作或支撑关系，如 0.2s 扶柜，1.8s 松手")
    if "compiled_from" in data:
        check_compilation(root, data)
    if verdict == "pass" and shot.get("visual_check"):
        import frames

        frames.require_native(root, shot)
    book = state.load(root / state.STATE_NAME, root.name)
    # 看板可在只有报告时读历史记录，签发回执必须核对两份本地 MP4。
    if not shot_progress(root, data, book, indices[0])[1]:
        raise ValueError(f"{sid} 请核对当前原片、变速片及两份听写，再记录画面复核")
    receipt = {**_identity(book, shot), "verdict": verdict, "note": note.strip(), "at": _now()}
    if reviewer is not None:
        receipt["reviewer"] = reviewer
    save(path(root, sid), receipt)
    return receipt


def summary(root, data, book, ready):
    """ready 仅含已核过生成指纹、变速配置、原片与变速听写的镜号。"""
    if not required(data):
        return {}
    pending, failed = [], {}
    passed = 0
    for shot in data["shots"]:
        sid = shot["id"]
        if sid not in ready:
            continue
        try:
            item = json.loads(path(root, sid).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            item = None
        if (not isinstance(item, dict) or item.get("verdict") not in ("pass", "fail")
                or not isinstance(item.get("note"), str) or not item["note"].strip()
                or (item["verdict"] == "pass" and not _observed(shot, item["note"]))
                or any(item.get(k) != v for k, v in _identity(book, shot).items())):
            pending.append(sid)
        elif item["verdict"] == "fail":
            failed[sid] = item["note"]
        else:
            passed += 1
    return {"visual_pass": f"{passed}/{len(data['shots'])}", "visual_pending": pending,
            "visual_failed": failed}


class ReviewRequired(ValueError):
    def __init__(self, report):
        failed = report["visual_failed"]
        action = "repair_visual" if failed else "review_visual"
        self.result = {"waiting": action, "exit_code": 6, **report}
        shots = ", ".join([*failed, *report["visual_pending"]])
        super().__init__(f"{shots} 画面复核未通过，请检查原片和变速片，用 aiv.py review-shot 记录结果")


def require(root, data, book, *, checked=False):
    """editing.sources 已核过素材，独立运行 edit_plan 时须在此重新核对。"""
    if not required(data):
        return []
    from flow import shot_progress

    ready = set()
    for i, shot in enumerate(data["shots"], 1):
        if not checked and shot.get("visual_check"):
            import frames

            frames.require_native(root, shot)
        if not checked and not shot_progress(root, data, book, i)[1]:
            raise ValueError(f"{shot['id']} 原片、变速或听写已变化，先续跑 video")
        ready.add(shot["id"])
    report = summary(root, data, book, ready)
    if report["visual_failed"] or report["visual_pending"]:
        raise ReviewRequired(report)
    return [path(root, s["id"]) for s in data["shots"]]
