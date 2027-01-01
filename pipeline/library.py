"""Store-promo inspiration library: validate, search, audit, match, and render the browse page."""

from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import shot_spec
from campaign_common import NARRATIVE_TEMPLATES, PACING_PRESETS

ROOT = Path(__file__).resolve().parents[1]
LIBRARY_DIR = ROOT / "library"
SCHEMA = "ai-video-inspiration/v2"
SCHEMA_V3 = "ai-video-inspiration/v3"
SCHEMAS = {SCHEMA, SCHEMA_V3}
SENTENCE_END = re.compile(r"[。！？]")
ACTIONS = (
    "stories",
    "list",
    "show",
    "search",
    "render",
    "check",
    "preview",
    "import",
    "adapt",
    "audit",
    "match",
)
EDIT_STYLES = {"ambient", "comedy", "vlog", "drama", "product", "promo"}
SELLING_KINDS = {"product_feature", "decision_reason"}
TRACKS = {"promo", "drama_comedy", "sensory"}
STATUSES = {"draft", "verified", "gold", "archived"}
STORY_PATTERNS = {
    "counter_intuitive_hook",   # 反常识提问 / 结论前置
    "budget_value_breakdown",   # 算账拆解 / 价格与决策保障
    "habit_reversal",           # 职业或生活肌肉记忆反差
    "sensory_mystery",          # 感官 / 声画局部猜谜揭晓
    "peer_bet_challenge",       # 同伴打赌 / 反差较劲
    "rookie_vs_veteran",        # 外行好奇提问 vs 懂行老客带路
    "myth_busting",             # 顾虑澄清 / 避坑排雷
    "process_reveal",           # 动线 / 工艺 / 手法可视化展示
    "reluctant_stay",           # 嘴硬赶时间 → 被体验留住（限额）
    "urgent_rescue",            # 突发状况 / 天气 / 加班救场
    "shared_bond",              # 结伴共享 / 送人 / 亲子互动
}
SHOT_LENGTHS = {k: round(v / 24, 4) for k, v in shot_spec.LENGTHS.items()}
BROLL_DEFAULT_SEC = shot_spec.BROLL["seconds"]
MIN_SHOTS = 3
MAX_SHOTS = 9
FORBIDDEN_CLAIMS = (
    "24小时营业",
    "免费停车",
    "全场五折",
    "包治百病",
    "祖传秘方",
    "医保可用",
    "五星级",
    "米其林",
    "充值返现",
    "连锁加盟",
    "全网最低",
    "第一品牌",
    "绝对有效",
    "百分百有效",
    "零差评",
)
ITEM_FIELDS = (
    "schema",
    "id",
    "title",
    "industry",
    "template",
    "core_idea",
    "hook",
    "plot_summary",
    "selling_point_kind",
    "selling_point",
    "selling_point_hint",
    "scene_desc",
    "dialogue_desc",
    "lines_desc",
    "audience",
    "structure",
    "relationship",
    "emotion",
    "ending",
    "difficulty",
    "duration",
    "estimated_shots",
    "pacing_preset",
    "edit_style",
    "tags",
    "cast",
    "shots",
    "scene_needs",
    "adapt_notes",
    "dialogue_preview",
)
ITEM_FIELDS_V3 = (
    "schema",
    "id",
    "title",
    "industry",
    "track",
    "story_pattern",
    "template",
    "hook",
    "plot_summary",
    "selling_point_kind",
    "selling_point",
    "audience",
    "relationship",
    "emotion",
    "ending",
    "difficulty",
    "duration",
    "estimated_shots",
    "pacing_preset",
    "edit_style",
    "tags",
    "cast",
    "shots",
    "scene_needs",
    "adapt_notes",
)
OPTIONAL_ITEM_FIELDS = (
    "track",
    "story_pattern",
    "status",
    "cta_slot",
    "core_idea",
    "selling_point_hint",
    "scene_desc",
    "dialogue_desc",
    "lines_desc",
    "structure",
    "dialogue_preview",
)
SUBMIT_ALLOWED_V2 = set(ITEM_FIELDS) | set(OPTIONAL_ITEM_FIELDS) - {"id"}
SUBMIT_ALLOWED_V3 = set(ITEM_FIELDS_V3) | set(OPTIONAL_ITEM_FIELDS) - {"id"}
CATALOG_FIELDS = (
    "id",
    "title",
    "industry",
    "template",
    "duration",
    "audience",
    "tags",
    "selling_point_kind",
    "core_idea",
    "selling_point",
)
ID_RE = re.compile(r"insp_(?:0[1-9]|[1-9][0-9]+)")
BATCH_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}")
WORD_RE = re.compile(r"[\w\u4e00-\u9fff]+")

# AI 生成画面易出现乱码或穿帮的高危道具（忽略显式避开/不出现的否定语境）
AI_PROP_TERMS = (
    "手机屏幕",
    "亮屏",
    "电脑",
    "PPT",
    "生产日期",
    "日期标签",
    "日期位置",
    "包装日期",
    "价目表",
    "胎压表",
    "气压表",
    "读数",
    "仪表盘",
    "仪表",
    "故障灯",
    "提示灯",
    "二维码",
    "色卡",
    "备忘录",
    "投影幕",
)
MATCH_STOP_GRAMS = {
    "可以", "一个", "没有", "这里", "什么", "自己", "已经", "不是", "还是",
    "我们", "你们", "他们", "这个", "那个", "一下", "一样", "如果", "因为",
    "所以", "或者", "以及", "通过", "使用", "进行", "提供", "门店", "客人",
    "顾客", "体验", "过程", "服务", "空间", "环境", "位置", "区域", "实拍",
}
AI_PROP_NEGATIONS = ("不出现", "避开", "裁去", "无", "不拍", "收进", "按灭", "不看", "不要")
FLAT_SHOT_TYPES = {"中景", "近景", "中近景", "半身", "胸像", "medium shot", "medium close-up", "medium two-shot"}
DYNAMIC_SHOT_HINTS = ("特写", "全景", "远景", "过肩", "俯拍", "低角", "仰拍", "close-up", "wide", "overhead", "low-angle")
DECISION_REASON_HINTS = ("价格", "两百", "随时退", "团购", "过期", "送", "预约", "优惠", "性价比", "下班", "不贵", "值", "退", "券")


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{path.name} 第 {exc.lineno} 行第 {exc.colno} 列 JSON 无效"
        ) from exc


