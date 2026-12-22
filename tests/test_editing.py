import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import editing
import timeline
from edit_plan import build_plan
from ffmpeg_path import probe_duration, require_ffmpeg
from orchestrator import read


class Edit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)

        def ff(*args):
            subprocess.run(
                [require_ffmpeg(), "-loglevel", "error", *map(str, args)], check=True
            )

        source = root / "fast_01.mp4"
        photo = root / "card.jpg"
        music = root / "BGM_test.mp3"
        ff(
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
            source,
        )
        ff("-i", source, "-frames:v", 1, photo)
        ff("-f", "lavfi", "-i", "sine=d=3", music)
        plan = build_plan(
            {"speedup": {"factor": 1}, "shots": [{"id": "a"}], "tail_subtitle": "你好"},
            {"a": 1},
            {},
            photo.name,
            1,
            {"file": photo.name, "mode": "overlay", "duration": 0.2},
        )
        plan["bgm"]["file"] = music.name
        timeline.write(root, plan, [source, photo, music])
        self.data = read(root / "timeline.json")

    def test_preview_and_kit(self):
        (self.root / "rounds").mkdir()
        (self.root / "rounds/总览_整片需求.md").write_text("plan")
        path = editing.preview(self.data, self.root)
        self.assertAlmostEqual(
            probe_duration(require_ffmpeg(), str(path)), 2, delta=0.1
        )
        kit = editing.package(self.data, self.root)
        for file in read(kit / "timeline.json")["assets"].values():
            self.assertTrue((kit / file["path"]).is_file())
            self.assertFalse(Path(file["path"]).is_absolute())

    @unittest.skipUnless(
        importlib.util.find_spec("pyJianYingDraft"), "optional pyJianYingDraft"
    )
    def test_draft(self):
        path = editing.draft(self.data, "demo", self.root)
        content = read(path / "draft_content.json")
        self.assertEqual(len(content["tracks"]), 4)
        self.assertEqual(content["duration"], 2000000)
        with self.assertRaises(ValueError):
            editing.draft(self.data, "demo", self.root)


class Styles(unittest.TestCase):
    def test_styles_follow_rounds(self):
        import jy_rounds as rounds

        for name in rounds.STYLES:
            style = rounds.preset(name)
            plan = build_plan(
                {
                    "edit_style": name,
                    "speedup": {"factor": 1},
                    "shots": [{"id": "a"}, {"id": "b"}],
                },
                {"a": 1, "b": 1},
                {},
                "card.jpg",
            )
            self.assertAlmostEqual(plan["total"], 2 + style["tail"])
            self.assertIn(f"{style['transition']:.2f}", rounds._r01(plan, "demo"))
            self.assertIn(str(style["font"]), rounds.subtitle_style(plan))
            self.assertIn(style["music"], rounds._r04(plan, "demo", None, False))
            self.assertIn(
                str(style["gain"]) + "dB", rounds._r04(plan, "demo", None, False)
            )
        with self.assertRaises(ValueError):
            rounds.preset("unknown")


class Delivery(unittest.TestCase):
    def test_verify_and_deliver(self):
        from unittest.mock import patch

        import campaign
        import delivery
        from orchestrator import save

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(delivery, "current", return_value={"assets": {}}),
        ):
            root = Path(tmp)
            final = root / "export.mp4"
            subprocess.run(
                [
                    require_ffmpeg(),
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=blue:s=720x1280:d=1:r=24",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=d=1",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(final),
                ],
                check=True,
            )
            edit = root / editing.EDIT
            save(edit / "inputs.json", {})
            (edit / "subtitles.srt").touch()
            save(
                edit / "rounds/r04_request.json",
                {
                    "round": "r04",
                    "expect": {
                        "width": 720,
                        "height": 1280,
                        "fps": 24,
                        "duration": 1,
                        "transitions": [],
                        "bgm": True,
                    },
                },
            )
            delivery.verify(root, final)
            with self.assertRaises(ValueError):
                delivery.deliver(root, final, "", "test", "test")
            delivery.deliver(root, final, "test", "test", "test")
            self.assertEqual(campaign.delivery_status(root), "delivered")
            (root / delivery.OUT / "封面.jpg").unlink()
            self.assertEqual(campaign.delivery_status(root), "stale")
            final.write_bytes(b"other")
            with self.assertRaises(ValueError):
                delivery.deliver(root, final, "test", "test", "test")
