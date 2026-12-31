"""Offline acceptance for variable lengths, local motion and moving an edit."""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "pipeline"))

import asset_paths
import bridge
import build_workflows
import campaign
import delivery
import editing
import flow
import frames
import jy_flow
import jy_progress
import photo_motion
import preflight
import review_tools
import script_v2
import shot_spec
import state
import store_locator
import timeline
import visual_review
from orchestrator import SHOTS, read, save


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.root = self.temp / "单集"
        self.root.mkdir()
        self.ep = read(REPO / "examples/v3test20_batch3/insp_46.json")
        store_locator.write_project_file(self.root, REPO / "视频项目/顺风顺水休闲洗浴", self.ep["title"])

    def compile(self):
        path = self.root / "episode.json"
        save(path, self.ep)
        result = script_v2.compile_ready(path)
        self.assertFalse(result["errors"])
        return read(self.root / SHOTS)

    def test_candidate_46_preserves_fixed_motion_and_refits_only_h3(self):
        self.ep["shots"][1]["broll"] = True
        self.ep["shots"][4].update(broll=True, motion="pull_out")
        data = self.compile()
        result = preflight.preflight(self.root / SHOTS)
        self.assertEqual(result["workload"]["broll"], ["shot_02", "shot_05"])
        self.assertEqual(len(result["workload"]["h3"]), 6)
        self.assertAlmostEqual(result["plan"]["total"], 32, places=2)
        self.assertAlmostEqual(data["speedup"]["factor"], 1.127, places=3)
        for n in (1, 4):
            self.assertEqual(result["plan"]["segments"][n]["duration"], 1.5)
            with self.assertRaisesRegex(ValueError, "H3"):
                build_workflows.build(data["shots"][n], data["spec"], True)

    def test_reorder_length_and_id_keep_other_source_keys(self):
        before = self.compile()

        def keys(data):
            return {s["id"]: bridge.generation_key(self.root, s, data["spec"], True)
                    for s in data["shots"] if not s.get("broll")}

        for s in before["shots"]:
            frame = frames.frame_path(self.root, s["id"])
            frame.parent.mkdir(parents=True, exist_ok=True)
            frame.write_bytes(b"unchanged")
        old = keys(before)
        self.ep["shots"][1].update(length="short")
        after = self.compile()
        self.assertEqual([k for k, v in keys(after).items() if v != old[k]], ["shot_02"])
        self.assertEqual(build_workflows.build(after["shots"][1], after["spec"], True)["6"]["inputs"]["length"], 90)
        jobs = {sid: d.name for sid, *_, d in frames.jobs(self.root)}
        self.ep["shots"].insert(1, {**self.ep["shots"][4], "id": "shot_09", "broll": True})
        moved = self.compile()
        self.assertEqual(keys(after), keys(moved))
        for sid, *_, folder in frames.jobs(self.root):
            if sid in jobs:
                self.assertEqual(folder.name, jobs[sid])
        self.assertEqual(shot_spec.fast_stem(moved["shots"][2], 3), "fast_02")

    def test_invalid_lengths_and_unsafe_motion_are_rejected(self):
        original = self.ep["shots"][1]
        for change in ({"frames": 100}, {"length": "unknown"}, {"length": "mid", "frames": 90},
                       {"length": "long", "seconds": 5}, {"broll": "true"},
                       {"broll": True, "motion": "pan"}, {"broll": True, "mode": "comfy_i2i"},
                       {"broll": True, "frames": 90}, {"broll": True, "cast": ["regular_guest"]},
                       {"broll": True, "say": [["regular_guest", "对白"]]}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "shot_02"):
                self.ep["shots"][1] = {**original, **change}
                self.compile()

    def local_shot(self):
        self.ep.update(shots=[{**self.ep["shots"][1], "broll": True}], fit_duration=False)
        self.ep.pop("planned_duration")
        data = self.compile()
        shot = data["shots"][0]
        sid = shot["id"]
        directory = next(frames.jobs(self.root, [sid]))[-1]
        directory.mkdir(parents=True)
        (directory / "01.jpg").write_bytes(b"mock safe crop")
        frames.pick(self.root, sid, 1)

        def fake(args, check):
            self.assertIn("anullsrc=r=48000:cl=stereo", args)
            self.assertIn("zoompan", args[args.index("-vf") + 1])
            Path(args[-1]).write_bytes(b"mock local motion")

        with (patch("bridge.require_ffmpeg", return_value="ffmpeg"),
              patch("photo_motion.subprocess.run", side_effect=fake) as encode,
              patch("bridge.run_workflow") as h3, patch("bridge.qa_shot.run") as asr,
              patch("bridge.speed_up") as speed, redirect_stdout(io.StringIO())):
            for _ in range(2):
                bridge._run_project_impl(self.root / SHOTS, None, 30, True, None, False,
                                         0, "small", "cpu", True, Mock())
            encode.assert_called_once()
            for stub in (h3, asr, speed):
                stub.assert_not_called()
        return data, shot

    def test_motion_cache_requires_current_crop_clip_and_visual_review(self):
        data, shot = self.local_shot()
        book = read(self.root / "state.json")
        self.assertEqual(set(book["shots"][shot["id"]]), {"broll"})
        self.assertEqual(editing.prepare(self.root)["waiting"], "review_visual")
        receipt = visual_review.record(self.root, shot["id"], "pass", "模拟画面")
        self.assertIn("broll", receipt)
        self.assertTrue(editing.sources(self.root))
        self.assertEqual(review_tools.preview(self.root)["shots"][0]["trim_frames"], [0, 0])
        self.assertEqual(review_tools.inputs(self.root, None, "both")[2], [])
        shot["motion"] = "pull_out"
        self.assertEqual(flow.shot_progress(self.root, data, book, 1), (False, False))
        shot["motion"] = "push_in"
        photo_motion.path(self.root, shot).write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "实拍动效"):
            editing.sources(self.root)

    def test_optional_rounds_do_not_change_inputs_or_block_package(self):
        data, shot = self.local_shot()
        visual_review.record(self.root, shot["id"], "pass", "模拟画面")
        editing.prepare(self.root)
        out = self.root / editing.EDIT
        self.assertFalse((out / "rounds").exists())
        plan = read(out / "edit_plan.json")
        self.assertEqual(plan["expect"]["duration"], plan["total"])
        self.assertNotIn("rounds", plan)
        before = (out / "inputs.json").read_bytes()
        self.assertTrue(editing.prepare(self.root, jianying=True)["rounds"])
        self.assertEqual((out / "inputs.json").read_bytes(), before)
        req = out / "rounds/r01_request.json"
        self.assertEqual(read(req)["attachments"][0]["scope"], "episode")
        self.assertTrue(jy_flow._prompt_and_files(jy_flow.load_request(req))[1])
        session = out / "rounds/session.json"
        save(session, {"tasks": [{"round": "r01", "status": "completed"}]})
        editing.prepare(self.root, jianying=True)
        self.assertEqual(read(session)["tasks"][0]["status"], "completed")
        (out / "rounds").rename(out / "old")
        kit = editing.package(editing.current(self.root), out)
        self.assertTrue((kit / "剪辑说明.md").is_file())
        self.assertEqual((out / "inputs.json").read_bytes(), before)


