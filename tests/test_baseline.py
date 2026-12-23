#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""baseline.py：回归样片基线的采集、覆盖保护与回退判定。"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import baseline  # noqa: E402
import state as ledger  # noqa: E402


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _make_project(root: Path, *, shot2_status: str = "passed", overlap: bool = False,
                  run_status: str = "success") -> Path:
    project = root / "T01_回归样片"
    _write(project / baseline.SHOTS_REL, {
        "episode_id": "T01",
        "compiled_from": {"content_sha": "abc"},
        "shots": [{"id": "shot_01"}, {"id": "shot_02"}],
    })
    book = ledger.empty_state("T01")
    book = ledger.record_attempt(book, "shot_01", seed=100, input_sha="x", verdict="pass",
                                 reasons=[], run="r1", boost=False)
    book = ledger.mark_passed(book, "shot_01", 100, "sha1")
    book = ledger.record_attempt(book, "shot_02", seed=200, input_sha="y", verdict="fail",
                                 reasons=["多出人声"], run="r1", boost=False)
    if shot2_status == "passed":
        book = ledger.set_boost(book, "shot_02")
        book = ledger.record_attempt(book, "shot_02", seed=201, input_sha="y", verdict="pass",
                                     reasons=[], run="r1", boost=True)
        book = ledger.mark_passed(book, "shot_02", 201, "sha2")
    else:
        book = ledger.mark_failed(book, "shot_02", "重试用尽")
    ledger.save(project / "state.json", book)
    for idx, dur in ((1, 6.2), (2, 7.1)):
        _write(project / baseline.QA_REL / f"fast_{idx:02d}.asr.json", {"duration": dur, "verdict": "pass"})
    second_start = 3.0 if overlap else 4.0
    _write(project / baseline.PLAN_REL, {
        "subtitles": [{"shot": "shot_01", "start": 0.5, "end": 3.5, "lines": ["下班了"]},
                      {"shot": "shot_02", "start": second_start, "end": 6.0, "lines": ["好嘞"]}],
        "subtitle_adjustments": [],
        "total": 13.3,
    })
    _write(project / baseline.RUNS_REL / "20261221_100000_WIN-4090D" / "run.json", {
        "run_id": "20261221_100000_WIN-4090D", "machine": "WIN-4090D", "commit": "deadbee",
        "status": run_status, "elapsed_sec": 812.4,
    })
    return project


class CollectTest(unittest.TestCase):
    def test_snapshot_summarises_ledger_asr_timeline_and_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            snap = baseline.collect(_make_project(Path(tmp)))
        self.assertEqual(snap["schema"], baseline.SCHEMA)
        self.assertEqual(snap["machine"], "WIN-4090D")
        self.assertEqual(snap["compiled_from"], {"content_sha": "abc"})
        shot2 = snap["shots"]["shot_02"]
        self.assertEqual((shot2["status"], shot2["attempts"], shot2["seeds"]), ("passed", 2, [200, 201]))
        self.assertEqual((shot2["selected_seed"], shot2["boost"]), (201, True))
        self.assertEqual(snap["shots"]["shot_01"]["fast_duration"], 6.2)
        self.assertEqual(snap["timeline"]["overlaps"], 0)
        self.assertEqual(snap["run"]["status"], "success")

    def test_missing_shots_json_stops(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            baseline.collect(Path(tmp))


class CaptureTest(unittest.TestCase):
    def test_refuses_to_overwrite_without_force_and_backs_up_with_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = _make_project(Path(tmp))
            out = project / "baseline.json"
            baseline.capture(project, out)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["project"], project.name)
            with self.assertRaises(SystemExit):
                baseline.capture(project, out)
            baseline.capture(project, out, force=True)
            self.assertEqual(len(list(project.glob("baseline_*.bak.json"))), 1)


class CompareTest(unittest.TestCase):
    def _compare(self, **changes):
        with tempfile.TemporaryDirectory() as tmp:
            base = baseline.collect(_make_project(Path(tmp) / "a"))
            now = baseline.collect(_make_project(Path(tmp) / "b", **changes))
        return baseline.compare(base, now)

    def test_identical_run_has_no_regression(self):
        regressions, diffs = self._compare()
        self.assertEqual(regressions, [])
        self.assertEqual(diffs, [])

    def test_shot_that_passed_before_and_fails_now_is_regression(self):
        regressions, _ = self._compare(shot2_status="failed")
        self.assertTrue(any("shot_02" in r for r in regressions), regressions)

    def test_subtitle_overlap_is_regression(self):
        regressions, _ = self._compare(overlap=True)
        self.assertTrue(any("字幕重叠" in r for r in regressions), regressions)

    def test_partial_run_is_regression(self):
        regressions, _ = self._compare(run_status="partial")
        self.assertTrue(any("partial" in r for r in regressions), regressions)

    def test_cli_exit_code_follows_regressions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = _make_project(Path(tmp))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(baseline.main(["capture", str(project)]), 0)
                self.assertEqual(baseline.main(["compare", str(project)]), 0)
                book = ledger.mark_failed(ledger.load(project / "state.json", "T01"), "shot_01", "x")
                ledger.save(project / "state.json", book)
                self.assertEqual(baseline.main(["compare", str(project)]), 1)


if __name__ == "__main__":
    unittest.main()
