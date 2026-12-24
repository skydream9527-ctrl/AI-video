"""用归档的 seed、听写、镜头结构与临时媒体回放 12-24 修复，不提交 GPU。"""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples"))

import bridge
import editing
import frames
import gates
import repair_ep05_20261224 as fix
import repair_pilots_20261223 as pilots
import state
import visual_review
from campaign import campaign_status
from orchestrator import SHOTS, read, save
from script_v2 import compile_ready


class Ep05Fixture:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.work = base / "work"
        store = base / "original/stores/sample"
        cam = self.cam = store / "campaigns/v3test20"
        ep = self.ep = cam / "episodes/ep_05"
        (store / "shared_assets").mkdir(parents=True)
        (store / "shared_assets/门头尾卡.jpg").touch()
        save(store / "store_profile.json", {"store_name": "sample", "style_lock": "Soft light, no text.", "photos": []})
        save(store / "cast_bible.json", {"characters": [
            {"id": "alien_guest", "name_en": "A-Xing", "lock": "young man with silver antennae."},
            {"id": "regular_guest", "name_en": "Lao Zhou", "lock": "older man, no antennae."},
        ]})
        save(cam / "brief.json", {"duration_range": [25, 45], "attempt_limit": 3, "batch_size": 4,
                                   "episode_budget": 18, "campaign_budget": 360})
        save(cam / "campaign_plan.json", {"episodes": [{"id": "ep_05", "title": "t", "pilot": True, "duration": 27}]})
        for gate in ("store", "plan"):
            save(gates.receipt(cam, gate), {"digest": gates.digest(cam, gate)})
        script = {
            "schema": "ai-video-episode/v2", "episode_id": "ep_05", "narrative_template": "ambient_showcase",
            "pacing_preset": "ambient_chill", "edit_style": "ambient", "spec": {"steps": 6},
            "cast_ids": ["alien_guest", "regular_guest"], "shots": [],
        }
        evidence = base / "evidence"
        for sid in fix.previous.ACTIONS:
            run = read(fix.EVIDENCE / f"reports/{sid}_run.json")
            save(evidence / f"reports/{sid}_run.json", run)
            lines = read(fix.EVIDENCE / f"logs/ep05/new_{sid}.asr.json")["expected"]
            row = {"id": sid, "scene": "warm room", "action": "two men rest", "mode": "comfy_t2i",
                   "shot_type": "medium two-shot with foreground detail",
                   "say": [["alien_guest" if sid == "shot_02" or n else "regular_guest", line]
                           for n, line in enumerate(lines)]}
            script["shots"].append(fix.previous._repair_shot(row, run["shots"][0]["seed"]))
        pilots.repair(script)
        save(ep / "episode.json", script)
        self.assertEqual(compile_ready(ep / "episode.json")["errors"], [])
        for sid, *_, folder in frames.jobs(ep):
            folder.mkdir(parents=True)
            (folder / "01.jpg").write_bytes(sid.encode())
            save(evidence / f"pick_{sid}.log", frames.pick(ep, sid, 1))

        data = read(ep / SHOTS)
        book = state.empty_state("ep_05")
        clips = ep / "04_切片视频"
        (clips / "fast").mkdir(parents=True)
        for i, shot in enumerate(data["shots"], 1):
            sid, seed = shot["id"], shot["seed"]
            raw, fast = clips / f"{sid}.mp4", clips / f"fast/fast_{i:02d}.mp4"
            for path in (raw, fast):
                path.write_bytes(path.name.encode())
                relative = f"logs/ep05/new_{path.stem}.asr.json"
                receipt = {**read(fix.EVIDENCE / relative), "clip_sha": state.file_sha256(path)}
                save(ep / "03_分镜/qa" / (path.stem + ".asr.json"), receipt)
                save(evidence / relative, receipt)
            book = state.record_attempt(book, sid, seed=seed, input_sha="test", verdict="pass",
                                        reasons=[], run="test", boost=False)
            book = state.bind_generation(book, sid, bridge.generation_key(ep, shot, data["spec"], True))
            book = state.mark_passed(book, sid, seed, state.file_sha256(raw))
            book = state.record_speed(book, sid, factor=1.215, src_sha=state.file_sha256(raw),
                                      dst=fast.name, dst_sha=state.file_sha256(fast), asr="pass")
        state.save(ep / "state.json", book)
        for update in (patch.object(fix, "EVIDENCE", evidence), patch.object(fix, "PICKS", evidence),
                       patch.dict(fix.MASK, clip_sha=book["shots"]["shot_01"]["h3"]["clip_sha"])):
            update.start()
            self.addCleanup(update.stop)


