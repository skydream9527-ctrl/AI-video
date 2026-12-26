#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则即代码（v3 P0）：把实跑踩过的坑写成可执行检查，每条带编号与事故出处。

设计见 docs/架构优化设计_20261221.md §4.2。约定：
  * 每条规则一个 Rule：id / stage / severity / title / source，check 为纯函数，返回问题文本列表；
  * stage：episode（episode.json 创意源）、shots（编译后的 shots.json）、timeline（edit_plan.json）、
    cards（Z-Image 生图提示词，构建工作流时自动修正）；
  * 已有检查仍由 check_shots.py 实现，这里以 implemented_in 登记，便于 `list --md` 生成完整规则清单；
  * 问题文本统一以 [规则编号] 开头，日志里能直接追到出处。

用法：
  python pipeline/rules.py list [--md]          # 打印规则清单（--md 输出 Markdown 表）
  python pipeline/rules.py scan <shots.json...> # 对现有 shots.json 跑 shots 级规则（只读）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

RULES_VERSION = "2026-12-21"

# 句间静默：12-20 / 12-21 多出人声多发生在 0.3–0.8s，拉开到 1.4s 后多数一次通过，故建议 ≥1.4s；
# 但动物来客 25 镜里 20 镜在 0.8s 一次通过、ep_05 shot_03 在 2.0s 仍反复失败，1.4s 不是硬门槛。
# 低于 0.8s（从未稳定通过过）才拦截，0.8–1.4s 只提示。
MIN_LINE_GAP = 1.4
HARD_MIN_LINE_GAP = 0.8
# 相邻字幕交叠时按重叠中点切分后保留的空隙（12-19 规范）
SUB_SPLIT_GAP = 0.08

CJK_CHAR = r"\u3400-\u4dbf\u4e00-\u9fff"
CJK_RUN_RE = re.compile(rf"[{CJK_CHAR}][{CJK_CHAR}\u3000-\u303f\uff00-\uffef]*")
_PLACEHOLDER = "\x00"

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
COUNT_ANCHOR_RE = re.compile(
    r"\bexactly\s+(one|two|three|four|five|six|\d+)\s+(?:[a-z-]+\s+){0,2}?"
    r"(?:figures?|people|persons?|characters?)\b",
    re.IGNORECASE,
)
NEGATION_PREFIXES = ("no ", "not ", "without ", "never ", "avoid ", "do not ", "don't ", "nothing ")


@dataclass(frozen=True)
class Rule:
    id: str
    stage: str
    severity: str
    title: str
    source: str
    check: Callable[[dict], list[str]] | None = None
    implemented_in: str = "rules.py"


# ---------- 公共小工具 ----------

def total_prompt(shot: dict) -> str:
    """实际送进 H3 的提示词，build_workflows.build 也用它：有官方格式用官方格式，否则 kf + motion + audio。"""
    if shot.get("h3_prompt"):
        return shot["h3_prompt"]
    return "\n\n".join(str(shot.get(k) or "").strip() for k in ("kf_prompt", "motion_prompt", "audio_prompt"))


def count_lines_in_prompt(prompt: str, lines: list[str]) -> tuple[dict[str, int], list[str]]:
    """返回 (每句台词在 prompt 中的出现次数, 台词以外残留的中文片段)。

    长句先数先挖掉，避免短句是长句子串时被重复计数。
    """
    counts: dict[str, int] = {}
    rest = prompt
    for line in sorted(set(lines), key=len, reverse=True):
        counts[line] = rest.count(line)
        rest = rest.replace(line, _PLACEHOLDER)
    leftovers = list(dict.fromkeys(m.group(0) for m in CJK_RUN_RE.finditer(rest)))
    return counts, leftovers


def count_anchor_numbers(text: str) -> list[int]:
    """取文本里的人数锚数字（Exactly two figures / exactly one animal figure ...）。"""
    found = []
    for m in COUNT_ANCHOR_RE.finditer(str(text or "")):
        token = m.group(1).lower()
        found.append(NUMBER_WORDS.get(token) or int(token))
    return found


