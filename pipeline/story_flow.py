"""先写故事，再定卡片，再排镜头。episode.json 是唯一可编辑的单集源。"""
from html import escape
from itertools import groupby
from pathlib import Path

import library
import script_v2
from campaign_common import _load_json as read, _locate_store_dir
from store_locator import find_store_dir, write_project_file

PLOT = "01_需求与脚本/文字情节.md"
BEATS = "02_剧情卡/剧情卡.md"
ROLES = "02_剧情卡/角色卡.md"
BOARD = "03_分镜/分镜与对白.md"
PREVIEW = "创作预览.html"
STAGES = [
    {"id": "plot", "name": "文字情节", "outputs": [PLOT], "command": "先写清人物动机、冲突、转折与结局"},
    {"id": "cards", "name": "剧情卡与角色卡", "outputs": [BEATS, ROLES], "command": "在 episode.json 补全 story.roles 和 story.beats"},
    {"id": "board", "name": "分镜与对白", "outputs": [BOARD, PREVIEW], "command": "补全 shots 后执行 python pipeline/aiv.py story EP"},
    {"id": "finish", "name": "视频制作与验收", "outputs": ["06_剪映工程/剧情核对.md", "07_交付/delivery.json"],
     "command": "核对首帧、动作、听写、剪辑和试片成片"},
]
TEXT = ("title", "hook", "plot_summary", "motivation", "conflict", "ending")


def enabled(ep):
    return "story" in ep or "story_id" in ep or ep.get("story_first") is True


def source(key):
    for row in library.load_stories():
        if row["id"] == key:
            return row
    raise ValueError(f"创意库里找不到 story_id {key}")


def require(row, fields, label):
    for k in fields:
        if not isinstance(row.get(k), str) or not row[k].strip():
            raise ValueError(f"{label} 缺少 {k}")


def start(root, key, store, point):
    from orchestrator import save

    if not store or not point:
        raise ValueError("从创意库新建单集须给 --store 和 --point")
    if root.exists() and any(root.iterdir()):
        raise ValueError("目标目录非空，请另选新目录以保留原项目")
    store = store.resolve()
    parent_store = find_store_dir(root.parent)
    if parent_store and parent_store != store:
        raise ValueError("目标目录隶属于另一门店")
    idea = source(key)
    ep = {**{k: idea[k] for k in TEXT}, "schema": script_v2.SCHEMA,
          "episode_id": root.name, "story_id": key, "primary_selling_point": point,
          "narrative_template": "hook_first", "pacing_preset": "ambient_chill",
          "edit_style": "vlog", "planned_duration": 34, "fit_duration": True,
          "cast_ids": [], "story": {"roles": {}, "beats": []}, "shots": []}
    validate(ep, read(store / "store_profile.json"), {})
    root.mkdir(parents=True, exist_ok=True)
    write_project_file(root, store, ep["title"])
    save(root / "episode.json", ep)


def evidence(profile, key):
    point = next((p for p in profile["selling_points"] if p["id"] == key), None)
    if not point or point.get("status") != "confirmed":
        raise ValueError(f"主卖点未确认 {key}")
    photos = {p["id"]: p for p in profile["photos"] if "exclude" not in p.get("usable_as", [])}
    proof = set(point.get("evidence_photos", []))
    proof.update(k for k, p in photos.items() if key in p.get("selling_point_ids", []))
    return point, photos, proof


