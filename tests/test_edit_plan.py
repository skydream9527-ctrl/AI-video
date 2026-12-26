import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from bridge import _effective_shot, _fail_action, _migrate_lines  # noqa: E402
from build_workflows import build  # noqa: E402
from edit_plan import _archive_rounds, _asr_matches, build_plan, render_markdown, wrap_line  # noqa: E402
from state import file_sha256  # noqa: E402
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
    def test_reviewed_times_keep_exact_handoffs_and_short_gaps(self):
        d = data()
        for second in (1.5, 1.55):
            with self.subTest(second=second):
                d["shots"][1]["subtitle_timing"] = {"fast_sha": "a" * 64, "spans": [[0.5, 1.5], [second, 4.7]]}
                plan = build_plan(d, DUR, ASR, None)
                first, following = plan["subtitles"][2:4]
                self.assertEqual((first["end"], following["start"]), (7.38, round(5.88 + second, 3)))
                self.assertNotIn("shot_02", [a["shot"] for a in plan["subtitle_adjustments"]])

    def test_reviewed_times_touch_automatic_subtitles_across_cuts(self):
        d = data()
        d["shots"][1]["subtitle_timing"] = {"fast_sha": "a" * 64, "spans": [[0, 2.3], [4, 5.88]]}
        asr = dict(ASR, shot_01=[ASR["shot_01"][0], dict(ASR["shot_01"][1], end=5.8)])
        plan = build_plan(d, DUR, asr, None)
        prev, first, last, following = plan["subtitles"][1:5]
        self.assertEqual((prev["end"], first["start"]), (5.88, 5.88))
        self.assertEqual((last["end"], following["start"]), (11.76, 11.76))
        self.assertEqual([a["shot"] for a in plan["subtitle_adjustments"]], ["shot_01", "shot_01"])

    def test_overlapping_reviewed_times_abort_instead_of_being_adjusted(self):
        d = data()
        d["shots"][1]["subtitle_timing"] = {"fast_sha": "a" * 64, "spans": [[0.5, 1.5], [1.4, 4.7]]}
        with self.assertRaisesRegex(SystemExit, "重叠"):
            build_plan(d, DUR, ASR, None)

    def test_reviewed_times_survive_merged_asr_and_keep_silence(self):
        d = data()
        timing = {"fast_sha": "a" * 64, "spans": [[0.5, 1.5], [3.5, 4.7]]}
        d["shots"][1]["subtitle_timing"] = timing
        merged = dict(ASR, shot_02=[{"start": 0, "end": 5, "text": "谁按俺老孙怕痒七十分钟云舒意境专业手法"}])
        subs = build_plan(d, DUR, merged, None)["subtitles"][2:4]
        self.assertEqual([(s["start"], s["end"]) for s in subs], [(6.38, 7.38), (9.38, 10.58)])
        with self.assertRaises(SystemExit):
            build_plan(d, DUR, dict(ASR, shot_02=[]), None)
        timing["spans"][1][1] = 6.5
        with self.assertRaises(SystemExit):
            build_plan(d, DUR, merged, None)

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
        # 原始 0.96–2.885 与 2.8–5.4 交叠 0.085s → R-SUB-01 按中点 2.8425 切分并留 0.08s
        self.assertEqual(first["start"], 0.96)
        self.assertAlmostEqual(first["end"], 2.8025, delta=0.001)
        self.assertAlmostEqual(second["start"], 2.8825, delta=0.001)
        self.assertEqual(second["end"], 5.4)
        self.assertEqual(plan["subtitle_adjustments"][0]["from"], [0.96, 2.885])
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
                       "| 1.0–2.8 | 牛哥，／角都累歪了！ |", "**17.64–19.64s**", "final_x_720P.mp4",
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

    def test_releases_text_encoder_between_conditioning_and_sampling(self):
        shot = {"id": "shot_01", "seed": 7, "kf_prompt": "k", "motion_prompt": "m", "audio_prompt": "a"}
        wf = build(shot, self.SPEC, False)
        self.assertEqual(wf["17"]["class_type"], "AIVideoH3MemoryBridge")
        self.assertEqual(wf["17"]["inputs"], {"conditioning": ["6", 0], "latent": ["6", 1]})
        self.assertEqual(wf["10"]["inputs"]["conditioning"], ["17", 0])
        self.assertEqual(wf["11"]["inputs"]["latent_image"], ["17", 1])

    def test_missing_first_frame(self):
        shot = {"id": "shot_01", "seed": 7, "kf_prompt": "k", "motion_prompt": "m", "audio_prompt": "a"}
        with self.assertRaises(SystemExit):
            build(shot, self.SPEC, True)


