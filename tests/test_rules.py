#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3 P0 规则即代码：R-H3-01 / R-H3-02 / R-H3-05 / R-IMG-01 / R-SUB-01 的小单测。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

import rules  # noqa: E402

SPEAK = ("{lead}Shange (lively male voice) speaks exactly one short line in Mandarin Chinese, clearly and "
         "naturally, only once, beginning around {a}s and finishing before {b}s: {text}")


def _shot(audio: str, lines: list[str], **extra) -> dict:
    return {"id": "shot_03", "kf_prompt": "cinematic realistic.", "motion_prompt": "One take.",
            "audio_prompt": audio, "lines": lines, **extra}


class CnOnceTest(unittest.TestCase):
    LINES = ["这手法，谁教的", "手法到家"]

    def _audio(self, front: str) -> str:
        return " ".join([
            "Audio:", front,
            SPEAK.format(lead="", a=0.6, b=3.0, text=self.LINES[0]),
            SPEAK.format(lead="Then ", a=4.4, b=7.2, text=self.LINES[1]),
        ])

    def test_p23_duplicate_line_in_rule_text_is_error(self):
        front = "TWO LINES ONLY: the second line has exactly 4 Chinese characters 手法到家; no repetitions."
        errors, _ = rules.run("shots", {"shots": [_shot(self._audio(front), self.LINES)]})
        self.assertTrue(any("[R-H3-01]" in e and "手法到家" in e and "2 次" in e for e in errors), errors)

    def test_p23_fixed_english_rule_passes(self):
        front = "TWO LINES ONLY, each spoken once, in the given order; no repetitions."
        errors, _ = rules.run("shots", {"shots": [_shot(self._audio(front), self.LINES)]})
        self.assertEqual([e for e in errors if "R-H3-01" in e], [])

    def test_chinese_speaker_name_is_flagged(self):
        audio = "Audio: 山哥（山顶猴子） (lively voice) speaks: 手法到家"
        errors, _ = rules.run("shots", {"shots": [_shot(audio, ["手法到家"])]})
        self.assertTrue(any("台词以外" in e and "山哥" in e for e in errors), errors)

    def test_substring_lines_counted_once_each(self):
        lines = ["这手法到家了", "手法到家"]
        audio = f"Audio: A speaks: {lines[0]} Then B speaks: {lines[1]}"
        errors, _ = rules.run("shots", {"shots": [_shot(audio, lines)]})
        self.assertEqual([e for e in errors if "R-H3-01" in e], [])


class GapTest(unittest.TestCase):
    def _ep(self, second_start: float) -> dict:
        return {"shots": [{"id": "shot_01", "dialogues": [
            {"speaker_id": "A", "text": "第一次来，怎么泡", "start_s": 0.6, "end_s": 3.0},
            {"speaker_id": "B", "text": "七十分钟，交给我", "start_s": second_start, "end_s": 7.2},
        ]}]}

    def test_episode_gap_below_hard_floor_is_error(self):
        errors, _ = rules.run("episode", self._ep(3.5))
        self.assertTrue(any("[R-H3-02]" in e and "0.50s" in e for e in errors), errors)

    def test_episode_gap_between_floor_and_recommended_warns(self):
        errors, warnings = rules.run("episode", self._ep(3.8))  # 0.8s：动物来客多数镜头这样一次通过
        self.assertEqual(errors, [])
        self.assertTrue(any("[R-H3-02]" in w and "0.80s" in w for w in warnings), warnings)

    def test_episode_gap_at_recommended_is_clean(self):
        self.assertEqual(rules.run("episode", self._ep(4.4)), ([], []))

    def test_shots_gap_only_warns(self):
        audio = ("Audio: A speaks beginning around 0.6s and finishing before 3.0s: 一 "
                 "Then B speaks beginning around 3.8s and finishing before 6.4s: 二")
        errors, warnings = rules.run("shots", {"shots": [_shot(audio, ["一", "二"])]})
        self.assertFalse(any("R-H3-02" in e for e in errors))
        self.assertTrue(any("[R-H3-02]" in w for w in warnings), warnings)