def count_anchor_text(names: list[str]) -> str:
    """编译器自动补的人数锚（R-H3-05）。names 用英文名，避免中文进入 prompt。"""
    n = len(names)
    word = next((w for w, v in NUMBER_WORDS.items() if v == n), str(n))
    noun = "figure" if n == 1 else "figures"
    who = " and ".join(names) if n <= 2 else ", ".join(names[:-1]) + " and " + names[-1]
    return (f"Exactly {word} {noun} in the entire frame: {who}; "
            "no other people, no other animals, no background figures.")


def split_negations(text: str) -> tuple[str, list[str]]:
    """把一段英文描述拆成 (纯正向描述, 否定项列表)。R-IMG-01 用。

    按 , ; . 与换行切子句；以 no / not / without / never / avoid 开头的子句视为否定，
    去掉否定词后进入 negative；其余子句按原顺序以逗号拼回正向。
    """
    positive: list[str] = []
    negatives: list[str] = []
    for raw in re.split(r"[,;.\n]+", str(text or "")):
        clause = raw.strip()
        if not clause:
            continue
        low = clause.lower()
        prefix = next((p for p in NEGATION_PREFIXES if low.startswith(p)), None)
        if prefix:
            term = clause[len(prefix):].strip()
            if term:
                negatives.append(term)
        else:
            positive.append(clause)
    return ", ".join(positive), negatives


# ---------- 新规则的检查函数 ----------

def _check_cn_once(data: dict) -> list[str]:
    problems = []
    for shot in data.get("shots") or []:
        sid = str(shot.get("id") or "<无 id>")
        lines = [str(x).strip() for x in (shot.get("lines") or []) if str(x).strip()]
        if not lines:
            continue
        expected = Counter(lines)
        counts, leftovers = count_lines_in_prompt(total_prompt(shot), lines)
        for line, want in expected.items():
            got = counts.get(line, 0)
            if got != want:
                problems.append(
                    f"[R-H3-01] {sid}: 台词「{line}」在 kf+motion+audio 总 prompt 中出现 {got} 次（应为 {want} 次）；"
                    "H3 会按出现次数念出中文串，规则与音色描述一律用英文"
                )
        if leftovers:
            problems.append(
                f"[R-H3-01] {sid}: 台词以外的 prompt 里还有中文「{'」「'.join(leftovers[:5])}」，"
                "H3 可能把它当台词念出；角色名、规则、描述请改成英文"
            )
    return problems


def _episode_gaps(ep: dict) -> list[tuple[str, float, str, str]]:
    """episode.json 各镜相邻台词的静默：[(镜头, 间隔秒, 上一句, 下一句)]；只看写了 start_s / end_s 的句子。"""
    gaps = []
    for shot in ep.get("shots") or []:
        sid = str(shot.get("id") or "<无 id>")
        timed = []
        for d in shot.get("dialogues") or []:
            if not str(d.get("text") or "").strip():
                continue
            if isinstance(d.get("start_s"), (int, float)) and isinstance(d.get("end_s"), (int, float)):
                timed.append((float(d["start_s"]), float(d["end_s"]), str(d["text"]).strip()))
        timed.sort()
        for (_, prev_end, prev_text), (cur_start, _, cur_text) in zip(timed, timed[1:]):
            gaps.append((sid, cur_start - prev_end, prev_text, cur_text))
    return gaps


def _episode_gap_errors(ep: dict) -> list[str]:
    return [
        f"[R-H3-02] {sid}: 「{a}」与「{b}」之间只留 {gap:.2f}s 静默（低于 {HARD_MIN_LINE_GAP}s，"
        f"H3 几乎必然在句间多出含混人声）；请调整 dialogues 的 start_s / end_s，建议 ≥{MIN_LINE_GAP}s"
        for sid, gap, a, b in _episode_gaps(ep) if gap < HARD_MIN_LINE_GAP - 1e-6
    ]


