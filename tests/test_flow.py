import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from flow import STAGES, init_project, ingest_files, status_project  # noqa: E402


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "demo-video"

    def tearDown(self):
        self.tmp.cleanup()

    def test_init_creates_dirs_templates_and_manifest(self):
        result = init_project(self.root, "演示视频")
        self.assertTrue((self.root / "01_需求与脚本").is_dir())
        self.assertTrue((self.root / "02_素材" / "raw").is_dir())
        self.assertTrue((self.root / "02_剧情卡" / "设定图").is_dir())
        self.assertTrue((self.root / "04_切片视频" / "fast").is_dir())
        manifest = json.loads((self.root / "video_flow.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], "ai-video-flow/v2")
        self.assertEqual(len(manifest["stages"]), len(STAGES))
        self.assertTrue((self.root / "01_需求与脚本" / "情节设计.md").is_file())
        self.assertIn("created_dirs", result)

    def test_status_detects_dialogue_and_generated_fast_clips(self):
        init_project(self.root)
        shots = {
            "characters": {"A": "Monkey King"},
            "shots": [
                {"id": "shot_01", "lines": ["第一句"], "seed": 1},
                {"id": "shot_02", "lines": ["第二句"], "seed": 2},
            ],
        }
        shots_path = self.root / "05_ComfyUI工作流" / "shots.json"
        shots_path.write_text(json.dumps(shots, ensure_ascii=False), encoding="utf-8")

        for sid in ("shot_01", "shot_02"):
            (self.root / "04_切片视频" / f"{sid}.mp4").write_bytes(b"video")
            (self.root / "03_分镜" / "qa").mkdir(parents=True, exist_ok=True)
            (self.root / "03_分镜" / "qa" / f"{sid}.asr.json").write_text(
                json.dumps({"verdict": "pass"}), encoding="utf-8"
            )
        fast_dir = self.root / "04_切片视频" / "fast"
        fast_dir.mkdir(parents=True, exist_ok=True)
        for index in (1, 2):
            (fast_dir / f"fast_{index:02d}.mp4").write_bytes(b"fast")
            (self.root / "03_分镜" / "qa" / f"fast_{index:02d}.asr.json").write_text(
                json.dumps({"verdict": "pass"}), encoding="utf-8"
            )

        rows = {row["id"]: row for row in status_project(self.root)}
        self.assertEqual(rows["dialogue"]["status"], "done")
        self.assertEqual(rows["character"]["status"], "done")
        self.assertEqual(rows["storyboard"]["status"], "done")
        self.assertEqual(rows["generate"]["status"], "done")
        self.assertIn("2/2", rows["generate"]["summary"])

    def test_ingest_copies_media_and_writes_manifest(self):
        init_project(self.root)
        src = Path(self.tmp.name) / "photo.JPG"
        src.write_bytes(b"image-bytes")
        result = ingest_files(self.root, [str(src)])
        self.assertEqual(len(result["imported"]), 1)
        raw_files = list((self.root / "02_素材" / "raw").iterdir())
        self.assertEqual(len(raw_files), 1)
        manifest = json.loads((self.root / "02_素材" / "素材清单.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["files"][0]["original_name"], "photo.JPG")
        self.assertEqual(manifest["files"][0]["kind"], "image")

    def test_blank_templates_are_reported_missing(self):
        init_project(self.root)
        rows = {row["id"]: row for row in status_project(self.root)}
        self.assertEqual(rows["plot"]["status"], "missing")
        self.assertIn("空白模板", rows["plot"]["summary"])


if __name__ == "__main__":
    unittest.main()
