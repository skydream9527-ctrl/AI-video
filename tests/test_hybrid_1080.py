"""Routing, output checks and restart behavior without needing a GPU."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

import hybrid_1080 as hybrid
import production_guard
import render_ffmpeg as rf


class Hybrid(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def route(self, tracks):
        data = {"video_tracks": tracks, "transitions": []}
        return [(v["start"], v["end"], v["method"]) for v in hybrid.ranges(data, rf.layout(data))]

    def test_tail_overlap_and_independent_story_clips(self):
        tracks = [dict(file="one", type="video", start=0, end=119/24),
                  dict(file="two", type="video", start=119/24, end=253/24),
                  dict(file="card", type="still", start=253/24, end=289/24, dissolve=.3)]
        self.assertEqual(self.route(tracks), [(0, 119, "seedvr2"), (119, 249, "seedvr2"),
                                              (249, 289, "ffmpeg")])

    def test_overlay_and_real_footage(self):
        tracks = [dict(file="lead", type="still", mode="overlay", start=0, end=.5),
                  dict(file="one", type="video", start=0, end=2),
                  dict(file="门头.mp4", type="video", start=2, end=3),
                  dict(file="shop", type="video", broll=True, start=3, end=4)]
        self.assertEqual(self.route(tracks), [(0, 12, "ffmpeg"), (12, 48, "seedvr2"),
                                              (48, 96, "ffmpeg")])

    def test_old_render_is_preserved(self):
        (self.root / "final.mp4").write_bytes(b"old")
        hybrid.archive_legacy(self.root)
        self.assertEqual(next(self.root.glob("_history/*/final.mp4")).read_bytes(), b"old")

    def test_cache_rechecks_hash_and_skips_gpu(self):
        src = self.root / "cut.mp4"

        def submit(staged, folder, key):
            output = folder / "fake.mp4"
            output.write_bytes(b"full HD")
            return output, "mock"

        with patch.object(hybrid, "submit", side_effect=submit) as job, patch.object(hybrid, "validate"):
            for i in range(3):
                src.write_bytes(b"same")
                path, row = hybrid.upscale(src, self.root, "ffmpeg", 24)
                self.assertEqual(row["cached"], i == 1)
                if i == 1:
                    path.write_bytes(b"corrupt")
            self.assertEqual(job.call_count, 2)

    def test_pending_resumes_without_resubmitting(self):
        (self.root / "workflow.pending.json").touch()
        with (patch("production_guard.GPU_LOCK", self.root / "gpu.lock"),
              production_guard.gpu(), patch("comfy_start.ensure"), patch("bridge.stage") as stage,
              patch("bridge.http_get") as get, patch("bridge.run_workflow", side_effect=SystemExit("lost"))):
            with self.assertRaisesRegex(ValueError, "lost"):
                hybrid.submit(self.root / "cut.mp4", self.root, "key")
            stage.assert_not_called()
            get.assert_not_called()

    def test_old_automated_export_is_upgraded_but_manual_export_is_kept(self):
        (self.root / "render.json").write_text("{}", encoding="utf-8")
        self.assertFalse(hybrid.current(self.root, {"renderer": "ffmpeg"}))
        self.assertTrue(hybrid.current(self.root, {"renderer": "jianying"}))

    def test_missing_weights_are_named(self):
        info = {n["class_type"]: {} for n in hybrid.graph("", "").values()}
        info["UNETLoader"] = {"input": {"required": {"unet_name": [[]]}}}
        with self.assertRaisesRegex(ValueError, hybrid.MODEL):
            hybrid.check_nodes(info)

    def test_invalid_specs_are_fatal(self):
        for change in (dict(duration=25/24), dict(width=720), dict(fps=30)):
            info = {**hybrid.SIZE, "duration": 1, "fps": 24, **change}
            with patch.object(hybrid, "probe", return_value=info), self.assertRaises(ValueError):
                hybrid.validate("ffmpeg", "wrong.mp4", 24)