def _episode_gap_warnings(ep: dict) -> list[str]:
    return [
        f"[R-H3-02] {sid}: 「{a}」与「{b}」之间 {gap:.2f}s 静默（建议 ≥{MIN_LINE_GAP}s，"
        "质检报「多出人声」时先用 dialogue_timing override 拉开）"
        for sid, gap, a, b in _episode_gaps(ep) if HARD_MIN_LINE_GAP - 1e-6 <= gap < MIN_LINE_GAP - 1e-6
    ]


def _shots_gap_problems(data: dict) -> list[str]:
    from check_shots import _anchors  # 延迟导入，避免与 check_shots 互相导入

    problems = []
    for shot in data.get("shots") or []:
        sid = str(shot.get("id") or "<无 id>")
        anchors = _anchors(shot.get("audio_prompt"))
        for i in range(1, len(anchors)):
            gap = anchors[i][0] - anchors[i - 1][1]
            if 0 <= gap < MIN_LINE_GAP - 1e-6:
                problems.append(
                    f"[R-H3-02] {sid}: 第 {i} 与第 {i + 1} 句锚点只隔 {gap:.2f}s（建议 ≥{MIN_LINE_GAP}s，"
                    "实测更不易多出人声）"
                )
    return problems


def _check_silent_tail(data: dict) -> list[str]:
    from check_shots import long_silent_tail, short_single_line

    issues = []
    for shot in data.get("shots") or []:
        if shot.get("h3_prompt") and short_single_line(shot):
            issues.append(f"[R-H3-06] {shot.get('id')}: 只有一句短台词，H3 可能复读或补念。"
                          "请复核 h3_action 的台词前后动作，出片后核对实际听写")
            continue
        tail = long_silent_tail(shot, data.get("spec") or {})
        if tail:
            issues.append(f"[R-H3-06] {shot.get('id')}: 单句后静默 {tail:.2f}s，H3 容易复读或补念。"
                          "可调整 dialogue_timing 或补一句自然回应，句间建议留 1.4s")
    return issues


def _check_official_prompt(data: dict) -> list[str]:
    from h3_prompt import check  # 延迟导入，h3_prompt 复用本模块的小工具

    return check(data)


def _check_count_anchor(data: dict) -> list[str]:
    problems = []
    for shot in data.get("shots") or []:
        cast_ids = shot.get("cast_ids")
        if not isinstance(cast_ids, list) or (not cast_ids and not shot.get("h3_prompt")):
            continue  # 未声明逐镜角色的老数据不检查（如外星人战役仍由 check_av_cast 管）
        sid = str(shot.get("id") or "<无 id>")
        want = len(cast_ids)
        if shot.get("h3_prompt"):
            from h3_prompt import SPEECH_RE

            # 台词里提到的人数不代表画面中的人数。旧格式的锚点也不会送进 H3。
            visual = SPEECH_RE.sub(" ", shot["h3_prompt"])
            found = {"h3_prompt": count_anchor_numbers(visual)}
            missing = "h3_prompt 没有人数锚"
        else:
            found = {key: count_anchor_numbers(shot.get(key)) for key in ("kf_prompt", "motion_prompt")}
            missing = "kf_prompt / motion_prompt 都没有人数锚"
        if want and not any(found.values()):
            problems.append(f"[R-H3-05] {sid}: {missing}"
                            f"（本镜 {want} 个角色，如 Exactly {want} figures ...）")
        for key, nums in found.items():
            wrong = sorted({n for n in nums if n != want})
            if wrong:
                problems.append(f"[R-H3-05] {sid}: {key} 的人数锚写的是 {wrong}，与本镜角色数 {want} 不一致")
    return problems


