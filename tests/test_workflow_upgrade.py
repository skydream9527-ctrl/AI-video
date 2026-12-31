"""Offline regressions only. No model, ComfyUI, project media or real approvals."""
import io
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_run_project as fixture
from test_ep05_face_repair import Ep05Fixture
import test_workflow_readiness as readiness

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "pipeline"))
import bridge
import editing
import fact_review
import ffmpeg_path
import frames
import gates
import package_skill
import post
import qa_shot
import quality
import render_ffmpeg as render
import review_board
import review_tools
import script_v2
import state
import store_locator
from orchestrator import read, save
from test_batch import execute


def sample(text="第二句"):
    return {"start": 0., "end": 4., "text": text,
            "words": [{"word": text, "start": 1., "end": 2.}]}


class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_short_spec_is_independent_of_previous_compile(self):
        ep = read(REPO / "examples/v3test20_batch3/insp_46.json")
        store_locator.write_project_file(self.root, REPO / "视频项目/顺风顺水休闲洗浴", ep["title"])
        ep["spec"].pop("seconds")
        for s in ep["shots"]:
            s.pop("overrides", None)
        path = self.root / "episode.json"
        save(path, ep)
        report = script_v2.compile_ready(path)
        self.assertFalse(report["errors"])
        self.assertAlmostEqual(report["duration"]["actual_sec"], 32, delta=.03)
        data = read(self.root / editing.SHOTS)
        self.assertAlmostEqual(data["spec"]["seconds"], 124/24, places=5)
        self.assertTrue(all(s["frames"] == 124 for s in data["shots"]))
        save(path, {**ep, "spec": {**ep["spec"], "frames": 243, "steps": 9}})
        script_v2.compile_ready(path)
        save(path, ep)
        script_v2.compile_ready(path)
        self.assertEqual(read(self.root / editing.SHOTS), data)
        for fields in ({"frames": 91}, {"length": "short", "frames": 124}, {"broll": True}, {"point": "unknown"}):
            save(path, {**ep, "shots": [{**ep["shots"][0], **fields}]})
            with self.assertRaises(ValueError):
                script_v2.compile_ready(path)
        save(path, {**ep, "spec": {**ep["spec"], "seconds": 10.125}})
        with self.assertRaisesRegex(ValueError, "seconds"):
            script_v2.compile_ready(path)

    def test_material_difference_is_not_a_retry(self):
        for said, heard in [("两百多", "三百多"), ("七十分钟", "十七分钟"),
                            ("浴资含泡澡", "浴资不含泡澡"), ("随时退", "不能随时退")]:
            result = qa_shot.apply_match_result({}, [said], [sample(heard)])
            self.assertEqual(result["verdict"], "pass")
            self.assertTrue(result["fact_issues"])
        self.assertFalse(fact_review.issues(["七十分钟"], [sample("70分钟。")]))
        self.assertFalse(fact_review.issues(["再待一会儿"], [sample("再待会")]))
        self.assertTrue(fact_review.issues(["两百五元"], [sample("205元")]))
        result = qa_shot.apply_match_result({}, ["两百多"], [sample("200多")])
        self.assertEqual(result["verdict"], "pass")
        self.assertFalse(result["fact_issues"])
        refs = {"fact_guardrails": {"confirmed_facts": ["两百多"]}}
        for role, waiting in (("猜价", False), ("承诺", True)):
            self.assertEqual(bool(fact_review.declared({"lines": ["三百多"], "fact_roles": [role]}, refs)), waiting)

    def test_claims_need_matching_conditions_not_just_keywords(self):
        for spoken, reference in [
            ("停车免费", "停车不免费"), ("可以随时退", "不支持随时退"),
            ("不能随时退", "支持随时退"), ("停车免费", "饮料免费"),
            ("随时退", "工作日随时退"), ("五元", "19.5元"),
            ("七十分钟", "不是70分钟"),
        ]:
            with self.subTest(spoken=spoken, reference=reference):
                data = {"fact_guardrails": {"confirmed_facts": [reference]}}
                shot = {"lines": [spoken], "fact_roles": ["承诺"]}
                self.assertTrue(fact_review.declared(shot, data))
        refs = {"fact_guardrails": {"confirmed_facts": ["70 分钟 SPA", "随时退，过期不怕"]}}
        shot = {"lines": ["七十分钟", "随时退，过期不怕"], "fact_roles": ["承诺", "纠正"]}
        self.assertFalse(fact_review.declared(shot, refs))

    def test_skill_check_on_windows_checkout(self):
        src = self.root / "ai-video-production"
        src.mkdir()
        doc = src / "SKILL.md"
        rules = self.root / "rules.md"
        with mock.patch.multiple(package_skill, SRC=src, ZIP=self.root / "skill.zip", RULES=rules):
            doc.write_bytes(b"first\nsecond\n")
            package_skill.package()
            doc.write_bytes(b"first\r\nsecond\r\n")
            rules.write_bytes(rules.read_bytes().replace(b"\n", b"\r\n"))
            package_skill.package(check=True)
            doc.write_bytes(b"changed\r\n")
            with self.assertRaises(SystemExit):
                package_skill.package(check=True)

    def test_word_timing_and_segment_fallback(self):
        s = sample("来了走了")
        s["words"] = [{"word": "来了", "start": .4, "end": 1.2},
                      {"word": "走了", "start": 3., "end": 3.7}]
        rows = qa_shot.match_lines(["来了", "走了"], [s])["matches"]
        self.assertEqual((rows[0]["end"], rows[1]["start"]), (1.2, 3.))
        for bad in (0.2, 3.8, float("nan"), None):
            s["words"][1]["start"] = bad
            self.assertFalse(qa_shot.word_spans(s))
            self.assertEqual(qa_shot._timed_chars([s])[1]["end"], 2)
        with (mock.patch("qa_shot.transcribe", return_value=[sample()]),
              mock.patch("qa_shot.require_ffmpeg"), mock.patch("qa_shot.probe_duration", return_value=1.5)):
            clip = self.root / "dummy"
            clip.write_bytes(b"a")
            report = qa_shot.run(clip, ["第二句"], self.root, make_sheet=False, device="cpu")
            self.assertEqual(report["timing_fallbacks"], 1)
            self.assertEqual(report["asr_profile"]["compute_type"], "int8")

    def test_unknown_submission_is_held(self):
        wf = self.root / "wf.json"
        save(wf, {"key": 1})
        with mock.patch("bridge.request.urlopen", side_effect=TimeoutError()) as submit:
            with self.assertRaises(TimeoutError):
                bridge.run_workflow(str(wf), str(self.root), 60)
            with self.assertRaisesRegex(SystemExit, "勿重复提交"):
                bridge.run_workflow(str(wf), str(self.root), 60)
            self.assertEqual(submit.call_count, 1)

    def test_trim_protects_non_dialogue_and_unreliable_timing(self):
        shot = {"lines": ["第二句"]}
        qa = {"duration": 4, "segments": [sample()]}
        silence = [[0, .8], [3, 4]]
        self.assertEqual(review_tools.edges(shot, qa, silence, False)[:2], (.6, 1))
        for change in ({"lines": []}, {"subtitle_timing": {"spans": [[1, 2]]}}, {"subtitle_mask": {"x": 1}}):
            self.assertEqual(review_tools.edges({**shot, **change}, qa, silence, False)[:2], (0, 0))
        self.assertEqual(review_tools.edges(shot, qa, [], False)[:2], (0, 0))
        qa["segments"][0].pop("words")
        self.assertEqual(review_tools.edges(shot, qa, silence, False)[:2], (0, 0))

    def test_caption_position_and_post_validation(self):
        style = post.style({"post": {"subtitle_center": .7, "tail_center": .75,
                                     "shadow": 2, "bold": True, "outline": 3}})
        row = {"lines": ["测试"], "start": 0, "end": 1}
        ass = render.ass_text({"style": style, "subtitles": [row, {**row, "tail": True}]},
                              SimpleNamespace(family="Test", cell=1))
        self.assertIn(r"\pos(360,896)", ass)
        self.assertIn(r"\pos(360,960)", ass)
        self.assertIn(",3,2,5,", ass)
        for config in ({"post": {"subtitle_center": .95}}, {"post": {"duck_db": 8}}, {"bgm": "../bad.mp3"}):
            with self.assertRaises(ValueError):
                post.options(config)

    def test_speech_graph_audio_only(self):
        ff = ffmpeg_path.find_ffmpeg()
        if not ff:
            self.skipTest("ffmpeg not found")
        ffmpeg_path.require_filters(ff, ["ebur128", "silencedetect", "loudnorm", "acompressor"])
        data = {"style": {"mix": "speech"}, "assets": {"a": {"path": "a"}, "b": {"path": "b"}},
                "video_tracks": [{"file": "a", "type": "video", "start": 0., "end": 4.}],
                "audio_tracks": [{"gain_db": 0}, {"file": "b", "volume_db": -18}],
                "transitions": [], "subtitles": [{"start": 1., "end": 2.}, {"start": 3., "end": 4., "tail": True}]}
        _, graph = render.sound_args(data)
        self.assertNotIn("t-3.0000", graph)
        self.assertIn("t-1.0000", graph)
        out = self.root / "noise.wav"
        cmd = [ff, "-nostdin", "-loglevel", "error"]
        for _ in range(3):
            cmd += ["-f", "lavfi", "-i", "anoisesrc=duration=4:sample_rate=48000:seed=123"]
        subprocess.run(cmd + ["-filter_complex", graph, "-map", "[sound]", str(out)], check=True)
        levels = quality.analyze(ff, out, True)
        self.assertLess(levels["dbtp"], -1.5)
        self.assertAlmostEqual(levels["lufs"], -16, delta=2)
        data["style"] = {}
        self.assertNotIn("loudnorm", render.sound_args(data)[1])


