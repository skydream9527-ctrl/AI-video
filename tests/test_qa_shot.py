import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from ffmpeg_path import parse_out_time  # noqa: E402
from qa_shot import match_lines, normalize, replay  # noqa: E402

LINES = ["哎，比筋斗云还飘！", "两百多，随时退，还能送兄弟。"]


def seg(start, end, text):
    return {"start": start, "end": end, "text": text}


class MatchLinesTest(unittest.TestCase):
    def test_separate_segments(self):
        segs = [seg(0.02, 2.145, "哎，比筋斗云还飘。"), seg(4.73, 8.33, "两百多，随时退，还能送兄弟。")]
        m = match_lines(LINES, segs)
        self.assertEqual([x["matched"] for x in m["matches"]], [True, True])
        self.assertEqual(m["extra"], [])
        self.assertEqual((m["matches"][1]["start"], m["matches"][1]["end"]), (4.73, 8.33))

    def test_merged_segment_splits_time_by_length(self):
        m = match_lines(LINES, [seg(1.0, 3.3, "哎，比筋斗云还飘。两百多，随时退，还能送兄弟。")])
        self.assertEqual([x["matched"] for x in m["matches"]], [True, True])
        first, second = m["matches"]
        self.assertEqual(first["start"], 1.0)
        self.assertEqual(second["end"], 3.3)
        self.assertTrue(1.0 < first["end"] == second["start"] < 3.3)

    def test_extra_voice_between_lines(self):
        segs = [seg(1.85, 3.0, "哎，比筋斗云还飘。"), seg(3.1, 5.9, "猛女胡求您要想老想"),
                seg(6.0, 8.33, "两百多，随时退，还能送兄弟。")]
        m = match_lines(LINES, segs)
        self.assertEqual(len(m["extra"]), 1)
        self.assertEqual(m["extra"][0]["text"], "猛女胡求您要想老想")

    def test_extra_voice_merged_into_segment(self):
        m = match_lines(LINES, [seg(1.0, 8.3, "哎，比筋斗云还飘。猛女胡求您要想老想。两百多，随时退，还能送兄弟。")])
        self.assertEqual(len(m["extra"]), 1)

    def test_misheard_characters_are_not_extra_voice(self):
        m = match_lines(["别硬扛，先泡开再按散。"], [seg(1.0, 4.0, "别硬扛，先泡开再按算。")])
        self.assertTrue(m["matches"][0]["matched"])
        self.assertEqual(m["extra"], [])

    def test_homophones_leading_filler_and_merged_segments_not_extra(self):
        # 004 shot_02 真实 ASR：同音误识别 + 句首短语气词，且两句各自在一个合并段内。
        lines = ["谁按？俺老孙怕痒！", "七十分钟云舒意境，专业手法。"]
        segs = [
            seg(1.84, 4.84, "谁啊﹔俺老孙怕痒﹔"),
            seg(4.84, 9.84, "嗯﹔七十分钟云疏易境,专业手法。"),
        ]
        m = match_lines(lines, segs)
        self.assertEqual([x["matched"] for x in m["matches"]], [True, True])
        self.assertEqual(m["extra"], [])
        self.assertTrue(all("start" in x and "end" in x for x in m["matches"]))

    def test_split_asr_chunks_of_one_line_are_not_unowned_extra(self):
        # 004 shot_02 另一次 ASR：同一句被 VAD/Whisper 切成多个短块，末尾“专业手法”不得判成额外人声。
        lines = ["谁按？俺老孙怕痒！", "七十分钟云舒意境，专业手法。"]
        segs = [
            seg(0.0, 2.0, "试验,按老孙怕痒﹔"),
            seg(2.0, 4.0, "啊﹔"),
            seg(4.0, 6.0, "妈﹔"),
            seg(6.0, 8.0, "七十分钟云疏易境,"),
            seg(8.0, 10.0, "专业手法。"),
        ]
        m = match_lines(lines, segs)
        self.assertEqual([x["matched"] for x in m["matches"]], [True, True])
        self.assertEqual(m["extra"], [])

    def test_missing_line(self):
        m = match_lines(LINES, [seg(1.0, 2.0, "哎，比筋斗云还飘。")])
        self.assertEqual([x["matched"] for x in m["matches"]], [True, False])
        self.assertEqual(m["extra"], [])

    def test_traditional_output_still_matches(self):
        m = match_lines(["两百多，随时退，还能送兄弟。"], [seg(1.0, 4.0, "兩百多，隨時退，還能送兄弟。")])
        self.assertTrue(m["matches"][0]["matched"])

    def test_normalize(self):
        self.assertEqual(normalize("哎，比筋斗云还飘！ OK"), "哎比筋斗云还飘ok")

    def test_similar_short_lines_do_not_steal_one_segment(self):
        # 两句相似短台词 + 两个片段：时序约束保证各认领一个，不把后一个片段误判「多出人声」
        lines = ["师傅手艺好", "师傅手法好"]
        segs = [seg(1.0, 2.5, "师傅手艺好"), seg(4.0, 5.5, "师傅手法好")]
        m = match_lines(lines, segs)
        self.assertEqual([x["matched"] for x in m["matches"]], [True, True])
        self.assertEqual([x["segment"] for x in m["matches"]], [0, 1])
        self.assertEqual(m["extra"], [])

    def test_segment_claimed_by_at_most_two_lines(self):
        # 一个片段最多被两句认领（听写合并短句），第三句不能再来抢
        lines = ["好啊", "好啊", "好啊"]
        m = match_lines(lines, [seg(1.0, 3.0, "好啊好啊")])
        self.assertEqual([x["matched"] for x in m["matches"]], [True, True, False])