def serialize(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _speech_chars(text: str) -> int:
    return len(re.sub(r"[^\w]", "", str(text or "")))


def infer_track(item: dict) -> str:
    explicit = item.get("track")
    if explicit in TRACKS:
        return explicit
    shots = item.get("shots") or []
    style = item.get("edit_style")
    if style == "promo":
        return "promo"
    if len(shots) >= 6 and (
        item.get("selling_point_kind") == "decision_reason" or item.get("cta_slot")
    ):
        return "promo"
    no_talk = sum(not (s.get("say") or []) for s in shots)
    empty_cast = sum(not (s.get("cast") or []) for s in shots)
    if (style == "ambient" or item.get("template") == "ambient_showcase") and (
        no_talk >= 1 or empty_cast >= 1
    ):
        return "sensory"
    return "drama_comedy"


def infer_pattern(item: dict) -> str:
    """返回标准母题标签；未显式填写时基于标题/钩子/情节/台词做规则推断。"""
    explicit = item.get("story_pattern")
    if explicit in STORY_PATTERNS:
        return explicit
    lines = " ".join(
        str(line[1])
        for s in (item.get("shots") or [])
        if isinstance(s, dict)
        for line in (s.get("say") or [])
        if isinstance(line, list) and len(line) >= 2
    )
    blob = " ".join(
        str(item.get(k) or "")
        for k in ("title", "hook", "plot_summary", "structure", "ending", "dialogue_preview", "core_idea")
    ) + " " + lines
    if not blob.strip():
        return "general"

    # 1. 嘴硬赶时间 → 留下来（库内最高频同构套路）
    rush_cues = ("十分钟就走", "坐一分钟", "练十分钟", "雨小一点就走", "打包", "赶时间", "赶下一班",
                 "还赶得上", "出来我们就走", "放下就出门", "不想走", "舍不得走", "只停一下", "只坐一分钟")
    stay_cues = ("再待会儿", "再坐会儿", "等雨停", "坐下吃完", "再来一组", "留够", "听着",
                 "先歇一会儿", "不出门", "下次还来", "不想走", "舍不得走", "不再看时间", "多留")
    if any(c in blob for c in rush_cues) and any(c in blob for c in stay_cues):
        return "reluctant_stay"

    # 2. 习惯动作反差
    if any(c in blob for c in ("划不动", "往上滑", "给毛巾开会", "散会", "找口袋", "条件反射", "习惯动作", "职业惯性")):
        return "habit_reversal"

    # 3. 声画/感官猜谜
    if any(c in blob for c in ("会游泳", "猜谜", "谜底", "声源", "声音转场", "出炉那一声", "亮斑")):
        return "sensory_mystery"

    # 4. 打赌较劲
    if any(c in blob for c in ("打赌", "赌约", "三分钟你就跑", "较劲", "争抢", "拌嘴", "起哄")):
        return "peer_bet_challenge"

    # 5. 算账 / 决策理由 / 性价比
    if any(c in blob for c in ("两百多", "贵不贵", "随时退", "团购", "性价比", "值在哪", "券快过期", "废了", "预算")):
        return "budget_value_breakdown"

    # 6. 反常识提问 / 结论前置
    if any(c in blob for c in ("为什么说", "居然", "其实不是", "颠覆", "反常识", "真能")):
        return "counter_intuitive_hook"

    # 7. 顾虑澄清 / 避坑防备
    if any(c in blob for c in ("推销", "办卡", "别剪太短", "别换件", "先不报名", "先不决定", "先看看再决定",
                               "先讲完", "防备", "顾虑", "疑虑", "严重吗", "日期怎么看", "改主意")):
        return "myth_busting"

    # 8. 外行提问 + 老客带路
    if any(c in blob for c in ("外星", "地球的云", "第一次来", "认门", "外行", "从这儿进")):
        return "rookie_vs_veteran"

    # 9. 突发状况 / 天气 / 加班救场
    if any(c in blob for c in ("雨夜", "买瓶水", "伞在这边", "急着", "加班后的第一口", "临时")):
        return "urgent_rescue"

    # 10. 结伴共享 / 亲子手足
    if any(c in blob for c in ("闺蜜", "手足", "姐弟", "兄弟", "小朋友", "孩子", "共享", "陪着")):
        return "shared_bond"

    # 11. 工艺/流程/动线展示
    if any(c in blob for c in ("纠正站姿", "看底色", "看进度", "复诊", "动线", "流程", "拆慢")):
        return "process_reveal"

    return "general"


def item_status(item: dict) -> str:
    return item.get("status") if item.get("status") in STATUSES else "verified"


def _shot_raw_seconds(shot: dict, default_sec: float) -> float:
    if shot.get("broll"):
        return BROLL_DEFAULT_SEC
    if isinstance(shot.get("frames"), int) and shot["frames"] > 0:
        return round(shot["frames"] / 24.0, 4)
    length = shot.get("length")
    if length in SHOT_LENGTHS:
        return SHOT_LENGTHS[length]
    return default_sec


def _default_shot_seconds(item: dict) -> float:
    from storyboard import DEFAULT_H3_SPEC

    if infer_track(item) == "promo" or item.get("edit_style") == "promo" or len(item.get("shots") or []) >= 6:
        return SHOT_LENGTHS["mid"]
    return DEFAULT_H3_SPEC["seconds"]


def _detect_ai_props(item: dict) -> list[str]:
    hits = []
    for shot in item.get("shots") or []:
        text = " ".join(str(shot.get(k) or "") for k in ("scene", "scene_desc", "action"))
        for term in AI_PROP_TERMS:
            idx = text.find(term)
            if idx == -1:
                continue
            window = text[max(0, idx - 6): idx]
            if any(neg in window for neg in AI_PROP_NEGATIONS):
                continue
            if term not in hits:
                hits.append(term)
    return hits


def quality_metrics(item: dict) -> dict:
    """计算单条灵感的客观可拍性与内容密度指标（不修改条目）。"""
    shots = item.get("shots") or []
    duration = float(item.get("duration") or 30)
    default_sec = _default_shot_seconds(item)
    total_chars = 0
    r_h3_06_shots = []
    multi_cast = 0
    empty_cast = 0
    no_dialogue = 0
    broll_count = 0
    actors = set()
    shot_types = []
    cameras = []

    for s in shots:
        cast = s.get("cast") or []
        say = s.get("say") or []
        actors.update(cast)
        if len(cast) > 1:
            multi_cast += 1
        elif not cast:
            empty_cast += 1
        if not say:
            no_dialogue += 1
        if s.get("broll") or (not cast and not say):
            broll_count += 1
        shot_chars = sum(_speech_chars(line[1]) for line in say if isinstance(line, list) and len(line) >= 2)
        total_chars += shot_chars
        sec = _shot_raw_seconds(s, default_sec)
        if sec >= 8.0 and len(say) == 1 and 1 <= shot_chars <= 6:
            r_h3_06_shots.append(s.get("id", ""))
        st = str(s.get("shot_type") or "").strip()
        cam = str(s.get("camera") or "").strip()
        if st:
            shot_types.append(st)
        if cam:
            cameras.append(cam)

    cps = round(total_chars / duration, 2) if duration > 0 else 0.0
    ai_props = _detect_ai_props(item)
    has_dynamic_shot = any(any(h in st.lower() for h in DYNAMIC_SHOT_HINTS) for st in shot_types)
    static_ratio = sum("固定" in c or "static" in c.lower() or "locked" in c.lower() for c in cameras) / max(1, len(cameras))
    flat_visuals = len(shots) >= 3 and not has_dynamic_shot and (
        all(st in FLAT_SHOT_TYPES for st in shot_types) and static_ratio >= 0.65
    )

    track = infer_track(item)
    pattern = infer_pattern(item)
    warnings = []
    if track == "promo" and cps < 2.5:
        warnings.append(f"promo 赛道台词密度偏低（{cps} 字/秒，建议 ≥2.5 字/秒、30 秒约 90～120 字）")
    elif track == "drama_comedy" and cps < 1.2:
        warnings.append(f"台词密度偏低（{cps} 字/秒，全片仅 {total_chars} 字），建议扩充对白或切短镜头")
    elif track == "sensory" and cps < 0.8 and broll_count == 0:
        warnings.append("低台词感官稿缺少空镜或 B-roll 细节镜头支撑画面节奏")

    if len(shots) >= 3 and multi_cast > max(1, len(shots) // 2):
        warnings.append(f"多人同框占比偏高（{multi_cast}/{len(shots)} 镜），建议改单人反打或加空镜以降低 H3 返工")
    if r_h3_06_shots:
        warnings.append(f"10 秒长镜单短句触犯 R-H3-06 复读风险（{', '.join(r_h3_06_shots)}），建议补第二句或缩短镜长")
    if ai_props:
        warnings.append(f"镜头含 AI 易糊/易乱码道具（{'、'.join(ai_props)}），落地前须避开画面文字或改实拍")
    if flat_visuals:
        warnings.append("景别与运镜偏单一（缺乏特写/全景或运动镜头），建议增加视觉变化")
    if track == "promo" and not item.get("cta_slot") and item.get("selling_point_kind") != "decision_reason":
        warnings.append("promo 赛道建议补充 cta_slot 或明确决策理由（decision_reason）")

    return {
        "track": track,
        "story_pattern": pattern,
        "status": item_status(item),
        "shot_count": len(shots),
        "total_chars": total_chars,
        "chars_per_sec": cps,
        "multi_cast_shots": multi_cast,
        "empty_cast_shots": empty_cast,
        "no_dialogue_shots": no_dialogue,
        "broll_shots": broll_count,
        "solo": len(actors) == 1,
        "no_multi_cast": multi_cast == 0,
        "r_h3_06_shots": r_h3_06_shots,
        "ai_prop_hits": ai_props,
        "flat_visuals": flat_visuals,
        "warnings": warnings,
    }


def _derived_core_idea(item: dict) -> str:
    if _text(item.get("core_idea")):
        return item["core_idea"].strip()
    hook = str(item.get("hook") or "").strip().rstrip("。！？")
    plot = str(item.get("plot_summary") or "").strip()
    if hook and plot:
        end = "" if plot[-1] in "。！？" else "。"
        return f"{hook}。{plot}{end}"
    return (plot or hook or item.get("title", "")).rstrip("。！？") + "。"


def _derived_dialogue_preview(item: dict) -> str:
    if _text(item.get("dialogue_preview")):
        return item["dialogue_preview"].strip()
    lines = [
        line[1].strip()
        for s in item.get("shots") or []
        for line in s.get("say") or []
        if isinstance(line, list) and len(line) >= 2 and _text(line[1])
    ]
    return " / ".join(lines[:3]) if lines else "无对白"


def validate_item(item: dict, filename: str) -> None:
    if not isinstance(item, dict):
        raise ValueError(f"{filename} 应为单条 JSON 对象")
    schema = item.get("schema")
    if schema not in SCHEMAS:
        raise ValueError(f"{filename} schema 无效")
    is_v3 = schema == SCHEMA_V3
    required_fields = ITEM_FIELDS_V3 if is_v3 else ITEM_FIELDS
    missing = [key for key in required_fields if key not in item]
    if missing:
        raise ValueError(f"{filename} 缺少 {', '.join(missing)}")

    non_text = {"duration", "estimated_shots", "tags", "scene_needs", "cast", "shots"}
    for key in set(required_fields) - non_text:
        if not _text(item[key]):
            raise ValueError(f"{filename} {key} 应是非空文本")
    for key in ("cta_slot", "core_idea", "selling_point_hint", "scene_desc", "dialogue_desc", "lines_desc", "structure", "dialogue_preview"):
        if key in item and not _text(item[key]):
            raise ValueError(f"{filename} {key} 应是非空文本")

    if "origin" in item:
        origin = item["origin"]
        if not isinstance(origin, dict) or not all(
            isinstance(origin.get(k), str) and BATCH_RE.fullmatch(origin[k])
            for k in ("source", "batch_id")
        ):
            raise ValueError(f"{filename} 来源或批号无效")
    if "track" in item and item["track"] not in TRACKS:
        raise ValueError(f"{item['id']} 赛道 track 无效，可选 {sorted(TRACKS)}")
    if "story_pattern" in item and item["story_pattern"] not in STORY_PATTERNS:
        raise ValueError(f"{item['id']} 母题 story_pattern 无效，可选 {sorted(STORY_PATTERNS)}")
    if "status" in item and item["status"] not in STATUSES:
        raise ValueError(f"{item['id']} 状态 status 无效，可选 {sorted(STATUSES)}")

    if not is_v3 or "core_idea" in item:
        idea = item["core_idea"].strip()
        sentences = [part for part in SENTENCE_END.split(idea) if part.strip()]
        if (
            not 1 <= len(sentences) <= 2
            or not SENTENCE_END.search(idea)
            or idea[-1] not in "。！？"
        ):
            raise ValueError(f"{item['id']} 核心思路须为一到两句完整的话")

    if not ID_RE.fullmatch(item["id"]):
        raise ValueError(f"{filename} 创意 ID 不合法")
    if Path(filename).stem != item["id"]:
        raise ValueError(f"{filename} 与 id {item['id']} 不一致")
    if item["industry"] != item["industry"].strip():
        raise ValueError(f"{filename} 行业名称有多余空白")
    if item["template"] not in NARRATIVE_TEMPLATES:
        raise ValueError(f"{item['id']} 模板无效")
    if item["selling_point_kind"] not in SELLING_KINDS:
        raise ValueError(f"{item['id']} 卖点类型无效")
    if item["pacing_preset"] not in PACING_PRESETS:
        raise ValueError(f"{item['id']} 节奏档无效")
    if item["edit_style"] not in EDIT_STYLES:
        raise ValueError(f"{item['id']} 剪辑风格无效")
    duration = item["duration"]
    if type(duration) not in (int, float) or not 25 <= duration <= 45:
        raise ValueError(f"{item['id']} 时长超范围")
    for key in ("tags", "scene_needs"):
        if (
            not isinstance(item[key], list)
            or not item[key]
            or not all(map(_text, item[key]))
        ):
            raise ValueError(f"{filename} {key} 需要非空文本列表")

    cast = item["cast"]
    if not isinstance(cast, list) or not 1 <= len(cast) <= 3:
        raise ValueError(f"{item['id']} 角色数量须为 1～3")
    cast_required = ("id", "name", "role", "description") if is_v3 else ("id", "name", "role", "personality", "speech", "description")
    cast_ids = []
    for person in cast:
        for key in cast_required:
            if not isinstance(person, dict) or not _text(person.get(key)):
                raise ValueError(f"{item['id']} 角色缺少 {key}")
        if person["id"] in cast_ids:
            raise ValueError(f"{item['id']} 角色 ID 重复")
        cast_ids.append(person["id"])

    shots = item["shots"]
    if not isinstance(shots, list) or not MIN_SHOTS <= len(shots) <= MAX_SHOTS:
        raise ValueError(f"{item['id']} 分镜数量须为 {MIN_SHOTS}～{MAX_SHOTS}")
    if type(item["estimated_shots"]) is not int or item["estimated_shots"] != len(shots):
        raise ValueError(f"{filename} estimated_shots 与实际镜数不符")

    shot_required = (
        ("id", "purpose", "scene", "shot_type", "camera", "action")
        if is_v3
        else ("id", "purpose", "scene", "scene_desc", "shot_type", "camera", "action", "line_desc")
    )
    shot_ids = set()
    spoken = False
    for shot in shots:
        for key in shot_required:
            if not isinstance(shot, dict) or not _text(shot.get(key)):
                raise ValueError(f"{item['id']} 分镜缺少 {key}")
        if shot["id"] in shot_ids:
            raise ValueError(f"{item['id']} 分镜 ID 重复")
        shot_ids.add(shot["id"])
        if "length" in shot and shot["length"] not in SHOT_LENGTHS:
            raise ValueError(f"{item['id']} {shot['id']} length 无效，可选 {sorted(SHOT_LENGTHS)}")
        if "frames" in shot and (type(shot["frames"]) is not int or shot["frames"] <= 0 or shot["frames"] % 17 != 5):
            raise ValueError(f"{item['id']} {shot['id']} frames 须落在 17k+5 网格")
        if "broll" in shot and type(shot["broll"]) is not bool:
            raise ValueError(f"{item['id']} {shot['id']} broll 须为布尔值")

        present = shot.get("cast")
        lines = shot.get("say")
        if not isinstance(present, list) or not isinstance(lines, list):
            raise ValueError(f"{item['id']} {shot['id']} 出场或对白格式无效")
        if (
            not all(map(_text, present))
            or len(set(present)) != len(present)
            or set(present) - set(cast_ids)
        ):
            raise ValueError(f"{item['id']} {shot['id']} 出场角色重复或未登记")
        if shot.get("broll") and (present or lines):
            raise ValueError(f"{item['id']} {shot['id']} 实拍空镜 broll 不得含角色或对白")
        if len(lines) > 2:
            raise ValueError(f"{item['id']} {shot['id']} 每镜至多两句")
        for line in lines:
            if (
                not isinstance(line, list)
                or len(line) not in (2, 3)
                or not all(map(_text, line))
            ):
                raise ValueError(f"{item['id']} {shot['id']} 对白格式无效")
            if line[0] not in present:
                raise ValueError(f"{item['id']} {shot['id']} 说话人不在本镜出场名单")
            spoken = True
    if not spoken:
        raise ValueError(f"{item['id']} 至少要有一句角色对话")
    blob = re.sub(r"\s+", "", json.dumps(item, ensure_ascii=False))
    hit = next((word for word in FORBIDDEN_CLAIMS if word in blob), None)
    if hit:
        raise ValueError(f"{item['id']} 含禁说口径：{hit}")


def load_items(folder: Path | None = None) -> list[dict]:
    folder = Path(folder or LIBRARY_DIR)
    items_dir = folder / "items"
    if not items_dir.is_dir():
        raise ValueError(f"灵感库目录不存在: {items_dir}")
    items = []
    seen = set()
    for path in sorted(items_dir.glob("*.json")):
        item = _read_json(path)
        validate_item(item, path.name)
        if item["id"] in seen:
            raise ValueError(f"重复的创意 ID {item['id']}")
        seen.add(item["id"])
        items.append(item)
    return sorted(items, key=lambda row: (len(row["id"]), row["id"]))


def validate_library(
    items: list[dict] | None = None, folder: Path | None = None
) -> list[dict]:
    if items is None:
        return load_items(folder)
    rows = list(items)
    for item in rows:
        validate_item(
            item, f"{item.get('id')}.json" if isinstance(item, dict) else "item"
        )
    if len({item["id"] for item in rows}) != len(rows):
        raise ValueError("重复的创意 ID")
    return rows


def catalog_rows(items: list[dict]) -> list[dict]:
    rows = []
    for item in items:
        qm = quality_metrics(item)
        row = {key: item[key] for key in (*CATALOG_FIELDS, "origin") if key in item}
        row.setdefault("core_idea", _derived_core_idea(item))
        row.update(
            {
                "schema": item["schema"],
                "track": qm["track"],
                "story_pattern": qm["story_pattern"],
                "status": qm["status"],
                "edit_style": item["edit_style"],
                "estimated_shots": qm["shot_count"],
                "multi_cast_shots": qm["multi_cast_shots"],
                "chars_per_sec": qm["chars_per_sec"],
                "solo": qm["solo"],
                "has_broll": qm["broll_shots"] > 0,
            }
        )
        rows.append(row)
    return rows


def _filter_items(
    items: list[dict],
    *,
    industry=None,
    template=None,
    track=None,
    selling_kind=None,
    edit_style=None,
    solo=False,
    status=None,
    include_archived=False,
) -> list[dict]:
    if template and template not in NARRATIVE_TEMPLATES:
        raise ValueError(f"模板无效: {template}")
    if track and track not in TRACKS:
        raise ValueError(f"赛道无效: {track}")
    if selling_kind and selling_kind not in SELLING_KINDS:
        raise ValueError(f"卖点类型无效: {selling_kind}")
    if edit_style and edit_style not in EDIT_STYLES:
        raise ValueError(f"剪辑风格无效: {edit_style}")
    if status and status not in STATUSES:
        raise ValueError(f"状态无效: {status}")

    out = []
    for item in items:
        st = item_status(item)
        if not include_archived and not status and st == "archived":
            continue
        if status and st != status:
            continue
        if industry and item["industry"] != industry:
            continue
        if template and item["template"] != template:
            continue
        if selling_kind and item["selling_point_kind"] != selling_kind:
            continue
        if edit_style and item["edit_style"] != edit_style:
            continue
        qm = quality_metrics(item)
        if track and qm["track"] != track:
            continue
        if solo and not qm["no_multi_cast"]:
            continue
        out.append(item)
    return out


def list_items(
    industry=None,
    template=None,
    folder: Path | None = None,
    *,
    track=None,
    selling_kind=None,
    edit_style=None,
    solo=False,
    status=None,
    include_archived=False,
) -> list[dict]:
    items = validate_library(folder=folder)
    filtered = _filter_items(
        items,
        industry=industry,
        template=template,
        track=track,
        selling_kind=selling_kind,
        edit_style=edit_style,
        solo=solo,
        status=status,
        include_archived=include_archived,
    )
    return catalog_rows(filtered)


def show_item(item_id: str, folder: Path | None = None) -> dict:
    items = validate_library(folder=folder)
    for item in items:
        if item["id"] == item_id:
            return item
    raise ValueError(f"找不到灵感 {item_id}")


def search_items(
    query: str,
    folder: Path | None = None,
    industry=None,
    template=None,
    *,
    track=None,
    selling_kind=None,
    edit_style=None,
    solo=False,
    status=None,
    include_archived=False,
) -> list[dict]:
    query = (query or "").strip()
    if not query:
        raise ValueError("搜索词不能为空")
    filtered = _filter_items(
        load_items(folder),
        industry=industry,
        template=template,
        track=track,
        selling_kind=selling_kind,
        edit_style=edit_style,
        solo=solo,
        status=status,
        include_archived=include_archived,
    )
    needle = query.casefold()
    return catalog_rows(
        [
            item
            for item in filtered
            if needle in json.dumps(item, ensure_ascii=False).casefold()
        ]
    )


def adapt(item: dict) -> dict:
    """Planning hints only. Store evidence, cast IDs, scoring and approvals remain local."""
    from duration import fit
    from jy_rounds import preset

    default_sec = _default_shot_seconds(item)
    shots = item["shots"]
    broll_sec = sum(BROLL_DEFAULT_SEC for s in shots if s.get("broll"))
    h3_raw = sum(_shot_raw_seconds(s, default_sec) for s in shots if not s.get("broll"))
    speed = PACING_PRESETS[item["pacing_preset"]]["factor"]
    tail = preset(item["edit_style"])["tail"]
    opening = 0.8 if (infer_track(item) == "promo" or item.get("edit_style") == "promo") and item["template"] == "storefront_progressive" else 0
    fixed = tail + opening + broll_sec
    proposal = fit(h3_raw, fixed, item["duration"]) if h3_raw > 0 else {
        "factor": 1.0,
        "seconds": round(fixed, 3),
        "delta_sec": round(fixed - item["duration"], 3),
    }
    qm = quality_metrics(item)
    return {
        "inspiration_id": item["id"],
        "title": item["title"],
        "industry": item["industry"],
        "track": qm["track"],
        "story_pattern": qm["story_pattern"],
        "status": qm["status"],
        "scene_needs": item["scene_needs"],
        "selling_point": item["selling_point"],
        "selling_point_hint": item.get("selling_point_hint", item["selling_point"]),
        "core_idea": _derived_core_idea(item),
        "adapt_notes": item["adapt_notes"],
        "multi_cast_shots": [s["id"] for s in shots if len(s["cast"]) > 1],
        "broll_shots": [s["id"] for s in shots if s.get("broll")],
        "target_sec": item["duration"],
        "assumptions": {
            "shot_sec": default_sec,
            "tail_sec": tail,
            "opening_sec": opening,
            "broll_sec": broll_sec,
        },
        "preset_sec": round(h3_raw / speed + fixed, 3),
        "same_shots": proposal,
        "review_shot_count": abs(proposal["delta_sec"]) > 1,
        "chars_per_sec": qm["chars_per_sec"],
        "quality_warnings": qm["warnings"],
    }


def audit(items: list[dict]) -> dict:
    """只读统计，供收稿人判断是否需要改写，不代表已审查事实或画面。"""
    from duration import fit

    shots = [shot for item in items for shot in item["shots"]]
    timing = []
    metrics = [(item, quality_metrics(item)) for item in items]
    for item, qm in metrics:
        plan = adapt(item)
        if not plan["review_shot_count"]:
            continue
        spec = plan["assumptions"]
        h3_shots = [s for s in item["shots"] if not s.get("broll")]
        avg_h3 = (
            sum(_shot_raw_seconds(s, spec["shot_sec"]) for s in h3_shots) / len(h3_shots)
            if h3_shots
            else spec["shot_sec"]
        )
        fixed_extra = spec["tail_sec"] + spec["opening_sec"] + spec["broll_sec"]
        broll_n = len(item["shots"]) - len(h3_shots)
        count = len(item["shots"])
        choices = []
        for n in range(max(MIN_SHOTS, broll_n + 1), MAX_SHOTS + 1):
            fitted = fit((n - broll_n) * avg_h3, fixed_extra, item["duration"])
            if abs(fitted["delta_sec"]) <= 1:
                choices.append(n)
        timing.append(
            {
                "id": item["id"],
                "shots": count,
                "target_sec": item["duration"],
                "delta_sec": plan["same_shots"]["delta_sec"],
                "suggested_shots": min(choices, key=lambda n: abs(n - count), default=None),
            }
        )
    avg_cps = round(sum(qm["chars_per_sec"] for _, qm in metrics) / len(metrics), 2) if metrics else 0.0
    return {
        "count": len(items),
        "sources": dict(Counter(i.get("origin", {}).get("source", "未标注") for i in items)),
        "templates": dict(Counter(i["template"] for i in items)),
        "tracks": dict(Counter(qm["track"] for _, qm in metrics)),
        "patterns": dict(Counter(qm["story_pattern"] for _, qm in metrics)),
        "selling_kinds": dict(Counter(i["selling_point_kind"] for i in items)),
        "statuses": dict(Counter(qm["status"] for _, qm in metrics)),
        "shots": len(shots),
        "multi_cast_shots": sum(len(s["cast"]) > 1 for s in shots),
        "empty_cast_shots": sum(not s["cast"] for s in shots),
        "no_dialogue_shots": sum(not s["say"] for s in shots),
        "broll_shots": sum(qm["broll_shots"] for _, qm in metrics),
        "solo_ids": [item["id"] for item, qm in metrics if qm["solo"]],
        "no_multi_cast_ids": [item["id"] for item, qm in metrics if qm["no_multi_cast"]],
        "avg_chars_per_sec": avg_cps,
        "low_density_ids": [
            item["id"]
            for item, qm in metrics
            if (qm["track"] == "promo" and qm["chars_per_sec"] < 2.5)
            or (qm["track"] == "drama_comedy" and qm["chars_per_sec"] < 1.2)
        ],
        "r_h3_06_risk_ids": [item["id"] for item, qm in metrics if qm["r_h3_06_shots"]],
        "ai_prop_risk_ids": [item["id"] for item, qm in metrics if qm["ai_prop_hits"]],
        "flat_camera_ids": [item["id"] for item, qm in metrics if qm["flat_visuals"]],
        "timing_review": timing,
    }


def _bigrams(text: str) -> set[str]:
    clean = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", str(text or "").lower())
    if len(clean) < 2:
        return {clean} if clean else set()
    return {
        clean[i: i + 2]
        for i in range(len(clean) - 1)
        if clean[i: i + 2] not in MATCH_STOP_GRAMS
    }


def _match_strength(a: set[str], b: set[str]) -> float:
    hits = len(a & b)
    if hits == 0:
        return 0.0
    # 兼容短卖点标签（如“桑拿汗蒸”“两百多”）与长场景描述
    denom = min(len(a), len(b), 8)
    return round(min(1.0, hits / max(1, denom)), 3)


def match_store(
    store_path: Path,
    *,
    folder: Path | None = None,
    industry: str | None = None,
    track: str | None = None,
    selling_kind: str | None = None,
    solo: bool = False,
    limit: int = 15,
) -> dict:
    """根据门店已确认卖点与实拍素材，跨行业推荐可直接改写的高性价比灵感。"""
    store_dir = Path(store_path).resolve()
    profile_path = store_dir / "store_profile.json" if store_dir.is_dir() else store_dir
    if not profile_path.is_file():
        raise ValueError(f"找不到门店档案 {profile_path}")
    profile = _read_json(profile_path)
    store_industry = (industry or profile.get("industry") or "").strip()
    confirmed = [
        p for p in (profile.get("selling_points") or [])
        if isinstance(p, dict) and p.get("status") == "confirmed"
    ]
    usable_photos = [
        p for p in (profile.get("photos") or [])
        if isinstance(p, dict) and "exclude" not in (p.get("usable_as") or [])
    ]
    forbidden = [
        str(x).strip()
        for x in ((profile.get("fact_guardrails") or {}).get("forbidden_claims") or [])
        if str(x).strip()
    ]

    photo_tokens = {
        p["id"]: _bigrams(
            " ".join(
                [
                    str(p.get("area") or ""),
                    str(p.get("description") or ""),
                    " ".join(str(x) for x in (p.get("visible_objects") or [])),
                    " ".join(str(x) for x in (p.get("visual_anchors") or [])),
                ]
            )
        )
        for p in usable_photos
        if p.get("id")
    }
    point_tokens = {}
    store_has_decision = False
    for p in confirmed:
        label = " ".join(str(p.get(k) or "") for k in ("label", "detail"))
        point_tokens[p["id"]] = _bigrams(label)
        if p.get("type") == "decision_reason" or any(h in label for h in DECISION_REASON_HINTS):
            store_has_decision = True

    candidates = _filter_items(
        load_items(folder),
        track=track,
        selling_kind=selling_kind,
        solo=solo,
        include_archived=False,
    )
    scored = []
    for item in candidates:
        qm = quality_metrics(item)
        plan = adapt(item)
        blob = json.dumps(item, ensure_ascii=False)
        hits_forbidden = [w for w in forbidden if w in blob]

        # 1. 实拍场景匹配（30 分）
        need_grams = _bigrams(
            " ".join(item.get("scene_needs") or [])
            + " "
            + " ".join(f"{s['scene']} {s.get('scene_desc', '')}" for s in item["shots"])
        )
        matched_photos = sorted(
            [
                (pid, _match_strength(need_grams, grams))
                for pid, grams in photo_tokens.items()
                if len(need_grams & grams) >= 1 and _match_strength(need_grams, grams) >= 0.125
            ],
            key=lambda x: (-x[1], x[0]),
        )
        scene_score = min(30.0, round(sum(r for _, r in matched_photos[:3]) * 18.0, 1))

        # 2. 卖点匹配（25 分）
        sp_grams = _bigrams(
            f"{item['title']} {item['selling_point']} {item.get('selling_point_hint', '')} {' '.join(item.get('tags') or [])}"
        )
        matched_points = sorted(
            [
                (pid, _match_strength(sp_grams, grams))
                for pid, grams in point_tokens.items()
                if len(sp_grams & grams) >= 1 and _match_strength(sp_grams, grams) >= 0.15
            ],
            key=lambda x: (-x[1], x[0]),
        )
        sp_score = min(20.0, round(sum(r for _, r in matched_points[:2]) * 16.0, 1))
        if item["selling_point_kind"] == "decision_reason" and store_has_decision:
            sp_score = min(25.0, sp_score + 6.0)
        elif item["selling_point_kind"] == "product_feature" and confirmed:
            sp_score = min(25.0, sp_score + 3.0)

        # 3. 单卡可拍性与制作稳健度（25 分）
        prod_score = 25.0
        multi_ratio = qm["multi_cast_shots"] / max(1, qm["shot_count"])
        prod_score -= round(multi_ratio * 10.0, 1)
        if plan["review_shot_count"]:
            prod_score -= 4.0
        if qm["r_h3_06_shots"]:
            prod_score -= 4.0
        if qm["ai_prop_hits"]:
            prod_score -= 4.0
        if qm["flat_visuals"]:
            prod_score -= 3.0
        if qm["broll_shots"] > 0:
            prod_score = min(25.0, prod_score + 2.0)
        prod_score = max(0.0, round(prod_score, 1))

        # 4. 密度与等级分（15 分）
        quality_score = 0.0
        if qm["status"] == "gold":
            quality_score += 5.0
        elif qm["status"] == "verified":
            quality_score += 2.0
        if qm["track"] == "promo":
            quality_score += min(7.0, round(qm["chars_per_sec"] * 2.0, 1))
        elif qm["track"] == "sensory":
            quality_score += 6.0 if qm["broll_shots"] > 0 else 2.0
        else:
            quality_score += min(7.0, round(qm["chars_per_sec"] * 3.0, 1))
        if item.get("cta_slot") or item["selling_point_kind"] == "decision_reason":
            quality_score += 3.0
        quality_score = min(15.0, round(quality_score, 1))

        # 5. 同行业亲和度（5 分；特意压低权重，鼓励跨行业优质结构迁移）
        same_industry = bool(store_industry and (store_industry in item["industry"] or item["industry"] in store_industry))
        industry_score = 5.0 if same_industry else 0.0

        total = round(scene_score + sp_score + prod_score + quality_score + industry_score - (30.0 if hits_forbidden else 0.0), 1)
        scored.append(
            {
                "inspiration_id": item["id"],
                "title": item["title"],
                "industry": item["industry"],
                "cross_industry": not same_industry,
                "track": qm["track"],
                "story_pattern": qm["story_pattern"],
                "status": qm["status"],
                "template": item["template"],
                "edit_style": item["edit_style"],
                "duration": item["duration"],
                "estimated_shots": qm["shot_count"],
                "chars_per_sec": qm["chars_per_sec"],
                "multi_cast_shots": qm["multi_cast_shots"],
                "match_score": total,
                "breakdown": {
                    "scene": scene_score,
                    "selling": sp_score,
                    "production": prod_score,
                    "quality": quality_score,
                    "industry": industry_score,
                },
                "suggested_photos": [pid for pid, _ in matched_photos[:4]],
                "suggested_selling_points": [pid for pid, _ in matched_points[:3]],
                "forbidden_hits": hits_forbidden,
                "quality_warnings": qm["warnings"],
            }
        )

    scored.sort(key=lambda x: (-x["match_score"], x["inspiration_id"]))
    return {
        "store": profile.get("store_name") or store_dir.name,
        "store_industry": store_industry or "未标注",
        "confirmed_selling_points": len(confirmed),
        "usable_photos": len(usable_photos),
        "evaluated": len(scored),
        "recommendations": scored[: max(1, limit)],
    }


def load_stories(folder=None):
    """完整文字情节可直接入库，不要求先定演员或对白。"""
    folder = Path(folder or LIBRARY_DIR)
    rows = json.loads((folder / "stories.json").read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("stories.json 应为故事列表")
    seen = set()
    for row in rows:
        for field in ("id", "title", "genre", "selling", "hook", "motivation", "conflict", "plot_summary", "ending"):
            if not isinstance(row, dict) or not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError(f"文字创意缺少 {field}")
        key = row["id"]
        if key in seen or not re.fullmatch(r"story_[0-9]+", key):
            raise ValueError(f"重复或无效的文字创意编号 {key}")
        seen.add(key)
        cover = row.get("cover")
        if "example" in row and (not isinstance(row["example"], str)
                                 or not re.fullmatch(r"[\w-]+/ep_\d+", row["example"])):
            raise ValueError(f"{key} 样例路径错误")
        if cover and (not isinstance(cover, str) or not re.fullmatch(r"covers/[a-z0-9_-]+\.jpg", cover)
                      or not (folder / cover).is_file()):
            raise ValueError(f"{key} 封面不存在或路径错误")
    return rows


def story_page(stories):
    if not stories:
        return ""
    cards = []
    for row in stories:
        s = {k: html.escape(v) for k, v in row.items() if isinstance(v, str)}
        image = f'<img src="{s["cover"]}" alt="{s["title"]} 概念画">' if row.get("cover") else ""
        link = (f'<a href="../idea/{s["example"]}/创作预览.html">看剧情卡、角色卡与分镜 →</a>'
                if row.get("example") else "")
        cards.append(f"""<article>{image}<div>
        <small>{s['id']}　/　{s['genre']}　·　{s['selling']}</small>
        <h2>{s['title']}</h2><p>{s['hook']}</p>
        <details><summary>展开完整情节</summary>
        <p>{s['plot_summary']}</p><strong>{s['ending']}</strong>
        <p><b>角色想要什么</b>　{s['motivation']}</p><p><b>阻碍</b>　{s['conflict']}</p>
        </details>{link}</div></article>""")
    template = Path(__file__).with_name("story_bank.html").read_text(encoding="utf-8")
    return template.replace("@COUNT@", str(len(cards))).replace("@CARDS@", "\n".join(cards))


def render_html(items: list[dict], stories=None) -> str:
    enriched = [
        {
            **item,
            "_meta": {
                **quality_metrics(item),
                "core_idea": _derived_core_idea(item),
                "dialogue_preview": _derived_dialogue_preview(item),
            },
        }
        for item in items
    ]
    payload = json.dumps(enriched, ensure_ascii=False, allow_nan=False).replace(
        "<", r"\u003c"
    )
    industries = "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in dict.fromkeys(row["industry"] for row in items)
    )
    styles = "".join(
        f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
        for name in sorted(EDIT_STYLES)
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>门店宣传灵感与素材库</title>
<style>
  :root {{
    --bg:#f4f1ea; --card:#fffdf8; --ink:#1f2430; --sub:#5d6570; --line:#e4dccf;
    --accent:#8a4b2f; --chip:#f3e6d8; --warn:#b45309; --warnbg:#fef3c7; --ok:#166534; --okbg:#dcfce7;
  }}
  * {{ box-sizing:border-box; }}
  body {{
    margin:0; background:var(--bg); color:var(--ink);
    font-family:"PingFang SC","Microsoft YaHei",sans-serif; line-height:1.6;
  }}
  .page {{ max-width:1240px; margin:0 auto; padding:28px 20px 48px; }}
  header {{ margin-bottom:16px; }}
  h1 {{ margin:0 0 6px; font-size:28px; }}
  .lede {{ color:var(--sub); margin:0; }}
  .toolbar {{
    display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin:16px 0;
  }}
  input, select {{
    border:1px solid var(--line); background:var(--card); border-radius:8px;
    padding:7px 10px; font:inherit; font-size:13px;
  }}
  input[type="search"] {{ min-width:220px; flex:1; }}
  label.toggle {{ display:flex; align-items:center; gap:5px; font-size:13px; color:var(--sub); padding:0 4px; }}
  .layout {{ display:grid; grid-template-columns: 340px 1fr; gap:16px; }}
  .list, .detail {{
    background:var(--card); border:1px solid var(--line); border-radius:12px;
  }}
  .list {{ max-height:78vh; overflow:auto; }}
  .card {{
    width:100%; text-align:left; border:0; border-bottom:1px solid var(--line);
    background:transparent; padding:11px 14px; cursor:pointer; font:inherit;
  }}
  .card.active {{ background:#f8efe6; }}
  .card b {{ display:block; }}
  .meta {{ color:var(--sub); font-size:12px; }}
  .detail {{ padding:18px 22px 26px; }}
  .chips {{ display:flex; gap:6px; flex-wrap:wrap; margin:8px 0 12px; }}
  .chip {{ background:var(--chip); border-radius:999px; padding:2px 9px; font-size:12px; }}
  .chip.ok {{ background:var(--okbg); color:var(--ok); }}
  .chip.warn {{ background:var(--warnbg); color:var(--warn); }}
  .health {{
    background:#faf6ee; border:1px solid var(--line); border-radius:10px;
    padding:10px 14px; margin:12px 0; font-size:13px;
  }}
  .health ul {{ margin:6px 0 0 18px; padding:0; color:var(--warn); }}
  h2 {{ margin:0 0 8px; font-size:22px; }}
  h3 {{ margin:18px 0 8px; font-size:15px; color:var(--accent); }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ border-bottom:1px solid var(--line); padding:7px 6px; text-align:left; vertical-align:top; }}
  .empty {{ color:var(--sub); padding:24px; }}
  @media (max-width: 860px) {{
    .layout {{ grid-template-columns:1fr; }}
    .list {{ max-height:40vh; }}
  }}
</style>
</head>
<body>
{story_page(stories)}
<div class="page">
  <header>
    <h1>门店宣传灵感与素材库</h1>
    {'<a href="#stories">进入文字创意库　→　奇想季</a>' if stories else ''}
    <p class="lede">共 {len(items)} 条灵感，覆盖 {len(set(i["industry"] for i in items))} 个行业。改写前请核对本店已确认的卖点和实拍。</p>
  </header>
  <div class="toolbar">
    <input id="q" type="search" placeholder="搜索标题、台词、母题、场景或投稿批号" aria-label="搜索灵感">
    <select id="industry" aria-label="行业"><option value="">全部行业</option>{industries}</select>
    <select id="track" aria-label="赛道">
      <option value="">全部赛道</option>
      <option value="promo">高转化种草 (promo)</option>
      <option value="drama_comedy">情景微剧 (drama_comedy)</option>
      <option value="sensory">感官创意 (sensory)</option>
    </select>
    <select id="kind" aria-label="卖点类型">
      <option value="">全部卖点类型</option>
      <option value="product_feature">商品特点 (product_feature)</option>
      <option value="decision_reason">决策理由 (decision_reason)</option>
    </select>
    <select id="style" aria-label="剪辑风格"><option value="">全部风格</option>{styles}</select>
    <label class="toggle"><input id="solo" type="checkbox"> 仅看无多人同框</label>
    <output id="matches" aria-live="polite"></output>
  </div>
  <div class="layout">
    <div class="list" id="list"></div>
    <article class="detail" id="detail"><p class="empty">从左侧选一条灵感。</p></article>
  </div>
</div>
<script>
const ITEMS = {payload};
const listEl = document.getElementById("list");
const detailEl = document.getElementById("detail");
const qEl = document.getElementById("q");
const industryEl = document.getElementById("industry");
const trackEl = document.getElementById("track");
const kindEl = document.getElementById("kind");
const styleEl = document.getElementById("style");
const soloEl = document.getElementById("solo");
let activeId = ITEMS[0] ? ITEMS[0].id : "";

function esc(value) {{
  return String(value ?? "").replace(/[&<>"']/g, ch => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}}[ch]));
}}

function matches(item) {{
  const q = qEl.value.trim();
  const meta = item._meta || {{}};
  if (industryEl.value && item.industry !== industryEl.value) return false;
  if (trackEl.value && meta.track !== trackEl.value) return false;
  if (kindEl.value && item.selling_point_kind !== kindEl.value) return false;
  if (styleEl.value && item.edit_style !== styleEl.value) return false;
  if (soloEl.checked && !meta.no_multi_cast) return false;
  if (!q) return true;
  return JSON.stringify(item).toLowerCase().includes(q.toLowerCase());
}}

function renderList() {{
  const rows = ITEMS.filter(matches);
  document.getElementById("matches").textContent = rows.length + " 条匹配";
  if (!rows.length) {{
    listEl.innerHTML = '<p class="empty">没有符合条件的灵感。</p>';
    detailEl.innerHTML = '<p class="empty">换个筛选条件或关键词再试。</p>';
    return;
  }}
  if (!rows.some(item => item.id === activeId)) activeId = rows[0].id;
  listEl.innerHTML = rows.map(item => {{
    const m = item._meta || {{}};
    return `<button class="card ${{item.id === activeId ? "active" : ""}}" data-id="${{esc(item.id)}}">
      <b>${{esc(item.title)}}</b>
      <span class="meta">${{esc(item.id)}} · ${{esc(item.industry)}} · ${{esc(m.track || "")}} · ${{item.shots.length}}镜 · ${{m.chars_per_sec ?? 0}}字/s</span>
    </button>`;
  }}).join("");
  renderDetail(ITEMS.find(item => item.id === activeId));
}}

function renderDetail(item) {{
  const m = item._meta || {{}};
  const source = item.origin ? esc(item.origin.source) + " · " + esc(item.origin.batch_id) : "首批灵感";
  const cast = item.cast.map(person => `<tr><td>${{esc(person.name)}}</td><td>${{esc(person.role)}}</td><td>${{esc(person.description)}}</td><td>${{esc([person.personality, person.speech].filter(Boolean).join(" · ") || "—")}}</td></tr>`).join("");
  const shots = item.shots.map(shot => {{
    const say = (shot.say || []).map(line => `${{esc(line[0])}}：${{esc(line[1])}}`).join("<br>") || (shot.broll ? "实拍空镜 B-roll" : "无对白");
    const desc = shot.scene_desc || shot.scene;
    const ldesc = shot.line_desc ? `<br><span class="meta">${{esc(shot.line_desc)}}</span>` : "";
    const tag = shot.length ? ` · ${{esc(shot.length)}}` : (shot.broll ? " · broll" : "");
    return `<tr><td>${{esc(shot.id)}}${{tag}}</td><td>${{esc(shot.purpose)}}</td><td>${{esc(desc)}}<br>${{esc(shot.shot_type)}} · ${{esc(shot.camera)}}</td><td>${{esc(shot.action)}}</td><td>${{say}}${{ldesc}}</td></tr>`;
  }}).join("");
  const warns = (m.warnings || []).map(w => `<li>${{esc(w)}}</li>`).join("");
  const health = `<div class="health">
    <b>制作体检：</b>赛道 <code>${{esc(m.track)}}</code> · 母题 <code>${{esc(m.story_pattern)}}</code> · 状态 <code>${{esc(m.status)}}</code> ·
    台词 <b>${{m.total_chars ?? 0}}</b> 字（<b>${{m.chars_per_sec ?? 0}}</b> 字/秒） ·
    多人同框 <b>${{m.multi_cast_shots ?? 0}}/${{item.shots.length}}</b> 镜 · 空镜/B-roll <b>${{m.broll_shots ?? 0}}</b> 镜
    ${{warns ? `<ul>${{warns}}</ul>` : ' <span class="chip ok">无明显制作风险</span>'}}
  </div>`;
  const sceneSummary = item.scene_desc || item.shots.map(s => s.scene).join(" → ");
  const dialogueSummary = item.dialogue_desc || (m.dialogue_preview || "—");
  const linesSummary = item.lines_desc || item.shots.map(s => (s.say || []).map(l => l[1]).join(" / ") || "无对白").join("；");
  detailEl.innerHTML = `
    <h2>${{esc(item.title)}}</h2>
    <div class="meta">${{esc(item.id)}} · ${{source}} · ${{esc(item.industry)}} · ${{esc(item.template)}} · ${{esc(item.edit_style)}} · ${{esc(item.duration)}} 秒 · ${{item.shots.length}} 镜 · ${{esc(item.audience)}}</div>
    <div class="chips">${{(item.tags || []).map(tag => `<span class="chip">${{esc(tag)}}</span>`).join("")}}</div>
    ${{health}}
    <h3>核心思路</h3>
    <p>${{esc(m.core_idea || item.core_idea)}}</p>
    <h3>核心卖点</h3>
    <p>${{esc(item.selling_point)}}</p>
    ${{item.cta_slot ? `<p><b>转化 / CTA 槽位：</b>${{esc(item.cta_slot)}}</p>` : ""}}
    ${{item.selling_point_hint ? `<p class="meta">卖点提示：${{esc(item.selling_point_hint)}}</p>` : ""}}
    <h3>场景描述</h3>
    <p>${{esc(sceneSummary)}}</p>
    <h3>对话描述</h3>
    <p>${{esc(dialogueSummary)}}</p>
    <h3>台词描述</h3>
    <p>${{esc(linesSummary)}}</p>
    <p><b>钩子：</b>${{esc(item.hook)}}</p>
    <p><b>情节：</b>${{esc(item.plot_summary)}}</p>
    <p><b>关系 / 情绪 / 收尾：</b>${{esc(item.relationship)}} · ${{esc(item.emotion)}} · ${{esc(item.ending)}}</p>
    <h3>人物描述</h3>
    <table><thead><tr><th>角色</th><th>身份</th><th>人物描述</th><th>性格 / 说话</th></tr></thead><tbody>${{cast}}</tbody></table>
    <h3>分镜、场景与台词</h3>
    <table><thead><tr><th>镜头</th><th>目的</th><th>场景描述</th><th>动作</th><th>对白 / 台词描述</th></tr></thead><tbody>${{shots}}</tbody></table>
    <h3>改写说明</h3>
    <p><b>场景需求：</b>${{(item.scene_needs || []).map(esc).join("、")}}</p>
    <p>${{esc(item.adapt_notes)}}</p>`;
}}

listEl.addEventListener("click", event => {{
  const button = event.target.closest("button[data-id]");
  if (!button) return;
  activeId = button.dataset.id;
  renderList();
}});
[qEl, industryEl, trackEl, kindEl, styleEl, soloEl].forEach(el => {{
  el.addEventListener(el.tagName === "INPUT" && el.type === "search" ? "input" : "change", renderList);
}});
renderList();
</script>
</body>
</html>
"""


def _outputs(items, folder):
    catalog = {
        "schema": "ai-video-inspiration-catalog/v1",
        "count": len(items),
        "items": catalog_rows(items),
    }
    stories = load_stories(folder) if (folder / "stories.json").is_file() else []
    return {"catalog.json": serialize(catalog), "index.html": render_html(items, stories)}


@contextmanager
def writer(folder):
    lock = folder / ".writer.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError(
            "灵感库正在写入，待完成后重试。如有残留锁，请先核实没有在途写入"
        ) from exc
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def publish(folder, items):
    # Generate both files before replacing either, retaining the first for rollback.
    outputs = _outputs(items, folder)
    with TemporaryDirectory(dir=folder, prefix=".render-") as tmp:
        stage = Path(tmp)
        for name, body in outputs.items():
            (stage / name).write_bytes(body.encode("utf-8"))
        catalog = folder / "catalog.json"
        previous = catalog.read_bytes() if catalog.exists() else None
        (stage / "catalog.json").replace(catalog)
        try:
            (stage / "index.html").replace(folder / "index.html")
        except OSError:
            if previous is None:
                catalog.unlink()
            else:
                catalog.write_bytes(previous)
            raise


def render(folder: Path | None = None) -> dict:
    folder = Path(folder or LIBRARY_DIR)
    with writer(folder):
        items = load_items(folder)
        publish(folder, items)
    return {
        "count": len(items),
        "catalog": str(folder / "catalog.json"),
        "page": str(folder / "index.html"),
    }


def check(folder=None):
    folder = Path(folder or LIBRARY_DIR)
    items = load_items(folder)
    for name, body in _outputs(items, folder).items():
        path = folder / name
        if not path.is_file() or path.read_text(encoding="utf-8") != body:
            raise ValueError(f"{name} 未同步，请运行 library render")
    return {
        "count": len(items),
        "industries": dict(Counter(i["industry"] for i in items)),
    }


def run(
    action: str,
    query: str | None = None,
    industry: str | None = None,
    template: str | None = None,
    *,
    track: str | None = None,
    selling_kind: str | None = None,
    edit_style: str | None = None,
    solo: bool = False,
    status: str | None = None,
    include_archived: bool = False,
    allow_partial: bool = False,
    limit: int = 15,
) -> dict:
    filter_actions = ("list", "search", "audit", "match")
    if (industry or template or track or selling_kind or edit_style or solo or status or include_archived) and action not in filter_actions:
        raise ValueError("只有 list、search、audit 和 match 支持筛选参数")
    if allow_partial and action not in ("preview", "import"):
        raise ValueError("只有 preview 和 import 支持 --allow-partial")
    if query and action in ("list", "check", "render", "audit"):
        raise ValueError(f"{action} 不接收额外路径或参数")
    if action == "stories":
        needle = (query or "").strip().casefold()
        rows = [s for s in load_stories() if needle in json.dumps(s, ensure_ascii=False).casefold()]
        return {"count": len(rows), "items": rows[:limit]}
    if action == "audit":
        filtered = _filter_items(
            load_items(),
            industry=industry,
            template=template,
            track=track,
            selling_kind=selling_kind,
            edit_style=edit_style,
            solo=solo,
            status=status,
            include_archived=include_archived,
        )
        return audit(filtered)
    if action == "list":
        rows = list_items(
            industry=industry,
            template=template,
            track=track,
            selling_kind=selling_kind,
            edit_style=edit_style,
            solo=solo,
            status=status,
            include_archived=include_archived,
        )
        return {"count": len(rows), "items": rows}
    if action in ("show", "adapt"):
        if not query:
            raise ValueError(f"{action} 需要灵感 ID，例如 insp_01")
        item = show_item(query)
        return item if action == "show" else adapt(item)
    if action == "search":
        rows = search_items(
            query or "",
            industry=industry,
            template=template,
            track=track,
            selling_kind=selling_kind,
            edit_style=edit_style,
            solo=solo,
            status=status,
            include_archived=include_archived,
        )
        return {"count": len(rows), "query": query, "items": rows}
    if action == "match":
        if not query:
            raise ValueError("match 需要门店目录或 store_profile.json 路径")
        return match_store(
            Path(query),
            industry=industry,
            track=track,
            selling_kind=selling_kind,
            solo=solo,
            limit=limit,
        )
    if action == "render":
        return render()
    if action == "check":
        return check()
    if action in ("preview", "import"):
        from library_intake import intake

        if not query:
            raise ValueError(f"{action} 需要投稿 JSON 文件路径")
        return intake(Path(query), apply=action == "import", allow_partial=allow_partial)
    raise ValueError(f"未知库操作 {action}")


def arguments(parser):
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("query", nargs="?")
    parser.add_argument("--industry")
    parser.add_argument("--template")
    parser.add_argument("--track", choices=sorted(TRACKS))
    parser.add_argument("--selling-kind", choices=sorted(SELLING_KINDS))
    parser.add_argument("--style", dest="edit_style", choices=sorted(EDIT_STYLES))
    parser.add_argument("--solo", action="store_true", help="仅看无多人同框灵感")
    parser.add_argument("--status", choices=sorted(STATUSES))
    parser.add_argument("--include-archived", action="store_true")
    parser.add_argument("--allow-partial", action="store_true", help="preview/import 跳过单条校验失败项并列出 rejected")
    parser.add_argument("--limit", type=int, default=15, help="match、stories 返回条数上限")


def main(argv=None):
    parser = argparse.ArgumentParser(description="检索、匹配、审计或生成门店宣传灵感库")
    arguments(parser)
    args = parser.parse_args(argv)
    try:
        result = run(
            args.action,
            args.query,
            args.industry,
            args.template,
            track=args.track,
            selling_kind=args.selling_kind,
            edit_style=args.edit_style,
            solo=args.solo,
            status=args.status,
            include_archived=args.include_archived,
            allow_partial=args.allow_partial,
            limit=args.limit,
        )
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
