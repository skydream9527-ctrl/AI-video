"""ffmpeg 正式渲染：时间线逐帧对齐、叠化不缩短成片、对白不移位、字幕与验收交付。"""

import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import render_ffmpeg as rf
import subtitle_font
import timeline
from edit_plan import build_plan
from ffmpeg_path import missing_features, require_ffmpeg
from orchestrator import read, save
from state import file_sha256
from verify_export import grab_rgb, probe, volume

W, H = 720, 1280


def ff(*args):
    subprocess.run([require_ffmpeg(), "-loglevel", "error", "-y", *map(str, args)], check=True)


def clip(path, color, tone, seconds=1.0):
    """纯色画面。提示音只在 0.4～0.6 秒出现，用来核对对白是否移位。"""
    ff("-f", "lavfi", "-i", f"color={color}:s=180x320:d={seconds}:r=24",
       "-f", "lavfi", "-i", f"sine=f={tone}:d={seconds},volume=enable='not(between(t,0.4,0.6))':volume=0",
       "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", path)


def center(video, t):
    frame = grab_rgb(require_ffmpeg(), video, t, W, H)
    at = (H // 2 * W + W // 2) * 3
    return tuple(frame[at:at + 3])


def font_bytes(family="Demo Hei", upem=1000, ascent=1100, descent=300):
    """只含 head / OS/2 / name 三张表的最小字体。"""
    head = bytearray(54)
    struct.pack_into(">H", head, 18, upem)
    os2 = bytearray(78)
    struct.pack_into(">HH", os2, 74, ascent, descent)
    text = family.encode("utf-16-be")
    name = struct.pack(">HHH", 0, 1, 18) + struct.pack(">HHHHHH", 3, 1, 0x409, 1, len(text), 0) + text
    tables = {b"OS/2": bytes(os2), b"head": bytes(head), b"name": name}
    offset = 12 + 16 * len(tables)
    index, body = b"", b""
    for tag, data in tables.items():
        index += tag + struct.pack(">III", 0, offset + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    return struct.pack(">IHHHH", 0x00010000, len(tables), 0, 0, 0) + index + body


class SubtitleFont(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "demo.ttf"
        self.path.write_bytes(font_bytes())

    def test_reads_family_and_cell_height(self):
        font = subtitle_font.load(self.path)
        self.assertEqual(font.family, "Demo Hei")
        self.assertAlmostEqual(font.cell, 1.4)

    def test_collection_uses_first_face(self):
        face = font_bytes()
        # 集合内的表偏移以文件头为基准，整体后移 16 字节
        moved = bytearray(face)
        for i in range(3):
            at = 12 + 16 * i + 8
            struct.pack_into(">I", moved, at, struct.unpack_from(">I", face, at)[0] + 16)
        ttc = self.path.with_suffix(".ttc")
        ttc.write_bytes(b"ttcf" + struct.pack(">III", 0x00010000, 1, 16) + bytes(moved))
        self.assertEqual(subtitle_font.load(ttc).family, "Demo Hei")

    def test_broken_font_is_reported(self):
        self.path.write_bytes(b"not a font")
        with self.assertRaisesRegex(ValueError, "字体"):
            subtitle_font.load(self.path)

    def test_explicit_font_env_wins(self):
        with patch.dict("os.environ", {"FONT": str(self.path)}):
            self.assertEqual(subtitle_font.locate(), self.path)


class Subtitles(unittest.TestCase):
    def data(self, subs, size=20):
        return {"subtitles": subs, "style": {"font": size}}

    def lines(self, subs, **kw):
        font = subtitle_font.Font(Path("x.ttf"), "Demo Hei", 1.4)
        return rf.ass_text(self.data(subs, **kw), font).splitlines()

    def test_size_follows_font_metrics_and_fits_safe_width(self):
        style = next(x for x in self.lines([]) if x.startswith("Style:")).split(",")
        self.assertEqual(style[0:2], ["Style: Default", "Demo Hei"])
        self.assertAlmostEqual(float(style[2]), 75 * 1.4)   # 字号 20 对应单字高 75px
        self.assertEqual(style[3], "&H00FAF9F8")            # ASS 为 BGR，对应 RGB 248,249,250
        self.assertLessEqual(8 * 75 * float(style[11]) / 100, 560)  # 八字一行不超过 560px

    def test_dialogue_is_absolute_and_tail_sits_below_sign(self):
        rows = [x for x in self.lines([
            {"start": 1.06, "end": 4.225, "lines": ["这热水味，", "比罐头香"]},
            {"start": 61.5, "end": 63, "lines": ["来坐坐"], "tail": True},
        ]) if x.startswith("Dialogue:")]
        self.assertIn("0:00:01.06,0:00:04.22,", rows[0])
        self.assertIn(r"\pos(360,973)", rows[0])
        self.assertTrue(rows[0].endswith(r"这热水味，\N比罐头香"))
        self.assertIn("0:01:01.50,0:01:03.00,", rows[1])
        self.assertIn(r"\pos(360,1024)", rows[1])

    def test_control_characters_cannot_become_styles(self):
        row = self.lines([{"start": 0, "end": 1, "lines": [r"{\b1}a\Nb"]}])[-1]
        self.assertEqual(row.count("{"), 1)
        self.assertTrue(row.endswith("｛＼b1｝a＼Nb"))


class Render(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = root = Path(tmp.name)
        cls.files = [root / f"fast_{i:02d}.mp4" for i in (1, 2, 3)]
        for path, color, tone in zip(cls.files, ("red", "lime", "blue"), (440, 660, 880)):
            clip(path, color, tone)
        cls.card = root / "card.jpg"
        ff("-f", "lavfi", "-i", "color=yellow:s=720x1280", "-frames:v", 1, cls.card)
        cls.music = root / "BGM_test.mp3"
        ff("-f", "lavfi", "-i", "sine=f=200:d=2,volume=12dB", cls.music)
        cls.plan = cls.make()
        cls.out = root / "render"
        cls.receipt = rf.render(cls.plan, cls.out)
        cls.final = cls.out / rf.FINAL

    @classmethod
    def make(cls, opening="overlay", tail=1.0, music=True, subtitle=None):
        shots = {"speedup": {"factor": 1}, "shots": [{"id": x} for x in "abc"]}
        if subtitle:
            shots["tail_subtitle"] = subtitle
        plan = build_plan(shots, dict.fromkeys("abc", 1.0), {}, cls.card.name if tail else None, tail,
                          {"file": cls.card.name, "mode": opening, "duration": 0.2} if opening else {})
        plan["bgm"]["file"] = cls.music.name if music else None
        return timeline.build(plan, [*cls.files, cls.card, cls.music])

    def test_length_is_frame_exact(self):
        info = probe(require_ffmpeg(), self.final)
        self.assertEqual((info["width"], info["height"], info["fps"]), (W, H, 24))
        self.assertTrue(info["has_audio"])
        self.assertAlmostEqual(info["duration"], 4.0, delta=0.02)

    def test_dissolve_is_centred_on_the_cut_and_never_black(self):
        red, green, _ = center(self.final, 0.9)
        self.assertGreater(red, 200)
        self.assertLess(green, 40)
        red, green, _ = center(self.final, 1.0)
        self.assertTrue(60 < red < 200 and 60 < green < 200, (red, green))
        red, green, _ = center(self.final, 1.1)
        self.assertLess(red, 40)
        self.assertGreater(green, 200)

    def test_opening_overlay_does_not_extend_the_film(self):
        self.assertGreater(min(center(self.final, 0.1)[:2]), 200)
        red, green, _ = center(self.final, 0.25)
        self.assertGreater(red, 200)
        self.assertLess(green, 40)

    def test_speech_stays_at_its_clip_position(self):
        path = self.root / "voice"
        rf.render(self.make(music=False), path)
        for cut in (0, 1, 2):
            loud, _ = volume(require_ffmpeg(), path / rf.FINAL, cut + 0.42, 0.16)
            quiet, _ = volume(require_ffmpeg(), path / rf.FINAL, cut + 0.05, 0.3)
            self.assertGreater(loud, quiet + 25, cut)

    def test_music_covers_tail_and_peak_is_limited(self):
        mean, _ = volume(require_ffmpeg(), self.final, 3.3, 0.3)
        self.assertGreater(mean, -50)
        _, peak = volume(require_ffmpeg(), self.final)
        self.assertLessEqual(peak, -1.5)

    def test_clipped_source_is_brought_under_the_limit(self):
        hot = self.root / "hot"
        hot.mkdir()
        loud = hot / self.files[0].name
        ff("-f", "lavfi", "-i", "color=red:s=180x320:d=1:r=24", "-f", "lavfi", "-i",
           "anoisesrc=d=1:a=1,volume=20dB", "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k", loud)
        data = self.make()
        data["assets"][loud.name] = {"path": str(loud), "sha256": file_sha256(loud)}
        rf.render(data, hot / "out")
        _, peak = volume(require_ffmpeg(), hot / "out" / rf.FINAL)
        self.assertLessEqual(peak, -1.5)

    def test_separate_opening_is_a_hard_cut_that_extends_the_film(self):
        rf.render(self.make(opening="prepend", tail=0), self.root / "prepend")
        path = self.root / "prepend" / rf.FINAL
        self.assertAlmostEqual(probe(require_ffmpeg(), path)["duration"], 3.2, delta=0.03)
        self.assertGreater(min(center(path, 0.1)[:2]), 200)
        self.assertGreater(center(path, 0.3)[0], 200)

    def test_quiet_music_is_judged_against_its_own_source(self):
        """真实 BGM 混入后可低于 -50dB。按源音量加增益核对，在位但偏轻只提示。"""
        from verify_export import check_audio

        folder = self.root / "quiet"
        folder.mkdir()
        soft = folder / self.music.name
        ff("-f", "lavfi", "-i", "sine=f=200:d=5,volume=-10dB", soft)
        data = self.make()
        data["assets"][soft.name] = {"path": str(soft), "sha256": file_sha256(soft)}
        receipt = rf.render(data, folder / "out")
        tail = {"start": 3.0, "end": 4.0}
        want = {"bgm": True, "final": True, "tail": tail,
                "bgm_target_mean_db": rf.music_target(data, tail, receipt["mix_gain_db"])}
        self.assertLess(want["bgm_target_mean_db"], -50)
        rows = {r["item"]: r for r in check_audio(require_ffmpeg(), folder / "out" / rf.FINAL, want)}
        self.assertEqual(rows["bgm"]["verdict"], "WARN", rows)
        self.assertIn("偏轻", rows["bgm"]["detail"])
        # 真的漏了配乐仍判 FAIL
        rf.render({**data, "audio_tracks": [data["audio_tracks"][0], {**data["audio_tracks"][1], "file": None}]},
                  folder / "missing")
        rows = {r["item"]: r for r in check_audio(require_ffmpeg(), folder / "missing" / rf.FINAL, want)}
        self.assertEqual(rows["bgm"]["verdict"], "FAIL", rows)

    def test_soft_music_is_bounded_and_the_measured_target_follows_it(self):
        from verify_export import check_audio

        data = self.make()
        soft = self.root / "low.mp3"
        ff("-f", "lavfi", "-i", "sine=f=200:d=5,volume=-10dB", soft)
        data["assets"][self.music.name] = {"path": str(soft)}
        tail = {"start": 3, "end": 4}
        before = data["audio_tracks"][1]["volume_db"]
        tuned, detail = rf.balance_music(data, tail)
        self.assertTrue(0 < detail["adjust_db"] <= 12)
        self.assertEqual(data["audio_tracks"][1]["volume_db"], before)
        self.assertEqual(tuned["audio_tracks"][0], data["audio_tracks"][0])
        folder = self.root / "balanced"
        receipt = rf.render(tuned, folder)
        target = rf.music_target(tuned, tail, receipt["mix_gain_db"])
        self.assertGreater(target, -50)
        checks = check_audio(require_ffmpeg(), folder / rf.FINAL,
                             {"bgm": True, "tail": tail, "final": True, "bgm_target_mean_db": target})
        self.assertTrue(all(c["verdict"] == "OK" for c in checks), checks)
        self.assertEqual(rf.balance_music(data, tail, 0)[1]["volume_db"], before)
        with self.assertRaises(ValueError):
            rf.balance_music(data, tail, 100)

    def test_detects_caption_risk_on_the_archived_problem_frame(self):
        from verify_export import source_text_band

        frames = Path(__file__).resolve().parents[1] / "docs/执行日志原文_20261223_ffmpeg渲染与剪映精修复测/frames"
        def band(name):
            rgb = subprocess.check_output([require_ffmpeg(), "-loglevel", "error",
                "-i", str(frames / name), "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
            return source_text_band(rgb, W, H)

        self.assertIsNotNone(band("E05_t2.33.jpg"))
        self.assertIsNone(band("T01_t7.492.jpg"))

    def test_native_caption_risk_before_any_overlay(self):
        from verify_export import source_text_band

        grids = Path(__file__).resolve().parents[1] / "docs/执行日志原文_20261223_V3交付时长角色复测/reports/角色对照"
        for episode, frames in (("01", {2, 3, 7, 8}), ("05", {4, 5, 6})):
            grid = grids / f"ep_{episode}_shot_02_grid.jpg"
            hits = set()
            for n in range(10):
                crop = f"crop=240:424:{n % 4 * 244}:{n // 4 * 428},scale=720:1280"
                rgb = subprocess.check_output([require_ffmpeg(), "-loglevel", "error", "-i", str(grid),
                    "-vf", crop, "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
                if source_text_band(rgb, W, H):
                    hits.add(n)
            self.assertEqual(hits, frames)

    def test_receipt_binds_the_exact_file(self):
        self.assertEqual(self.receipt["video_sha"], file_sha256(self.final))
        self.assertEqual(self.receipt["renderer"], "ffmpeg")
        self.assertEqual(self.receipt, read(self.out / rf.RECEIPT))

    def test_failed_render_keeps_the_previous_film(self):
        data = self.make()
        path = self.root / "keep"
        rf.render(data, path)
        before = file_sha256(path / rf.FINAL)
        broken = self.root / "broken.mp4"
        broken.write_bytes(b"broken")
        data["assets"]["fast_02.mp4"]["path"] = str(broken)
        with self.assertRaisesRegex(ValueError, "ffmpeg"):
            rf.render(data, path)
        self.assertEqual(file_sha256(path / rf.FINAL), before)
        self.assertEqual({p.name for p in path.iterdir()} - {rf.FINAL, rf.CLEAN, rf.RECEIPT}, set())

    def test_film_open_in_a_player_leaves_everything_as_it_was(self):
        """Windows 上正被播放的成片无法替换，此时基线也不能先换掉。"""
        path = self.root / "locked"
        rf.render(self.make(), path)
        before = {p.name: file_sha256(p) for p in path.iterdir()}
        replace = Path.replace

        def locked(source, target):
            if Path(target).name == rf.FINAL:
                raise PermissionError("WinError 32")
            return replace(source, target)

        with patch.object(Path, "replace", locked), self.assertRaisesRegex(ValueError, "占用"):
            rf.render(self.make(music=False), path)
        self.assertEqual({p.name: file_sha256(p) for p in path.iterdir()}, before)

    def test_tail_too_short_to_measure_asks_for_a_listen(self):
        from verify_export import check_audio

        for seconds, verdict in ((0.5, "WARN"), (0.9, "OK")):
            path = self.root / f"tail{seconds}"
            data = self.make(tail=seconds)
            receipt = rf.render(data, path)
            tail = {"start": 3.0, "end": 3.0 + seconds}
            target = rf.music_target(data, tail, receipt["mix_gain_db"])
            want = {"bgm": True, "final": True, "tail": tail,
                    **({} if target is None else {"bgm_target_mean_db": target})}
            rows = {r["item"]: r for r in check_audio(require_ffmpeg(), path / rf.FINAL, want)}
            self.assertEqual(rows["bgm"]["verdict"], verdict, rows)

    def test_subtitles_need_a_capable_ffmpeg(self):
        with patch.object(rf, "missing_features", return_value=("ass",)), self.assertRaisesRegex(ValueError, "libass"):
            rf.render(self.make(subtitle="来坐坐"), self.root / "nosub")

    def test_subtitles_need_a_font(self):
        with (patch.object(rf, "missing_features", return_value=()), patch.object(rf, "locate", return_value=None),
              self.assertRaisesRegex(ValueError, "FONT")):
            rf.render(self.make(subtitle="来坐坐"), self.root / "nofont")

    @unittest.skipIf("ass" in missing_features(require_ffmpeg()), "本机 ffmpeg 不含 libass")
    @unittest.skipUnless(subtitle_font.locate(), "本机没有中文字体")
    def test_burned_subtitle_passes_the_export_check(self):
        from verify_export import check_subtitles

        path = self.root / "subs"
        rf.render(self.make(subtitle="热水已经放好，来坐坐"), path)
        info = probe(require_ffmpeg(), path / rf.FINAL)
        want = {"tail_subtitle": {"start": 3.0, "end": 4.0, "text": "热水已经放好，／来坐坐"}}
        result = check_subtitles(require_ffmpeg(), path / rf.FINAL, path / rf.CLEAN, want, info, path)
        self.assertEqual([r["verdict"] for r in result], ["OK"], result)


class Produce(unittest.TestCase):
    """渲染 → 验收 → 等待审阅 → 交付，全程不碰剪映会话。"""

    def setUp(self):
        import delivery
        import editing

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        files = [root / f"fast_{i:02d}.mp4" for i in (1, 2)]
        for path, color in zip(files, ("gray", "olive")):
            clip(path, color, 440)
        plan = build_plan({"speedup": {"factor": 1}, "shots": [{"id": "a"}, {"id": "b"}]},
                          {"a": 1.0, "b": 1.0}, {}, None)
        plan["bgm"]["file"] = None
        self.data = timeline.build(plan, files)
        edit = root / editing.EDIT
        edit.mkdir()
        (edit / "subtitles.srt").touch()
        save(edit / "inputs.json", {})
        expect = {"width": W, "height": H, "fps": 24, "duration": 2.0, "transitions": [1.0], "bgm": True}
        save(edit / "edit_plan.json", {"rounds": [{"id": "r04", "expect": expect}]})
        save(root / "episode.json", {"planned_duration": 2})
        from hybrid_fixture import simulate_seedvr2
        self.edit = edit
        for target in (
            patch("hybrid_1080.submit", side_effect=simulate_seedvr2),
            patch.object(editing, "prepare", return_value={"waiting": "edit_in_jianying"}),
            patch.object(editing, "current", return_value=self.data),
            patch.object(delivery, "current", return_value=self.data),
        ):
            target.start()
            self.addCleanup(target.stop)

    def test_render_verifies_and_delivers_despite_a_stuck_jianying_session(self):
        import campaign
        import delivery
        import jy_progress

        session = self.edit / "rounds/session.json"
        save(session, {"pending_edit": {"requestId": "E1", "round": "r01"}})
        before = session.read_bytes()
        result = rf.produce(self.root)
        self.assertEqual(result["waiting"], "review_delivery")
        self.assertIn("未配背景音乐", " ".join(w["detail"] for w in result["warnings"]))
        self.assertEqual(campaign.delivery_status(self.root), "verified")
        save(session, {})
        self.assertEqual(jy_progress.progress(self.root)["video"], result["video"])
        session.write_bytes(before)
        with self.assertRaises(ValueError):
            delivery.deliver(self.root, Path(result["video"]), "", "ok", "ok")
        delivery.deliver(self.root, Path(result["video"]), "ok", "ok", "ok")
        self.assertEqual(campaign.delivery_status(self.root), "delivered")
        self.assertEqual(read(self.root / delivery.OUT / "delivery.json")["renderer"], "ffmpeg")
        self.assertEqual(session.read_bytes(), before)

    def test_film_from_an_older_timeline_is_rejected(self):
        import delivery

        result = rf.produce(self.root)
        save(self.edit / "inputs.json", {"changed": "yes"})
        self.assertFalse(delivery.verified(self.root))
        with self.assertRaisesRegex(ValueError, "render"):
            delivery.verify(self.root, Path(result["video"]))

    def test_failed_check_names_the_items(self):
        plan = read(self.edit / "edit_plan.json")
        plan["rounds"][0]["expect"]["duration"] = 9
        save(self.edit / "edit_plan.json", plan)
        with self.assertRaisesRegex(ValueError, "duration"):
            rf.produce(self.root)

    def test_blocked_preparation_stops_before_rendering(self):
        import editing

        blocked = {"error": "超出范围", "duration": {"status": "blocked"}}
        with patch.object(editing, "prepare", return_value=blocked), patch.object(rf, "render") as render:
            self.assertEqual(rf.produce(self.root)["exit_code"], 5)
            render.assert_not_called()

    def test_verified_film_is_reused(self):
        rf.produce(self.root)
        request = read(self.root / rf.RENDER / rf.REQUEST)["expect"]
        self.assertEqual((request["width"], request["height"]), (1080, 1920))
        receipt = read(self.root / rf.RENDER / rf.RECEIPT)
        self.assertEqual(receipt["enhancement"]["ranges"][0]["method"], "seedvr2")
        with patch.object(rf, "render") as render:
            again = rf.produce(self.root, reuse=True)
            render.assert_not_called()
        self.assertEqual(again["waiting"], "review_delivery")

    def test_script_change_retires_verified_export_without_visual_receipts(self):
        import delivery

        script = self.root / "episode.json"
        save(self.edit / "inputs.json", {"episode.json": file_sha256(script)})
        rf.produce(self.root)
        self.assertTrue(delivery.verified(self.root))
        save(script, {"planned_duration": 2, "tail_subtitle": "新尾卡"})
        self.assertFalse(delivery.verified(self.root))

    def test_visual_rejection_retires_a_previously_verified_export(self):
        import delivery

        name = "03_分镜/qa/shot_02.visual.json"
        save(self.root / name, {"verdict": "pass"})
        save(self.edit / "inputs.json", {name: file_sha256(self.root / name)})
        rf.produce(self.root)
        self.assertTrue(delivery.verified(self.root))
        save(self.root / name, {"verdict": "fail"})
        self.assertFalse(delivery.verified(self.root))
        (self.root / name).unlink()
        self.assertFalse(delivery.verified(self.root))

    def test_jianying_export_still_uses_the_round_report(self):
        import campaign
        import delivery

        manual = self.export(rf.produce(self.root)["video"])
        delivery.verify(self.root, manual)
        self.assertTrue((self.root / delivery.CHECK).is_file())
        self.assertEqual(campaign.delivery_status(self.root), "verified")
        delivery.deliver(self.root, manual, "ok", "ok", "ok")
        self.assertEqual(read(self.root / delivery.OUT / "delivery.json")["renderer"], "jianying")

    def export(self, film, **expect):
        """模拟剪映人工导出，返回导出文件。"""
        manual = self.root / "jianying.mp4"
        ff("-i", film, "-vf", "scale=720:1280", "-c:v", "libx264", "-af", "volume=-1dB", "-c:a", "aac", manual)
        want = {**read(self.edit / "edit_plan.json")["rounds"][0]["expect"], **expect}
        save(self.edit / "rounds/r04_request.json", {"round": "r04", "expect": want})
        return manual

    def test_evidence_from_before_the_renderer_is_still_usable(self):
        import delivery

        manual = self.export(rf.produce(self.root)["video"])
        record = delivery.verify(self.root, manual)
        save(self.root / delivery.EVIDENCE, {k: v for k, v in record.items() if k not in ("renderer", "report")})
        again = rf.produce(self.root, reuse=True)
        self.assertEqual((again["waiting"], again["renderer"]), ("review_delivery", "jianying"))
        self.assertEqual(Path(again["video"]).resolve(), manual.resolve())

    def test_timeline_rebuilt_during_a_render_rejects_the_film(self):
        import delivery

        render = rf.render

        def slow(data, out):
            receipt = render(data, out)
            save(self.edit / "inputs.json", {"changed": "yes"})
            return receipt

        with patch.object(rf, "render", slow), self.assertRaisesRegex(ValueError, "重新执行 render"):
            rf.produce(self.root)
        self.assertFalse(delivery.verified(self.root))

    def test_replaced_baseline_is_rejected(self):
        import delivery

        film = Path(rf.produce(self.root)["video"])
        film.with_name(rf.CLEAN).write_bytes(film.read_bytes())
        self.assertFalse(delivery.verified(self.root))
        with self.assertRaisesRegex(ValueError, "verify"):
            delivery.deliver(self.root, film, "ok", "ok", "ok")
        with self.assertRaisesRegex(ValueError, "重新执行 render"):
            delivery.verify(self.root, film)

    def test_changed_final_cannot_masquerade_as_a_jianying_export(self):
        import delivery

        film = Path(rf.produce(self.root)["video"])
        film.write_bytes(b"replaced film")
        with self.assertRaisesRegex(ValueError, "重新执行 render"):
            delivery.verify(self.root, film)

    def test_changed_check_inputs_invalidate_delivery(self):
        import delivery

        film = Path(rf.produce(self.root)["video"])
        save(film.with_name(rf.REQUEST), {"round": "final", "expect": {}})
        self.assertFalse(delivery.verified(self.root))
        with self.assertRaisesRegex(ValueError, "重新执行 render"):
            delivery.verify(self.root, film)

    def test_rejected_jianying_export_keeps_the_verified_film(self):
        import delivery

        film = rf.produce(self.root)["video"]
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            delivery.verify(self.root, self.export(film, duration=9))
        self.assertTrue(delivery.verified(self.root))
        delivery.deliver(self.root, Path(film), "ok", "ok", "ok")

    def test_refining_in_jianying_still_shows_its_next_step(self):
        import delivery
        import jy_progress

        film = rf.produce(self.root)["video"]
        save(self.edit / "rounds/session.json", {"tasks": [{"round": "r04", "status": "completed", "taskId": "T"}]})
        self.assertEqual(jy_progress.progress(self.root)["next"], "export")
        delivery.deliver(self.root, Path(film), "ok", "ok", "ok")
        self.assertEqual(jy_progress.progress(self.root)["next"], "export")
        save(self.edit / "rounds/session.json", {})
        self.assertEqual(jy_progress.progress(self.root)["next"], "done")

    def test_command_renders_one_episode(self):
        import aiv

        result = aiv.dispatch(aiv.parser().parse_args(["render", str(self.root)]))
        self.assertEqual(result["waiting"], "review_delivery")
        self.assertEqual(Path(result["video"]).name, rf.FINAL)


class Rebuild(unittest.TestCase):
    """镜头改动后要能重排时间线，除非剪映里真有任务在执行。"""

    def prepare(self, session):
        import editing

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save(root / editing.EDIT / "rounds/session.json", session)
            save(root / editing.EDIT / "timeline.json", {"duration": 1})
            save(root / editing.EDIT / "edit_plan.json", {"rounds": []})
            with (patch.object(editing, "sources"), patch.object(editing, "dependencies", return_value={}),
                  patch.object(editing, "current", side_effect=ValueError("剪辑依据已变更")),
                  patch.object(editing, "tool") as tool):
                try:
                    editing.prepare(root)
                finally:
                    self.rebuilt = tool.called

    def test_unconfirmed_switch_does_not_block(self):
        self.prepare({"pending_switch": {"round": "r01", "receipt": {"projectId": "new"}}})
        self.assertTrue(self.rebuilt)

    def test_running_task_still_blocks(self):
        with self.assertRaisesRegex(ValueError, "待处理任务"):
            self.prepare({"pending_edit": {"round": "r01", "requestId": "R"}})
        self.assertFalse(self.rebuilt)


class Limits(unittest.TestCase):
    def test_oversized_jianying_rounds_do_not_block_the_timeline(self):
        import edit_plan

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clip(root / "seed.mp4", "gray", 440, 0.5)
            fast = root / "04_切片视频/fast"
            fast.mkdir(parents=True)
            shots = []
            for i in range(1, 12):  # 11 段，超过剪映单轮 10 个附件
                path = fast / f"fast_{i:02d}.mp4"
                path.write_bytes((root / "seed.mp4").read_bytes())
                shots.append({"id": f"s{i}", "lines": [], "no_dialogue": True})
                save(root / f"03_分镜/qa/fast_{i:02d}.asr.json", {"duration": 0.5, "segments": []})
            source = root / "05_ComfyUI工作流/shots.json"
            save(source, {"project": "demo", "speedup": {"factor": 1}, "shots": shots})
            with (patch.object(edit_plan, "accepted", return_value=True),
                  patch.object(sys, "argv", ["edit_plan.py", str(source)])):
                edit_plan.main()
            self.assertEqual(len(read(root / "06_剪映工程/timeline.json")["video_tracks"]), 11)
            problems = read(root / "06_剪映工程/edit_plan.json")["jianying_problems"]
            self.assertTrue(any("附件" in p for p in problems), problems)

    def test_final_check_flags_loud_peaks_and_missing_music(self):
        import verify_export

        want = {"bgm": False, "final": True}
        with patch.object(verify_export, "volume", return_value=(-20.0, -0.5)):
            rows = {r["item"]: r["verdict"] for r in verify_export.check_audio("ff", Path("x"), want)}
        self.assertEqual(rows, {"peak": "FAIL", "bgm": "WARN"})


if __name__ == "__main__":
    unittest.main()
