"""Flag material changes for listening, independently from ASR retry rules."""
import json
import re
from pathlib import Path

from campaign_common import _load_json as read, _now
from shot_spec import fast_stem
from state import file_sha256, text_sha

QA = Path("03_分镜/qa")
NUMBER = re.compile(r"[零〇一二两三四五六七八九十百千万\d]+(?:[点.][零〇一二两三四五六七八九\d]+)?")
DIGITS = str.maketrans("零〇一二两三四五六七八九", "001223456789")
TERMS = re.compile(r"不|无|没|仅|限|除外|另收|另付|免费|包含|含|随时|退款|退|过期|有效|"
                   r"工作日|周末|节假日|通用|预约|团购|原价|起价|折|赠|每人|每位|分钟|小时|元|块|天|次|张|以上|以下|多|"
                   r"券|套餐|单人|双人|收费|营业|加价|免单|百分之|百分比")


def number(m):
    value = m[0].translate(DIGITS).replace("点", ".")
    # 两百五、三千二等省略单位的口语有歧义，保留原单位等待核对。
    if re.search(r"[百千万]\d$", value):
        return value
    if not any(ch in value for ch in "十百千万"):
        return value
    part, _, decimals = value.partition(".")
    whole = block = 0
    digits = ""
    for token in part:
        if token.isdigit():
            digits += token
        elif token == "万":
            whole += (block + int(digits or 0) or 1) * 10000
            block, digits = 0, ""
        else:
            block += int(digits or 1) * {"十": 10, "百": 100, "千": 1000}[token]
            digits = ""
    return str(whole + block + int(digits or 0)) + ("." + decimals if decimals else "")


def normalized(text):
    text = text.replace("块钱", "元").replace("包含", "含").replace("%", "百分比").replace("％", "百分比")
    text = NUMBER.sub(number, text)
    return re.sub(r"[^\w.]", "", text.lower()).strip(".")


def issues(lines, segments):
    """Compare the full shot too, so a negation outside a matched span isn't lost."""
    if not lines:
        return []

    def spoken(text):
        # “一会儿”“看一下”没有数量承诺，普通口头语不应占用复听队列。
        return normalized(re.sub(r"一(?=会儿?|下|起|直|样|般|定)", "", text))

    expected = spoken("".join(lines))
    actual = spoken("".join(s.get("text", "") for s in segments))
    if actual == expected:
        return []
    flags = []
    if NUMBER.findall(expected) != NUMBER.findall(actual):
        flags.append("金额、数量或时长")
    if TERMS.findall(expected) != TERMS.findall(actual):
        flags.append("单位、否定或适用条件")
    if not flags and re.search(r"含|赠|退|团购|免费|预约|限用|适用", expected + actual):
        flags.append("套餐或权益表述")
    return flags


def path(root, sid):
    from visual_review import path as visual_path
    return visual_path(root, sid).with_name(sid + ".facts.json")


def _claims(text):
    # A benefit belongs to its subject and conditions. Extract bare numbers
    # only from unrestricted statements, never by searching digit suffixes.
    if re.search(r"不(?!怕)|否|无|没|仅|限|除外|工作日|周末|节假日|预约", text):
        parts = [text]
    else:
        parts = re.split(r"[，,。；;！!？?\n]", text)
    for part in parts:
        phrase = normalized(part)
        amounts = re.findall(r"\d+(?:\.\d+)?(?:多|分钟|小时|元|块|折|天|次|张)", phrase)
        if re.search(r"退|免费|过期不怕|含|赠送", phrase):
            yield phrase
        elif amounts:
            if re.search(r"不|否|无|没|仅|限|除外|工作日|周末|节假日|预约", phrase):
                yield phrase
            else:
                yield from amounts


