#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run-project 逐镜隔离 + state.json 账本（不碰 ComfyUI / 显卡 / Whisper，全部打桩）。

场景：shot_01 每次都「多出人声」，shot_02 一次通过。
期望：shot_01 记失败后 shot_02 照常出片和变速；结束退出码 5；shots.json 一字不改；
续跑时 shot_02 跳过、shot_01 不重用已试过的 seed。
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import bridge  # noqa: E402
import state  # noqa: E402

SHOTS = {
    "spec": {"fps": 24},
    "speedup": {"factor": 1.5},
    "shots": [
        {"id": "shot_01", "seed": 100, "lines": ["第一句"], "kf_prompt": "k", "motion_prompt": "m",
         "audio_prompt": "Audio: A says 第一句"},
        {"id": "shot_02", "seed": 200, "lines": ["第二句"], "kf_prompt": "k", "motion_prompt": "m",
         "audio_prompt": "Audio: B says 第二句"},
    ],
}


def _fake_build(shot, spec, i2v):
    return {"7": {"class_type": "RandomNoise", "inputs": {"noise_seed": shot["seed"]}},
            "audio": {"inputs": {"text": shot["audio_prompt"]}}}


def _fake_run_workflow(wf_path, out_dir, timeout, meta=None):
    wf = json.loads(Path(wf_path).read_text(encoding="utf-8"))
    seed = wf["7"]["inputs"]["noise_seed"]
    out = Path(out_dir) / f"video_{seed}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(f"clip-{seed}-{wf['audio']['inputs']['text']}".encode("utf-8"))
    if meta is not None:
        meta["prompt_id"] = f"p{seed}"
    return [str(out)]


def _fake_qa_run(clip, lines, out_dir, model_name="medium", make_sheet=True, device=None, vad=True, no_dialogue=False):
    bad = clip.stem == "shot_01"
    result = {"qa_version": bridge.qa_shot.QA_VERSION, "expected": lines, "clip": str(clip), "clip_sha": state.file_sha256(clip), "segments": [],
              "verdict": "fail" if bad else "pass",
              "reasons": ["多出人声"] if bad else [],
              "extra": [{"text": "含混"}] if bad else []}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{clip.stem}.asr.json").write_text(json.dumps(result, ensure_ascii=False),
                                                   encoding="utf-8")
    return result


def _fake_speed_up(src, dst, factor, ffmpeg, subtitle_mask=None):
    dst.write_bytes(b"fast-" + src.read_bytes())


class RunProjectIsolationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "episodes/ep_01"
        self.shots_path = root / "05_ComfyUI工作流" / "shots.json"
        self.shots_path.parent.mkdir(parents=True)
        self.shots_path.write_text(json.dumps(SHOTS, ensure_ascii=False, indent=2), encoding="utf-8")
        self.original = self.shots_path.read_bytes()
        self.state_path = root / "state.json"
        self.speed = mock.Mock(side_effect=_fake_speed_up)
        self.seeds: list[int] = []

        def run_workflow(wf_path, out_dir, timeout, meta=None):
            wf = json.loads(Path(wf_path).read_text(encoding="utf-8"))
            self.seeds.append(wf["7"]["inputs"]["noise_seed"])  # 同名工作流文件每次覆盖，要在调用时取
            return _fake_run_workflow(wf_path, out_dir, timeout, meta)

        self.workflows = mock.Mock(side_effect=run_workflow)
        patches = [
            mock.patch.object(bridge, "check_shots", return_value=([], [])),
            mock.patch.object(bridge, "require_ffmpeg", return_value="ffmpeg"),
            mock.patch.object(bridge, "comfy_status", return_value={"ok": True}),
            mock.patch.object(bridge, "build", side_effect=_fake_build),
            mock.patch.object(bridge, "run_workflow", self.workflows),
            mock.patch.object(bridge, "speed_up", self.speed),
            mock.patch.object(bridge.qa_shot, "run", side_effect=_fake_qa_run),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def _run(self, run_id: str, retry: int = 1):
        logger = SimpleNamespace(run_dir=Path(run_id), record_shot=mock.Mock(),
                                 record_skip=mock.Mock(), record_speedup=mock.Mock())
        with redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(bridge.PartialFailure) as cm:
                bridge._run_project_impl(self.shots_path, None, 60, False, None, False, retry,
                                         "small", "cpu", True, logger)
        return cm.exception, out.getvalue()

    def test_long_tail_repetition_stops_before_third_submission_including_resume(self):
        import rules

        data = json.loads(self.original)
        data["spec"]["frames"] = 243
        shot = data["shots"][0]
        shot.update(lines=["先躺一会"], audio_prompt="Audio: beginning around 0.4s and finishing before 2.6s: 先躺一会")
        self.shots_path.write_text(json.dumps(data))
        warnings = rules.run("shots", data)[1]
        self.assertTrue(any("R-H3-06" in w and "shot_01" in w for w in warnings))
        exc, _ = self._run("first", retry=2)
        self.assertIn("连续两次多出人声", str(exc))
        self.assertEqual(self.seeds, [100, 101, 200])
        book = state.load(self.state_path, "ep")
        self.assertTrue(all(a["boost"] for a in state.h3_of(book, "shot_01")["attempts"]))
        self.seeds.clear()
        self._run("resume", retry=2)
        self.assertEqual(self.seeds, [])
        shot.update(lines=["先躺一会", "这灯真暖"])
        shot["audio_prompt"] += " Then beginning around 4.0s and finishing before 7.6s: 这灯真暖"
        self.assertFalse(rules.run("shots", data)[1])
        self.shots_path.write_text(json.dumps(data))
        self._run("repaired", retry=0)
        self.assertEqual(self.seeds, [102])

    def test_mask_only_invalidates_fast_clip_and_can_run_offline(self):
        self._run("initial")
        self.seeds.clear()
        self.speed.reset_mock()
        clip = self.state_path.parent / "04_切片视频/shot_02.mp4"
        rectangle = {"x": 0.1, "y": 0.78, "w": 0.8, "h": 0.14}
        mask = {**rectangle, "clip_sha": state.file_sha256(clip), "spans": [[0.4, 1.9]]}
        retimed = {**mask, "spans": [[0.4, 1.9], [4.1, 5.2]]}
        data = json.loads(self.original)
        shot = data["shots"][1]
        logger = mock.Mock()
        with redirect_stdout(io.StringIO()), mock.patch.object(bridge, "comfy_status") as status:
            for value, expected in ((mask, 1), (mask, 1), (retimed, 2), (rectangle, 3), (None, 4)):
                if value:
                    shot["subtitle_mask"] = value
                else:
                    del shot["subtitle_mask"]
                self.shots_path.write_text(json.dumps(data))
                bridge._run_project_impl(self.shots_path, None, 60, False, ["shot_02"], False, 1,
                                         "small", "cpu", True, logger)
                self.assertEqual(self.speed.call_count, expected)
                speed = state.load(self.state_path, "ep")["shots"]["shot_02"]["speed"]
                self.assertEqual(speed.get("subtitle_mask"), shot.get("subtitle_mask"))
            status.assert_not_called()
        self.assertEqual(self.seeds, [])
        self.assertEqual(self.speed.call_args_list[0].kwargs["subtitle_mask"], mask)

    def test_bound_mask_never_submits_a_replacement_or_changes_accepted_media(self):
        self._run("initial")
        self.workflows.reset_mock()
        self.speed.reset_mock()
        clip = self.state_path.parent / "04_切片视频/shot_02.mp4"
        book = self.state_path.read_bytes()
        data = json.loads(self.original)
        shot = data["shots"][1]
        digest = state.file_sha256(clip)
        shot["subtitle_mask"] = {"x": 0.32, "y": 0.68, "w": 0.36, "h": 0.075, "clip_sha": digest}

        def blocked(force=False):
            self.shots_path.write_text(json.dumps(data))
            with redirect_stdout(io.StringIO()), self.assertRaisesRegex(bridge.PartialFailure, "移除.*subtitle_mask"):
                bridge._run_project_impl(self.shots_path, None, 60, False, ["shot_02"], force, 1,
                                         "small", "cpu", True, mock.Mock())
            self.workflows.assert_not_called()
            self.speed.assert_not_called()
            self.assertEqual(self.state_path.read_bytes(), book)

        blocked(force=True)
        shot["motion_prompt"] = "walk"
        pending = self.shots_path.with_name("wf_h3_t2v_shot_02_api.pending.json")
        pending.write_text('{"prompt_id":"previous"}')
        blocked()
        self.assertEqual(pending.read_text(), '{"prompt_id":"previous"}')
        self.assertEqual(state.file_sha256(clip), digest)
        clip.unlink()
        shot["motion_prompt"] = "m"
        blocked()

    def test_reviewed_timing_protects_clips_but_allows_rechecking_asr(self):
        self._run("initial")
        self.workflows.reset_mock()
        self.speed.reset_mock()
        root = self.state_path.parent
        clip = root / "04_切片视频/shot_02.mp4"
        fast = root / "04_切片视频/fast/fast_02.mp4"
        qa = root / "03_分镜/qa/fast_02.asr.json"
        digest = state.file_sha256(fast)
        data = json.loads(self.original)
        timing = {"fast_sha": digest, "spans": [[0.25, 1.75]]}
        data["shots"][1]["subtitle_timing"] = timing

        def resume(force=False):
            self.shots_path.write_text(json.dumps(data))
            with redirect_stdout(io.StringIO()):
                bridge._run_project_impl(self.shots_path, None, 60, False, ["shot_02"], force, 1,
                                         "small", "cpu", True, mock.Mock())

        def blocked(force=False):
            before = self.state_path.read_bytes()
            with self.assertRaisesRegex(bridge.PartialFailure, "subtitle_timing"):
                resume(force)
            self.assertEqual(self.state_path.read_bytes(), before)

        resume()
        qa.unlink()
        resume()
        self.assertEqual(json.loads(qa.read_text())["clip_sha"], digest)
        blocked(force=True)
        timing["fast_sha"] = "a" * 64
        blocked()
        timing["fast_sha"] = digest
        data["speedup"]["factor"] = 1.25
        blocked()
        data["speedup"]["factor"] = 1.5
        saved = fast.rename(fast.with_suffix(".saved"))
        blocked()
        self.assertFalse(fast.exists())
        saved.rename(fast)
        clip.unlink()
        blocked()
        self.assertEqual(state.file_sha256(fast), digest)
        self.workflows.assert_not_called()
        self.speed.assert_not_called()

    def test_review_hint_applies_to_the_whole_episode_even_on_a_single_shot_rerun(self):
        self._run("initial")
        campaign = Path(self.tmp.name)
        (campaign / "campaign_plan.json").write_text("{}")
        ep = self.state_path.parent

        def resume():
            with redirect_stdout(io.StringIO()) as out:
                bridge._run_project_impl(self.shots_path, None, 60, False, ["shot_02"], False, 0,
                                         "small", "cpu", True, mock.Mock())
            return out.getvalue()

        self.assertIn("edit_plan.py", resume())
        data = json.loads(self.original)
        data["shots"][0]["h3_prompt"] = "official"
        self.shots_path.write_text(json.dumps(data))
        message = resume()
        self.assertIn("原速听写已通过，复用源片", message)
        self.assertIn(f'aiv.py status "{campaign}"', message)
        self.assertIn(f'aiv.py review-shot "{ep}"', message)
        self.assertNotIn("edit_plan.py", message)

    def test_long_tail_does_not_change_inflight_prompt(self):
        data = json.loads(self.original)
        data["spec"]["frames"] = 243
        data["shots"][0].update(
            lines=["先躺一会"], audio_prompt="Audio: beginning around 0.4s and finishing before 2.6s: 先躺一会"
        )
        self.shots_path.write_text(json.dumps(data))
        pending = self.shots_path.with_name("wf_h3_t2v_shot_01_api.pending.json")
        pending.write_text("{}", encoding="utf-8")
        self._run("pending", retry=0)
        book = state.load(self.state_path, "ep")
        self.assertFalse(state.h3_of(book, "shot_01")["attempts"][0]["boost"])

    def test_bad_transcode_is_isolated_and_reported(self):
        self.speed.side_effect = bridge.subprocess.CalledProcessError(1, "ffmpeg")
        exc, _ = self._run("broken")
        self.assertIn("shot_02: 变速失败", str(exc))

    def test_failed_shot_does_not_stop_the_rest(self):
        exc, log = self._run("run1")
        self.assertEqual(exc.code, 5)
        self.assertIn("shot_01", str(exc))
        self.assertNotIn("shot_02:", str(exc))
        self.assertEqual(self.shots_path.read_bytes(), self.original)  # 运行不再回写 shots.json

        book = state.load(self.state_path, "ep_01")
        h3_01, h3_02 = state.h3_of(book, "shot_01"), state.h3_of(book, "shot_02")
        self.assertEqual(h3_01["status"], "failed")
        self.assertEqual([a["seed"] for a in h3_01["attempts"]], [100, 101])
        self.assertEqual([a["boost"] for a in h3_01["attempts"]], [False, True])
        self.assertTrue(h3_01["boost"])
        self.assertEqual((h3_02["status"], h3_02["selected_seed"]), ("passed", 200))
        self.assertEqual(book["shots"]["shot_02"]["speed"]["dst"], "fast_02.mp4")
        self.assertNotIn("speed", book["shots"]["shot_01"])
        self.speed.assert_called_once()
        self.assertIn("继续下一镜", log)

    def test_resume_skips_passed_and_moves_past_tried_seeds(self):
        self._run("run1")
        self.assertEqual(self.seeds, [100, 101, 200])
        self.seeds.clear()
        self.speed.reset_mock()
        self._run("run2")
        self.assertEqual(self.seeds, [102, 103])  # 只重出 shot_01，且不重用 100/101
        self.speed.assert_not_called()  # shot_02 的变速段哈希没变，跳过
        attempts = state.h3_of(state.load(self.state_path, "ep_01"), "shot_01")["attempts"]
        self.assertEqual([a["run"] for a in attempts], ["run1", "run1", "run2", "run2"])
        self.assertEqual(self.shots_path.read_bytes(), self.original)


    def test_fast_failure_reaches_exit_status(self):
        def fail_fast(clip, *args, **kwargs):
            result = _fake_qa_run(clip, *args, **kwargs)
            if clip.stem.startswith("fast"):
                result["verdict"] = "fail"
            return result

        bridge.qa_shot.run.side_effect = fail_fast
        exc, _ = self._run("fast")
        self.assertIn("shot_02", str(exc))

    def test_explicit_silence(self):
        score = bridge.qa_shot.apply_match_result
        self.assertEqual(score({}, [], [])["verdict"], "unchecked")
        self.assertEqual(score({"no_dialogue": True}, [], [])["verdict"], "pass")
        self.assertEqual(score({"no_dialogue": True}, [], [{"text": "不该说话"}])["verdict"], "fail")

    def test_changed_motion_requires_rerender(self):
        self._run("run1")
        changed = json.loads(self.original)
        changed["shots"][1]["motion_prompt"] = "walk"
        self.shots_path.write_text(json.dumps(changed))
        self.seeds.clear()
        self._run("run2")
        self.assertIn(201, self.seeds)
        self.assertTrue(list((self.shots_path.parents[1] / "04_切片视频/_accepted").glob("*/shot_02.mp4")))

    def test_legacy_seed_can_be_unknown(self):
        book = state.mark_passed(state.empty_state("test"), "01", None, "old")
        self.assertIsNone(state.h3_of(book, "01")["selected_seed"])


class PartialStatusTest(unittest.TestCase):
    def test_run_json_records_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            shots = Path(tmp) / "05_ComfyUI工作流" / "shots.json"
            shots.parent.mkdir(parents=True)
            shots.write_text("{}", encoding="utf-8")
            with (mock.patch.dict(os.environ, {"AIVIDEO_MACHINE_ID": "WIN-4090D"}),
                  mock.patch.object(bridge.runlog, "gpu_name", return_value="RTX 4090D"),
                  mock.patch.object(bridge.runlog, "git_commit", return_value="abc1234"),
                  mock.patch.object(bridge, "_run_project_impl",
                                    side_effect=bridge.PartialFailure("1 个镜头未完成")),
                  redirect_stdout(io.StringIO())):
                with self.assertRaises(SystemExit) as cm:
                    bridge.run_project(str(shots), None, 60, True, None, False, 0,
                                       "medium", "cpu", True)
            self.assertEqual(cm.exception.code, 5)
            run_dir = next((shots.parent / "runs").glob("*_WIN-4090D"))
            record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
            self.assertEqual((record["status"], record["error"]), ("partial", "1 个镜头未完成"))


class SetFirstFrameTest(unittest.TestCase):
    def test_finds_load_image_by_class_type(self):
        from build_workflows import set_first_frame
        wf = {"16": {"class_type": "LoadImage", "inputs": {"image": "a.jpg"}},
              "7": {"class_type": "RandomNoise", "inputs": {"noise_seed": 1}}}
        renumbered = {"42": wf["16"], "7": wf["7"]}
        self.assertEqual(set_first_frame(renumbered, "sub/b.jpg")["42"]["inputs"]["image"], "sub/b.jpg")
        self.assertEqual(renumbered["42"]["inputs"]["image"], "a.jpg")  # 不改入参
        with self.assertRaises(SystemExit):
            set_first_frame({"7": wf["7"]}, "b.jpg")


if __name__ == "__main__":
    unittest.main()
