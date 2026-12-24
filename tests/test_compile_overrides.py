#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""编译层（P0 ②）：overrides、规则拦截、人数锚自动补、来源哈希、防手改、旧运行字段迁移。

最后一组用仓库里动物来客 5 集的真实数据在临时目录重编译（不碰生产文件）：
旧 shots.json 原样作为「上一版」，不加 --force 必须能通过防手改检查——
即 episode.json + overrides 能逐字重现生产提示词（静默加强转记 state.json）。
"""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))

import overrides  # noqa: E402
import rules  # noqa: E402
import state  # noqa: E402
from bridge import _effective_shot  # noqa: E402
from episode_compiler import compile_episode  # noqa: E402
from qa_shot import SILENCE_BOOST  # noqa: E402

STYLE = "warm amber spa interior, vertical 9:16 composition, cinematic, no signage, no lettering, no text, no watermark"
CAST = [
    {"id": "A", "name": "加班打工人", "name_en": "Tired Office Worker",
     "lock": "a tired young man in a plain grey bathrobe.", "voice_en": "tired young male voice"},
    {"id": "B", "name": "懂行老客", "name_en": "Knowing Regular",
     "lock": "a relaxed middle-aged man in a plain grey bathrobe.", "voice_en": "calm warm male voice"},
]


def _shot(**extra) -> dict:
    shot = {
        "id": "shot_01", "title": "肩颈", "scene_name": "休息区",
        "scene_lock": "quiet lounge with a warm tea table", "first_frame_mode": "comfy_t2i",
        "cast_ids": ["A", "B"], "visual_action": "A rubs his neck and B nods",
        "dialogues": [
            {"speaker_id": "A", "text": "脖子快断了", "start_s": 0.5, "end_s": 2.4},
            {"speaker_id": "B", "text": "跟我走就对了", "start_s": 4.0, "end_s": 7.2},
        ],
    }
    shot.update(extra)
    return shot


class Fixture:
    def __init__(self, root: Path):
        self.store = root / "store"
        self.store.mkdir()
        (self.store / "store_profile.json").write_text(json.dumps({
            "store_name": "云舒温泉馆", "style_lock": STYLE, "photos": [],
            "fact_guardrails": {"forbidden_claims": ["全场五折"]},
        }, ensure_ascii=False), encoding="utf-8")
        (self.store / "cast_bible.json").write_text(json.dumps({"characters": CAST}, ensure_ascii=False),
                                                    encoding="utf-8")
        self.ep_dir = self.store / "campaigns" / "c1" / "episodes" / "ep_01"
        self.ep_dir.mkdir(parents=True)
        self.episode = self.ep_dir / "episode.json"
        self.shots = self.ep_dir / "05_ComfyUI工作流" / "shots.json"

    def write_episode(self, *shots: dict) -> None:
        self.episode.write_text(json.dumps({
            "schema": "ai-video-episode/v1", "episode_id": "ep_01", "title": "测试",
            "narrative_template": "hook_first", "pacing_preset": "comedy_fast",
            "cast_ids": ["A", "B"], "seed_base": 1000, "shots": list(shots),
        }, ensure_ascii=False), encoding="utf-8")

    def load_shots(self) -> dict:
        return json.loads(self.shots.read_text(encoding="utf-8"))


class OverrideValidationTest(unittest.TestCase):
    def _bad(self, ov: dict, needle: str) -> None:
        with self.assertRaises(SystemExit) as cm:
            overrides.validate({"overrides": [ov]}, "ep/shot")
        self.assertIn(needle, str(cm.exception))

    def test_rejects_bad_entries(self):
        self._bad({"field": "audio_prompt", "value": "x", "reason": "r"}, "不支持的字段")
        self._bad({"field": "kf_extra_en", "value": "x"}, "reason")
        self._bad({"field": "kf_extra_en", "value": "说中文", "reason": "r"}, "只能写英文")
        self._bad({"field": "audio_rules_en", "op": "append", "value": "x", "reason": "r"}, "prepend")
        self._bad({"field": "denoise", "value": 1.5, "reason": "r"}, "denoise")
        self._bad({"field": "subtitle_mask", "value": {"x": 0, "y": 0.8, "w": 1, "h": 0.15},
                   "reason": "字幕"}, "subtitle_mask")
        self._bad({"field": "dialogue_timing", "value": [{"line": 2, "start_s": 5, "end_s": 4}],
                   "reason": "r"}, "dialogue_timing")

    def test_op_is_inferred_when_unambiguous(self):
        ovs = overrides.validate({"overrides": [{"field": "kf_extra_en", "value": "x", "reason": "r"}]}, "w")
        self.assertEqual(ovs[0]["op"], "append")

    def test_prepends_go_right_after_audio_prefix_in_order(self):
        ovs = overrides.validate({"overrides": [
            {"field": "audio_rules_en", "op": "prepend", "value": "RULE ONE.", "reason": "r"},
            {"field": "audio_rules_en", "op": "prepend", "value": "RULE TWO.", "reason": "r"},
        ]}, "w")
        self.assertEqual(overrides.apply_audio("Audio: A speaks.", ovs), "Audio: RULE ONE. RULE TWO. A speaks.")

    def test_timing_points_at_existing_line(self):
        ovs = overrides.validate({"overrides": [{"field": "dialogue_timing", "reason": "r",
                                                 "value": [{"line": 3, "start_s": 1, "end_s": 2}]}]}, "w")
        with self.assertRaises(SystemExit):
            overrides.apply_dialogue_timing([{"text": "一"}, {"text": "二"}], ovs, "w")


class CompileTest(unittest.TestCase):
    def test_subtitle_times_require_clip_and_one_span_per_line(self):
        timing = {"fast_sha": "a" * 64, "spans": [[0.5, 1.5], [3.5, 4.7]]}
        ov = {"field": "subtitle_timing", "reason": "复听校时", "value": timing}
        self.fx.write_episode(_shot(overrides=[ov]))
        compile_episode(self.fx.episode)
        self.assertEqual(self.fx.load_shots()["shots"][0]["subtitle_timing"], timing)
        for invalid in ({"fast_sha": ""}, {"spans": [[1, 3], [2, 4]]}, {"spans": [[1, 2]]}):
            self.fx.write_episode(_shot(overrides=[dict(ov, value={**timing, **invalid})]))
            with self.assertRaises(SystemExit):
                compile_episode(self.fx.episode)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fx = Fixture(Path(self.tmp.name))

    def test_compiles_with_anchor_provenance_and_name_en(self):
        self.fx.write_episode(_shot())
        res = compile_episode(self.fx.episode)
        self.assertEqual(res["errors"], [])
        self.assertTrue(res["written"])
        data = self.fx.load_shots()
        shot = data["shots"][0]
        self.assertEqual(shot["cast_ids"], ["A", "B"])
        anchor = "Exactly two figures in the entire frame: Tired Office Worker and Knowing Regular"
        self.assertNotIn(anchor, shot["kf_prompt"])
        self.assertIn(anchor, shot["motion_prompt"])  # 人数锚补进 motion（kf+motion 合计一处即可）
        self.assertTrue(data["compiled_from"]["episode_sha"])
        self.assertEqual(data["compiled_from"]["rules"], rules.RULES_VERSION)
        cards = json.loads(Path(res["story_cards"]).read_text(encoding="utf-8"))
        self.assertEqual([c["name_en"] for c in cards["characters"]], ["Tired Office Worker", "Knowing Regular"])
        self.assertEqual(rules.run("shots", data)[0], [])

    def test_existing_anchor_is_not_duplicated(self):
        self.fx.write_episode(_shot(scene_lock="quiet lounge. Exactly two figures: the two guests."))
        compile_episode(self.fx.episode)
        shot = self.fx.load_shots()["shots"][0]
        # scene_lock 同时进 kf 与 motion，手写的人数锚各一次；编译器不再另补
        self.assertEqual(len(re.findall(r"Exactly two figures", shot["kf_prompt"])), 1)
        self.assertNotIn("Tired Office Worker and Knowing Regular", shot["motion_prompt"])

    def test_short_gap_blocks_and_timing_override_fixes(self):
        tight = _shot()
        tight["dialogues"][1].update({"start_s": 2.8})  # 只隔 0.4s
        self.fx.write_episode(tight)
        res = compile_episode(self.fx.episode)
        self.assertTrue(any("[R-H3-02]" in e for e in res["errors"]), res["errors"])
        self.assertFalse(res["written"])
        self.assertFalse(self.fx.shots.exists())  # 有 error 不写文件

        fixed = {**tight, "overrides": [{"field": "dialogue_timing", "reason": "P22 句间静默不足",
                                         "value": [{"line": 2, "start_s": 4.0, "end_s": 7.2}]}]}
        self.fx.write_episode(fixed)
        res = compile_episode(self.fx.episode)
        self.assertEqual(res["errors"], [])
        self.assertIn("beginning around 4.0s and finishing before 7.2s", self.fx.load_shots()["shots"][0]["audio_prompt"])

    def test_all_override_fields_land_where_expected(self):
        self.fx.write_episode(_shot(overrides=[
            {"field": "audio_rules_en", "value": "TWO LINES ONLY.", "reason": "P23", "incident": "P23"},
            {"field": "kf_extra_en", "value": "soft rim light.", "reason": "r"},
            {"field": "motion_extra_en", "value": "slow push in.", "reason": "r"},
            {"field": "negative_extra", "value": ["hat", "glasses"], "reason": "r"},
            {"field": "denoise", "value": 0.8, "reason": "r"},
            {"field": "seed_start", "value": 777, "reason": "r"},
            {"field": "subtitle_mask", "value": {"x": 0.1, "y": 0.78, "w": 0.8, "h": 0.14},
             "reason": "实看片段有内嵌字幕"},
        ]))
        res = compile_episode(self.fx.episode)
        self.assertEqual(res["errors"], [])
        shot = self.fx.load_shots()["shots"][0]
        self.assertTrue(shot["audio_prompt"].startswith("Audio: TWO LINES ONLY. "))
        self.assertTrue(shot["kf_prompt"].endswith("soft rim light."))
        self.assertTrue(shot["motion_prompt"].endswith("slow push in."))
        self.assertEqual(shot["seed"], 777)
        self.assertEqual(shot["subtitle_mask"]["y"], 0.78)
        self.assertEqual(shot["overrides"][0], {"field": "audio_rules_en", "op": "prepend",
                                                "reason": "P23", "incident": "P23"})
        beat = json.loads(Path(res["story_cards"]).read_text(encoding="utf-8"))["beats"][0]
        self.assertEqual((beat["denoise"], beat["negative_extra"]), (0.8, ["hat", "glasses"]))
        self.assertEqual(beat["image_prompt_extra"], "soft rim light.")

    def test_recompile_is_allowed_until_someone_hand_edits(self):
        self.fx.write_episode(_shot())
        compile_episode(self.fx.episode)
        data = self.fx.load_shots()
        data["shots"][0]["first_frame"] = "picked_by_link.jpg"  # storyboard link 回写不算手改
        self.fx.shots.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.assertTrue(compile_episode(self.fx.episode)["written"])

        data = self.fx.load_shots()
        data["shots"][0]["audio_prompt"] += " hand fix"
        self.fx.shots.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            compile_episode(self.fx.episode)
        self.assertIn("overrides", str(cm.exception))
        res = compile_episode(self.fx.episode, force=True)
        self.assertTrue(res["written"])
        self.assertEqual(len(list(self.fx.shots.parent.glob("shots_*.bak.json"))), 1)
        self.assertNotIn("hand fix", self.fx.load_shots()["shots"][0]["audio_prompt"])

    def test_legacy_runtime_fields_move_to_state(self):
        self.fx.write_episode(_shot())
        compile_episode(self.fx.episode)
        legacy = self.fx.load_shots()
        legacy.pop("compiled_from")
        shot = legacy["shots"][0]
        shot.update({"seed": 1003, "failed_seeds": [1001, 1002], "revision": "第 1 次重出",
                     "audio_prompt": shot["audio_prompt"] + "\n" + SILENCE_BOOST})
        self.fx.shots.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")

        res = compile_episode(self.fx.episode)
        self.assertTrue(res["written"])
        self.assertTrue(any("state.json" in n for n in res["notes"]))
        book = state.load(self.fx.ep_dir / "state.json", "ep_01")
        h3 = state.h3_of(book, "shot_01")
        self.assertTrue(h3["boost"])
        self.assertEqual(state.next_seed(h3, 1001), 1003)
        self.assertNotIn("failed_seeds", self.fx.load_shots()["shots"][0])

    def test_legacy_manual_prompt_edit_is_refused(self):
        self.fx.write_episode(_shot())
        compile_episode(self.fx.episode)
        legacy = self.fx.load_shots()
        legacy.pop("compiled_from")
        legacy["shots"][0]["audio_prompt"] = "Audio: STRICT RULES. " + legacy["shots"][0]["audio_prompt"][7:]
        self.fx.shots.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            compile_episode(self.fx.episode)
        self.assertIn("shot_01.audio_prompt", str(cm.exception))


ANIMAL = ROOT / "stores" / "顺风顺水休闲洗浴" / "campaigns" / "202612_动物来客5条" / "episodes"


@unittest.skipUnless(ANIMAL.is_dir(), "仓库里没有动物来客战役数据")
class AnimalCampaignReproductionTest(unittest.TestCase):
    """P0 验收 T0：动物来客 5 集按 episode.json + overrides 重编译，逐字重现生产提示词。"""

    def test_recompile_reproduces_production_prompts(self):
        store = ANIMAL.parent.parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            tstore = Path(tmp) / "store"
            tstore.mkdir()
            for name in ("store_profile.json", "cast_bible.json"):
                shutil.copy(store / name, tstore / name)
            for ep_src in sorted(p for p in ANIMAL.iterdir() if (p / "episode.json").is_file()):
                with self.subTest(episode=ep_src.name):
                    ep_dir = tstore / "episodes" / ep_src.name
                    (ep_dir / "05_ComfyUI工作流").mkdir(parents=True)
                    shutil.copy(ep_src / "episode.json", ep_dir / "episode.json")
                    prod_path = ep_src / "05_ComfyUI工作流" / "shots.json"
                    shutil.copy(prod_path, ep_dir / "05_ComfyUI工作流" / "shots.json")
                    prod = {s["id"]: s for s in json.loads(prod_path.read_text(encoding="utf-8"))["shots"]}

                    res = compile_episode(ep_dir / "episode.json")  # 不加 force：防手改检查必须通过
                    self.assertEqual(res["errors"], [])
                    data = json.loads(Path(res["shots_json"]).read_text(encoding="utf-8"))
                    self.assertEqual(rules.run("shots", data)[0], [])  # 含 R-H3-01 每句恰好 1 次
                    book = state.load(ep_dir / "state.json", "ep")
                    for shot in data["shots"]:
                        old = prod[shot["id"]]
                        for key in ("kf_prompt", "motion_prompt", "lines"):
                            self.assertEqual(shot[key], old[key], f"{shot['id']}.{key}")
                        eff = _effective_shot(shot, old["seed"], state.is_boosted(book, shot["id"]))
                        self.assertEqual(eff["audio_prompt"], old["audio_prompt"], shot["id"])
                        if old.get("failed_seeds"):
                            self.assertEqual(state.next_seed(state.h3_of(book, shot["id"]), shot["seed"]),
                                             max(old["failed_seeds"]) + 1)


if __name__ == "__main__":
    unittest.main()
