"""Offline pilot tests. Keep the real compiler, candidate provenance, H3 runner and receipt checks."""

import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples/new_insp_3"))

import ai_review as ai
import bridge
import editing
import frames
import qa_shot
import review_model
import run_last_message as pilot
import scaffold_standalone as draft
import state
import visual_review
from orchestrator import read, save


def sample_frames(path, duration, count):
    return [i * duration / count for i in range(count)], [str(i).encode() for i in range(count)]


def observed(place="更衣柜", people=1):
    return dict(subtitle="无字幕", people=people, place=place, first="人物正在转身",
                middle="右手触碰柜门", last="右手离开柜门")


def motion(verdict="pass"):
    return dict(fast="一致", reason="手臂运动自然" if verdict == "pass" else "画面中出现多手",
                verdict=verdict)


class LocalReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.root = self.parent / "ep_02_最后一条"
        self.events = []
        self.selections = 0
        self.viewed = 0

    def workflow(self, path, out, timeout, meta):
        wf = read(Path(path))
        if "h3_i2v" not in path:
            return [str(next((draft.STORE / "raw_photos").glob("photo_08*.jpg")))]
        self.assertEqual(wf["6"]["class_type"], "MiniMaxH3ImageToVideo")
        sid = Path(path).stem.removeprefix("wf_h3_i2v_").removesuffix("_api")
        self.events.append(sid)
        clip = Path(out) / "demo.mp4"
        clip.write_bytes(f"{sid}-{len(self.events)}".encode())
        return [str(clip)]

    def hear(self, clip, lines, out, *args, no_dialogue=False, **kwargs):
        segments = [dict(start=i + .2, end=i + .9, text=line) for i, line in enumerate(lines)]
        if clip.stem == "fast_05" and self.events.count("shot_05") == 1:
            segments = []  # only this shot fails its first sped-up speech check
        result = dict(clip_sha=state.file_sha256(clip), segments=segments, no_dialogue=no_dialogue, duration=2)
        qa_shot.apply_match_result(result, lines, segments)
        save(out / (clip.stem + ".asr.json"), result)
        return result

    def ask(self, prompt, images, schema):
        if "overlay" in schema["properties"]:
            self.assertEqual(len(images), 1)
            self.selections += 1
            return {"reason": "泳池空镜无人", "people": 0, "place": "泳池", "overlay": "无"}
        if "choice" in schema["properties"]:
            self.assertIn("场地参照", images[-1][0])
            self.selections += 1
            # First batch rejected on just the first shot. Second batch maps 2 → 5.
            choice = 0 if self.selections == 1 else min(2, len(images) - 1)
            return {"reason": "本批未见接触" if not choice else "场地和人物符合要求", "choice": choice}
        if "subtitle" in schema["properties"]:
            self.assertEqual(len(images), 3)
            self.assertNotIn("老周", prompt)
            places = ["更衣柜", "更衣柜", "泳池", "休息床", "休息床", "休息床", "更衣柜"]
            place = places[self.viewed]
            return observed(place, int(place != "泳池"))
        self.assertEqual(len(images), 15)
        self.viewed += 1
        return motion("fail" if self.viewed == 1 else "pass")

    def test_auto_retries_only_rejected_shot_then_resumes_without_model_or_input(self):
        def speed(src, dst, *args, **kwargs):
            dst.write_bytes(b"fast" + src.read_bytes())

        def render(root, reuse):
            self.assertTrue(reuse)
            editing.sources(root)
            return {"waiting": "review_delivery"}

        with (patch.object(sys, "argv", ["run_last_message.py", "--auto"]),
              patch.dict("os.environ", {"AIVIDEO_MEDIA": ""}),
              patch.object(draft, "OUT_PARENT", self.parent),
              patch.object(bridge, "check", return_value=0) as check,
              patch.object(bridge, "comfy_status", return_value={"ok": True}),
              patch.object(bridge, "stage", return_value={"name": "frame.jpg"}),
              patch.object(bridge, "run_workflow", side_effect=self.workflow),
              patch.object(bridge, "speed_up", side_effect=speed),
              patch.object(qa_shot, "run", side_effect=self.hear),
              patch.object(ai, "samples", side_effect=sample_frames),
              patch.object(review_model, "prepare", return_value=("test",)) as prepare,
              patch.object(review_model, "server", side_effect=lambda paths: nullcontext(self.ask)),
              patch.object(pilot.render_ffmpeg, "produce", side_effect=render) as produce,
              patch.object(pilot, "show_board", side_effect=AssertionError("opened review UI")),
              patch("builtins.input", side_effect=AssertionError("blocking prompt"))):
            pilot.main()
            pilot.main()
            prepare.assert_called_once()
            check.assert_called_once_with(start_comfy=True)
            self.assertEqual(produce.call_count, 2)
            self.assertEqual(self.events, [f"shot_{i:02d}" for i in range(1, 7)] + ["shot_05", "shot_01"])
            self.assertEqual((self.selections, self.viewed), (7, 7))
            folder = next(frames.jobs(self.root))[-1]
            pick = read(folder / "pick.json")
            self.assertEqual(pick["candidate"], 5)
            self.assertEqual(pick["reviewer"]["kind"], "local-ai")
            receipt = read(visual_review.path(self.root, "shot_01"))
            self.assertEqual(receipt["reviewer"]["model"], review_model.MODEL)
            self.assertEqual(len(receipt["reviewer"]["raw_s"]), 10)
            history = list((self.root / "_review/ai").rglob("*.visual.json"))
            self.assertEqual([read(p)["verdict"] for p in history], ["fail"])
            self.assertFalse((self.root / "07_交付/delivery.json").exists())
            visual_review.record(self.root, "shot_01", "fail", "人工退回")
            with self.assertRaisesRegex(ValueError, "人工退回"):
                pilot.main()
            self.assertEqual(produce.call_count, 2)
            self.assertEqual(len(self.events), 8)

    def test_rejects_malformed_choices_and_inconsistent_video(self):
        bad = Mock(return_value={"choice": True, "reason": "假装选中首张"})
        with self.assertRaisesRegex(ValueError, "有效审阅"):
            ai.select(bad, {"characters": ["guest"], "composition": "locker"}, [b"ref", b"candidate"])
        self.assertEqual(bad.call_count, 2)
        occupied = Mock(return_value={"reason": "泳池旁边有人", "people": 1, "place": "泳池", "overlay": "无"})
        self.assertEqual(ai.select(occupied, {"characters": []}, [b"pool", b"pool"])["choice"], 0)
        shot = {"seconds": 3, "cast_ids": ["regular_guest"], "visual_check": "收手", "ref_photo_id": "photo_08"}
        for changes in ({"place": "泳池"}, {"people": 0}, {"subtitle": "回完这条就下班"}):
            ask = Mock(side_effect=[{**observed(), **changes}, motion()])
            with patch.object(ai, "samples", side_effect=sample_frames):
                verdict, note, info = ai.inspect_motion(ask, shot, "raw", "fast", 2.9)
            self.assertEqual(verdict, "fail")
            self.assertTrue(info["issues"])

    def test_fantasy_episode_mixes_reference_free_and_real_shots(self):
        import aiv
        import render_ffmpeg
        from store_locator import write_project_file

        ep = read(ROOT / "idea/顺风顺水_奇想季/ep_01/episode.json")
        self.root.mkdir()
        write_project_file(self.root, ROOT / "视频项目/顺风顺水休闲洗浴", ep["title"])
        save(self.root / "episode.json", ep)
        rows = ep["shots"]

        def ask(prompt, images, schema):
            if "choice" in schema["properties"]:
                row = rows[self.selections]
                self.selections += 1
                self.assertEqual(len(images), 4 if row.get("photo") else 3)
                self.assertNotIn("中年男子", prompt)
                self.assertIn("阿星" if row["cast"] else "空镜", prompt)
                return {"choice": 1, "reason": "场景和构图均符合要求"}
            if "subtitle" in schema["properties"]:
                row = rows[self.viewed]
                return observed("泳池" if row.get("photo") else "其他", len(row["cast"]))
            self.viewed += 1
            return motion()

        def render(root, reuse):
            editing.sources(root)
            return {"waiting": "review_delivery"}

        args = aiv.parser().parse_args(["story", str(self.root), "--auto"])
        with (patch.dict("os.environ", {"AIVIDEO_MEDIA": ""}),
              patch.object(bridge, "check", return_value=0),
              patch.object(bridge, "comfy_status", return_value={"ok": True}),
              patch.object(bridge, "stage", return_value={"name": "frame.jpg"}),
              patch.object(bridge, "run_workflow", side_effect=self.workflow),
              patch.object(bridge, "speed_up", side_effect=lambda src, dst, *a, **kw: dst.write_bytes(src.read_bytes())),
              patch.object(qa_shot, "run", side_effect=self.hear),
              patch.object(ai, "samples", side_effect=sample_frames),
              patch.object(review_model, "prepare", return_value=("test",)),
              patch.object(review_model, "server", side_effect=lambda paths: nullcontext(ask)),
              patch.object(render_ffmpeg, "produce", side_effect=render)):
            self.assertEqual(aiv.dispatch(args)["stage"], 4)
            self.assertEqual(aiv.dispatch(args)["waiting"], "review_delivery")
        self.assertEqual((self.selections, self.viewed), (len(rows), len(rows)))
        self.assertFalse((self.root / "07_交付/delivery.json").exists())

    def test_budget_holds_across_restarts(self):
        book = {"shots": {"shot_01": {"h3": {"generation_key": "k", "clip_sha": "abc",
                                              "attempts": [{"generation_key": "k"}] * 3}}}}
        data = {"spec": {}, "shots": [{"id": "shot_01"}]}
        with (patch.object(bridge, "generation_key", return_value="k"),
              patch.object(bridge, "run_project") as submit, self.assertRaisesRegex(ValueError, "已生成 3 次")):
            ai.generate(self.root, data, book, {"shot_01"}, force=True)
        submit.assert_not_called()

    def test_facts_require_both_decodes(self):
        shot = {"lines": ["六点下班。"]}
        good = [dict(start=0, end=1, text="六点下班")]
        bad = [dict(start=0, end=1, text="九点下班")]
        for tracks, expected in (([good, good], "pass"), ([good, bad], "fail")):
            with patch.object(qa_shot, "transcribe", side_effect=tracks) as listen:
                self.assertEqual(ai.listen_again(shot, "raw", "fast")[0], expected)
            self.assertEqual([call.kwargs["vad"] for call in listen.call_args_list], [False, False])

    def test_untrusted_runtime_is_never_launched(self):
        (self.parent / review_model.ARCHIVE).write_bytes(b"not an official runtime")
        with (patch.object(review_model.subprocess, "Popen") as launch, self.assertRaisesRegex(ValueError, "校验")):
            with review_model.server((self.parent / review_model.ARCHIVE, None, None)):
                self.fail()
        launch.assert_not_called()
