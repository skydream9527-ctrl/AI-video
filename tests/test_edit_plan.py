import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from build_workflows import build  # noqa: E402
from edit_plan import build_plan, render_markdown, wrap_line  # noqa: E402
from storyboard import validate_cards  # noqa: E402

DUR = {"shot_01": 5.88, "shot_02": 5.88, "shot_03": 5.88}
ASR = {
    "shot_01": [{"start": 1.16, "end": 2.685, "text": "牛哥，角都累歪了"},
                {"start": 3.0, "end": 5.2, "text": "别硬扛，先泡开再按散"}],
    "shot_02": [{"start": 1.0, "end": 2.6, "text": "谁按，俺老孙怕痒"},
                {"start": 4.0, "end": 7.5, "text": "七十分钟云舒意境，专业手法"}],
    "shot_03": [{"start": 0.1, "end": 1.9, "text": "哎，比筋斗云还飘"},
                {"start": 3.9, "end": 7.5, "text": "两百多，随时退，还能送兄弟"}],
}


def data():
    return {
        "project": "p", "speedup": {"factor": 1.7},
        "shots": [
            {"id": "shot_01", "lines": ["牛哥，角都累歪了！", "别硬扛，先泡开再按散。"]},
            {"id": "shot_02", "lines": ["谁按？俺老孙怕痒！", "七十分钟云舒意境，专业手法。"]},
            {"id": "shot_03", "lines": ["哎，比筋斗云还飘！", "两百多，随时退，还能送兄弟。"]},
        ],
    }


class WrapLineTest(unittest.TestCase):
    def test_breaks_at_punctuation(self):
        self.assertEqual(wrap_line("谁按？俺老孙怕痒！"), ["谁按？", "俺老孙怕痒！"])
        self.assertEqual(wrap_line("两百多，随时退，还能送兄弟。"), ["两百多，随时退，", "还能送兄弟。"])

    def test_short_line_stays_whole(self):
        self.assertEqual(wrap_line("别硬扛，"), ["别硬扛，"])

    def test_long_chunk_is_split_evenly(self):
        self.assertEqual(wrap_line("七十分钟云舒意境，专业手法。"), ["七十分钟", "云舒意境，", "专业手法。"])

    def test_never_exceeds_limit(self):
        for line in wrap_line("这一句话完全没有标点但是特别特别长需要被切开成好几行才行"):
            self.assertLessEqual(len(line), 8)


class BuildPlanTest(unittest.TestCase):
    def test_timeline_and_tail(self):
        plan = build_plan(data(), DUR, ASR, "门头尾卡_720x1280.jpg")
        self.assertEqual([s["start"] for s in plan["segments"]], [0, 5.88, 11.76])
        self.assertEqual([t["time"] for t in plan["transitions"]], [5.88, 11.76])
        self.assertEqual(plan["tail_card"]["start"], 17.64)
        self.assertEqual(plan["total"], 19.64)
        self.assertEqual(plan["bgm"]["end"], 19.64)

    def test_without_tail(self):
        plan = build_plan(data(), DUR, ASR, None)
        self.assertIsNone(plan["tail_card"])
        self.assertEqual(plan["total"], 17.64)

    def test_subtitles_are_shifted_onto_timeline_with_padding(self):
        plan = build_plan(data(), DUR, ASR, None)
        first, second, third = plan["subtitles"][:3]
        self.assertEqual((first["start"], first["end"]), (0.96, 2.885))
        self.assertEqual((second["start"], second["end"]), (2.8, 5.4))
        self.assertAlmostEqual(third["start"], 5.88 + 0.8)
        self.assertEqual(third["lines"], ["谁按？", "俺老孙怕痒！"])

    def test_subtitle_is_clipped_to_its_clip(self):
        asr = {k: [dict(s) for s in v] for k, v in ASR.items()}
        asr["shot_03"][1] = {"start": 3.0, "end": 8.0, "text": "两百多，随时退，还能送兄弟"}
        last = build_plan(data(), DUR, asr, "tail.jpg")["subtitles"][-1]
        self.assertEqual(last["end"], 17.64)
        self.assertAlmostEqual(last["start"], 11.76 + 2.8)

    def test_unmatched_line_aborts(self):
        with self.assertRaises(SystemExit):
            build_plan(data(), DUR, {k: [] for k in ASR}, None)


class RenderMarkdownTest(unittest.TestCase):
    def test_renders_plan_numbers(self):
        plan = build_plan(data(), DUR, ASR, "门头尾卡_720x1280.jpg")
        md = render_markdown(plan, "顺风顺水_外星人探店", "final_x_720P.mp4", "BGM_系列同款.mp3")
        for needle in ("1.7 倍整体变速", "`fast_01.mp4` 放 0.00–5.88s", "**5.88s** 与 **11.76s**",
                       "| 1.0–2.9 | 牛哥，／角都累歪了！ |", "**17.64–19.64s**", "final_x_720P.mp4",
                       "BGM_系列同款.mp3", "连续覆盖 0–19.64s"):
            self.assertIn(needle, md)
        self.assertNotIn("None", md)

    def test_renders_without_tail_or_bgm(self):
        plan = build_plan(data(), DUR, ASR, None)
        md = render_markdown(plan, "p", "final_p_720P.mp4", None)
        self.assertNotIn("门头尾卡", md)
        self.assertNotIn("None", md)


class BuildWorkflowTest(unittest.TestCase):
    SPEC = {"diffusion_model": "m", "text_encoder": "t", "video_vae": "vv", "audio_vae": "av",
            "turbo_lora": "l", "width": 544, "height": 960, "frames": 243, "sampler": "res_multistep",
            "scheduler": "simple", "steps": 6, "fps": 24}

    def test_i2v_adds_first_frame_node(self):
        shot = {"id": "shot_01", "seed": 7, "kf_prompt": "k", "motion_prompt": "m", "audio_prompt": "a",
                "first_frame": "f.jpg"}
        wf = build(shot, self.SPEC, True)
        self.assertEqual(wf["6"]["inputs"]["first_frame"], ["16", 0])
        self.assertEqual(wf["16"]["inputs"]["image"], "f.jpg")
        self.assertEqual(wf["6"]["inputs"]["prompt"], "k\n\nm\n\na")
        self.assertNotIn("16", build(shot, self.SPEC, False))

    def test_missing_first_frame(self):
        shot = {"id": "shot_01", "seed": 7, "kf_prompt": "k", "motion_prompt": "m", "audio_prompt": "a"}
        with self.assertRaises(SystemExit):
            build(shot, self.SPEC, True)


class StoryboardTest(unittest.TestCase):
    def test_validate_rejects_unknown_reference(self):
        cards = {"project": "p", "grid": 9, "style": "s", "characters": [{"id": "A"}], "scenes": [{"id": "s1"}],
                 "beats": [{"cell": 1, "shot": "shot_01", "scene": "nope", "characters": ["A"],
                            "composition": "c", "action": "a"}]}
        with self.assertRaises(SystemExit):
            validate_cards(cards)


if __name__ == "__main__":
    unittest.main()
