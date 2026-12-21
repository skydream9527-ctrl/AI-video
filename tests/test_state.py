#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""state.json 账本：seed 选择、记账不可变、原子写、旧 shots.json 运行字段迁移、哈希判新旧。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import state  # noqa: E402


class SeedTest(unittest.TestCase):
    def test_first_attempt_uses_compiled_seed(self):
        self.assertEqual(state.next_seed({}, 100), 100)

    def test_never_reuses_a_tried_seed(self):
        h3 = {"attempts": [{"seed": 100, "verdict": "fail"}, {"seed": 103, "verdict": "fail"}]}
        self.assertEqual(state.next_seed(h3, 100), 104)

    def test_untried_compiled_seed_wins(self):
        # 重编译改了 seed_start（override）时，新 seed 没试过就直接用
        h3 = {"attempts": [{"seed": 205, "verdict": "pass"}]}
        self.assertEqual(state.next_seed(h3, 300), 300)
        self.assertEqual(state.next_seed(h3, 205), 206)


class RecordTest(unittest.TestCase):
    def test_record_attempt_returns_new_state(self):
        s0 = state.empty_state("ep_05")
        s1 = state.record_attempt(s0, "shot_03", seed=7, input_sha="abc", verdict="fail",
                                  reasons=["多出人声"], run="r1", boost=False)
        self.assertEqual(s0["shots"], {})
        h3 = s1["shots"]["shot_03"]["h3"]
        self.assertEqual(h3["status"], "running")
        self.assertEqual(h3["attempts"][0]["seed"], 7)
        self.assertEqual(h3["attempts"][0]["reasons"], ["多出人声"])

    def test_pass_fail_and_boost(self):
        s = state.empty_state("ep")
        s = state.set_boost(s, "shot_01")
        self.assertTrue(state.is_boosted(s, "shot_01"))
        self.assertFalse(state.is_boosted(s, "shot_02"))
        s = state.mark_failed(s, "shot_01", "连续 2 次不合格")
        self.assertEqual(state.h3_of(s, "shot_01")["status"], "failed")
        s = state.mark_passed(s, "shot_01", 9, "sha9")
        h3 = state.h3_of(s, "shot_01")
        self.assertEqual((h3["status"], h3["selected_seed"], h3["clip_sha"]), ("passed", 9, "sha9"))
        self.assertNotIn("error", h3)
        self.assertTrue(h3["boost"])

    def test_h3_of_is_a_copy(self):
        s = state.record_attempt(state.empty_state("ep"), "shot_01", seed=1, input_sha="x",
                                 verdict="fail", reasons=[], run="r", boost=False)
        state.h3_of(s, "shot_01")["attempts"].clear()
        self.assertEqual(len(state.h3_of(s, "shot_01")["attempts"]), 1)


class SpeedTest(unittest.TestCase):
    def test_fresh_only_when_source_and_factor_match(self):
        s = state.record_speed(state.empty_state("ep"), "shot_01", factor=1.7, src_sha="aaa",
                               dst="fast_01.mp4", asr="pass")
        self.assertTrue(state.speed_fresh(s, "shot_01", 1.7, "aaa"))
        self.assertFalse(state.speed_fresh(s, "shot_01", 1.7, "bbb"))
        self.assertFalse(state.speed_fresh(s, "shot_01", 1.3, "aaa"))
        self.assertIsNone(state.speed_fresh(s, "shot_02", 1.7, "aaa"))


class PersistTest(unittest.TestCase):
    def test_round_trip_and_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            shots = Path(tmp) / "ep_05" / "05_ComfyUI工作流" / "shots.json"
            shots.parent.mkdir(parents=True)
            path = state.path_for(shots)
            self.assertEqual(path, (Path(tmp) / "ep_05" / "state.json").resolve())
            loaded = state.load(path, "ep_05")
            self.assertEqual(loaded["schema"], state.SCHEMA)
            s = state.set_boost(loaded, "shot_01")
            state.save(path, s)
            self.assertTrue(state.is_boosted(state.load(path, "ep_05"), "shot_01"))
            self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_rejects_corrupt_or_foreign_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text("{oops", encoding="utf-8")
            with self.assertRaises(SystemExit):
                state.load(path, "ep")
            path.write_text(json.dumps({"schema": "other"}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                state.load(path, "ep")


class MigrateTest(unittest.TestCase):
    def test_moves_legacy_runtime_fields_once(self):
        data = {"shots": [
            {"id": "shot_01", "seed": 12, "failed_seeds": [10, 11], "revision": "第 1 次重出"},
            {"id": "shot_02", "seed": 20},
        ]}
        s, migrated = state.migrate_from_shots(state.empty_state("ep"), data)
        self.assertEqual(migrated, ["shot_01"])
        h3 = state.h3_of(s, "shot_01")
        self.assertEqual([a["seed"] for a in h3["attempts"]], [10, 11])
        self.assertTrue(all(a["legacy"] and a["verdict"] == "fail" for a in h3["attempts"]))
        self.assertEqual(h3["legacy_revision"], "第 1 次重出")
        self.assertEqual(state.next_seed(h3, 10), 12)
        again, migrated_again = state.migrate_from_shots(s, data)
        self.assertEqual(migrated_again, [])
        self.assertEqual(again, s)
        self.assertIn("failed_seeds", data["shots"][0])  # 不改输入


class HashTest(unittest.TestCase):
    def test_file_and_text_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.bin"
            f.write_bytes(b"abc")
            self.assertEqual(state.file_sha256(f),
                             "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        self.assertEqual(state.text_sha("a", "b"), state.text_sha("a", "b"))
        self.assertNotEqual(state.text_sha("a", "b"), state.text_sha("ab"))


if __name__ == "__main__":
    unittest.main()
