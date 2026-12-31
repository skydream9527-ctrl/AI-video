"""Local HTML review. The exported JSON never supplies a filesystem path."""
import json
import subprocess
from html import escape
from pathlib import Path

import editing
import photo_motion
from shot_spec import fast_stem
import fact_review
import flow
import frames
import gates
import orchestrator
import ownership
import production_guard
import quality
import state
import visual_review
from campaign import _resolve_episode_dir
from campaign_common import _load_json as read
from ffmpeg_path import require_ffmpeg
from review_tools import ensure_open

SCHEMA = "ai-video-reviews/v1"


def sha(path):
    return state.file_sha256(path) if path and path.is_file() else ""


def snapshot(folder, item, root, sid):
    ep = read(root / "episode.json")
    if (ep.get("episode_id") != item["id"]
            or ep.get("primary_selling_point") != item.get("primary_selling_point")):
        raise ValueError("单集编号或主卖点偏离企划")
    data = read(root / editing.SHOTS)
    editing.check_compilation(root, data)
    index, shot = next((i, s) for i, s in enumerate(data["shots"], 1) if s["id"] == sid)
    _, _, ref, _, _, directory = next(frames.jobs(root, [sid]))
    choices = {n: p for n in range(1, 9) if (p := directory / f"{n:02}.jpg").is_file()}
    picked = frames.frame_path(root, sid)
    raw = root / editing.CLIPS / f"{sid}.mp4"
    fast = raw.parent / "fast" / (fast_stem(shot, index) + ".mp4")
    if shot.get("broll"):
        raw = fast = photo_motion.path(root, shot)
    files = [folder / "campaign_plan.json", folder / "brief.json", root / "episode.json",
             root / editing.SHOTS, root / frames.CARDS, ref, picked, directory / "pick.json",
             raw, fast, root / editing.EDIT / "timeline.json",
             *(root / editing.QA / (p.stem + ".asr.json") for p in (raw, fast))]
    base = state.text_sha(SCHEMA, str(folder.resolve()), item["id"], sid, directory.name,
                          *(sha(p) for p in files), *(f"{k}-{sha(p)}" for k, p in choices.items()))
    book = state.load(root / "state.json", root.name)
    ready = flow.shot_progress(root, data, book, index)[1]
    finding = fact_review.inspect(root, shot, index, data)
    tokens = {}
    if not (root / "07_交付/delivery.json").exists():
        if choices and not ready:
            tokens["pick"] = base
        if ready and frames.ready(root, sid, directory, native=bool(shot.get("visual_check"))):
            if visual_review.required(data):
                tokens["visual"] = state.text_sha(base, sha(visual_review.path(root, sid)))
            if finding["conflicts"]:
                tokens["facts"] = state.text_sha(base, finding["signature"], sha(fact_review.path(root, sid)))
    return shot, ref, picked, choices, raw, fast, finding, tokens


def player(clip, title, scan):
    src = clip.parents[1] if clip.parent.name == "fast" else clip.parent
    report = src.parent / editing.QA / (clip.stem + ".asr.json")
    qa = read(report) if report.is_file() else {}
    body = [f"<div><h4>{title}</h4>"]
    if clip.is_file():
        body.append(f'<video preload="none" controls src="{escape(clip.as_uri())}"></video>')
    else:
        body.append("<p>本机无媒体，仅供查阅</p>")
    for seg in qa.get("segments", []):
        a, b = float(seg["start"]), float(seg["end"])
        marker = "" if seg.get("words") and not seg.get("timing_fallback") else " · 段级"
        body.append(f'<button type="button" data-time="{a}">{a:.2f} – {b:.2f} s</button> '
                    f'{escape(seg["text"])}{marker}<br>')
    if qa.get("first_speech_sec") is not None:
        body.append(f'<p>首句 {float(qa["first_speech_sec"]):.2f}s　'
                    f'最长句间停顿 {float(qa.get("max_line_gap_sec") or 0):.2f}s</p>')
    for note in qa.get("reasons", []) + qa.get("warnings", []):
        body.append(f'<p class="warn">{escape(note)}</p>')
    if scan and clip.is_file() and qa.get("duration"):
        try:
            m = quality.scan(require_ffmpeg(), clip, qa["duration"])
            body.append(f'<p>帧差均值 {m["ydif_mean"]} · 低电平 {m["quiet_sec"]} 秒</p>')
            for t in m["text_suspect_sec"]:
                body.append(f'<button type="button" data-time="{t}">疑似画内字 {t:.1f}s</button>')
        except (ValueError, OSError, SystemExit, subprocess.SubprocessError) as exc:
            body.append(f"<p>抽检不可用 {escape(str(exc))}</p>")
    return "".join(body) + "</div>"


