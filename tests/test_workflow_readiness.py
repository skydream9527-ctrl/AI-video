import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import cast_review
import duration
import editing
import frames
import jy_flow
import test_batch
from ffmpeg_path import require_ffmpeg
from orchestrator import read, save
from script_v2 import compile_ready
from state import file_sha256
from test_batch import execute
from test_compile_overrides import CAST, Fixture


class Duration(unittest.TestCase):
    def setUp(self):
        case = test_batch.Campaign("test_gates")
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.folder = case.root

    def sample(self, strict=False):
        cfg = self.folder / "brief.json"
        save(cfg, {**read(cfg), "duration_strict": strict})
        execute("approve", self.folder, "plan", "--note", "test")
        rows = execute("batch", self.folder, "--batch", 0)["episodes"]
        root = Path(rows["ep_01"]["project"])
        ep = root / "episode.json"
        data = read(ep)
        self.assertEqual(data["planned_duration"], 30)
        save(
            ep,
            {
                **data,
                "duration_note": "测试单镜",
                "shots": [
                    {
                        "scene": "pool",
                        "action": "steam",
                        "cast": [],
                        "mode": "photo_crop",
                        "photo": "photo_01",
                    }
                ],
            },
        )
        return root

    def test_default_warns_and_old_episodes_use_plan(self):
        root = self.sample()
        source = root / "episode.json"
        ep = read(source)
        ep.pop("planned_duration")
        save(source, ep)
        result = execute(
            "run", self.folder, "--stage", "compile", "--episodes", "ep_01"
        )
        self.assertEqual(result["exit_code"], 0, result)
        report = result["episodes"]["ep_01"]["duration"]
        self.assertEqual(report["status"], "warning")
        self.assertEqual(report["target_sec"], 30)
        self.assertIn("测试单镜", report["message"])
        self.assertLess(report["delta_sec"], 0)
        self.assertEqual(len(report["options"]), 3)
        self.assertTrue(all(1 <= item["shots"] <= 9 for item in report["options"]))
        self.assertEqual(read(source), ep)
        self.assertIn(
            report["message"], (root / "审阅单.md").read_text(encoding="utf-8")
        )

    def test_hard_range_blocks_before_gpu_even_with_note(self):
        root = self.sample(True)
        with patch("frames.candidates") as render:
            result = execute(
                "resume", self.folder, "--stage", "all", "--episodes", "ep_01"
            )
            self.assertEqual(result["exit_code"], 5)
            self.assertEqual(
                result["episodes"]["ep_01"]["duration"]["status"], "blocked"
            )
            render.assert_not_called()
        for seconds in (25, 30, 45):
            duration.enforce(duration.assess(root, seconds, "时间线"))
        with self.assertRaisesRegex(ValueError, "硬性"):
            duration.enforce(duration.assess(root, 45.2, "导出"))

    def test_strict_edit_checks_timeline(self):
        root = self.sample(True)
        edit = root / editing.EDIT
        save(edit / "timeline.json", {"duration": 20.5})
        with (
            patch("editing.sources"),
            patch("editing.current"),
            patch("edit_plan._find_bgm", return_value=None),
            patch("edit_plan._find_in_assets", return_value=None),
        ):
            result = execute("jy", root, "prepare")
        self.assertEqual(result["exit_code"], 5)
        self.assertEqual(result["duration"]["stage"], "时间线")
        self.assertEqual(result["duration"]["actual_sec"], 20.5)

    def test_duration_fit_preserves_original_inputs(self):
        from bridge import _input_sha

        root = self.sample()
        source = root / "episode.json"
        ep = read(source)
        ep["shots"] *= 3
        save(source, ep)
        baseline = read(Path(compile_ready(source)["shots_json"]))
        save(source, {**ep, "fit_duration": True, "planned_duration": 99})
        result = compile_ready(source)
        revised = read(Path(result["shots_json"]))
        self.assertEqual(result["duration"]["target_sec"], 30)
        self.assertAlmostEqual(result["duration"]["actual_sec"], 30, delta=0.02)
        self.assertNotEqual(baseline["speedup"], revised["speedup"])
        for old, new in zip(baseline["shots"], revised["shots"], strict=True):
            self.assertEqual(
                _input_sha(old, baseline["spec"], "frame"),
                _input_sha(new, revised["spec"], "frame"),
            )

    def test_bounded_fit_and_hard_target_tolerance(self):
        self.assertEqual(duration.fit(30.375, 1.5, 32)["seconds"], 31.875)
        self.assertEqual(duration.fit(30.375, 2, 27)["factor"], 1.215)
        self.assertEqual(duration.fit(90, 1, 25)["factor"], 2)
        root = self.sample()
        cfg = self.folder / "brief.json"
        save(cfg, {**read(cfg), "duration_tolerance_sec": 1})
        self.assertEqual(duration.assess(root, 31, "导出")["status"], "warning")
        for stage in ("预演", "时间线", "导出"):
            with self.assertRaisesRegex(ValueError, "超差"):
                duration.enforce(duration.assess(root, 32.375, stage))

    def test_invalid_policies(self):
        for cfg in (
            {"duration_range": [10, 5]},
            {"duration_range": [0, 5]},
            {"duration_range": [True, 45]},
            {"duration_strict": True},
            {"duration_strict": "false"},
            {"duration_tolerance_sec": False},
            {"duration_tolerance_sec": -1},
            {"duration_range": [5, float("nan")]},
        ):
            with self.assertRaises(ValueError):
                duration.policy(cfg)

    def test_campaign_points_to_running_edit(self):
        root = self.sample()
        save(root / "production.json", {"waiting": "edit_in_jianying"})
        save(
            root / editing.EDIT / "rounds/session.json",
            {"tasks": [{"round": "r01", "status": "running", "taskId": "T1"}]},
        )
        row = next(
            r for r in execute("status", self.folder)["episodes"] if r["id"] == "ep_01"
        )
        self.assertEqual(row["next_actions"], ["poll"])
        self.assertEqual(row["jianying"]["task_id"], "T1")