def validate(ep, profile, actors):
    """Return the last complete stage. Never infer missing cards from finished dialogue."""
    if ep.get("schema") != script_v2.SCHEMA:
        raise ValueError("故事流程须用 episode v2")
    require(ep, TEXT, "文字情节")
    if "story_id" in ep:
        source(ep["story_id"])
    point, photos, proof = evidence(profile, ep.get("primary_selling_point"))
    story = ep.get("story")
    if not isinstance(story, dict):
        raise ValueError("缺少 story 剧情卡和角色卡")
    roles, beats, shots = story.get("roles"), story.get("beats"), ep.get("shots", [])
    if not isinstance(roles, dict) or not isinstance(beats, list) or not isinstance(shots, list):
        raise ValueError("story.roles 应为对象，story.beats 和 shots 应为数组")
    if not roles and not beats and not shots:
        return 1
    if (not roles or len(roles) != len(ep.get("cast_ids", [])) or set(roles) != set(ep.get("cast_ids", []))
            or set(roles) - actors.keys()):
        raise ValueError("角色卡须逐一匹配本集 cast_ids 和门店角色库")
    require(roles, roles, "角色卡表演说明")
    if len(beats) < 3:
        raise ValueError("剧情卡至少写清起因、变化和结局")
    if any(not isinstance(b, dict) for b in [*beats, *shots]):
        raise ValueError("每张剧情卡和分镜必须是对象")
    cards = {}
    seen = set()
    for b in beats:
        require(b, ("id", "title", "change", "kind"), "剧情卡")
        key = b["id"]
        if key in cards or b["kind"] not in ("store", "fantasy"):
            raise ValueError(f"剧情卡编号重复或场景类型错误 {key}")
        cast = b.get("cast")
        if not isinstance(cast, list) or set(cast) - roles.keys() or len(set(cast)) != len(cast):
            raise ValueError(f"剧情卡 {key} 的角色未定义或重复")
        seen.update(cast)
        if b["kind"] == "store":
            if b.get("photo") not in photos:
                raise ValueError(f"剧情卡 {key} 须绑定可用门店实拍")
        elif b.get("photo"):
            raise ValueError(f"幻想剧情卡 {key} 不得借用门店实拍作虚构场景")
        cards[key] = b
    if len({b["change"].strip() for b in beats}) != len(beats):
        raise ValueError("每张剧情卡都要发生新的变化")
    if seen != set(roles):
        raise ValueError("存在未登场的角色卡")
    if not any(b["kind"] == "store" and (not proof or b["photo"] in proof) for b in beats):
        raise ValueError(f"缺少主卖点的门店剧情卡 {point['label']}")
    if not shots:
        return 2
    if [k for k, _ in groupby(s.get("beat_id") for s in shots)] != list(cards):
        raise ValueError("分镜须按顺序覆盖全部剧情卡，检查 beat_id 是否跳过、倒序或遗漏")
    cast_by_beat = {k: set() for k in cards}
    shown = silent_action = False
    for i, s in enumerate(shots, 1):
        label = f"分镜 {i}"
        b = cards[s["beat_id"]]
        require(s, ("purpose", "action", "transition", "shot_type", "camera"), label)
        if s.get("cut_in") not in ("hard", "dissolve"):
            raise ValueError(f"{label} 需指定实际剪辑 cut_in")
        cast = s.get("cast", ep["cast_ids"])
        cast_by_beat[b["id"]].update(cast)
        if cast and not s.get("say"):
            silent_action = True
        if b["kind"] == "fantasy":
            if (s.get("photo") or s.get("point") or s.get("mode", "comfy_t2i") != "comfy_t2i"
                    or s.get("cast_reference")):
                raise ValueError(f"{label} 幻想场景须文生首帧，不得作为门店卖点依据")
        else:
            if s.get("photo") != b["photo"] or s.get("mode", "comfy_i2i") not in ("comfy_i2i", "photo_crop"):
                raise ValueError(f"{label} 须沿用剧情卡的门店实拍")
            if s.get("point") == point["id"]:
                if proof and s["photo"] not in proof:
                    raise ValueError(f"{label} 绑定的照片不能证明主卖点")
                shown = True
        if not s.get("broll"):
            require(s, ("visual_check", "h3_action"), label)
    if any(cast_by_beat[k] != set(b["cast"]) for k, b in cards.items()):
        raise ValueError("分镜出场角色与剧情卡不一致")
    if not shown or not silent_action:
        raise ValueError("需要真实店景里标明主卖点 point 的镜头，以及至少一个靠角色动作推进的无台词镜头")
    return 3


def sheets(root, ep, profile, actors, stage, factor=None):
    """Render readable documents from validated inputs, including timed shots after compile."""
    title = ep["title"]
    story = ep["story"]
    point, photos, _ = evidence(profile, ep["primary_selling_point"])

    def write(name, lines):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n\n".join(line.rstrip() for line in lines) + "\n", encoding="utf-8")

    write(PLOT, [f"# {title}", f"{ep.get('story_id', '原创')}　·　{point['label']}",
                 ep["hook"], ep["plot_summary"], ep["ending"],
                 f"动机　{ep['motivation']}", f"冲突　{ep['conflict']}"])
    if stage < 2:
        return
    cast = [f"# {title} · 角色卡"]
    for cid, part in story["roles"].items():
        actor = actors[cid]
        cast.extend([f"## {actor['name']}　{cid}", part, actor["lock"],
                     actor.get("wardrobe", ""), actor.get("voice_en", "")])
    write(ROLES, cast)
    cards = [f"# {title} · 剧情卡"]
    for b in story["beats"]:
        place = "幻想" if b["kind"] == "fantasy" else b["photo"] + " " + photos[b["photo"]].get("area", "")
        names = "、".join(actors[c]["name"] for c in b["cast"]) or "空镜"
        cards.extend([f"## {b['id']}　{b['title']}", f"{place}　·　{names}", b["change"]])
    write(BEATS, cards)
    if stage < 3:
        return
    board = [f"# {title} · 分镜与对白", "以下为预计入点，尾卡另计。最终以成片时间线和实际听写为准。"]
    opening = ep.get("opening_card") or {}
    t = float(opening.get("duration", .8)) if opening.get("mode") == "prepend" and opening.get("file") else 0
    shot_rows = []
    beats = {b["id"]: b for b in story["beats"]}
    for s in ep["shots"]:
        d = s["seconds"] / (1 if s.get("broll") else factor)
        talk = "　".join(actors[line["speaker_id"]]["name"] + "「" + line["text"] + "」"
                         for line in s["dialogues"]) or "无对白"
        cut = "硬切" if s["cut_in"] == "hard" else "叠化"
        board.extend([f"## {t:.1f}–{t+d:.1f}s　{s['beat_id']} / {s['id']}　{s['purpose']}",
                      f"{s['shot_type']}　·　{cut}　·　{s['transition']}",
                      s.get("visual_check") or s["action"], talk])
        b = beats[s["beat_id"]]
        shot_rows.append((t, t+d, b, s, cut, talk))
        t += d
    write(BOARD, board)
    preview(root, ep, point, shot_rows)


