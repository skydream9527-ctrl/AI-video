import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import h3_compare
import preview_1080
import bridge
import build_workflows
from storyboard import DEFAULT_H3_SPEC
from ffmpeg_path import require_ffmpeg


class ComparisonTest(unittest.TestCase):
    def test_sol_is_opt_in_and_changes_generation_fingerprint(self):
        shot = dict(id="shot_01", seed=1, first_frame="a.jpg", h3_prompt="A still landscape")
        spec = dict(DEFAULT_H3_SPEC)
        sol = dict(spec, h3_attention="sol")
        base = build_workflows.build(shot, spec, True)
        self.assertNotIn("18", base)
        fast = build_workflows.build(shot, sol, True)
        self.assertEqual(fast["18"]["inputs"]["selection"], "sol-attn")
        self.assertEqual(fast["18"]["inputs"]["sink_conditioning"], "exact_kv_and_rows")
        self.assertEqual(fast["18"], h3_compare.variants(base)["sol"]["18"])
        self.assertNotEqual(bridge._input_sha(shot, spec, "f"), bridge._input_sha(shot, sol, "f"))
        with self.assertRaises(ValueError):
            build_workflows.build(shot, dict(spec, h3_attention="unknown"), True)

    def test_variants_keep_inputs_and_only_patch_intended_nodes(self):
        nodes = {1: "UNETLoader", 2: "LoraLoaderModelOnly", 6: "MiniMaxH3ImageToVideo",
                 7: "RandomNoise", 9: "BasicScheduler", 10: "BasicGuider",
                 15: "SaveVideo", 16: "LoadImage", 17: "AIVideoH3MemoryBridge"}
        wf = {str(k): {"class_type": v, "inputs": {}} for k, v in nodes.items()}
        wf["2"]["inputs"].update(model=["1", 0], lora_name="minimax_h3_fl2v_turbo_8step_v1")
        wf["7"]["inputs"]["noise_seed"] = 123
        wf["9"]["inputs"].update(model=["2", 0], steps=6)
        wf["10"]["inputs"]["model"] = ["2", 0]
        original = json.dumps(wf)
        variants = h3_compare.variants(wf)
        self.assertEqual(json.dumps(wf), original)
        self.assertEqual(variants["turbo8"]["9"]["inputs"]["steps"], 8)
        self.assertNotIn("2", variants["base20"])
        for k in ("9", "10"):
            self.assertEqual(variants["base20"][k]["inputs"]["model"], ["1", 0])
        self.assertEqual(variants["sol"]["10"]["inputs"]["model"], ["18", 0])
        self.assertEqual(variants["sol"]["9"], wf["9"])
        for variant in variants.values():
            for k in ("6", "7", "16", "17"):
                self.assertEqual(variant[k], wf[k])
        wf["2"]["inputs"]["lora_name"] = "other"
        with self.assertRaises(ValueError):
            h3_compare.variants(wf)

    def test_dimensions(self):
        self.assertEqual(preview_1080.target(dict(width=720, height=1280)), (1080, 1920))
        with self.assertRaises(ValueError):
            preview_1080.target(dict(width=608, height=1088))

    def test_landscape_silent_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "sample.mp4", Path(tmp) / "out"
            subprocess.run([require_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                            "color=blue:s=1280x720:r=25:d=0.2", "-c:v", "libx264", str(src)], check=True)
            report = preview_1080.preview(src, out)
            self.assertEqual(report["after"]["width"], 1920)
            self.assertEqual(report["after"]["fps"], 25)
            self.assertFalse(report["after"]["has_audio"])
            with self.assertRaises(FileExistsError):
                preview_1080.preview(src, out)