class Resume(unittest.TestCase):
    def setUp(self):
        case = self.case = fixture.RunProjectIsolationTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.root = case.shots_path.parents[1]
        save(self.root.parents[1] / "store_profile.json", {})
        self.raw = self.root / editing.QA / "shot_02.asr.json"
        self.fast = self.raw.with_name("fast_02.asr.json")

    def generate(self, model="small"):
        with redirect_stdout(io.StringIO()):
            bridge._run_project_impl(self.case.shots_path, None, 60, False, ["shot_02"], False,
                                     0, model, "cpu", True, mock.Mock(run_dir=Path("test")))

    def test_interrupted_raw_download_uses_one_seed(self):
        qa_shot.run.side_effect = RuntimeError("interrupt")
        with self.assertRaises(RuntimeError):
            self.generate()
        row = read(self.case.state_path)["shots"]["shot_02"]["h3"]
        self.assertEqual(row["status"], "downloaded")
        self.assertEqual(row["attempts"][0]["prompt_id"], "p200")
        qa_shot.run.side_effect = fixture._fake_qa_run
        self.generate()
        self.assertEqual(self.case.seeds, [200])
        self.assertEqual(len(read(self.case.state_path)["shots"]["shot_02"]["h3"]["attempts"]), 1)

    def test_changed_decoder_rechecks_previously_failed_source(self):
        self.generate()
        book = read(self.case.state_path)
        state.save(self.case.state_path, state.mark_failed(book, "shot_02", "fixture"))
        for qa in (self.raw, self.fast):
            save(qa, {**read(qa), "asr_profile": qa_shot.profile("small", "cpu", True),
                      "verdict": "fail"})
        qa_shot.run.reset_mock()
        self.generate("medium")
        self.assertEqual(qa_shot.run.call_count, 2)
        self.assertEqual((self.case.seeds, self.case.speed.call_count), ([200], 1))

    def test_interrupted_fast_asr_never_reencodes(self):
        def stop(clip, *args, **kwargs):
            if clip.stem == "fast_02":
                raise RuntimeError("interrupt")
            return fixture._fake_qa_run(clip, *args, **kwargs)
        qa_shot.run.side_effect = stop
        with self.assertRaises(RuntimeError):
            self.generate()
        qa_shot.run.side_effect = fixture._fake_qa_run
        self.generate()
        self.assertEqual(self.case.seeds, [200])
        self.assertEqual(self.case.speed.call_count, 1)

    def test_rule_and_model_invalidation(self):
        self.generate()
        for qa in (self.raw, self.fast):
            save(qa, {**read(qa), "asr_profile": qa_shot.profile("small", "cpu", True),
                      "qa_version": -1, "segments": [sample()]})
        qa_shot.run.reset_mock()
        self.generate()
        qa_shot.run.assert_not_called()
        self.generate("medium")
        self.assertEqual(qa_shot.run.call_count, 2)
        self.assertEqual((self.case.seeds, self.case.speed.call_count), ([200], 1))

    def test_recheck_only_fast_and_protect_delivery(self):
        self.generate()
        original = self.raw.read_bytes()
        self.case.speed.reset_mock()
        qa_shot.run.reset_mock()

        def fake(*a, settings, **kw):
            return {**fixture._fake_qa_run(*a, **kw), "asr_profile": settings, "segments": [sample()]}
        qa_shot.run.side_effect = fake
        args = ["recheck", self.root, "--shots", "shot_02", "--asr-model", "medium"]
        before = [p.read_bytes() for p in [self.fast, self.case.state_path]]
        self.assertTrue(execute(*args, "--compare")["compare_only"])
        self.assertEqual(before, [p.read_bytes() for p in [self.fast, self.case.state_path]])
        qa_shot.run.reset_mock()
        self.assertEqual(execute(*args)["exit_code"], 0)
        self.assertEqual(self.raw.read_bytes(), original)
        self.assertEqual(read(self.fast)["asr_profile"]["model"], "medium")
        self.assertEqual(self.case.seeds, [200])
        self.case.speed.assert_not_called()
        save(self.root / "07_交付/delivery.json", {})
        with self.assertRaisesRegex(ValueError, "交付"):
            execute(*args)
        self.assertEqual(qa_shot.run.call_count, 1)

    def test_partial_decode_does_not_replace_old_qa(self):
        self.generate()
        before = (self.raw.read_bytes(), self.fast.read_bytes())
        qa_shot.run.side_effect = [read(self.raw), RuntimeError("interrupted")]
        with self.assertRaises(RuntimeError):
            execute("recheck", self.root, "--shots", "shot_02", "--track", "both")
        self.assertEqual(before, (self.raw.read_bytes(), self.fast.read_bytes()))

    def test_fact_gate_binds_both_transcripts(self):
        self.generate()
        data = read(self.case.shots_path)
        shot = data["shots"][1]
        save(self.raw, {**read(self.raw), "segments": [sample("第三句")]})
        save(self.fast, {**read(self.fast), "segments": [sample()]})
        with self.assertRaises(fact_review.Pending):
            fact_review.require(self.root, data)
        execute("review-facts", self.root, "shot_02", "pass", "--note", "fixture")
        self.assertFalse(fact_review.inspect(self.root, shot, 2)["pending"])
        save(self.fast, {**read(self.fast), "model": "new"})
        self.assertTrue(fact_review.inspect(self.root, shot, 2)["pending"])