class Ep05VisualCopy(Ep05Fixture, unittest.TestCase):
    def test_copy_changes_only_second_prompt_and_first_speed(self):
        save(self.ep / "03_分镜/qa/shot_03.visual.json", {"old": True})
        before = {p: p.read_bytes() for p in self.cam.rglob("*") if p.is_file()}
        with redirect_stderr(io.StringIO()):
            cam = fix.stage(self.cam, self.work)
        self.assertEqual(before, {p: p.read_bytes() for p in self.cam.rglob("*") if p.is_file()})
        copy = fix.previous._episode(cam)
        self.assertFalse(list(copy.rglob("*.visual.json")))
        self.assertFalse((copy / "04_切片视频/shot_02.mp4").exists())
        self.assertFalse((copy / "04_切片视频/fast/fast_01.mp4").exists())
        self.assertEqual(read(copy / "复测证据_20261224/state.json"), read(self.ep / "state.json"))
        book = read(copy / "state.json")
        self.assertEqual(compile_ready(copy / "episode.json")["errors"], [])
        first, second, third = read(copy / SHOTS)["shots"]
        self.assertEqual(first["subtitle_mask"], fix.MASK)
        self.assertEqual(third, read(self.ep / SHOTS)["shots"][2])
        self.assertEqual(state.next_seed(state.h3_of(book, "shot_02"), second["seed"]), 20262504)
        self.assertIn("locked wide two-shot", second["h3_prompt"])
        self.assertIn("cloud-shaped wall lamp", second["h3_prompt"])
        self.assertNotIn("lowering onto", second["h3_prompt"])
        self.assertNotIn("foreground detail", second["h3_prompt"])
        self.assertEqual(second["h3_prompt"].count("<d>[Chinese] 这里不用说话。</d>"), 1)
        row = campaign_status(cam / "campaign_plan.json")[0]
        self.assertEqual((row["first_frames"], row["h3_pass"], row["fast_pass"]), ("3/3", "2/3", "1/3"))

    def test_one_new_generation_and_two_speedups_then_review_before_edit(self):
        with redirect_stderr(io.StringIO()):
            ep = fix.previous._episode(fix.stage(self.cam, self.work))
        log = Mock(run_dir=Path("simulation"))

        def asr(clip, *args, **kwargs):
            result = read(self.ep / "03_分镜/qa" / f"{clip.stem}.asr.json")
            result["clip_sha"] = state.file_sha256(clip)
            save(ep / "03_分镜/qa" / f"{clip.stem}.asr.json", result)
            return result

        def generate(ctx, shot, attempt):
            clip = ctx.out_dir / f"{shot['id']}.mp4"
            clip.write_bytes(b"test replacement")
            return asr(clip), "simulated"

        def speed(src, dst, *args, **kwargs):
            dst.write_bytes(b"speed " + src.read_bytes())

        with (patch.object(bridge, "_render_and_check", side_effect=generate) as render,
              patch.object(bridge, "speed_up", side_effect=speed) as retime,
              patch.object(bridge.qa_shot, "run", side_effect=asr), redirect_stdout(io.StringIO())):
            for only in (["shot_02"], ["shot_01"], None):
                bridge._run_project_impl(ep / SHOTS, None, 60, True, only, False, 0, "small", "cpu", True, log)
        render.assert_called_once()
        self.assertEqual(render.call_args.args[1]["id"], "shot_02")
        self.assertEqual(render.call_args.args[1]["seed"], 20262504)
        self.assertEqual([c.args[0].stem for c in retime.call_args_list], ["shot_02", "shot_01"])
        self.assertEqual(retime.call_args.kwargs["subtitle_mask"], fix.MASK)
        self.assertEqual(editing.prepare(ep)["waiting"], "review_visual")
        for sid in fix.previous.ACTIONS:
            visual_review.record(ep, sid, "pass", "模拟审核")
        editing.prepare(ep)
        self.assertAlmostEqual(editing.current(ep)["duration"], 27, places=2)
        visual_review.record(ep, "shot_02", "fail", "模拟撤销")
        with self.assertRaises(visual_review.ReviewRequired):
            editing.current(ep)

    def test_pending_generation_or_replaced_clip_stops_before_copy(self):
        pending = self.ep / "05_ComfyUI工作流/wf_h3_i2v_shot_02_api.pending.json"
        save(pending, {"prompt_id": "wait"})
        with self.assertRaisesRegex(ValueError, "在途任务"):
            fix.stage(self.cam, self.work)
        pending.unlink()
        (self.ep / "04_切片视频/shot_01.mp4").write_bytes(b"another clip")
        with self.assertRaisesRegex(ValueError, "shot_01"):
            fix.stage(self.cam, self.work)
        self.assertFalse(self.work.exists())

    def test_stale_speed_receipt_stops_before_copy(self):
        path = self.ep / "03_分镜/qa/fast_03.asr.json"
        save(path, {**read(path), "expected": ["旧台词"]})
        with self.assertRaisesRegex(ValueError, "shot_03"):
            fix.stage(self.cam, self.work)
        self.assertFalse(self.work.exists())
