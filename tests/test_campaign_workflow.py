import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from campaign import (  # noqa: E402
    campaign_status,
    compile_episode,
    init_campaign,
    render_campaign_markdown,
    scaffold_episodes,
    validate_campaign,
)
from check_shots import check as check_shots  # noqa: E402
from store_intake import init_store, render_summary, validate_store  # noqa: E402
from storyboard import build_comfy_image_workflow, select_first_frame_beats, validate_cards  # noqa: E402


class StoreIntakeTest(unittest.TestCase):
    def test_init_ingest_and_validate_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo_dir = root / "photos"
            photo_dir.mkdir()
            (photo_dir / "front.jpg").write_bytes(b"front")
            (photo_dir / "room.jpg").write_bytes(b"room")

            store_dir = root / "stores" / "demo_spa"
            res = init_store(
                store_dir,
                name="云舒温泉馆",
                industry="洗浴SPA",
                features=["70分钟舒缓SPA", "独立暖木包间"],
                reasons=["两百多随时退"],
                photos=[str(photo_dir)],
            )
            profile_path = Path(res["profile"])
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertEqual(len(profile["photos"]), 2)
            self.assertEqual(len(profile["selling_points"]), 3)

            # 未打标且无 style_lock 时应报 warning 但不阻断 error
            errors, warnings = validate_store(profile, store_dir)
            self.assertEqual(errors, [])
            self.assertTrue(any("style_lock" in w for w in warnings))
            self.assertTrue(any("尚未完成视觉打标" in w for w in warnings))

            # 含文字照片直接标 i2v_first_frame 且无避字说明应提示风险
            profile["style_lock"] = "warm natural lighting, vertical 9:16 composition, no text, no signage"
            profile["photos"][0].update({
                "area": "门头招牌",
                "has_text": True,
                "usable_as": ["opening_card", "tail_card", "i2v_first_frame"],
            })
            profile["photos"][1].update({
                "area": "暖木包间",
                "has_text": False,
                "usable_as": ["i2i_background", "i2v_first_frame"],
            })
            errors, warnings = validate_store(profile, store_dir)
            self.assertEqual(errors, [])
            self.assertTrue(any("safe_crop" in w for w in warnings))

            # 安全裁切框格式错误 -> error；合法框 -> 风险提示消失
            profile["photos"][0]["safe_crop"] = {"x": 0.5, "y": 0.2, "w": 0.7, "h": 0.5}
            errors, _ = validate_store(profile, store_dir)
            self.assertTrue(any("safe_crop 格式错误" in e for e in errors))
            profile["photos"][0]["safe_crop"] = {"x": 0.0, "y": 0.35, "w": 1.0, "h": 0.65}
            errors, warnings = validate_store(profile, store_dir)
            self.assertEqual(errors, [])
            self.assertFalse(any("safe_crop" in w for w in warnings))
            self.assertIn("x0.00 y0.35 w1.00 h0.65", render_summary(profile))

            # 修正后完全通过
            profile["photos"][0]["safe_crop"] = None
            profile["photos"][0]["usable_as"] = ["opening_card", "tail_card"]
            errors, warnings = validate_store(profile, store_dir)
            self.assertEqual((errors, warnings), ([], []))
            md = render_summary(profile)
            self.assertIn("云舒温泉馆", md)
            self.assertIn("70分钟舒缓SPA", md)