class ReviewExisting(Ep05Fixture, unittest.TestCase):
    def test_archived_reports_do_not_create_unactionable_fact_tasks(self):
        path = self.ep / editing.QA / "fast_01.asr.json"
        save(path, {**read(path), "segments": [sample("免费，七百元")]})
        self.assertIn("shot_01", execute("status", self.cam)["episodes"][0]["fact_pending"])
        # Like a Git checkout on another machine, keep the delivery manifest but no export.
        save(self.ep / "07_交付/delivery.json", {"file": "final.mp4"})
        row = execute("status", self.cam)["episodes"][0]
        self.assertEqual(row["next_actions"], ["verify_media"])
        self.assertFalse(row.get("fact_pending"))

    def test_replaced_video_rejects_only_its_own_decision(self):
        html = Path(execute("review-board", self.cam)["page"]).read_text(encoding="utf8")
        tokens = re.findall('data-kind="visual" data-token="([a-f0-9]+)"', html)
        self.assertEqual(len(tokens), 3)
        rows = [{"episode": "ep_05", "shot": f"shot_{i+1:02}", "decision": "pass",
                 "kind": "visual", "token": token, "note": "fixture"} for i, token in enumerate(tokens[:2])]
        path = self.cam / "_review/decisions.json"
        save(path, {"schema": review_board.SCHEMA, "rows": rows})
        fast = self.ep / editing.CLIPS / "fast/fast_01.mp4"
        fast.write_bytes(b"replacement")
        result = execute("apply-reviews", self.cam, path)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual(result["applied"], [("ep_05", "shot_02", "visual")])
        self.assertFalse((self.ep / editing.QA / "shot_03.visual.json").exists())

    def test_trim_budget_is_read_only(self):
        path = self.ep / editing.QA / "fast_02.asr.json"
        qa = read(path)
        qa.update(duration=10, segments=[sample("".join(qa["expected"]))])
        save(path, qa)
        old = {p: state.file_sha256(p) for p in self.ep.rglob("*") if p.is_file()}
        with (mock.patch("quality.analyze", return_value={"quiet": [[0, .7], [9, 10]]}),
              mock.patch("review_tools.require_ffmpeg", return_value="ffmpeg")):
            report = execute("trim-preview", self.ep, "--max-loss", ".25", "--protect", "shot_01", "shot_03")
        self.assertLessEqual(report["before_sec"] - report["after_sec"], .251)
        self.assertEqual(report["shots"][0]["trim_frames"], [0, 0])
        self.assertEqual(old, {p: state.file_sha256(p) for p in self.ep.rglob("*") if p.is_file()})

    def test_post_only_keeps_generation_and_speed(self):
        path = self.ep / "episode.json"
        data = read(path)
        save(path, {**data, "post": {"mix": "speech", "subtitle_center": .70}})
        self.assertFalse(script_v2.compile_ready(path)["errors"])
        revised, _, tasks = review_tools.inputs(self.ep, None, "both")
        self.assertEqual(len(tasks), 6)
        self.assertEqual(post.style(revised)["subtitle_center"], .70)


