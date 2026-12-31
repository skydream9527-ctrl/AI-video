"""Post-generation actions. Never enqueue jobs, change a seed, or encode media."""
import math
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

import duration
import editing
import fact_review
import qa_shot
import quality
import state
from campaign_common import _load_json as read
from ffmpeg_path import require_ffmpeg
from shot_spec import fast_stem
from machine_profile import default_asr_device


def ensure_open(root):
    if (root / "07_交付/delivery.json").exists():
        raise ValueError("已有交付记录，请在独立的未交付副本中试验")


def inputs(root, only, track):
    from bridge import generation_key

    data = read(root / editing.SHOTS)
    if "compiled_from" in data or (root / "episode.json").exists():
        editing.check_compilation(root, data)
    book = state.load(root / "state.json", root.name)
    if only and set(only) - {s["id"] for s in data["shots"]}:
        raise ValueError("无效镜号")
    tasks = []
    for index, shot in enumerate(data["shots"], 1):
        sid = shot["id"]
        if shot.get("broll") or (only and sid not in only):
            continue
        row = book["shots"].get(sid, {})
        h3, speed = row.get("h3", {}), row.get("speed", {})
        sha = h3.get("clip_sha")
        key = generation_key(root, shot, data["spec"], bool(shot.get("first_frame")))
        raw = root / editing.CLIPS / f"{sid}.mp4"
        if (not key or key != h3.get("generation_key") or h3.get("status") != "passed"
                or not raw.is_file() or state.file_sha256(raw) != sha):
            raise ValueError(f"{sid} 原片或生成输入已过期")
        if track in ("raw", "both"):
            tasks.append((shot, index, raw, sha, "raw"))
        if track in ("fast", "both"):
            fast = raw.parent / "fast" / (fast_stem(shot, index) + ".mp4")
            factor = data.get("speedup", {}).get("factor")
            if (not factor or not state.speed_fresh(book, sid, factor, sha, shot.get("subtitle_mask"))
                    or speed.get("dst") != fast.name or not fast.is_file()
                    or speed.get("dst_sha") != state.file_sha256(fast)):
                raise ValueError(f"{sid} 变速片或修补参数已过期")
            tasks.append((shot, index, fast, speed["dst_sha"], "fast"))
    return data, book, tasks


def recheck(root, args):
    ensure_open(root)
    _, book, tasks = inputs(root, args.shots, args.track)
    settings = qa_shot.profile(args.asr_model, args.asr_device or default_asr_device(),
                               not args.no_vad, words=not args.no_words, precision=args.precision)
    results = []
    from production_guard import gpu

    with (gpu() if settings["device"] != "cpu" else nullcontext()), TemporaryDirectory() as tmp:
        for shot, index, clip, digest, track in tasks:
            qa = qa_shot.run(clip, shot.get("lines", []), Path(tmp), args.asr_model,
                             make_sheet=False, device=settings["device"], vad=settings["vad"],
                             no_dialogue=bool(shot.get("no_dialogue")), settings=settings)
            if digest != qa.get("clip_sha") or digest != state.file_sha256(clip):
                raise ValueError(f"{clip.name} 在重听期间发生变化，未写回")
            results.append(qa)
    # Do not publish partial results after a decoder error or changed input.
    ensure_open(root)
    _, current, fresh = inputs(root, args.shots, args.track)
    if fresh != tasks or current != book:
        raise ValueError("重听时输入发生变化，未写回")
    rows = []
    for (shot, index, clip, digest, track), qa in zip(tasks, results):
        sid = shot["id"]
        target = root / editing.QA / (clip.stem + ".asr.json")
        extra = {}
        if args.compare:
            old = read(target) if target.is_file() else {}
            prior = old.get("matches", []) if old.get("clip_sha") == digest else []
            delta = []
            for a, b in zip(prior, qa.get("matches", [])):
                if a.get("matched") and b.get("matched") and a["line"] == b["line"]:
                    delta.append({"line": b["line"], "start": round(b["start"]-a["start"], 3),
                                  "end": round(b["end"]-a["end"], 3)})
            extra = {"before": prior, "after": qa.get("matches", []), "delta_sec": delta,
                     "segments": qa["segments"]}
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            qa_shot.save_result(target, qa)
            if track == "fast":
                book["shots"][sid]["speed"]["asr"] = qa["verdict"]
        rows.append({"shot": sid, "track": track, **extra, **{k: qa.get(k) for k in
                     ("verdict", "reasons", "fact_issues", "timing_fallbacks", "runtime", "asr_sec")}})
    if not args.compare and args.track != "raw":
        state.save(root / "state.json", book)
    return {"compare_only": args.compare, "asr_profile": settings, "results": rows,
            "exit_code": 5 if any(r["verdict"] != "pass" for r in rows) else
                         6 if any(r["fact_issues"] for r in rows) else 0}