class ReplayTest(unittest.TestCase):
    def test_pass_replay_exports_existing_sheet_jpg(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp).resolve()
            cached = out_dir / "shot_02.asr.json"
            cached.write_text(json.dumps({
                "clip": str(out_dir / "shot_02.mp4"),
                "segments": [seg(1.0, 3.0, "谁按？俺老孙怕痒！")],
            }), encoding="utf-8")
            png = out_dir / "shot_02_sheet.png"
            png.write_bytes(b"png")

            with (mock.patch("qa_shot.require_ffmpeg", return_value="ffmpeg"),
                  mock.patch("qa_shot.export_sheet_jpg") as export_jpg):
                result, out_path = replay(
                    cached, ["谁按？俺老孙怕痒！"], out_dir
                )

            self.assertEqual(result["verdict"], "pass")
            self.assertEqual(out_path, cached.resolve())
            export_jpg.assert_called_once_with("ffmpeg", png)

    def test_failed_replay_does_not_export_pass_sheet_jpg(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cached = out_dir / "shot_03.asr.json"
            cached.write_text(json.dumps({
                "clip": "shot_03.mp4",
                "segments": [seg(1.0, 3.0, "完全无关的听写内容")],
            }), encoding="utf-8")
            (out_dir / "shot_03_sheet.png").write_bytes(b"png")

            with (mock.patch("qa_shot.require_ffmpeg") as require_ffmpeg,
                  mock.patch("qa_shot.export_sheet_jpg") as export_jpg):
                result, _ = replay(cached, ["应当匹配的台词"], out_dir)

            self.assertEqual(result["verdict"], "fail")
            require_ffmpeg.assert_not_called()
            export_jpg.assert_not_called()


class ParseOutTimeTest(unittest.TestCase):
    def test_clock_format(self):
        self.assertAlmostEqual(parse_out_time("out_time_us=1\nout_time=00:00:08.833333\n"), 8.833333)

    def test_microseconds_format(self):
        self.assertEqual(parse_out_time("out_time=8833000\n"), 8.833)

    def test_uses_last_value(self):
        self.assertEqual(parse_out_time("out_time=00:00:01.0\nout_time=00:00:05.5\n"), 5.5)

    def test_missing_value(self):
        with self.assertRaises(SystemExit):
            parse_out_time("frame=10\n")


if __name__ == "__main__":
    unittest.main()