class Move(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.store = self.base / "门店"
        save(self.store / "store_profile.json", {})
        self.root = self.store / "episodes/ep"
        self.clip = self.root / "04_切片视频/fast/fast_01.mp4"
        self.card = self.store / "shared_assets/尾卡.jpg"
        for f in [self.clip, self.card]:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(f.name.encode())
        self.out = self.root / editing.EDIT
        plan = {"segments": [{"file": self.clip.name, "start": 0, "end": 1}],
                "subtitles": [], "bgm": {}, "transitions": [], "total": 1}
        timeline.write(self.out, plan, [self.clip, self.card])

    def move(self):
        self.store.rename(self.base / "新位置")
        return self.base / "新位置/episodes/ep"

    def test_moved_rounds_rebind_local_attachments_and_reject_swapped_export(self):
        import verify_export

        req = self.out / "rounds/r01_request.json"
        save(req, {"prompt_file": "r01.md", "attachments": [
            {**asset_paths.reference(self.root, self.clip), "name": self.clip.name}]})
        req.with_name("r01.md").write_text("mock", encoding="utf-8")
        export = self.root / "07_交付/剪映轮次/demo.mp4"
        export.parent.mkdir(parents=True)
        export.write_bytes(b"mock")
        save(req.with_name("session.json"), {
            "exports": [{"round": "r01", **asset_paths.reference(self.root, export)}]})
        new = self.move()
        request = new / req.relative_to(self.root)
        _, files = jy_flow._prompt_and_files(jy_flow.load_request(request))
        self.assertEqual(Path(files[0]["path"]), new / self.clip.relative_to(self.root))
        video = verify_export.pick_video(request, "r01", None)
        self.assertEqual(video, new / export.relative_to(self.root))
        video.write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "已变更"):
            verify_export.pick_video(request, "r01", None)

    def test_move_rechecks_scope_and_hash(self):
        raw = read(self.out / "timeline.json")
        self.assertEqual(raw["assets"][self.card.name]["scope"], "shared")
        self.assertEqual(raw["assets"][self.clip.name]["scope"], "episode")
        new = self.move()
        data = timeline.load(new)
        path = Path(data["assets"][self.card.name]["path"])
        self.assertTrue(path.is_relative_to(self.base / "新位置"))
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "缺失"):
            timeline.load(new)

    def test_legacy_windows_paths_only_rebased_in_memory(self):
        file = self.out / "timeline.json"
        raw = read(file)
        raw["schema"] = "ai-video-timeline/v2"
        for k, v in raw["assets"].items():
            v.pop("scope")
            v["path"] = "D:\\old\\" + str((self.clip if k == self.clip.name else self.card)
                                         .relative_to(self.store)).replace("/", "\\")
        save(file, raw)
        original = file.read_bytes()
        new = self.move()
        self.assertTrue(Path(timeline.load(new)["assets"][self.clip.name]["path"]).exists())
        self.assertEqual((new / editing.EDIT / "timeline.json").read_bytes(), original)

    def test_missing_media_and_path_escape_fail_closed(self):
        ref = asset_paths.reference(self.root, self.clip)
        for bad in ("../尾卡.jpg", "Z:/file.jpg", "\\\\host\\share\\file.jpg", "/tmp/a.jpg"):
            with self.assertRaises(ValueError):
                asset_paths.checked(self.root, {**ref, "path": bad})
        with self.assertRaises(ValueError):
            asset_paths.checked(self.root, {**ref, "scope": "unknown"})
        self.clip.rename(self.clip.with_suffix(".old"))
        with self.assertRaisesRegex(ValueError, "缺失"):
            timeline.load(self.root)

    def test_verified_export_follows_new_root_and_detects_missing_file(self):
        save(self.out / "inputs.json", {})
        video = self.out / "render/final.mp4"
        video.parent.mkdir()
        video.write_bytes(b"mock")
        check = self.out / "rounds/r04_verify.json"
        report = {"verdict": "PASS", **asset_paths.report_fields(self.root, "video", video)}
        save(check, report)
        save(self.root / delivery.EVIDENCE, {"inputs": state.file_sha256(self.out / "inputs.json"),
             "video_sha": report["video_sha"], "check": state.file_sha256(check)})
        new = self.move()
        self.assertTrue(delivery.verified(new))
        self.assertEqual(campaign.delivery_status(new), "verified")
        self.assertEqual(Path(delivery.report(new)["video"]), new / editing.EDIT / "render/final.mp4")
        (new / editing.EDIT / "render/final.mp4").rename(new / "other.mp4")
        self.assertFalse(delivery.verified(new))
        self.assertEqual(campaign.delivery_status(new), "media_missing")

    def test_audit_rejects_missing_or_replaced_inputs_even_when_assets_match(self):
        inputs = self.out / "inputs.json"
        save(inputs, {"06_剪映工程/timeline.json": state.file_sha256(self.out / "timeline.json")})
        check = self.root / delivery.CHECK
        report = {"verdict": "PASS", **asset_paths.report_fields(self.root, "video", self.clip)}
        save(check, report)
        save(self.root / delivery.EVIDENCE, {"inputs": state.file_sha256(inputs),
             "video_sha": report["video_sha"], "check": state.file_sha256(check)})
        self.assertEqual(editing.check_edit(self.root)["exit_code"], 0)
        inputs.rename(self.out / "original.json")
        audit = editing.check_edit(self.root)
        self.assertEqual(audit["waiting"], "verify_media")
        self.assertIn("inputs.json", audit["missing"])
        save(inputs, {})
        audit = editing.check_edit(self.root)
        self.assertEqual(audit["exit_code"], 5)
        self.assertIn("inputs.json", audit["changed"])

    def test_legacy_render_requires_original_clean_plate_after_a_move(self):
        inputs = self.out / "inputs.json"
        inputs.write_bytes(b"{}\n")
        folder = self.out / "render"
        folder.mkdir()
        clean = folder / "clean.mp4"
        clean.write_bytes(b"clean")
        video = folder / "final.mp4"
        video.write_bytes(b"final")
        receipt = {"inputs": state.file_sha256(inputs), "video_sha": state.file_sha256(video),
                   "clean_sha": state.file_sha256(clean)}
        save(folder / "render.json", receipt)
        report = folder / "final_verify.json"
        save(report, {"video": str(video), "video_sha": receipt["video_sha"], "verdict": "PASS",
                      "baseline": str(clean)})
        save(self.root / delivery.EVIDENCE, {"renderer": "ffmpeg", "inputs": receipt["inputs"],
             "report": report.relative_to(self.root).as_posix(), "video_sha": receipt["video_sha"],
             "check": state.file_sha256(report)})
        inputs.write_bytes(b"{}\r\n")
        root = self.move()
        self.assertTrue(delivery.rendered(root, receipt["video_sha"],
                        state.file_sha256(root / editing.EDIT / "inputs.json")))
        moved = root / editing.EDIT / "render/clean.mp4"
        self.assertEqual(editing.check_edit(root)["exit_code"], 0)
        moved.rename(root / "other.mp4")
        result = editing.check_edit(root)
        self.assertEqual(result["waiting"], "verify_media")
        self.assertEqual(result["delivery"], "media_missing")
        self.assertIn("字幕基线", result["missing"])

    def test_changed_subtitle_baseline_invalidates_round_and_final_delivery(self):
        inputs = self.out / "inputs.json"
        save(inputs, {})
        base = self.root / "07_交付/剪映轮次/r01.mp4"
        base.parent.mkdir(parents=True)
        base.write_bytes(b"original")
        report = {"verdict": "PASS", "info": {"duration": 1},
                  **asset_paths.report_fields(self.root, "video", self.clip),
                  **asset_paths.report_fields(self.root, "baseline", base)}
        check = self.root / delivery.CHECK
        save(check, report)
        save(self.root / delivery.EVIDENCE, {"inputs": state.file_sha256(inputs),
             "video_sha": report["video_sha"], "check": state.file_sha256(check)})
        self.assertTrue(jy_progress.checked(check.parent, "r04", {}))
        base.write_bytes(b"replaced")
        self.assertFalse(jy_progress.checked(check.parent, "r04", {}))
        self.assertFalse(delivery.verified(self.root))
        with patch("delivery.current"), patch("delivery.require_ffmpeg", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "verify"):
                delivery.deliver(self.root, self.clip, "mock", "mock", "mock")

    def test_git_newline_conversion_is_reported_separately_from_changed_inputs(self):
        source = self.root / "episode.json"
        source.write_bytes(b'{\r\n  "frames": 124\r\n}\r\n')
        save(self.out / "inputs.json", {"episode.json": state.file_sha256(source)})
        source.write_bytes(source.read_bytes().replace(b"\r\n", b"\n"))
        report = editing.check_edit(self.root)
        self.assertEqual(report["line_endings"], ["episode.json"])
        self.assertEqual(report["exit_code"], 0)
        source.write_bytes(source.read_bytes().replace(b"124", b"243"))
        self.assertEqual(editing.check_edit(self.root)["changed"], ["episode.json"])
        self.clip.write_bytes(b"v\r\n")
        before = state.file_sha256(self.clip)
        self.clip.write_bytes(b"v\n")
        self.assertFalse(state.evidence_matches(self.clip, before))

    def test_offline_audit_never_prepares_or_rewrites(self):
        import aiv

        new = self.move()
        path = new / editing.EDIT / "timeline.json"
        original = path.read_bytes()
        with patch("editing.prepare", side_effect=AssertionError):
            result = aiv.dispatch(aiv.parser().parse_args(["check-edit", str(new)]))
            self.assertEqual(result["exit_code"], 0)
            self.assertEqual(result["checked"], 2)
            clip = new / "04_切片视频/fast/fast_01.mp4"
            clip.rename(new / "misplaced.mp4")
            result = editing.check_edit(new)
            self.assertEqual(result["waiting"], "verify_media")
            self.assertEqual(result["missing"], [clip.name])
            self.assertEqual(path.read_bytes(), original)
