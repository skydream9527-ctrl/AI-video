import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import functools
import operator

import creative


class CreativeTest(unittest.TestCase):
    def test_brief(self):
        self.assertEqual(creative.brief(20, ["sp"])["pilot_count"], 2)
        with self.assertRaises(ValueError):
            creative.brief(0, [])

    def test_rank_and_select(self):
        rows = [
            {
                "id": f"i{i}",
                "title": str(i),
                "hook": "开始",
                "plot_summary": "剧情",
                "structure": "反转",
                "audience": "朋友",
                "ending": "包袱",
                "relationship": "同事",
                "difficulty": "中",
                "template": "hook_first",
                "duration": 32,
                "photo_refs": ["pic"],
                "primary_selling_point": "A" if i < 29 else "B",
                "scores": {**creative.WEIGHTS, "cost": i % 5},
            }
            for i in range(30)
        ]
        profile = {
            "photos": [{"id": "pic"}],
            "selling_points": [{"id": s, "status": "confirmed"} for s in "AB"],
        }
        cfg = creative.brief(20, ["A", "B"])
        ranked = creative.rank(rows, cfg, profile)
        selected, backup = creative.select(ranked, cfg)
        self.assertEqual((len(selected), len(backup)), (20, 10))
        self.assertIn("B", [s["primary_selling_point"] for s in selected])
        rows[0]["inspiration_id"] = "insp_01"
        self.assertEqual(
            next(r for r in creative.rank(rows, cfg, profile) if r["id"] == "i0")[
                "inspiration_id"
            ],
            "insp_01",
        )
        rows[0]["inspiration_id"] = "missing"
        with self.assertRaisesRegex(ValueError, "inspiration_id"):
            creative.rank(rows, cfg, profile)
        del rows[0]["inspiration_id"]
        rows[1]["scores"]["cost"] = 100
        with self.assertRaises(ValueError):
            creative.rank(rows, cfg, profile)

    def test_similar(self):
        a = {"id": "a", "series": "x", "relationship": "朋友", "hook": "终于下班了"}
        b = {**a, "id": "b", "hook": "终于下班啦！"}
        report = creative.similarities([a, b])
        self.assertIn("hook", report[0])
        self.assertNotIn("relationship", report[0])
        source = {"inspiration_id": "insp_01"}
        self.assertIn(
            "同源 insp_01",
            creative.similarities([dict(source, id="a"), dict(source, id="b")])[0],
        )

    def test_batches(self):
        from orchestrator import batches

        for count in range(2, 21):
            rows = [{"id": i, "pilot": i < 2} for i in range(count)]
            groups = batches(rows, 4)
            self.assertEqual(functools.reduce(operator.iadd, groups, []), rows)
        self.assertEqual(list(map(len, groups)), [2, 4, 4, 5, 5])