def edges(shot, qa, quiet, protected):
    if not shot.get("lines") or shot.get("no_dialogue"):
        return 0, 0, "无对白"
    if protected or shot.get("subtitle_timing") or shot.get("subtitle_mask"):
        return 0, 0, "动作保护、人工校时或修补镜头"
    length = qa["duration"]
    words = [qa_shot.word_spans(s, length) if not s.get("timing_fallback") else []
             for s in qa["segments"]]
    if not words or not all(words) or any(a[-1][2] > b[0][1] for a, b in zip(words, words[1:])):
        return 0, 0, "词级时间不完整"
    head = max((b for a, b in quiet if a <= .001), default=0)
    tail = max((length-a for a, b in quiet if b >= length-.02), default=0)
    return (max(0, min(head, words[0][0][1]-.4)),
            max(0, min(tail, length-words[-1][-1][2]-.5)), "静音与对白保护区取交集")


def preview(root, max_loss=1.5, protect=None):
    from edit_plan import _find_in_assets
    from flow import shot_progress
    from post import style
    from render_ffmpeg import FPS

    if not math.isfinite(max_loss) or max_loss < 0:
        raise ValueError("max-loss 必须为非负有限秒数")
    data, book, tasks = inputs(root, None, "fast")
    if set(protect or []) - {s["id"] for s in data["shots"]}:
        raise ValueError("无效保护镜号")
    oc = data.get("opening_card") or {}
    prepend = str(oc.get("mode", "overlay")).strip().lower() == "prepend"
    total = float(oc.get("duration", .8)) if oc.get("file") and prepend else 0
    if oc.get("file") and not _find_in_assets(root, oc["file"]):
        raise ValueError("缺少片头，无法准确预演片长")
    if _find_in_assets(root, "门头尾卡*.jpg"):
        total += style(data)["tail"]
    rows = []
    clips = {i: p for _, i, p, _, _ in tasks}
    for index, shot in enumerate(data["shots"], 1):
        if shot.get("broll"):
            if not shot_progress(root, data, book, index)[1]:
                raise ValueError(f"{shot['id']} 实拍动效需更新")
            total += shot["seconds"]
            rows.append({"shot": shot["id"], "duration": shot["seconds"],
                         "possible_frames": [0, 0], "reason": "固定实拍动效"})
            continue
        clip = clips[index]
        sid = shot["id"]
        qa = read(root / editing.QA / (clip.stem + ".asr.json"))
        if not shot_progress(root, data, book, index)[1]:
            raise ValueError(f"{sid} 原片或变速听写需更新")
        length = duration.seconds(qa["duration"])
        total += length
        if fact_review.inspect(root, shot, index, data)["pending"]:
            head, tail, reason = 0, 0, "宣传事实待复听"
        elif index == 1 and oc.get("file") and not prepend:
            head, tail, reason = 0, 0, "片头叠加"
        else:
            head, tail, reason = edges(shot, qa, quality.analyze(require_ffmpeg(), clip)["quiet"],
                                       sid in (protect or []))
        rows.append({"shot": sid, "duration": length, "possible_frames": [math.floor(head*FPS),
                     math.floor(tail*FPS)], "reason": reason})
    before = duration.assess(root, total, "现有") or {}
    floor = (before.get("range_sec") or [0])[0]
    if before.get("target_sec"):
        tolerance = before.get("tolerance_sec")
        floor = max(floor, before["target_sec"] - (max_loss if tolerance is None else tolerance))
    budget = max(0, math.floor(min(max_loss, total-floor)*FPS + 1e-8))
    remaining = budget
    for row in rows:
        a, b = row["possible_frames"]
        head = min(remaining, a)
        tail = min(remaining-head, b)
        remaining -= head + tail
        row.update(trim_frames=[head, tail], keep_sec=[round(head/FPS, 4), round(row["duration"]-tail/FPS, 4)])
    after = total - (budget-remaining)/FPS
    return {"preview_only": True, "fps": FPS, "before_sec": round(total, 3),
            "after_sec": round(after, 3), "max_loss_sec": max_loss, "shots": rows,
            "assessment": duration.assess(root, after, "预演")}
