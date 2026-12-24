"""用 ep_05 三组实机听写和隔离测试文件验证审片门槛，不运行模型。"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

import aiv
import edit_plan
import editing
import flow
import orchestrator
import state
import visual_review
from orchestrator import SHOTS, read, save
from test_ep05_face_repair import Ep05Fixture


def execute(*args):
    return aiv.dispatch(aiv.parser().parse_args(list(map(str, args))))


class VisualReview(Ep05Fixture, unittest.TestCase):
    def review(self, sid, verdict="pass", note="测试复核"):
        return execute("review-shot", self.ep, sid, verdict, "--note", note)

    def status(self):
        return execute("status", self.cam)["episodes"][0]

    def test_passed_asr_waits_for_visual_review_across_edit_paths(self):
        row = self.status()
        self.assertEqual((row["h3_pass"], row["fast_pass"], row["visual_pass"]), ("3/3", "3/3", "0/3"))
        self.assertEqual(row["next_actions"], ["review_visual"])
        self.assertEqual(flow._generate_status(self.ep)[0], "partial")
        stage = next(step for step in flow.status_project(self.ep) if step["id"] == "generate")
        self.assertIn("review-shot", stage["next"])
        self.assertEqual(stage["visual_pending"], ["shot_01", "shot_02", "shot_03"])
        with patch("editing.tool") as plan, patch("render_ffmpeg.render") as render:
            self.assertEqual(execute("render", self.ep)["waiting"], "review_visual")
            note = "2–10s 壁灯上多出放大人脸"
            self.review("shot_02", "fail", note)
            row = self.status()
            self.assertEqual(row["next_actions"], ["repair_visual"])
            self.assertIn(note, row["failed_shots"]["shot_02"])
            self.assertEqual(execute("status", self.cam)["errors"], 1)
            self.assertIn(note, orchestrator.status_text(execute("status", self.cam)))
            for stage in ("edit", "all"):
                with patch("bridge.run_project"):
                    result = execute("resume", self.cam, "--episodes", "ep_05", "--stage", stage)
                self.assertEqual(result["exit_code"], 6)
                self.assertEqual(result["episodes"]["ep_05"]["waiting"], "repair_visual")
            self.assertEqual(execute("jy", self.ep, "prepare")["waiting"], "repair_visual")
            with (patch.object(sys, "argv", ["edit_plan.py", str(self.ep / SHOTS)]),
                  self.assertRaisesRegex(SystemExit, "shot_02")):
                edit_plan.main()
            plan.assert_not_called()
            render.assert_not_called()
        self.assertEqual(self.status()["attempts"], 3)
        self.assertEqual(self.status()["fast_pass"], "3/3")
        self.assertFalse((self.ep / "06_剪映工程/render/final.mp4").exists())

    def test_each_receipt_pins_both_files_and_clears_a_stale_wait(self):
        save(self.ep / "production.json", {"waiting": "review_visual"})
        for i in range(1, 4):
            row = self.review(f"shot_{i:02d}")
            self.assertTrue(row["clip_sha"] and row["fast_sha"] and row["generation_key"])
        self.assertEqual(self.status()["next_actions"], ["edit"])
        self.assertEqual(flow._generate_status(self.ep)[0], "done")
        sources = editing.sources(self.ep)
        self.assertEqual(len([k for k in sources if k.endswith(".visual.json")]), 3)
        # 只给第二镜换一段已通过新听写的变速片，旧复核只对这一镜失效。
        fast = self.ep / "04_切片视频/fast/fast_02.mp4"
        fast.write_bytes(b"repaired")
        digest = state.file_sha256(fast)
        asr = self.ep / "03_分镜/qa/fast_02.asr.json"
        save(asr, {**read(asr), "clip_sha": digest})
        book = read(self.ep / "state.json")
        book["shots"]["shot_02"]["speed"]["dst_sha"] = digest
        state.save(self.ep / "state.json", book)
        row = self.status()
        self.assertEqual((row["visual_pass"], row["visual_pending"]), ("2/3", ["shot_02"]))
        self.assertEqual(row["next_actions"], ["review_visual"])
        with self.assertRaises(visual_review.ReviewRequired):
            editing.sources(self.ep)
        self.review("shot_02")
        self.assertEqual(self.status()["visual_pass"], "3/3")

    def test_no_approval_from_reports_only_or_outdated_source(self):
        with self.assertRaisesRegex(ValueError, "依据"):
            self.review("shot_01", note="  ")
        with self.assertRaisesRegex(ValueError, "镜头编号"):
            self.review("shot_99")
        self.review("shot_02")
        clips = self.ep / "04_切片视频"
        clips.rename(self.ep / "offline")
        self.assertEqual(self.status()["visual_pass"], "1/3")
        self.assertEqual(self.status()["next_actions"], ["verify_media"])
        with self.assertRaisesRegex(ValueError, "原片"):
            self.review("shot_01")
        (self.ep / "offline").rename(clips)
        (clips / "shot_02.mp4").write_bytes(b"replacement")
        self.assertEqual(self.status()["visual_pass"], "0/3")
        with self.assertRaisesRegex(ValueError, "原片"):
            self.review("shot_02")

    def test_bad_or_unrelated_receipt_does_not_approve(self):
        record = self.review("shot_01")
        path = visual_review.path(self.ep, "shot_01")
        path.write_text("{", encoding="utf-8")
        self.assertEqual(self.status()["visual_pass"], "0/3")
        for change in ({"note": " "}, {"shot": "other"}, {"generation_key": "old"}, {"clip_sha": "other"},
                       {"factor": 1.7}, {"subtitle_mask": {"x": 0.2}}, {"verdict": "unknown"}):
            with self.subTest(change=change):
                save(path, {**record, **change})
                self.assertEqual(self.status()["visual_pass"], "0/3")

    def test_stale_script_cannot_receive_a_new_review(self):
        file = self.ep / "episode.json"
        script = read(file)
        script["shots"][0]["h3_action"] += " The lamp glows."
        save(file, script)
        with self.assertRaisesRegex(ValueError, "compile"):
            self.review("shot_01")

    def test_plan_and_machine_ownership_are_checked_before_writing(self):
        with patch("ownership.check", side_effect=ValueError("认领")), self.assertRaisesRegex(ValueError, "认领"):
            self.review("shot_01")
        save(self.cam / "approved_plan.json", {"digest": "stale"})
        self.assertEqual(self.review("shot_01")["waiting"], "approve_plan")
        self.assertFalse(visual_review.path(self.ep, "shot_01").exists())