def _check_subtitle_overlap(plan: dict) -> list[str]:
    problems = []
    subs = sorted(plan.get("subtitles") or [], key=lambda s: s["start"])
    for prev, cur in zip(subs, subs[1:]):
        if cur["start"] < prev["end"] - 1e-6:
            problems.append(
                f"[R-SUB-01] 字幕 {prev['start']:.2f}–{prev['end']:.2f} 与 {cur['start']:.2f}–{cur['end']:.2f} 重叠"
            )
    return problems


def _check_positive_clean(cards_prompt: dict) -> list[str]:
    """cards_prompt = {"cell": n, "positive": "..."}；构建后的正向提示词里不应再有否定子句。"""
    _, negs = split_negations(cards_prompt.get("positive", ""))
    if negs:
        return [f"[R-IMG-01] cell {cards_prompt.get('cell')}: 正向提示词仍含否定子句 {negs[:3]}"]
    return []


# ---------- 规则登记 ----------

RULES: tuple[Rule, ...] = (
    Rule("R-H3-01", "shots", "error", "每句中文台词在 kf+motion+audio 总 prompt 中恰好出现 1 次，台词外不得有中文",
         "P23 2026-12-21 ep_05 shot_03 累计 11 个 seed 失败", _check_cn_once),
    Rule("R-H3-02", "episode", "error", f"句间静默不得低于 {HARD_MIN_LINE_GAP}s（episode.json 的 dialogues 时间）",
         "P21/P22 2026-12-20~21：0.3–0.8s 高频多出人声", _episode_gap_errors),
    Rule("R-H3-02", "episode", "warn", f"句间静默建议 ≥{MIN_LINE_GAP}s",
         "P21/P22：拉到 1.4s 多数一次通过；动物来客 20 镜 0.8s 也一次通过，故只提示", _episode_gap_warnings),
    Rule("R-H3-02", "shots", "warn", f"锚点句间静默 ≥{MIN_LINE_GAP}s（已编译 / 手写 shots.json 只提示）",
         "同上", _shots_gap_problems),
    Rule("R-H3-03", "shots", "warn", "生成阶段禁提速词（dialogue_style / audio_prompt）",
         "004 吞字教训", implemented_in="check_shots.check"),
    Rule("R-H3-04", "shots", "error", "严格音频规则置于 audio_prompt 开头（override 的 audio_rules_en 只能 prepend）",
         "P22 长提示词稀释尾部约束", implemented_in="overrides.apply_audio"),
    Rule("R-H3-05", "shots", "error", "有出镜角色时，h3_prompt 台词外（旧格式为 kf+motion）至少一处人数锚，所有人数锚与 cast_ids 一致",
         "12-19 角色数量漂移 / P11 check_av_cast 写死外星人", _check_count_anchor),
    Rule("R-H3-06", "shots", "warn", "单句不超过 6 字时提示复读风险，旧格式仅在句后静默 ≥6s 时提示",
         "12-22 WIN-4090D ep_05：单句后 7.5s 空白，3 镜首轮均多出人声", _check_silent_tail),
    Rule("R-H3-07", "shots", "error", "写了 h3_action 的镜头每句台词用一对 <d> 和 </d>，禁止嵌套，标签外只写正向英文",
         "12-23 WIN-4090D ep_05：shot_03 两次多出人声；官方说明 H3 无负面分支", _check_official_prompt,
         implemented_in="h3_prompt.check"),
    Rule("R-IMG-01", "cards", "error", "Z-Image 正向提示词不含否定子句，禁词只进 negative（构建工作流时自动移走）",
         "P18 2026-12-21 正向堆禁词反而渲染出字幕", _check_positive_clean),
    Rule("R-IMG-02", "episode", "error", "含字照片无 safe_crop / ref_crop 不得用于 photo_crop / comfy_i2i",
         "12-18 E-video 复盘", implemented_in="episode_compiler._shot_ref_crop"),
    Rule("R-SUB-01", "timeline", "error", f"相邻字幕不重叠：交叠按中点切分并留 {SUB_SPLIT_GAP}s（edit_plan 自动修正）",
         "12-19 规范；12-21 复查 7 份 edit_plan 中 15 处重叠", _check_subtitle_overlap),
    Rule("R-SUB-02", "shots", "error", "字幕每行 ≤8 字、≤2 行", "12-19 字号事故",
         implemented_in="check_shots.check_editability"),
    Rule("R-FACT-01", "shots", "error", "台词 / 尾卡 / audio_prompt 不得出现事实边界禁词", "真实边界铁律",
         implemented_in="check_shots.check"),
    Rule("R-SPD-01", "shots", "error", "变速倍率在 [1.0, 2.0]", "atempo 上限", implemented_in="check_shots.check"),
    Rule("R-FRM-01", "shots", "error", "H3 帧数落在 17k+5 网格", "H3 实测", implemented_in="check_shots.check"),
)