class Board(unittest.TestCase):
    def setUp(self):
        case = readiness.Duration()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.folder = case.folder
        self.root = case.sample()
        script_v2.compile_ready(self.root / "episode.json")
        self.directory = next(frames.jobs(self.root))[-1]
        self.directory.mkdir(parents=True, exist_ok=True)
        self.candidate = self.directory / "01.jpg"
        self.candidate.write_bytes(b"fixture")

    def board(self):
        page = Path(execute("review-board", self.folder, "--batch", "0")["page"])
        html = page.read_text(encoding="utf8")
        self.assertIn('data-kind="pick"', html)
        token = re.search('data-kind="pick" data-token="([a-f0-9]+)"', html)[1]
        row = {"episode": "ep_01", "shot": "shot_01", "decision": "1", "kind": "pick", "token": token}
        path = self.folder / "_review/reviews.json"
        save(path, {"schema": review_board.SCHEMA, "rows": [row]})
        return path

    def test_batch_run_skips_valid_delivery_before_recompile(self):
        folder = self.root / "07_交付"
        folder.mkdir(exist_ok=True)
        artifact, report = folder / "fixture.mp4", folder / "质检报告.md"
        artifact.write_bytes(b"fixture")
        report.write_text("fixture", encoding="utf8")
        save(folder / "delivery.json", {
            "file": artifact.name, "sha256": state.file_sha256(artifact),
            "verdict": "PASS", "report_sha": state.file_sha256(report),
            "dependencies": {editing.SHOTS.as_posix(): state.file_sha256(self.root / editing.SHOTS)},
        })
        before = {p: state.file_sha256(p) for p in self.root.rglob("*") if p.is_file()}
        with mock.patch("orchestrator.advance", return_value={"ready": "recompiled"}) as advance:
            for action in ("run", "resume"):
                result = execute(action, self.folder, "--episodes", "ep_01", "--stage", "compile")
                self.assertEqual(result["episodes"]["ep_01"], {"ready": "delivered"})
            advance.assert_not_called()
        self.assertEqual(before, {p: state.file_sha256(p) for p in self.root.rglob("*") if p.is_file()})

    def test_candidate_change_and_replay(self):
        path = self.board()
        self.candidate.write_bytes(b"replacement")
        rejected = execute("apply-reviews", self.folder, path)
        self.assertEqual(len(rejected["skipped"]), 1)
        self.assertFalse(frames.frame_path(self.root, "shot_01").exists())
        path = self.board()
        self.assertEqual(len(execute("apply-reviews", self.folder, path)["applied"]), 1)
        self.assertEqual(execute("apply-reviews", self.folder, path)["exit_code"], 6)

    def test_shared_asset_gates_and_no_implicit_approval(self):
        path = self.board()
        store = self.folder.parents[1]
        shared = store / "shared_assets/BGM_test.mp3"
        shared.parent.mkdir(exist_ok=True)
        shared.write_bytes(b"fixture")
        self.assertEqual(gates.waiting(store, "store"), "approve_store")
        self.assertEqual(execute("apply-reviews", self.folder, path)["exit_code"], 6)
        execute("approve", store, "store", "--note", "fixture")
        self.assertIsNone(gates.waiting(store, "store"))
        shared.write_bytes(b"replacement")
        self.assertEqual(gates.waiting(store, "store"), "approve_store")