class TailSubtitleTest(unittest.TestCase):
    def test_tail_subtitle_wrapped_into_plan_and_md(self):
        d = data()
        d["tail_subtitle"] = "能送兄弟的澡堂子，才是好澡堂子。"
        plan = build_plan(d, DUR, ASR, "门头尾卡_720x1280.jpg")
        self.assertIn("subtitle", plan["tail_card"])
        md = render_markdown(plan, "p", "final_p_720P.mp4", None)
        self.assertIn("尾卡字幕", md)
        self.assertIn("不配语音", md)

    def test_no_tail_subtitle_no_block(self):
        plan = build_plan(data(), DUR, ASR, "门头尾卡_720x1280.jpg")
        self.assertNotIn("subtitle", plan["tail_card"])
        self.assertNotIn("尾卡字幕", render_markdown(plan, "p", "f.mp4", None))

    def test_opening_card_overlay_and_prepend(self):
        d = data()
        d["opening_card"] = {"file": "门头片头_720x1280.jpg", "duration": 0.8, "mode": "overlay"}
        plan = build_plan(d, DUR, ASR, "门头尾卡_720x1280.jpg")
        self.assertEqual(plan["opening_card"]["mode"], "overlay")
        self.assertEqual(plan["segments"][0]["start"], 0.0)
        self.assertEqual(plan["total"], 19.64)
        md = render_markdown(plan, "p", "f.mp4", None)
        self.assertIn("片头真实门头静帧", md)
        self.assertIn("画中画叠加", md)

        d["opening_card"] = {"file": "门头片头_720x1280.jpg", "duration": 1.0, "mode": "prepend"}
        plan_pre = build_plan(d, DUR, ASR, "门头尾卡_720x1280.jpg")
        self.assertEqual(plan_pre["segments"][0]["start"], 1.0)
        self.assertEqual(plan_pre["total"], 20.64)

    def test_factor_one_renders_original_speed_note(self):
        d = data()
        d["speedup"] = {"factor": 1.0}
        plan = build_plan(d, DUR, ASR, None)
        md = render_markdown(plan, "p", "f.mp4", None)
        self.assertIn("1.0 倍原速", md)


class MigrateLinesTest(unittest.TestCase):
    def test_backfills_from_subtitle(self):
        d = {"shots": [
            {"id": "shot_01", "subtitle": [{"time": "0.7-3.8", "text": "睡一觉，这身乏能好吗？"},
                                            {"time": "4.6-9.0", "text": "睡是关机，得先泡开再按散。"}]},
            {"id": "shot_02", "lines": ["已有台词"]},
        ]}
        migrated = _migrate_lines(d)
        self.assertEqual(migrated, ["shot_01"])
        self.assertEqual(d["shots"][0]["lines"], ["睡一觉，这身乏能好吗？", "睡是关机，得先泡开再按散。"])
        self.assertEqual(d["shots"][1]["lines"], ["已有台词"])

    def test_no_subtitle_no_migration(self):
        d = {"shots": [{"id": "shot_01"}]}
        self.assertEqual(_migrate_lines(d), [])
        self.assertNotIn("lines", d["shots"][0])