def card(folder, item, root, sid, timeline, scan, *, kinds=None):
    shot, ref, picked, choices, raw, fast, finding, tokens = snapshot(folder, item, root, sid)
    body = [f'<article data-episode="{escape(item["id"])}" data-shot="{escape(sid)}">',
            f'<h3>{escape(sid)}　{escape(" / ".join(shot.get("lines", [])) or "无对白")}</h3>']
    if shot.get("visual_check"):
        body.append(f'<p class="warn">MiniMax H3 · {escape(shot["visual_check"])}'
                    '　通过时填写两处原速时间及动作，例如 0.2s 扶柜，1.8s 松手</p>')
    if shot.get("point") or shot.get("fact_roles"):
        body.append(f'<p>卖点 {escape(shot.get("point", ""))}　'
                    f'{escape(" / ".join(shot.get("fact_roles", [])))}</p>')
    body.append('<div class="gallery">')
    for label, path in [("参考", ref), ("已选", picked), *choices.items()]:
        if path and path.is_file():
            url = escape(path.as_uri())
            body.append(f'<a href="{url}" target="_blank" rel="noopener"><img loading="lazy" '
                        f'src="{url}" alt="{label}"><br>{label}</a>')
    players = (player(fast, "实拍动效 · 静音", scan) if shot.get("broll")
               else player(raw, "原速", scan) + player(fast, "变速", scan))
    body.append('</div><section>' + players + '</section>')
    for sub in timeline.get("subtitles", []):
        if sub.get("shot") == sid:
            body.append(f'<p>时间线 {sub["start"]:.2f} – {sub["end"]:.2f}s　'
                        f'{escape(" / ".join(sub["lines"]))}</p>')
    fact_status = "待复听" if finding["pending"] else "已有复听记录"
    if (root / "07_交付/delivery.json").exists():
        fact_status = "历史交付，仅供核对"
    for row in finding["conflicts"]:
        body.append(f'<p class="warn">{escape(row["track"])} · {escape("、".join(row["reasons"]))}　'
                    f'{fact_status}</p>')
    if "visual" in tokens:
        data = read(root / editing.SHOTS)
        book = state.load(root / "state.json", root.name)
        status = visual_review.summary(root, data, book, {sid})
        if sid in status["visual_failed"]:
            body.append(f'<p class="warn">画面退回　{escape(status["visual_failed"][sid])}</p>')
        elif sid not in status["visual_pending"]:
            body.append("<p>当前版本画面已复核通过</p>")
    for kind, token in tokens.items():
        if kinds is not None and kind not in kinds:
            continue
        label = {"pick": "选帧", "visual": "画面", "facts": "事实复听"}[kind]
        options = ([(str(n), f"候选 {n}") for n in choices] if kind == "pick"
                   else [("pass", "通过"), ("fail", "退回")])
        body.append(f'<fieldset data-kind="{kind}" data-token="{token}"><label>{label} '
                    '<select><option value="">暂不提交</option>')
        body.extend(f'<option value="{v}">{k}</option>' for v, k in options)
        body.append('</select></label>')
        if kind != "pick":
            body.append('<input placeholder="填写实际复核时间点和依据" aria-label="复核依据">')
        body.append('</fieldset>')
    if not tokens:
        body.append("<p>只读 · 尚无可提交项或已交付</p>")
    return "".join(body) + "</article>"