class CountAnchorTest(unittest.TestCase):
    LOCK = "Mizi the zoo kitten with exactly one long thin striped tail"

    def test_missing_anchor_everywhere_is_error(self):
        shot = _shot("Audio: x", [], cast_ids=["zoo_cat", "regular_guest"],
                     kf_prompt=f"style. {self.LOCK}.", motion_prompt=f"One take. {self.LOCK}.")
        errors, _ = rules.run("shots", {"shots": [shot]})
        self.assertTrue(any("[R-H3-05]" in e and "都没有人数锚" in e for e in errors), errors)

    def test_anchor_in_motion_only_is_enough(self):
        # 动物来客 25 镜都是只在 motion 里写人数锚（forbidden_visuals），H3 看的是三段合起来的总 prompt
        shot = _shot("Audio: x", [], cast_ids=["zoo_cat", "regular_guest"],
                     kf_prompt=f"style. {self.LOCK}.",
                     motion_prompt="One take. Exactly two figures in the entire frame: Mizi and Lao Zhou.")
        errors, _ = rules.run("shots", {"shots": [shot]})
        self.assertFalse(any("R-H3-05" in e for e in errors), errors)

    def test_wrong_number_is_error(self):
        anchor = "Exactly one animal figure in the entire frame: Mizi."
        shot = _shot("Audio: x", [], cast_ids=["zoo_cat", "regular_guest"],
                     kf_prompt=anchor, motion_prompt=anchor)
        errors, _ = rules.run("shots", {"shots": [shot]})
        self.assertEqual(sum("R-H3-05" in e and "不一致" in e for e in errors), 2, errors)

    def test_lock_tail_phrase_is_not_an_anchor(self):
        self.assertEqual(rules.count_anchor_numbers(self.LOCK), [])
        self.assertEqual(rules.count_anchor_numbers("Exactly one animal figure in frame"), [1])

    def test_generated_anchor_matches_rule(self):
        text = rules.count_anchor_text(["Mizi the zoo kitten", "Lao Zhou"])
        self.assertEqual(rules.count_anchor_numbers(text), [2])
        self.assertIsNone(rules.CJK_RUN_RE.search(text))

    def test_legacy_shot_without_cast_ids_is_skipped(self):
        errors, _ = rules.run("shots", {"shots": [_shot("Audio: x", [])]})
        self.assertFalse(any("R-H3-05" in e for e in errors))


class SplitNegationsTest(unittest.TestCase):
    def test_negations_move_to_negative(self):
        text = ("warm wooden lobby, no signage, no text; Exactly one animal figure in the entire frame: Mizi; "
                "no other animals, without people. Gentle film grain")
        positive, negatives = rules.split_negations(text)
        self.assertEqual(positive,
                         "warm wooden lobby, Exactly one animal figure in the entire frame: Mizi, Gentle film grain")
        self.assertEqual(negatives, ["signage", "text", "other animals", "people"])
        self.assertEqual(rules.run("cards", {"cell": 1, "positive": positive}), ([], []))

    def test_check_flags_leftover_negation(self):
        errors, _ = rules.run("cards", {"cell": 2, "positive": "lobby, no text"})
        self.assertTrue(errors and "[R-IMG-01]" in errors[0])


class StoryboardPromptTest(unittest.TestCase):
    """R-IMG-01 落在 storyboard.compose_prompts：构建 Z-Image 工作流时正向自动净化。"""

    CARDS = {
        "style": "cinematic realistic photo, vertical 9:16, no signage, no text",
        "negative": "no watermark, distorted faces",
        "characters": [{"id": "zoo_cat", "name": "咪仔", "name_en": "Mizi",
                        "lock": "silver tabby kitten, no collar, no human face"}],
        "scenes": [{"id": "s1", "lock": "warm lobby; no people in background"}],
    }
    BEAT = {"cell": 1, "scene": "s1", "characters": ["zoo_cat"], "composition": "low shot",
            "action": "Mizi sits on the desk, no other animals", "negative_extra": ["mirror reflections"]}

    def test_positive_is_clean_and_negative_collects_terms(self):
        from storyboard import build_comfy_image_workflow, compose_prompts

        positive, negative = compose_prompts(self.CARDS, self.BEAT)
        self.assertEqual(rules.run("cards", {"cell": 1, "positive": positive}), ([], []))
        self.assertIsNone(rules.CJK_RUN_RE.search(positive))
        self.assertIn("(Mizi)", positive)
        for term in ("signage", "collar", "people in background", "other animals", "mirror reflections"):
            self.assertIn(term, negative)
        self.assertTrue(negative.startswith("no watermark, distorted faces"))
        wf, _ = build_comfy_image_workflow(self.CARDS, self.BEAT, seed=1)
        self.assertEqual(wf["4"]["inputs"]["text"], positive)
        self.assertEqual(wf["5"]["inputs"]["text"], negative)


class SubtitleOverlapTest(unittest.TestCase):
    def test_midpoint_split_with_gap(self):
        subs = [{"start": 4.06, "end": 7.46, "lines": ["二"]}, {"start": 1.06, "end": 4.46, "lines": ["一"]}]
        fixed = rules.resolve_subtitle_overlaps(subs)
        self.assertEqual([(s["start"], s["end"]) for s in fixed], [(1.06, 4.22), (4.3, 7.46)])
        self.assertEqual(subs[1]["end"], 4.46)  # 不改入参
        self.assertEqual(rules.run("timeline", {"subtitles": fixed}), ([], []))
        errors, _ = rules.run("timeline", {"subtitles": subs})
        self.assertTrue(errors and "[R-SUB-01]" in errors[0])

    def test_enough_gap_untouched(self):
        subs = [{"start": 1.0, "end": 3.0}, {"start": 3.2, "end": 5.0}]
        self.assertEqual(rules.resolve_subtitle_overlaps(subs), subs)


class CatalogTest(unittest.TestCase):
    def test_markdown_lists_every_rule(self):
        md = rules.render_markdown()
        for rule in rules.RULES:
            self.assertIn(rule.id, md)


if __name__ == "__main__":
    unittest.main()