class FailActionTest(unittest.TestCase):
    def test_extra_voice_asks_for_boost_once(self):
        result = {"extra": [{"start": 3.0, "end": 5.0, "text": "含混人声"}]}
        action, boost = _fail_action(result, False)
        self.assertIn("静默", action)
        self.assertTrue(boost)
        action2, boost2 = _fail_action(result, True)
        self.assertFalse(boost2)  # 已加强过不再重复要求
        self.assertIn("仍复现", action2)

    def test_missing_line_only_changes_seed(self):
        action, boost = _fail_action({"extra": []}, False)
        self.assertIn("换 seed", action)
        self.assertFalse(boost)

    def test_effective_shot_leaves_source_untouched(self):
        shot = {"id": "shot_01", "seed": 1, "audio_prompt": "Audio: A says line one."}
        eff = _effective_shot(shot, 5, True)
        self.assertEqual(eff["seed"], 5)
        self.assertIn("COMPLETE SILENCE", eff["audio_prompt"])
        self.assertEqual(shot, {"id": "shot_01", "seed": 1, "audio_prompt": "Audio: A says line one."})
        again = _effective_shot(eff, 5, True)
        self.assertEqual(again["audio_prompt"].count("COMPLETE SILENCE"), 1)
        self.assertEqual(_effective_shot(shot, 5, False)["audio_prompt"], shot["audio_prompt"])


class StoryboardTest(unittest.TestCase):
    def test_validate_rejects_unknown_reference(self):
        cards = {"project": "p", "grid": 9, "style": "s", "characters": [{"id": "A"}], "scenes": [{"id": "s1"}],
                 "beats": [{"cell": 1, "shot": "shot_01", "scene": "nope", "characters": ["A"],
                            "composition": "c", "action": "a"}]}
        with self.assertRaises(SystemExit):
            validate_cards(cards)


class ArchiveRoundsTest(unittest.TestCase):
    """P29：重跑 edit_plan 归档 rounds/ 时，剪映工程绑定要带到新目录，旧提交/导出记录留在归档里。"""

    def test_binding_survives_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            rounds = Path(tmp) / "rounds"
            rounds.mkdir()
            (rounds / "session.json").write_text(json.dumps({
                "name": "ep_01", "projectId": "P1", "projectName": "动物来客01", "hostConversationId": "H1",
                "agentSessionId": "S1", "tasks": [{"round": "r01"}], "exports": [{"round": "r01", "path": "x.mp4"}],
            }, ensure_ascii=False), encoding="utf-8")
            (rounds / "r01_request.json").write_text("{}", encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                _archive_rounds(rounds)
            archived = [d for d in Path(tmp).iterdir() if d.name.startswith("rounds_")]
            self.assertEqual(len(archived), 1)
            self.assertTrue((archived[0] / "r01_request.json").is_file())
            carried = json.loads((rounds / "session.json").read_text(encoding="utf-8"))
            self.assertEqual((carried["projectId"], carried["hostConversationId"], carried["agentSessionId"]),
                             ("P1", "H1", "S1"))
            self.assertEqual((carried["tasks"], carried["exports"]), ([], []))
            self.assertEqual(carried["carried_from"], archived[0].name)

    def test_no_binding_no_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            rounds = Path(tmp) / "rounds"
            rounds.mkdir()
            (rounds / "session.json").write_text(json.dumps({"name": "x", "tasks": []}), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                _archive_rounds(rounds)
            self.assertFalse((rounds / "session.json").exists())


class AsrMatchesTest(unittest.TestCase):
    def test_hash_beats_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip, asr = Path(tmp) / "fast_01.mp4", Path(tmp) / "fast_01.asr.json"
            clip.write_bytes(b"clip")
            asr.write_text("{}", encoding="utf-8")
            past = time.time() - 60
            os.utime(asr, (past, past))  # 听写比片子旧（跨机拷贝常见），但哈希对得上
            self.assertTrue(_asr_matches({"clip_sha": file_sha256(clip)}, asr, clip))
            self.assertFalse(_asr_matches({"clip_sha": "0" * 64}, asr, clip))
            self.assertFalse(_asr_matches({}, asr, clip))  # 老听写无哈希：退回 mtime


if __name__ == "__main__":
    unittest.main()