def run(stage: str, data: dict) -> tuple[list[str], list[str]]:
    """跑某一阶段全部可执行规则，返回 (errors, warnings)。"""
    errors: list[str] = []
    warnings: list[str] = []
    for rule in RULES:
        if rule.stage != stage or rule.check is None:
            continue
        found = rule.check(data)
        (errors if rule.severity == "error" else warnings).extend(found)
    return errors, warnings


def resolve_subtitle_overlaps(subtitles: list[dict], gap: float = SUB_SPLIT_GAP, *,
                              reviewed_shots: set[str] | frozenset[str] = frozenset()) -> list[dict]:
    """R-SUB-01 只切分相邻的自动字幕。涉及复听校时的重叠留给时间线校验报错。"""
    subs = [dict(s) for s in sorted(subtitles, key=lambda s: s["start"])]
    for prev, cur in zip(subs, subs[1:]):
        if prev.get("shot") in reviewed_shots or cur.get("shot") in reviewed_shots:
            continue
        if cur["start"] - prev["end"] >= gap - 1e-9:
            continue
        mid = (prev["end"] + cur["start"]) / 2
        new_end = round(mid - gap / 2, 3)
        new_start = round(mid + gap / 2, 3)
        if new_end <= prev["start"] or new_start >= cur["end"]:
            continue  # 极端情况（一句完全包住另一句）不强切，留给 check 报出
        prev["end"], cur["start"] = new_end, new_start
    return subs


def render_markdown() -> str:
    rows = ["| 编号 | 阶段 | 级别 | 规则 | 出处 | 实现 |", "|---|---|---|---|---|---|"]
    for r in RULES:
        rows.append(f"| {r.id} | {r.stage} | {r.severity} | {r.title} | {r.source} | `{r.implemented_in}` |")
    return "\n".join([f"# 规则清单（自动生成，版本 {RULES_VERSION}）", "",
                      "> 由 `python pipeline/rules.py list --md` 生成，请勿手改。", "", *rows, ""])


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="规则清单与只读扫描")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("--md", action="store_true")
    p_scan = sub.add_parser("scan")
    p_scan.add_argument("shots", nargs="+")
    a = ap.parse_args()
    if a.cmd == "list":
        if a.md:
            print(render_markdown())
        else:
            for r in RULES:
                print(f"{r.id:9} {r.stage:8} {r.severity:5} {r.title}")
        return
    total = 0
    for p in a.shots:
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            print(f"== {p}: 跳过（无法读取: {e}）")
            continue
        if not isinstance(data, dict) or not isinstance(data.get("shots"), list):
            print(f"== {p}: 跳过（不是 {{\"shots\": [...]}} 格式，可能是 E-video 旧版归档）")
            continue
        errors, warnings = run("shots", data)
        total += len(errors)
        print(f"== {p}: {len(errors)} 错误 / {len(warnings)} 提示")
        for e in errors:
            print("  错误", e)
        for w in warnings:
            print("  提示", w)
    sys.exit(1 if total else 0)


if __name__ == "__main__":
    main()