def preview(root, ep, point, rows):
    """Static, portable review page. All authored content is plain text."""
    story = ep["story"]
    cards = "".join(
        f'<li><b>{escape(b["title"])}</b><p>{escape(b["change"])}</p></li>' for b in story["beats"])
    roles = "".join(f'<p>{escape(part)}</p>' for part in story["roles"].values())
    track, shots = [], []
    for i, (start, end, b, s, cut, talk) in enumerate(rows, 1):
        style = "real" if b["kind"] == "store" else "dream"
        track.append(f'<a href="#s{i}" class="{style}" style="flex:{end-start:.4f}">{i}</a>')
        place = "门店" if style == "real" else "幻想"
        shot = escape(s["purpose"])
        check = escape(s.get("visual_check") or s["action"])
        speech = escape(talk) if s["dialogues"] else "无对白"
        shots.append(f"""<article id="s{i}"><aside>{i:02d}　{start:.1f}–{end:.1f}s
          <small>{place} / {escape(b['title'])}</small></aside>
          <div><b>{shot}</b><p>{check}</p><strong>{speech}</strong>
          <small>{cut}　{escape(s['transition'])}　·　{escape(s['shot_type'])}</small></div></article>""")
    template = Path(__file__).with_name("story_preview.html").read_text(encoding="utf-8")
    body = template.format(title=escape(ep["title"]), plot=escape(ep["plot_summary"]), ending=escape(ep["ending"]),
                           point=escape(point["label"]), roles=roles, cards=cards, count=len(rows),
                           silent=sum(not r[3]["dialogues"] for r in rows), track="".join(track),
                           shots="".join(shots), duration=rows[-1][1], tail=escape(ep.get("tail_subtitle") or ""))
    (root / PREVIEW).write_text(body, encoding="utf-8")


def draft(root, ep):
    store = _locate_store_dir(root)
    profile = read(store / "store_profile.json")
    actors = {}
    if isinstance(ep.get("story"), dict) and ep["story"].get("roles"):
        actors = {a["id"]: a for a in read(store / "cast_bible.json")["characters"]}
    stage = validate(ep, profile, actors)
    sheets(root, ep, profile, actors, stage)
    return {"stage": stage, "waiting": "write_cards" if stage == 1 else "write_script",
            "project": str(root), "source": str(root / "episode.json")}


def status(root, ep):
    from campaign import delivery_status
    from editing import check_compilation
    from flow import _generate_status
    from orchestrator import SHOTS

    rows = []
    current = True
    for stage in STAGES:
        paths = [p for p in stage["outputs"] if (root / p).is_file()]
        summary = stage["command"]
        if stage["id"] == "finish":
            result = "missing"
            if current:
                state, summary, _ = _generate_status(root)
                delivery = delivery_status(root)
                if delivery == "delivered":
                    result, summary = "done", "已验收交付"
                elif delivery == "verified":
                    result, summary = "partial", "技术验收通过，待审片"
                elif state != "missing":
                    result = "partial"
        else:
            current = current and len(paths) == len(stage["outputs"])
            if stage["id"] == "cards":
                current = current and bool((ep.get("story") or {}).get("beats"))
            if current and stage["id"] == "board":
                try:
                    check_compilation(root, read(root / SHOTS))
                except (ValueError, OSError, KeyError):
                    current = False
            result = "done" if current else "missing"
            if current:
                summary = "已生成" + stage["name"]
        rows.append({"id": stage["id"], "name": stage["name"], "status": result, "outputs": paths,
                     "summary": summary, "next": stage["command"]})
    return rows


def run(root, args):
    from flow import init_project
    from review_tools import ensure_open

    ensure_open(root)
    if args.from_story:
        start(root, args.from_story, args.store, args.point)
    elif args.store or args.point:
        raise ValueError("--store、--point 仅在 --from-story 新建时使用")
    ep = read(root / "episode.json")
    if not enabled(ep):
        raise ValueError("本集沿用旧流程，请用原命令或新建故事项目")
    if not ep.get("shots"):
        return draft(root, ep)
    result = script_v2.compile_ready(root / "episode.json")
    if result["errors"]:
        return {**result, "exit_code": 5}
    result.update(stage=3, waiting="produce_video")
    if not args.auto:
        return result
    import gates
    import ai_review
    import render_ffmpeg

    data = read(Path(result["shots_json"]))
    if any(s.get("broll") for s in data["shots"]):
        raise ValueError("实拍动效镜头请用批量流程处理")
    waiting = gates.waiting(root, "store")
    if waiting:
        return {"stage": 3, "exit_code": 6, "waiting": waiting}
    init_project(root, title=ep["title"], story_first=True)
    ai_review.process(root, data)
    return {"stage": 4, **render_ffmpeg.produce(root, reuse=True)}
