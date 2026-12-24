"""在临时门店按归档候选重建企划，验证首批导入；不调用生成服务。"""

import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples"))

import aiv
import creative
import gates
import prepare_v3test20_batch1 as batch
from campaign import _resolve_episode_dir
from orchestrator import read, save
from script_v2 import compile_ready


class PrepareBatch(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"AIVIDEO_MEDIA": ""})
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = ROOT / "stores/顺风顺水休闲洗浴"
        store = self.store = Path(tmp.name).resolve() / src.name
        self.cam = store / "campaigns/v3test20"
        scripts = ROOT / "docs/执行日志原文_20261222_V3Windows实机/scripts"
        tags = runpy.run_path(str(scripts / "fill_store_profile.py"))["TAGS"]
        profile = read(src / "store_profile.json")
        (store / "raw_photos").mkdir(parents=True)
        for p in profile["photos"]:
            p.update(tags[p["id"]])
            (store / "raw_photos" / p["file"]).touch()
        # Windows 企划将团购独立列为 sp_13，后两项顺延。
        profile["selling_points"].insert(12, {"label": "团购"})
        for i, point in enumerate(profile["selling_points"], 1):
            point.update(id=f"sp_{i:02d}", status="confirmed")
        save(store / "store_profile.json", profile)
        save(store / "cast_bible.json", read(src / "cast_bible.json"))
        (store / "shared_assets").mkdir()
        (store / "shared_assets/门头尾卡.jpg").touch()

        source = runpy.run_path(str(scripts / "build_ideas.py"))
        ideas = [source["expand"](v) for v in source["IDEAS"]]
        cfg = creative.brief(20, [p["id"] for p in profile["selling_points"]])
        items, _ = creative.select(creative.rank(ideas, cfg, profile), cfg)
        save(self.cam / "brief.json", cfg)
        save(self.cam / "campaign_plan.json", {"campaign_id": "v3test20", "episodes": items})
        self.paths = {i["id"]: _resolve_episode_dir(self.cam, i) / "episode.json" for i in items}
        for gate in ("store", "plan"):
            save(gates.receipt(self.cam, gate), {"digest": gates.digest(self.cam, gate)})

    def allow_pilots(self):
        delivered = patch.object(gates, "delivery_status", return_value="delivered")
        delivered.start()
        self.addCleanup(delivered.stop)
        for eid in ("ep_01", "ep_05"):
            save(self.paths[eid], {"episode_id": eid})
            save(self.paths[eid].parent / "07_交付/delivery.json", {"test": True})
        save(gates.receipt(self.cam, "pilot"), {"digest": gates.digest(self.cam, "pilot")})

    def create_batch(self):
        self.allow_pilots()
        args = aiv.parser().parse_args(["batch", str(self.cam), "--batch", "1"])
        self.assertEqual(aiv.dispatch(args)["exit_code"], 0)

    def snapshot(self):
        return {p: p.read_bytes() if p.is_file() else None for p in self.store.rglob("*")}

    def test_previews_before_pilot_approval_without_touching_store(self):
        before = self.snapshot()
        report = batch.prepare(self.cam)
        self.assertEqual(report["waiting"], "approve_pilot")
        self.assertEqual([r["shots"] for r in report["episodes"]], [4, 3, 3, 3])
        self.assertEqual(batch.prepare(self.cam, apply=True), report)
        self.assertEqual(self.snapshot(), before)

    def test_requires_batch_and_current_pilot_receipt(self):
        self.allow_pilots()
        self.assertEqual(batch.prepare(self.cam, True)["waiting"], "create_batch")
        save(self.paths["ep_05"], {"episode_id": "ep_05", "updated": True})
        self.assertEqual(batch.prepare(self.cam, True)["waiting"], "approve_pilot")
        self.assertFalse(self.paths["ep_02"].exists())

    def test_cross_volume_preview_with_absolute_store_ref(self):
        with patch("store_locator.os.path.relpath", side_effect=ValueError("different drives")):
            self.assertEqual(batch.prepare(self.cam)["waiting"], "approve_pilot")

    def test_check_requires_original_photos_and_tail_card(self):
        tail = self.store / "shared_assets/门头尾卡.jpg"
        tail.rename(tail.with_suffix(".unused"))
        with self.assertRaisesRegex(ValueError, "门头尾卡"):
            batch.prepare(self.cam)
        tail.touch()
        photo = next((self.store / "raw_photos").glob("photo_07*"))
        photo.rename(photo.with_suffix(".unused"))
        with self.assertRaisesRegex(ValueError, "门店原图 photo_07"):
            batch.prepare(self.cam)

    def test_shared_media_requires_claim_for_every_write(self):
        self.create_batch()
        with patch.dict(os.environ, {"AIVIDEO_MEDIA": str(self.store.parent)}):
            for eid in ("ep_02", "ep_03", "ep_04"):
                batch.ownership.claim(self.paths[eid].parent)
            with self.assertRaisesRegex(ValueError, "未认领"):
                batch.prepare(self.cam, True)
            self.assertEqual(read(self.paths["ep_02"])["shots"], [])
            batch.ownership.claim(self.paths["ep_06"].parent)
            self.assertEqual(len(batch.prepare(self.cam, True)["written"]), 4)

    def test_apply_keeps_scaffold_and_idempotently_skips_compiled(self):
        self.create_batch()
        before = self.snapshot()
        ready = batch.prepare(self.cam)
        self.assertFalse(ready["waiting"])
        self.assertEqual(self.snapshot(), before)
        originals = {eid: read(self.paths[eid]) for eid in batch.IDEAS}
        self.assertEqual(batch.prepare(self.cam, True)["written"], list(batch.IDEAS))
        for eid, empty in originals.items():
            path = self.paths[eid]
            self.assertEqual(read(path), {**empty, **read(batch.DRAFTS / f"{eid}.json")})
            check = compile_ready(path)
            self.assertEqual(check["errors"], [])
            self.assertEqual(check["duration"]["status"], "ok")
        before = self.snapshot()
        self.assertEqual(batch.prepare(self.cam, True)["written"], [])
        self.assertEqual(self.snapshot(), before)

    def test_last_conflict_leaves_all_four_untouched(self):
        self.create_batch()
        last = self.paths["ep_06"]
        save(last, {**read(last), "shots": [{"action": "keep"}]})
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "已有不同剧本"):
            batch.prepare(self.cam, True)
        self.assertEqual(self.snapshot(), before)

    def test_unexpected_media_stops_before_import(self):
        self.create_batch()
        (self.paths["ep_04"].parent / "04_切片视频/shot_01.mp4").touch()
        with self.assertRaisesRegex(ValueError, "已有工作成果"):
            batch.prepare(self.cam, True)
        self.assertEqual(read(self.paths["ep_02"])["shots"], [])

    def test_changed_plan_or_photo_blocks_import(self):
        self.create_batch()
        (self.store / "raw_photos" / read(self.store / "store_profile.json")["photos"][1]["file"]).write_bytes(b"new")
        self.assertEqual(batch.prepare(self.cam, True)["waiting"], "approve_store")
        plan = read(self.cam / "campaign_plan.json")
        plan["episodes"][1]["duration"] += 1
        save(self.cam / "campaign_plan.json", plan)
        with self.assertRaisesRegex(ValueError, "当前企划"):
            batch.prepare(self.cam, True)
        self.assertEqual(read(self.paths["ep_02"])["shots"], [])
