import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import campaign
import state


class Production(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_delivery_requires_evidence(self):
        out = self.root / "07_交付"
        out.mkdir()
        (out / "README.md").touch()
        self.assertFalse(campaign._episode_delivered(self.root))
        clip = out / "final.mp4"
        clip.write_bytes(b"test")
        self.assertEqual(campaign.delivery_status(self.root), "exported")
        report = out / "质检报告.md"
        report.write_text("PASS")
        (out / "delivery.json").write_text(
            json.dumps(
                {
                    "file": clip.name,
                    "sha256": state.file_sha256(clip),
                    "verdict": "PASS",
                    "report_sha": state.file_sha256(report),
                }
            )
        )
        self.assertTrue(campaign._episode_delivered(self.root))
        clip.write_bytes(b"new")
        self.assertEqual(campaign.delivery_status(self.root), "stale")
        clip.unlink()
        self.assertEqual(campaign.delivery_status(self.root), "media_missing")

    def test_cast_and_frame_boundaries(self):
        from storyboard import validate_cards
        from test_compile_overrides import Fixture, _shot

        fx = Fixture(self.root)
        for changes in (
            {"cast_ids": ["A"]},
            {"cast_ids": ["A", "X"]},
            {"first_frame_mode": "comfy_i2i"},
        ):
            fx.write_episode(_shot(**changes))
            with self.assertRaises(SystemExit):
                campaign.compile_episode(fx.episode)
        fx.write_episode(
            _shot(cast_ids=[], dialogues=[], no_dialogue=True, visual_action="steam")
        )
        result = campaign.compile_episode(fx.episode)
        self.assertTrue(result["written"], result)
        cards = validate_cards(json.loads(Path(result["story_cards"]).read_text()))
        self.assertEqual(cards["beats"][0]["characters"], [])

    def test_t01_shadow_compile(self):
        import shutil

        source = Path(__file__).resolve().parents[1]
        sample = Path("视频项目/T01_回归样片")
        for name in ("project.json", "episode.json"):
            (self.root / sample).mkdir(parents=True, exist_ok=True)
            shutil.copy(source / sample / name, self.root / sample)
        store = Path("stores/顺风顺水休闲洗浴")
        (self.root / store).mkdir(parents=True)
        for name in ("store_profile.json", "cast_bible.json"):
            shutil.copy(source / store / name, self.root / store)
        result = campaign.compile_episode(self.root / sample / "episode.json")
        self.assertTrue(result["written"], result)
        data = json.loads(Path(result["shots_json"]).read_text())
        self.assertEqual(
            {s["first_frame_mode"] for s in data["shots"]},
            {"photo_crop", "comfy_i2i", "comfy_t2i"},
        )

    def test_real_photos(self):
        import shutil

        from store_intake import find_ffmpeg, ingest_store_media, init_store

        raw = next(Path(__file__).resolve().parents[1].glob("stores/*/raw_photos"))
        pics = sorted(raw.glob("*.jpg"))
        store = self.root / "new"
        init_store(store, "demo", photos=[str(pics[0])])
        src = self.root / pics[0].name
        shutil.copy(pics[1], src)
        ingest_store_media(store, [str(src), str(pics[0])])
        photos = json.loads((store / "store_profile.json").read_text())["photos"]
        self.assertEqual(len(photos), 2)
        profile = store / "store_profile.json"
        before = profile.read_bytes()
        ingest_store_media(store, [str(src)])
        self.assertEqual(before, profile.read_bytes())
        if find_ffmpeg():
            self.assertTrue(all(p["image_info"]["decode"] == "ok" for p in photos))
        self.assertTrue((store / "素材总览.md").exists())

    def test_screen_needs_crop(self):
        from episode_compiler import _shot_ref_crop

        with self.assertRaises(SystemExit):
            _shot_ref_crop(
                {}, {"has_screen": True, "id": "screen"}, "comfy_i2i", "test"
            )

    def test_scene_views(self):
        from store_review import scenes

        photos = [{"id": i, "area": "前台"} for i in range(2)]
        data = scenes({"store_name": "sample", "photos": photos})
        self.assertEqual(len(data["scenes"]["前台"]), 2)

    def test_unverified_facts(self):
        from store_intake import init_store
        from store_review import review_store

        init_store(self.root, "Demo", reasons=["半价"])
        pending = review_store(self.root)
        self.assertTrue(any("半价" in msg for msg in pending))
        self.assertTrue((self.root / "scene_bible.json").exists())

    def test_short_script(self):
        import shutil

        from test_compile_overrides import Fixture

        fx = Fixture(self.root)
        sample = Path(__file__).resolve().parents[1] / "examples/episode-v2.json"
        shutil.copy(sample, fx.episode)
        result = campaign.compile_episode(fx.episode)
        self.assertTrue(result["written"], result)
        self.assertEqual(fx.load_shots()["shots"][0]["lines"], ["就坐一分钟"])
        self.assertEqual(
            fx.load_shots()["planned_exposure_s"], {"门店": None, "主卖点": 0}
        )
        from script_v2 import compile_ready

        checked = compile_ready(fx.episode)
        self.assertFalse(checked["errors"])
        self.assertGreater(checked["shot_savings_pct"], 0)
        for doc in ("创意卡", "剧本", "对话设计"):
            self.assertTrue((fx.ep_dir / "01_需求与脚本" / (doc + ".md")).exists())

    def test_frame_selection_is_bound_to_source(self):
        import shutil

        from frames import candidates, jobs, pick, ready
        from orchestrator import CARDS, save
        from store_intake import find_ffmpeg

        if not find_ffmpeg():
            self.skipTest("ffmpeg")
        pic = next(
            Path(__file__).resolve().parents[1].glob("stores/*/raw_photos/photo_02*")
        )
        (self.root / "raw_photos").mkdir()
        shutil.copy(pic, self.root / "raw_photos" / pic.name)
        save(self.root / "store_profile.json", {})
        beat = {
            "shot": "a",
            "scene": "room",
            "cell": 1,
            "characters": [],
            "composition": "empty",
            "action": "still",
            "ref_image": pic.name,
            "first_frame_mode": "photo_crop",
        }
        save(
            self.root / CARDS,
            {
                "grid": 1,
                "project": "demo",
                "seed_base": 1,
                "style": "spa",
                "scenes": [{"id": "room"}],
                "characters": [],
                "beats": [beat],
            },
        )
        self.assertIn("a", candidates(self.root))
        pick(self.root, "a", 1)
        self.assertFalse(candidates(self.root))
        self.assertFalse(candidates(self.root, n=2))
        (self.root / "raw_photos" / pic.name).write_bytes(b"new")
        self.assertFalse(ready(self.root, "a", next(jobs(self.root))[-1]))

    def test_budget_and_lock(self):
        from unittest.mock import patch

        from creative import brief
        from orchestrator import save
        from production_guard import check, gpu

        cfg = brief(1, ["point"])
        save(self.root / "brief.json", cfg)
        ep = self.root / "episodes" / "ep_01"
        book = state.empty_state("ep_01")
        for seed in range(3):
            book = state.record_attempt(
                book,
                "a",
                seed=seed,
                input_sha="x",
                verdict="fail",
                reasons=[],
                run="r",
                boost=False,
            )
            book = state.bind_generation(book, "a", "key")
        self.assertTrue(check(ep, book, "a", "key"))
        self.assertIsNone(check(ep, book, "a", "new"))
        with patch("production_guard.GPU_LOCK", self.root / "test.lock"), gpu(), self.assertRaises(ValueError), gpu():
            pass

    def test_timeline(self):
        from timeline import srt, stamp

        self.assertEqual(stamp(59.9999), "00:01:00,000")
        line = {"start": 0, "end": 1.23, "lines": ["你好"]}
        self.assertIn("00:00:01,230", srt([line]))
        with self.assertRaises(ValueError):
            srt([line, line])

    def test_queue_timeout_recovery(self):
        import io
        from unittest.mock import patch

        import bridge

        path = self.root / "wf.json"
        path.write_text("{}")
        pending = path.with_suffix(".pending.json")
        with patch.object(
            bridge.request,
            "urlopen",
            return_value=io.BytesIO(b'{"prompt_id":"sample"}'),
        ) as submit:
            with self.assertRaises(SystemExit):
                bridge.run_workflow(
                    str(path), str(self.root), 0, meta={"input_sha": "one"}
                )
            self.assertTrue(pending.is_file())
            with self.assertRaises(SystemExit):
                bridge.run_workflow(
                    str(path), str(self.root), 0, meta={"input_sha": "different"}
                )
            history = {"sample": {"status": {"status_str": "success"}, "outputs": {}}}
            with patch.object(bridge, "http_get", return_value=history):
                recovered = {"input_sha": "one"}
                bridge.run_workflow(str(path), str(self.root), 5, meta=recovered)
            self.assertEqual(submit.call_count, 1)
            self.assertEqual(recovered["prompt_id"], "sample")
            self.assertFalse(pending.exists())
