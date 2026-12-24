"""官方 I2VA 格式的 H3 提示词：只对写了 h3_action 的镜头生效，其余镜头的提示词与缓存键不变。"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "tests"))

import bridge
import check_shots
import h3_prompt
import rules
import state
from build_workflows import build
from episode_compiler import compile_episode
from qa_shot import SILENCE_BOOST
from storyboard import DEFAULT_H3_SPEC
from test_compile_overrides import Fixture, _shot

POSITIONS = {
    "A": "left, standing by the tea table, young man with short black hair",
    "B": "right, seated on the sofa, middle-aged man with short dark hair",
}
ACTION = (
    "The camera pushes in with small amplitude at slow speed as A rubs his neck. {1} "
    "B turns toward him and nods. {2} Both men close their lips and breathe slowly."
)


class OfficialPromptTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fx = Fixture(Path(tmp.name))

    def _compile(self, **extra) -> tuple[dict, dict]:
        self.fx.write_episode(_shot(**extra))
        result = compile_episode(self.fx.episode)
        return result, self.fx.load_shots()["shots"][0] if result["written"] else {}

    def test_official_layout_marks_each_line_once(self) -> None:
        result, shot = self._compile(
            h3_action=ACTION, cast_positions=POSITIONS, ambience="quiet lounge tone, no music")
        self.assertEqual(result["errors"], [])
        text = shot["h3_prompt"]
        self.assertTrue(text.startswith(h3_prompt.ALIGNMENT + "\n\nintegrated_multimodal_description: [Shot 1] "))
        self.assertIn("(S1) says: <d>[Chinese] 脖子快断了。</d> B turns", text)
        self.assertIn("(S2) says: <d>[Chinese] 跟我走就对了。</d> Both men", text)
        self.assertIn("Exactly two figures are in frame", text)
        self.assertIn("overall_soundscape: Quiet lounge tone", text)
        self.assertTrue(text.endswith("non_diegetic_music: N/A"))
        self.assertIsNone(h3_prompt.NEGATION_RE.search(text))
        self.assertEqual(build(shot, DEFAULT_H3_SPEC, True)["6"]["inputs"]["prompt"], text)

    def test_h3_framing_tracks_selected_image_without_changing_the_frame_job(self):
        opts = {"h3_action": ACTION, "shot_type": "medium shot", "cast_positions": POSITIONS}
        result, old = self._compile(**opts)
        cards = Path(result["story_cards"])
        before = json.loads(cards.read_text(encoding="utf-8"))["beats"]
        layout = {"A": "lower left, seated", "B": "right, standing still"}
        result, new = self._compile(**opts, h3_shot_type="locked wide two-shot", h3_cast_positions=layout)
        self.assertEqual(result["errors"], [])
        self.assertEqual(json.loads(cards.read_text(encoding="utf-8"))["beats"], before)
        self.assertEqual({**old, "h3_prompt": new["h3_prompt"]}, new)
        prompt = build(new, DEFAULT_H3_SPEC, True)["6"]["inputs"]["prompt"]
        self.assertIn("locked wide two-shot", prompt)
        self.assertIn(layout["A"], prompt)
        self.assertNotIn(POSITIONS["A"], prompt)
        self.assertNotIn("medium shot", prompt)
        for bad in ({"h3_cast_positions": {"A": "left"}}, {"h3_cast_positions": {"A": "left", "B": "Left"}},
                    {"h3_shot_type": "全景"}, {"h3_shot_type": None}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "h3_"):
                self._compile(**opts, **bad)
        with self.assertRaisesRegex(ValueError, "h3_action"):
            self._compile(h3_shot_type="wide")

    def test_count_anchor_uses_submitted_visual_description(self) -> None:
        result, shot = self._compile(h3_action=ACTION, cast_positions=POSITIONS)
        self.assertEqual(result["errors"], [])
        text = shot["h3_prompt"]
        # A number in dialogue is not a direction to change the cast.
        line = "Exactly three people"
        spoken = text.replace(shot["lines"][0], line)
        check = {**shot, "h3_prompt": spoken, "lines": [line, shot["lines"][1]]}
        self.assertEqual(rules.run("shots", {"shots": [check]})[0], [])
        missing = {**shot, "h3_prompt": text.replace("Exactly two figures", "Both figures")}
        errors, _ = rules.run("shots", {"shots": [missing]})
        self.assertTrue(any("R-H3-05" in e and "h3_prompt" in e for e in errors), errors)
        before = self.fx.shots.read_bytes()
        result, _ = self._compile(h3_action=ACTION + " Exactly three figures are seated.", cast_positions=POSITIONS)
        self.assertFalse(result["written"])
        self.assertTrue(any("R-H3-05" in e and "h3_prompt" in e and "[3]" in e for e in result["errors"]))
        self.assertEqual(self.fx.shots.read_bytes(), before)

    def test_dialogue_tags_must_be_paired_and_cannot_nest(self) -> None:
        for bad in (ACTION + " <d>", ACTION + " </d>", ACTION.replace("{1}", "<d>{1}</d>"),
                    ACTION + " </d><d>", ACTION + " <d", ACTION + " <D>"):
            with self.subTest(action=bad):
                result, _ = self._compile(h3_action=bad, cast_positions=POSITIONS)
                self.assertFalse(result["written"])
                self.assertTrue(any("R-H3-07" in e and "成对" in e for e in result["errors"]), result["errors"])

    def test_empty_frame_needs_no_anchor_but_cannot_add_figures(self) -> None:
        empty = {"cast_ids": [], "dialogues": [], "no_dialogue": True}
        result, _ = self._compile(h3_action="Light falls on the bench.", **empty)
        self.assertEqual(result["errors"], [])
        result, _ = self._compile(h3_action="Exactly two figures enter the scene.", **empty)
        self.assertFalse(result["written"])
        self.assertTrue(any("R-H3-05" in e for e in result["errors"]), result["errors"])

    def test_no_dialogue_needs_no_tags(self) -> None:
        result, shot = self._compile(h3_action="A and B sit quietly.", cast_positions=POSITIONS,
                                     dialogues=[], no_dialogue=True)
        self.assertEqual(result["errors"], [])
        self.assertNotIn("<d>", shot["h3_prompt"])
        bad = {**shot, "h3_prompt": shot["h3_prompt"] + " <d>"}
        self.assertTrue(any("R-H3-07" in e for e in h3_prompt.check({"shots": [bad]})))

    def test_plain_shot_keeps_the_old_prompt_and_cache_key(self) -> None:
        _, shot = self._compile()
        self.assertNotIn("h3_prompt", shot)
        old = "\n\n".join(shot[k].strip() for k in ("kf_prompt", "motion_prompt", "audio_prompt"))
        self.assertEqual(build(shot, DEFAULT_H3_SPEC, True)["6"]["inputs"]["prompt"], old)
        fields = {k: shot[k] for k in ("kf_prompt", "motion_prompt", "audio_prompt", "seconds", "frames")}
        expected = state.text_sha(json.dumps(fields, ensure_ascii=False, sort_keys=True),
                                  json.dumps(DEFAULT_H3_SPEC, ensure_ascii=False, sort_keys=True), "frame")
        self.assertEqual(bridge._input_sha(shot, DEFAULT_H3_SPEC, "frame"), expected)

    def test_retry_never_adds_the_ban_list(self) -> None:
        _, shot = self._compile(h3_action=ACTION, cast_positions=POSITIONS)
        sent = bridge._effective_shot(shot, 7, True)
        self.assertNotIn(SILENCE_BOOST, rules.total_prompt(sent) + sent["audio_prompt"])
        boosted = state.set_boost(state.empty_state("ep"), shot["id"])
        self.assertFalse(bridge._uses_boost(boosted, shot))
        self.assertTrue(bridge._uses_boost(boosted, {"id": shot["id"]}))
        self.assertFalse(bridge._fail_action({"extra": [1]}, False, official=True)[1])
        changed = {**shot, "h3_prompt": shot["h3_prompt"] + " "}
        self.assertNotEqual(bridge._input_sha(shot, {}, ""), bridge._input_sha(changed, {}, ""))

    def test_reference_prompt_requires_i2v_only_for_selected_shots(self) -> None:
        _, shot = self._compile(h3_action=ACTION, cast_positions=POSITIONS)
        data = self.fx.load_shots()
        data["shots"].append({k: v for k, v in {**shot, "id": "legacy"}.items() if k != "h3_prompt"})
        self.assertTrue(any("--i2v" in e for e in check_shots.check(data, False)[0]))
        self.assertEqual(check_shots.check(data, False, only=["legacy"])[0], [])
        with self.assertRaisesRegex(SystemExit, "--i2v"):
            build(shot, DEFAULT_H3_SPEC, False)
        with self.assertRaisesRegex(SystemExit, "first_frame"):
            build({**shot, "first_frame": " "}, DEFAULT_H3_SPEC, True)

    def test_same_h3_input_stays_paused_after_timing_only_edit(self) -> None:
        action = "A pauses. {1} Both men watch the water."
        args = dict(cast_positions=POSITIONS, h3_action=action, dialogues=_shot()["dialogues"][:1])
        _, shot = self._compile(**args)
        spec = self.fx.load_shots()["spec"]
        frame = self.fx.ep_dir / "02_素材/first_frames" / shot["first_frame"]
        frame.parent.mkdir(parents=True, exist_ok=True)
        frame.write_bytes(b"same selected frame")
        logger = Mock(run_dir=Path("offline"))
        fail = {"verdict": "fail", "reasons": ["多出人声"], "extra": [{"text": "extra"}]}

        def run_once():
            with redirect_stdout(io.StringIO()), self.assertRaises(bridge.PartialFailure) as exc:
                bridge._run_project_impl(self.fx.shots, None, 60, True, None, False, 0, "small", "cpu", True, logger)
            return str(exc.exception)

        with patch.object(bridge, "require_ffmpeg", return_value="ffmpeg"), \
                patch.object(bridge, "_render_and_check", return_value=(fail, "hash")) as render:
            run_once()
            self.assertIn("连续两次多出人声", run_once())
            self.assertEqual(render.call_count, 2)
            self.assertNotEqual(*(call.args[1]["seed"] for call in render.call_args_list))
            timing = {"field": "dialogue_timing", "reason": "仅调整预演",
                      "value": [{"line": 1, "start_s": 3.2, "end_s": 5.2}]}
            _, revised = self._compile(**args, overrides=[timing])
            self.assertNotEqual(shot["audio_prompt"], revised["audio_prompt"])
            self.assertEqual(build(shot, spec, True), build(revised, spec, True))
            for current in (shot, revised):
                self.assertEqual(check_shots.long_silent_tail(current, spec), 0)
                warnings = rules.run("shots", {"shots": [current], "spec": spec})[1]
                self.assertTrue(any("R-H3-06" in w and "h3_action" in w and "静默" not in w for w in warnings))
            self.assertIn("h3_action", run_once())
            self.assertEqual(render.call_count, 2)
            self._compile(**{**args, "h3_action": action + " A takes a breath."})
            run_once()
            self.assertEqual(render.call_count, 3)

    def test_bad_creative_source_is_rejected(self) -> None:
        ban = [{"field": "audio_rules_en", "op": "prepend", "value": "TWO LINES", "reason": "r"}]
        for extra, needle in (
            ({"h3_action": "A waves. {1}", "cast_positions": POSITIONS}, "{2}"),
            ({"h3_action": ACTION}, "cast_positions"),
            ({"h3_action": ACTION, "cast_positions": POSITIONS, "overrides": ban}, "audio_rules_en"),
        ):
            with self.subTest(needle), self.assertRaises(ValueError) as cm:
                self._compile(**extra)
            self.assertIn(needle, str(cm.exception))
        for bad, needle in ((ACTION + " No subtitles.", "否定"), (ACTION.replace("{2}", "{2}."), "标点")):
            result, _ = self._compile(h3_action=bad, cast_positions=POSITIONS)
            self.assertFalse(result["written"])
            self.assertTrue(any("R-H3-07" in e and needle in e for e in result["errors"]), result["errors"])


if __name__ == "__main__":
    unittest.main()