def declared(shot, data):
    """Only enforce explicit claims. Questions and guesses are context for the listener."""
    facts = (data.get("fact_guardrails") or {}).get("confirmed_facts", [])
    references = {claim for fact in facts for claim in _claims(str(fact))}
    conflicts = []
    for line, role in zip(shot.get("lines", []), shot.get("fact_roles", [])):
        if role not in ("纠正", "承诺"):
            continue
        missing = [x for x in _claims(line) if x not in references]
        if missing:
            conflicts.append({"track": "剧本", "reasons": ["待核实 " + "、".join(missing)],
                              "expected": [line], "heard": []})
    return conflicts


def inspect(root, shot, index, data=None):
    sid = shot["id"]
    receipt = path(root, sid)
    if data is None:
        from orchestrator import SHOTS
        data = read(root / SHOTS) if (root / SHOTS).is_file() else {}
    source = {"point": shot.get("point"), "roles": shot.get("fact_roles", []),
              "lines": shot.get("lines", []), "guardrails": data.get("fact_guardrails", {})}
    keys = [json.dumps(source, ensure_ascii=False, sort_keys=True)]
    conflicts = declared(shot, data)
    tracks = [] if shot.get("broll") else [("原速", sid), ("变速", fast_stem(shot, index))]
    for label, name in tracks:
        src = root / QA / (name + ".asr.json")
        if not src.is_file():
            continue
        keys.append(label + file_sha256(src))
        try:
            qa = read(src)
        except (OSError, ValueError):
            conflicts.append({"track": label, "reasons": ["听写损坏，需重新核验"], "heard": []})
            continue
        segments = qa.get("segments", [])
        reasons = issues(shot.get("lines", []), segments)
        if reasons:
            conflicts.append({"track": label, "reasons": reasons, "expected": shot["lines"],
                              "heard": [{k: s.get(k) for k in ("start", "end", "text")} for s in segments]})
    signature = text_sha("facts-v1", sid, json.dumps(conflicts, ensure_ascii=False, sort_keys=True), *keys)
    try:
        saved = read(receipt) if receipt.is_file() else {}
    except (ValueError, OSError):
        saved = {}
    approved = (isinstance(saved, dict) and saved.get("signature") == signature
                and saved.get("verdict") == "pass" and isinstance(saved.get("note"), str)
                and bool(saved["note"].strip()))
    return {"shot": sid, "signature": signature, "conflicts": conflicts,
            "source": source, "pending": bool(conflicts) and not approved}


def record(root, sid, verdict, note, *, reviewer=None):
    from editing import check_compilation
    from flow import shot_progress
    from orchestrator import SHOTS, save
    from state import load
    data = read(root / SHOTS)
    if "compiled_from" in data:
        check_compilation(root, data)
    book = load(root / "state.json", root.name)
    for i, shot in enumerate(data["shots"], 1):
        if sid != shot["id"]:
            continue
        if not shot_progress(root, data, book, i)[1]:
            raise ValueError("请先核验原片、变速片及听写版本")
        finding = inspect(root, shot, i)
        if not finding["conflicts"] or not note.strip() or verdict not in ("pass", "fail"):
            raise ValueError("仅记录存在差异且已实际复听的镜头，请给出结论与依据")
        item = {k: finding[k] for k in ("signature", "shot", "conflicts", "source")}
        item.update(at=_now(), verdict=verdict, note=note.strip())
        if reviewer is not None:
            item["reviewer"] = reviewer
        save(path(root, sid), item)
        return item
    raise ValueError("未知镜号")


class Pending(ValueError):
    def __init__(self, rows):
        self.result = {"exit_code": 6, "waiting": "review_facts", "facts": rows}
        super().__init__("宣传事实需要复听：" + "、".join(r["shot"] for r in rows))


def require(root, data):
    rows = [inspect(root, s, i, data) for i, s in enumerate(data["shots"], 1)]
    if waiting := [row for row in rows if row["pending"]]:
        raise Pending(waiting)
    return [path(root, r["shot"]) for r in rows if r["conflicts"]]