class CampaignWorkflowTest(unittest.TestCase):
    def _setup_store(self, root: Path) -> Path:
        photo_dir = root / "src_photos"
        photo_dir.mkdir()
        import struct
        import zlib

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

        # Real, distinct RGB images so ffmpeg can decode the fixtures on Windows.
        header = chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
        for name in ("door.png", "lobby.png", "spa.png", "lounge.png"):
            rows = (b"\0" + name[:3].encode() * 64) * 64
            (photo_dir / name).write_bytes(b"\x89PNG\r\n\x1a\n" + header +
                                         chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))

        store_dir = root / "stores" / "demo_store"
        init_store(
            store_dir,
            name="云舒温泉馆",
            industry="洗浴SPA",
            features=["70分钟舒缓SPA", "独立暖木包间"],
            reasons=["两百多随时退"],
            photos=[str(photo_dir)],
        )
        profile_path = store_dir / "store_profile.json"
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        profile["style_lock"] = "warm amber contemporary spa interior, vertical 9:16 composition, cinematic, no signage, no lettering, no text, no watermark"
        profile["fact_guardrails"]["forbidden_claims"] = ["免费体验", "全场五折"]
        profile["shared_assets"]["opening_card"] = "门头片头_720x1280.jpg"
        for p, area, has_t in zip(
            profile["photos"],
            ("门头", "大堂", "SPA房", "休息区"),
            (True, False, False, False),
        ):
            p["area"] = area
            p["has_text"] = has_t
            p["usable_as"] = ["opening_card", "tail_card"] if has_t else ["i2i_background", "i2v_first_frame"]
        profile_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")

        cast_path = store_dir / "cast_bible.json"
        cast = json.loads(cast_path.read_text(encoding="utf-8"))
        cast["characters"] = [
            {
                "id": "A",
                "name": "加班打工人",
                "name_en": "Tired Office Worker",
                "lock": "a tired young Chinese man in a plain light grey cotton bathrobe, rubbing his stiff neck, no logo, no lettering.",
                "wardrobe": "plain light grey cotton bathrobe",
                "voice_en": "relatable tired young male voice",
            },
            {
                "id": "B",
                "name": "懂行老客",
                "name_en": "Knowing Regular",
                "lock": "a relaxed middle-aged man in a plain light grey cotton bathrobe with a warm knowing smile, no logo, no lettering.",
                "wardrobe": "plain light grey cotton bathrobe",
                "voice_en": "calm warm middle-aged male voice",
            },
        ]
        cast_path.write_text(json.dumps(cast, ensure_ascii=False, indent=2), encoding="utf-8")
        return store_dir

    def test_campaign_validation_catches_fatigue_and_uncovered_sp(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_dir = self._setup_store(Path(tmp))
            profile = json.loads((store_dir / "store_profile.json").read_text(encoding="utf-8"))
            plan = {
                "campaign_id": "c1",
                "target_count": 6,
                "episodes": [
                    {
                        "id": f"ep_{i:02d}",
                        "title": f"第{i}条",
                        "template": "storefront_progressive",
                        "pacing_preset": "comedy_fast",
                        "primary_selling_point": "sp_01",
                        "hook": "同一个钩子",
                        "plot_summary": "梗概",
                        "photo_refs": ["photo_02"],
                    }
                    for i in range(1, 7)
                ],
            }
            errors, warnings = validate_campaign(plan, profile)
            self.assertEqual(errors, [])
            self.assertTrue(any("尚未覆盖" in w for w in warnings))
            self.assertTrue(any("同一模板" in w for w in warnings))
            self.assertTrue(any("重复" in w for w in warnings))
            self.assertTrue(any("pilot" in w for w in warnings))
            self.assertTrue(any("连续 3 条" in w for w in warnings))

    def test_end_to_end_scaffold_compile_and_local_comfy_i2i(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_dir = self._setup_store(Path(tmp))
            res = init_campaign(store_dir, "202612_开业批量", count=2)
            plan_path = Path(res["plan"])
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan["episodes"] = [
                {
                    "id": "ep_01",
                    "title": "下班救命肩颈",
                    "pilot": True,
                    "template": "hook_first",
                    "pacing_preset": "comedy_fast",
                    "primary_selling_point": "sp_01",
                    "secondary_selling_points": ["sp_03"],
                    "cast_ids": ["A", "B"],
                    "hook": "脖子僵成木头，老客带路直接按松",
                    "plot_summary": "痛点开场 → 暖木包间专业手法 → 价格随时退收尾",
                    "photo_refs": ["photo_02", "photo_03", "photo_04"],
                    "tail_subtitle": "两百多随时退，下班直接来",
                },
                {
                    "id": "ep_02",
                    "title": "原速疗愈空间",
                    "pilot": False,
                    "template": "ambient_showcase",
                    "pacing_preset": "ambient_chill",
                    "primary_selling_point": "sp_02",
                    "secondary_selling_points": [],
                    "cast_ids": ["B"],
                    "hook": "下班后安静的一小时长什么样",
                    "plot_summary": "原速展示暖木包间与休息区松弛感",
                    "photo_refs": ["photo_03", "photo_04"],
                },
            ]
            plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            profile = json.loads((store_dir / "store_profile.json").read_text(encoding="utf-8"))
            errors, warnings = validate_campaign(plan, profile)
            self.assertEqual((errors, warnings), ([], []))

            md = render_campaign_markdown(plan, profile)
            self.assertIn("下班救命肩颈", md)
            self.assertIn("痛点/反差前置钩子", md)

            created = scaffold_episodes(plan_path)
            self.assertEqual(len(created), 2)

            # 填写 ep_01（hook_first，不需要门头开场！）并编译
            ep1_path = Path(created[0]["dir"]) / "episode.json"
            ep1 = json.loads(ep1_path.read_text(encoding="utf-8"))
            ep1["shots"][0].update({
                "title": "脖子僵硬",
                "scene_name": "大堂休息处",
                "scene_lock": "warm marble lobby with soft lamp light",
                "first_frame_mode": "comfy_i2i",
                "ref_photo_id": "photo_02",
                "visual_action": "Tired Office Worker rubs his stiff neck and asks Knowing Regular for help",
                "dialogues": [
                    {"speaker_id": "A", "text": "脖子快断了，哪能按？", "start_s": 0.4, "end_s": 2.5},
                    {"speaker_id": "B", "text": "跟我走，七十分钟按透。", "start_s": 3.9, "end_s": 7.8},
                ],
            })
            ep1["shots"][1].update({
                "title": "暖木包间",
                "scene_name": "暖木SPA房",
                "scene_lock": "warm wooden spa room with soft lighting",
                "first_frame_mode": "photo_crop",
                "ref_photo_id": "photo_03",
                "visual_action": "Calm treatment room reveal as guests relax",
                "dialogues": [
                    {"speaker_id": "A", "text": "这包间也太安静了。", "start_s": 0.5, "end_s": 2.6},
                    {"speaker_id": "B", "text": "独立空间，手法真稳。", "start_s": 4.0, "end_s": 7.5},
                ],
            })
            ep1["shots"][2].update({
                "title": "松弛收尾",
                "scene_name": "休息区",
                "scene_lock": "quiet lounge area with warm tea table",
                "first_frame_mode": "comfy_t2i",
                "ref_photo_id": "",
                "visual_action": "Both stretch comfortably on lounge chairs",
                "dialogues": [
                    {"speaker_id": "A", "text": "值吗？怕踩坑。", "start_s": 0.5, "end_s": 2.4},
                    {"speaker_id": "B", "text": "两百多，随时能退。", "start_s": 3.8, "end_s": 7.5},
                ],
            })
            ep1_path.write_text(json.dumps(ep1, ensure_ascii=False, indent=2), encoding="utf-8")

            compiled = compile_episode(ep1_path)
            self.assertEqual(compiled["errors"], [])
            # hook_first 模板不应触发门头递进 warning
            self.assertFalse(any("门头递进" in w for w in compiled["warnings"]))

            shots_data = json.loads(Path(compiled["shots_json"]).read_text(encoding="utf-8"))
            self.assertEqual(check_shots(shots_data, i2v=True), ([], []))
            self.assertEqual(shots_data["speedup"]["factor"], 1.7)
            self.assertEqual(shots_data["tail_subtitle"], "两百多随时退，下班直接来")

            # story_cards 使用紧凑 3 格，并验证本地 ComfyUI i2i / t2i 工作流构建
            cards = json.loads(Path(compiled["story_cards"]).read_text(encoding="utf-8"))
            self.assertEqual(cards["grid"], 3)
            validate_cards(cards)
            wf_i2i, mode_i2i = build_comfy_image_workflow(cards, cards["beats"][0], seed=100)
            self.assertEqual(mode_i2i, "comfy_i2i")
            self.assertEqual(wf_i2i["10"]["class_type"], "LoadImage")
            self.assertEqual(wf_i2i["6"]["class_type"], "VAEEncode")
            self.assertAlmostEqual(wf_i2i["7"]["inputs"]["denoise"], 0.65)

            wf_t2i, mode_t2i = build_comfy_image_workflow(cards, cards["beats"][2], seed=102)
            self.assertEqual(mode_t2i, "comfy_t2i")
            # Z-Image 的 ae.safetensors VAE 为 16 通道，t2i 必须用 EmptySD3LatentImage
            # （与 storyboard.build_comfy_image_workflow 的 4090D 实跑验证、仓库其余生产脚本一致；
            #  EmptyLatentImage 仅 4 通道，VAEDecode 会维度不符）
            self.assertEqual(wf_t2i["6"]["class_type"], "EmptySD3LatentImage")
            self.assertAlmostEqual(wf_t2i["7"]["inputs"]["denoise"], 1.0)

            # 触发事实边界禁词必须拦截
            shots_data["shots"][0]["lines"].append("今天全场五折")
            errs, _ = check_shots(shots_data, i2v=True)
            self.assertTrue(any("事实边界禁词" in e for e in errs))

            # 进度看板
            rows = campaign_status(plan_path)
            self.assertEqual(len(rows), 2)
            self.assertTrue(rows[0]["compiled"])
            self.assertFalse(rows[1]["compiled"])

            # 生图种子按集区分，并与 AuraFlow 采样节点一起进入工作流
            self.assertEqual(cards["seed_base"], ep1["seed_base"])
            self.assertEqual(wf_i2i["13"]["class_type"], "ModelSamplingAuraFlow")
            self.assertEqual(wf_i2i["7"]["inputs"]["model"], ["13", 0])

            # 含字照片（photo_01 门头）无安全裁切框时禁止用作实拍首帧
            ep1["shots"][1]["ref_photo_id"] = "photo_01"
            ep1_path.write_text(json.dumps(ep1, ensure_ascii=False, indent=2), encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                compile_episode(ep1_path)
            self.assertIn("safe_crop", str(ctx.exception))

            # 镜头级 ref_crop 放行，并写入 shots 与 story_cards
            ep1["shots"][1]["ref_crop"] = {"x": 0.0, "y": 0.4, "w": 1.0, "h": 0.6}
            ep1_path.write_text(json.dumps(ep1, ensure_ascii=False, indent=2), encoding="utf-8")
            compiled = compile_episode(ep1_path)
            cards = json.loads(Path(compiled["story_cards"]).read_text(encoding="utf-8"))
            self.assertEqual(cards["beats"][1]["ref_crop"], {"x": 0.0, "y": 0.4, "w": 1.0, "h": 0.6})
            self.assertNotIn("ref_crop", cards["beats"][0])
            review = Path(compiled["review_md"]).read_text(encoding="utf-8")
            self.assertIn("安全框裁切", review)

            # photo_crop 不给实拍图直接拒绝
            ep1["shots"][1]["ref_photo_id"] = ""
            ep1_path.write_text(json.dumps(ep1, ensure_ascii=False, indent=2), encoding="utf-8")
            with self.assertRaises(SystemExit):
                compile_episode(ep1_path)


class StoryboardLinkSelectionTest(unittest.TestCase):
    def test_select_first_frame_does_not_overwrite_with_later_cell(self):
        beats = [
            {"cell": 1, "shot": "shot_01"},
            {"cell": 2, "shot": "shot_01"},
            {"cell": 3, "shot": "shot_01"},
            {"cell": 4, "shot": "shot_02"},
            {"cell": 5, "shot": "shot_02", "is_first_frame": True},
            {"cell": 6, "shot": "shot_02"},
        ]
        chosen = select_first_frame_beats(beats)
        self.assertEqual(chosen["shot_01"]["cell"], 1)
        self.assertEqual(chosen["shot_02"]["cell"], 5)


if __name__ == "__main__":
    unittest.main()