class Jianying(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.edit = self.root / editing.EDIT
        self.rounds = self.edit / "rounds"
        self.session = self.rounds / "session.json"
        save(self.edit / "edit_plan.json", {"rounds": [{"id": "r01"}, {"id": "r04"}]})
        self.req = {
            "_dir": self.rounds,
            "_project": self.root,
            "round": "r01",
            "name": "sample",
        }
        self.task = {"round": "r01", "kind": "new", "requestId": "R", "taskId": "T"}

    def status(self):
        return execute("jy", self.root, "status")

    def test_standalone_prepare_and_legacy_plan(self):
        save(self.edit / "edit_plan.json", {})
        self.assertEqual(self.status(), {"next": "prepare"})
        with patch("editing.prepare", return_value={"rounds": ["r01"]}) as prepare:
            self.assertEqual(execute("jy", self.root, "prepare")["rounds"], ["r01"])
            prepare.assert_called_once_with(self.root.resolve(), jianying=True)

    def test_disconnect_returns_recovery_step(self):
        def disconnected(*args):
            save(
                self.session,
                {"pending_edit": {"round": "r01", "requestId": "original"}},
            )
            raise subprocess.CalledProcessError(2, "submit")

        with patch("editing.current"), patch("editing.tool", side_effect=disconnected):
            result = editing.jy(self.root, "submit", "r01")
        self.assertEqual(result["waiting"], "poll")
        self.assertEqual(result["request_id"], "original")

    def test_lifecycle_uses_latest_task_and_export(self):
        self.assertEqual(self.status(), {"next": "submit", "round": "r01"})
        records = [{**self.task, "status": "accepted"}]
        save(self.session, {"tasks": records})
        self.assertEqual(self.status()["next"], "poll")
        with patch("editing.current"), patch("editing.tool") as tool:
            self.assertEqual(editing.jy(self.root, "submit", "r01")["exit_code"], 4)
            tool.assert_not_called()
        records.append({**self.task, "kind": "poll", "status": "completed"})
        save(self.session, {"tasks": records})
        self.assertEqual(self.status()["next"], "export")
        video = self.root / "one.mp4"
        video.write_bytes(b"video")
        session = {"tasks": records, "exports": [{"round": "r01", "path": str(video)}]}
        save(self.session, session)
        self.assertEqual(self.status()["next"], "check")
        report = {
            "video": str(video),
            "video_sha": file_sha256(video),
            "verdict": "FAIL",
        }
        save(self.rounds / "r01_verify.json", report)
        self.assertEqual(self.status()["next"], "repair_check")
        save(self.rounds / "r01_verify.json", {**report, "verdict": "PASS"})
        self.assertEqual(self.status(), {"next": "submit", "round": "r04"})
        video.write_bytes(b"changed")
        self.assertEqual(self.status()["next"], "check")
        with patch("editing.current"), self.assertRaisesRegex(ValueError, "r01"):
            editing.jy(self.root, "submit", "r04")
        video.write_bytes(b"video")
        other = self.root / "new.mp4"
        session["exports"][-1]["requestId"] = "second"
        save(self.session, session)
        self.assertEqual(self.status()["next"], "check")
        save(
            self.rounds / "r01_verify.json",
            {**report, "verdict": "PASS", "export_request_id": "second"},
        )
        self.assertEqual(self.status()["round"], "r04")
        other.write_bytes(b"video")
        session["exports"].append({"round": "r01", "path": str(other)})
        save(self.session, session)
        self.assertEqual(self.status()["next"], "check")

    def test_failed_and_partial_edits_cannot_export(self):
        for state in ("failed", "cancelled", "not_submitted", "error"):
            save(self.session, {"tasks": [{**self.task, "status": state}]})
            self.assertEqual(self.status()["next"], "repair_edit")
            with patch("editing.current"), self.assertRaises(ValueError):
                editing.jy(self.root, "export", "r01")
        with self.assertRaises(SystemExit) as exc:
            jy_flow._finish(
                self.req, {}, "R", {"status": "running", "taskId": "T"}, 10, "new"
            )
        self.assertEqual(exc.exception.code, 4)
        self.assertEqual(self.status()["next"], "poll")
        with (
            patch("jy_flow.follow", return_value={"status": "failed"}),
            self.assertRaises(jy_flow.JyError),
        ):
            jy_flow.cmd_poll(self.req, Mock(timeout=5))
        self.assertEqual(self.status()["next"], "repair_edit")

    def test_transport_failure_before_receipt_does_not_resubmit(self):
        with (
            patch("jy_flow.call", side_effect=jy_flow.JyError("disconnect")),
            self.assertRaises(jy_flow.JyError),
        ):
            jy_flow._submit_new(self.req, {}, "m", [])
        info = self.status()
        self.assertEqual(info["next"], "poll")
        with patch("jy_flow.call") as call, self.assertRaises(SystemExit):
            jy_flow.cmd_submit(self.req, Mock(force=False))
        call.assert_not_called()
        with patch(
            "jy_flow.follow",
            return_value={"status": "completed", "projectId": "P", "taskId": "T"},
        ) as follow:
            jy_flow.cmd_poll(self.req, Mock(timeout=10))
        self.assertEqual(follow.call_args.args[-1], info["request_id"])
        self.assertEqual(self.status()["next"], "export")
        self.assertEqual(self.status()["task_id"], "T")

    def test_lost_receipt_switch_and_mismatch(self):
        save(self.session, {"pending_edit": {"round": "r01", "requestId": "R"}})
        with (
            patch(
                "jy_flow.follow",
                return_value={"requestId": "OTHER", "status": "completed"},
            ),
            self.assertRaises(jy_flow.JyError),
        ):
            jy_flow.cmd_poll(self.req, Mock(timeout=5))
        self.assertEqual(self.status()["request_id"], "R")
        switch = {
            "status": "blocked",
            "code": "project_switch_required",
            "projectId": "new",
            "switchFromProjectId": "old",
            "requestId": "R",
        }
        with (
            patch("jy_flow.follow", return_value=switch),
            self.assertRaises(SystemExit) as err,
        ):
            jy_flow.cmd_poll(self.req, Mock(timeout=5))
        self.assertEqual(err.exception.code, 3)
        self.assertEqual(self.status()["next"], "confirm_switch")
        self.assertEqual(self.status()["target_project"], "new")

    def test_failed_reexport_and_live_export_are_not_checks(self):
        save(
            self.session,
            {"tasks": [{**self.task, "kind": "export", "status": "failed"}]},
        )
        self.assertEqual(self.status()["next"], "repair_export")
        with patch("editing.current"), self.assertRaisesRegex(ValueError, "不能复用"):
            editing.jy(self.root, "check", "r01")
        save(self.session, {"pending_export": {"requestId": "X", "round": "r01"}})
        self.assertEqual(self.status()["request_id"], "X")
        with patch("editing.current"), patch("editing.tool") as tool:
            self.assertEqual(editing.jy(self.root, "check", "r01")["waiting"], "poll")
            tool.assert_not_called()


class Cast(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fx = Fixture(Path(tmp.name))
        self.root = self.fx.ep_dir
        self.pic = self.fx.store / "cast/A/front.jpg"
        self.pic.parent.mkdir(parents=True)
        shutil.copy(
            next(
                Path(__file__)
                .resolve()
                .parents[1]
                .glob("stores/*/raw_photos/photo_02*")
            ),
            self.pic,
        )
        self.actor = {
            **CAST[0],
            "identity_en": "single silver hair clip on the left.",
            "references": {"front": "cast/A/front.jpg"},
        }
        save(self.fx.store / "cast_bible.json", {"characters": [self.actor, CAST[1]]})
        self.shot = {
            "scene": "quiet lounge",
            "action": "A sits",
            "cast": ["A"],
            "say": [["A", "坐一会儿"]],
            "cast_reference": {"id": "A", "view": "front"},
        }

    def compile(self, *shots):
        save(
            self.fx.episode,
            {
                "schema": "ai-video-episode/v2",
                "episode_id": "ep_01",
                "narrative_template": "hook_first",
                "pacing_preset": "vlog_standard",
                "shots": list(shots),
            },
        )
        result = compile_ready(self.fx.episode)
        self.assertFalse(result["errors"], result)
        return self.fx.load_shots()["shots"]

    def test_cast_input_is_staged_and_content_keyed(self):
        shot = self.compile(self.shot)[0]
        _, _, raw, _, wf, directory = next(frames.jobs(self.root))
        self.assertEqual(raw, self.pic.resolve())
        for text in (
            shot["kf_prompt"],
            shot["motion_prompt"],
            wf["4"]["inputs"]["text"],
        ):
            self.assertIn("silver hair clip", text)
        self.assertIn(self.actor["voice_en"], shot["audio_prompt"])
        with (
            patch("bridge.stage", return_value={"name": "uploaded.jpg"}) as stage,
            patch("bridge.run_workflow", return_value=[self.pic]) as run,
        ):
            frames.candidates(self.root)
            stage.assert_called_once_with(str(self.pic.resolve()))
            self.assertEqual(
                read(Path(run.call_args.args[0]))["10"]["inputs"]["image"],
                "uploaded.jpg",
            )
        self.pic.write_bytes(self.pic.read_bytes() + b"modified")
        with self.assertRaisesRegex(ValueError, "重新编译"):
            next(frames.jobs(self.root))
        self.compile(self.shot)
        self.assertNotEqual(next(frames.jobs(self.root))[-1], directory)

    def test_duplicate_role_id_cannot_change_reference(self):
        save(self.fx.store / "cast_bible.json", {"characters": [self.actor, CAST[0]]})
        with self.assertRaisesRegex(ValueError, "ID 重复"):
            self.compile(self.shot)

    def test_multicast_positions_are_bound_to_the_right_people(self):
        save(
            self.fx.store / "cast_bible.json",
            {
                "characters": [
                    self.actor,
                    {
                        **CAST[1],
                        "lock": "a relaxed man, no hair clip, absolutely no green skin.",
                    },
                ]
            },
        )
        row = {
            **self.shot,
            "cast": ["A", "B"],
            "cast_positions": {"A": "left on the bed", "B": "right by the door"},
        }
        row.pop("cast_reference")
        shot = self.compile(row)[0]
        wf = next(frames.jobs(self.root))[4]
        neg = next(
            node["inputs"]["text"]
            for k, node in wf.items()
            if k != "4" and "text" in node["inputs"]
        )
        self.assertIn("hair clip on Knowing Regular", neg)
        self.assertNotIn("hair clip", [part.strip() for part in neg.split(",")])
        self.assertNotIn("green skin", wf["4"]["inputs"]["text"])
        for value in (
            shot["motion_prompt"],
            shot["kf_prompt"],
            wf["4"]["inputs"]["text"],
        ):
            self.assertIn("left on the bed", value)
            self.assertIn("right by the door", value)
            self.assertIn("silver hair clip", value)
        for wrong in (
            {"A": "left"},
            {"A": "left", "C": "right"},
            {"A": "left", "B": "Left"},
            {"A": "左", "B": "right"},
        ):
            with self.assertRaisesRegex(ValueError, "cast_positions"):
                self.compile({**row, "cast_positions": wrong})

    def test_invalid_role_or_scene_mix(self):
        for edit in (
            {"cast": ["A", "B"]},
            {"cast_reference": {"id": "A", "view": "wrong"}},
            {"cast_reference": {"id": "B", "view": "front"}},
            {"mode": "comfy_t2i"},
            {"denoise": 1},
            {"ref_crop": {"x": 0}},
            {"cast_reference": "A"},
        ):
            with self.assertRaises(ValueError):
                self.compile({**self.shot, **edit})

    def test_actual_picture_and_voice_reel(self):
        shots = self.compile(self.shot, {**self.shot, "scene": "pool"})
        clips = self.root / editing.CLIPS
        clips.mkdir(exist_ok=True)
        for shot in shots:
            path = clips / (shot["id"] + ".mp4")
            subprocess.run(
                [
                    require_ffmpeg(),
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=blue:s=180x320:d=1:r=24",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=d=1",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(path),
                ],
                check=True,
            )
            save(
                self.root / editing.QA / (shot["id"] + ".asr.json"),
                {
                    "clip_sha": file_sha256(path),
                    "matches": [
                        {"matched": True, "start": 0.1, "end": 0.6, "line": "坐一会儿"}
                    ],
                },
            )
        second = self.root.with_name("ep_05")
        shutil.copytree(self.root, second)
        with patch("editing.sources"):
            result = cast_review.build([self.root, second], self.root / "reviews")
        folder = Path(result["report"]).parent
        role = read(Path(result["manifest"]))["roles"]["A"]
        self.assertEqual(len(role["images"]), 9)
        self.assertEqual(len(role["lines"]), 4)
        self.assertEqual(len(role["sheets"]), 2)
        self.assertIn("ep_05", role["images"][-1])
        for sheet in role["sheets"]:
            self.assertTrue((folder / role["folder"] / sheet).is_file())
        with wave.open(str(folder / role["folder"] / role["audio"])) as audio:
            self.assertAlmostEqual(
                audio.getnframes() / audio.getframerate(), 4, places=2
            )
        self.assertEqual(role["warnings"], [])