def build(folder, batch=None, episodes=None, scan=False, cast=False):
    items = orchestrator.select(folder, batch, episodes)
    output = folder / "_review"
    output.mkdir(exist_ok=True)
    body, roots = [], []
    for item in items:
        root = _resolve_episode_dir(folder, item)
        body.append(f'<h2>{escape(item["id"])}　{escape(item.get("title", ""))}</h2>')
        if not (root / editing.SHOTS).is_file():
            body.append("<p>尚未编译</p>")
            continue
        roots.append(root)
        data = read(root / editing.SHOTS)
        facts = data.get("fact_guardrails", {}).get("confirmed_facts", [])
        body.append(f'<details><summary>门店已确认事实与尾卡文案</summary>'
                    f'<p>{escape(" · ".join(map(str, facts)))}</p>'
                    f'<p>尾卡　{escape(str(data.get("tail_subtitle") or "无"))}</p></details>')
        try:
            timeline = editing.current(root, check_duration=False)
        except (KeyError, ValueError, OSError, SystemExit):
            timeline = {}
            body.append("<p>时间线缺失或已过期，以下为听写时间。</p>")
        for shot in data["shots"]:
            try:
                body.append(card(folder, item, root, shot["id"], timeline, scan))
            except (ValueError, KeyError, OSError, SystemExit, StopIteration) as exc:
                body.append(f'<p class="warn">{escape(shot["id"])} 无法载入　{escape(str(exc))}</p>')
    if cast and roots:
        import cast_review
        report = Path(cast_review.build(roots, output)["report"])
        body.insert(0, f'<a href="{escape(report.as_uri())}">打开跨镜角色对照</a>')
    template = Path(__file__).with_name("review_board.html").read_text(encoding="utf8")
    page = output / "index.html"
    page.write_text(template.replace("<!-- CARDS -->", "".join(body)), encoding="utf8")
    return {"page": str(page), "episodes": len(items), "waiting": "review"}


def apply_one(folder, item, row):
    root = _resolve_episode_dir(folder, item)
    with production_guard.episode(root):
        ownership.check(root, required=bool(ownership.mount()))
        ensure_open(root)
        if waiting := gates.waiting(folder, "plan" if item.get("pilot") else "pilot"):
            raise ValueError(waiting)
        record_locked(folder, item, root, row)


def record_locked(folder, item, root, row):
    """调用方先持有单集锁并检查归属、交付状态及适用的企划审批。"""
    sid, kind, decision = row["shot"], row["kind"], row["decision"]
    _, _, _, choices, _, _, _, tokens = snapshot(folder, item, root, sid)
    if row["episode"] != item["id"] or kind not in tokens or tokens[kind] != row["token"]:
        raise ValueError("素材、听写或回执已变，请刷新审阅页")
    if kind == "pick":
        if str(decision) not in {str(n) for n in choices}:
            raise ValueError("无效候选编号")
        frames.pick(root, sid, int(decision))
    else:
        if not isinstance(row.get("note"), str) or not row["note"].strip():
            raise ValueError("缺少实际审阅依据")
        module = visual_review if kind == "visual" else fact_review
        module.record(root, sid, decision, row["note"])


def apply(folder, file):
    request = read(file)
    if request.get("schema") != SCHEMA or not isinstance(request.get("rows"), list):
        raise ValueError("审阅文件格式错误")
    registered = {item["id"]: item for item in orchestrator.select(folder, None, None)}
    applied, skipped, seen = [], [], set()
    for row in request["rows"]:
        try:
            if not isinstance(row, dict):
                raise ValueError("格式错误")
            key = (row["episode"], row["shot"], row["kind"])
            if key in seen or row["episode"] not in registered:
                raise ValueError("重复记录或未知集")
            seen.add(key)
            apply_one(folder, registered[row["episode"]], row)
            applied.append(key)
        except (OSError, KeyError, TypeError, ValueError, SystemExit, StopIteration) as exc:
            skipped.append({"row": row, "reason": str(exc) or "未知镜号"})
    return {"applied": applied, "skipped": skipped, "exit_code": 6 if skipped else 0}
