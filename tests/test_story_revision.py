"""Offline tests for the three new scripts, frame provenance, review and final cuts."""

import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples/new_insp_3"))

import bridge
import edit_plan
import editing
import frames
import gen_firstframes
import preflight
import render_ffmpeg
import review_board
import run_last_message as pilot
import scaffold_standalone as draft
import script_v2
import shot_spec
import state
import timeline
import visual_review
from orchestrator import SHOTS, read, save


class StoryRevision(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.docs = draft.scripts()

    def stage_one(self):
        doc = self.docs[1]
        draft.stage(self.parent, [doc])
        root = self.parent / (doc["episode_id"] + "_" + doc["title"])
        data = read(root / SHOTS)
        editing.check_compilation(root, data)
        return root, data

    def test_preview_uses_verified_store_and_17_h3_workflows(self):
        reports = draft.stage(self.parent, self.docs)
        self.assertEqual([r["seconds"] for r in reports], [26, 25, 26])
        self.assertEqual([len(r["h3_i2v_frames"]) for r in reports], [6, 6, 5])
        self.assertEqual([len(r["dissolves"]) for r in reports], [0, 1, 0])
        for r in reports:
            self.assertFalse(r["warnings"])
            self.assertGreaterEqual(len(set(r["h3_i2v_frames"])), 3)
        with self.assertRaises(FileExistsError):
            draft.stage(self.parent, self.docs)

    def test_only_a_generated_candidate_can_be_picked(self):
        root, data = self.stage_one()
        shot = data["shots"][2]  # actual crop of the pool, no GPU
        sid = shot["id"]
        frames.candidates(root, [sid])
        folder = next(frames.jobs(root, [sid]))[-1]
        frames.pick(root, sid, 1)
        frames.require_native(root, shot)
        original = frames.frame_path(root, sid).read_bytes()
        for n in [3, 1]:
            (folder / f"{n:02}.jpg").write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError, "原始候选"):
                frames.pick(root, sid, n)
            self.assertEqual(frames.frame_path(root, sid).read_bytes(), original)
        frames.frame_path(root, sid).write_bytes(b"replacement")
        save(folder / "pick.json", {"sha256": state.file_sha256(frames.frame_path(root, sid)), "candidate": 1})
        with self.assertRaisesRegex(ValueError, "原始候选"):
            frames.require_native(root, shot)
        with self.assertRaisesRegex(ValueError, "原始候选"):
            editing.sources(root)

    def test_windows_entrypoint_uses_i2v_and_guards_deliveries(self):
        root, _ = self.stage_one()
        argv = ["gen_firstframes.py", "--episode", "ep_02", "--stage", "video", "--shots", "shot_04"]
        with (patch.object(gen_firstframes, "OUT_PARENT", self.parent),
              patch.object(sys, "argv", argv), patch.object(bridge, "run_project") as run,
              patch.dict("os.environ", {"AIVIDEO_MEDIA": ""})):
            gen_firstframes.main()
            self.assertEqual(run.call_args.args[:6], (str(root / SHOTS), None, 5400, True, ["shot_04"], False))
            save(root / "07_交付/delivery.json", {"verdict": "PASS"})
            with self.assertRaises(SystemExit), patch("sys.stderr"):
                gen_firstframes.main()
            run.assert_called_once()

    def test_pilot_requires_real_decisions_and_resumes_only_ep02(self):
        doc = self.docs[1]
        root = self.parent / "ep_02_最后一条"
        source = next((draft.STORE / "raw_photos").glob("photo_08*.jpg"))
        stages = []

        def export(_):
            kind = "visual" if stages else "pick"
            page = root / "_review" / ("clips.html" if stages else "frames.html")
            html = page.read_text(encoding="utf-8")
            rows = []
            for sid, token in re.findall(r'data-shot="(shot_\d+)".*?data-kind="' + kind
                                         + r'" data-token="(\w+)"', html, re.S):
                rows.append({"episode": "ep_02", "shot": sid, "token": token, "kind": kind,
                             "decision": "1" if kind == "pick" else "pass", "note": "0.1s 测试，1.2s 测试"})
            self.assertEqual(len(rows), 6)
            file = self.parent / f"{kind}.json"
            save(file, {"schema": review_board.SCHEMA, "rows": rows})
            stages.append(kind)
            return f'"{file}"'

        def generate(path, out_dir, timeout, i2v, only, force, *args):
            self.assertTrue(i2v)
            self.assertFalse(force)
            self.assertIsNone(only)
            self.assertEqual(stages, ["pick"])
            data = read(Path(path))
            book = state.empty_state(root.name)
            for i, shot in enumerate(data["shots"], 1):
                frames.require_native(root, shot)
                sid = shot["id"]
                digest = state.text_sha(sid)
                book["shots"][sid] = {
                    "h3": {"status": "passed", "generation_key": "mock", "clip_sha": digest},
                    "speed": {"dst_sha": digest, "factor": data["speedup"]["factor"]}}
            state.save(root / "state.json", book)

        def progress(root, data, book, i):
            ready = bool(book["shots"])
            return ready, ready

        with (patch.dict("os.environ", {"AIVIDEO_MEDIA": ""}), patch("sys.stdin.isatty", return_value=False),
              patch.object(bridge, "check", return_value=0),
              patch.object(bridge, "stage", return_value={"name": source.name}),
              patch.object(bridge, "run_workflow", return_value=[str(source)]),
              patch.object(bridge, "run_project", side_effect=generate) as h3,
              patch.object(pilot.flow, "shot_progress", side_effect=progress),
              patch.object(render_ffmpeg, "produce", return_value={"waiting": "review_delivery"}) as render):
            with patch("builtins.input", return_value=""), self.assertRaises(EOFError):
                pilot.run(root, doc)
            h3.assert_not_called()
            render.assert_not_called()
            self.assertEqual(list(self.parent.glob("ep_*")), [root])
            with patch("builtins.input", side_effect=export):
                pilot.run(root, doc)
                pilot.run(root, doc)
            self.assertEqual(stages, ["pick", "visual"])
            h3.assert_called_once()
            render.assert_called_with(root, reuse=True)
            self.assertFalse((root / "07_交付/delivery.json").exists())

    def test_pilot_failed_check_creates_no_project(self):
        root = self.parent / "ep_02_最后一条"
        with patch.object(bridge, "check", return_value=1), self.assertRaises(SystemExit):
            pilot.run(root, self.docs[1])
        self.assertFalse(root.exists())

    def test_h3_log_records_actual_node_model_frames_and_hashes(self):
        root, data = self.stage_one()
        shot = data["shots"][2]
        sid = shot["id"]
        frames.candidates(root, [sid])
        frames.pick(root, sid, 1)
        ctx = SimpleNamespace(project=root, spec=data["spec"], i2v=True, shots_path=root / SHOTS,
                              out_dir=root, timeout=1, logger=Mock(), on_download=None,
                              qa_dir=root, asr_model="small", asr_device="cpu", vad=True)
        fake = root / "test.mp4"
        fake.write_bytes(b"offline stub")
        with (patch.object(bridge, "comfy_status", return_value={"ok": True}),
              patch.object(bridge, "stage", return_value={"name": "renamed.jpg"}),
              patch.object(bridge, "run_workflow", return_value=[str(fake)]),
              patch.object(bridge.qa_shot, "run", return_value={"segments": []})):
            bridge._render_and_check(ctx, shot, 0)
        log = ctx.logger.record_shot.call_args.args[3]["engine"]
        self.assertEqual(log["node"], "MiniMaxH3ImageToVideo")
        self.assertEqual(log["model"], data["spec"]["diffusion_model"])
        self.assertEqual(log["frames"], 56)
        wf = bridge._workflow_path(ctx, sid)
        self.assertEqual(read(wf)["16"]["inputs"]["image"], "renamed.jpg")
        self.assertEqual(log["workflow_sha"], state.file_sha256(wf))
        self.assertEqual(log["clip_sha"], state.file_sha256(root / (sid + ".mp4")))
        self.assertEqual(log["first_frame_sha"], state.file_sha256(frames.frame_path(root, sid)))

    def test_visual_receipt_needs_observations_on_current_action(self):
        shot = {"id": "shot_01", "seconds": 3.75, "h3_prompt": "test", "visual_check": "手扶柜门"}
        data = {"shots": [shot]}
        book = {"shots": {"shot_01": {"h3": {"clip_sha": "orig", "generation_key": "g"},
                                      "speed": {"factor": 1.04, "dst_sha": "fast"}}}}
        receipt = visual_review._identity(book, shot)
        path = visual_review.path(self.parent, "shot_01")
        def passes(note):
            save(path, {**receipt, "verdict": "pass", "note": note})
            return visual_review.summary(self.parent, data, book, {"shot_01"})["visual_pass"]
        note = "0.2s 扶柜，1.8秒 松手"
        for bad in ["无穿帮", "0.2s 1.8s", "0.2s …，1.8s …", "0.2s 扶柜，0.20s 松手", "0秒 扶柜，3.75秒 松手"]:
            self.assertEqual(passes(bad), "0/1")
        self.assertEqual(passes(note), "1/1")
        shot["visual_check"] = "头靠枕头"
        self.assertEqual(passes(note), "0/1")

    def test_mixed_cuts_keep_timeline_length_and_tail(self):
        root, data = self.stage_one()
        result = preflight.preflight(root / SHOTS)
        plan = result["plan"]
        tl = timeline.build(plan, [])
        clips = render_ffmpeg.layout(tl)
        self.assertEqual([c.dissolve for c in clips], [0, 0, 0, 0, 0, 4, 7])
        self.assertEqual(sum(c.count for c in clips), 25 * 24)
        self.assertIn("其余正片切点硬切", result["rounds"][0]["prompt"])
        for shot in data["shots"]:
            shot.pop("cut_in", None)
        save(root / SHOTS, data)
        legacy = preflight.preflight(root / SHOTS)
        self.assertEqual(len(legacy["plan"]["transitions"]), 5)
        with self.assertRaisesRegex(ValueError, "cut_in"):
            shot_spec.resolve({"cut_in": "flash"}, data["spec"])

    def test_guarded_people_require_same_scene_i2i(self):
        for field, value in [("mode", "comfy_t2i"), ("mode", "photo_crop"),
                             ("denoise", 1), ("first_frame", "foreign.jpg")]:
            with self.subTest(field=field, value=value), tempfile.TemporaryDirectory() as tmp:
                doc = read(draft.SRC / "ep_02.json")
                doc["shots"][0][field] = value
                with self.assertRaises((ValueError, SystemExit)):
                    draft.stage(Path(tmp), [doc])

    def test_old_editing_problems_are_detected(self):
        ep = {"shots": [{"id": str(i), "dialogues": ["a", "b"], "cast_ids": ["actor"]}
                        for i in range(5)]}
        warnings = script_v2.inspect_script(ep, 5, 1)[1]
        self.assertTrue(any("全片等长" in x for x in warnings))
        self.assertTrue(any("都是两句" in x for x in warnings))
        for text, unit in [("想试就点左下角团购。", "左下角"), ("肩膀抬到一半卡住了。", "一半"),
                           ("下班固定动作今晚改。", "动作"), ("先囤着下班再决定。", "下班")]:
            lines = edit_plan.wrap_line(text)
            self.assertEqual("".join(lines), text)
            self.assertTrue(any(unit in line for line in lines))
            self.assertLessEqual(max(map(len, lines)), edit_plan.LINE_LIMIT)
