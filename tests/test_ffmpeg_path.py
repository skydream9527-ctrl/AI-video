import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from ffmpeg_path import _candidates, _env_dirs, _expand, _search  # noqa: E402


class FfmpegPathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _touch(self, rel: str) -> Path:
        p = self.base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
        return p

    def test_env_dirs_split_on_pathsep(self):
        with mock.patch.dict(os.environ, {"FFMPEG_DIRS": f" {self.base}{os.pathsep} /missing "}, clear=False):
            self.assertEqual(_env_dirs(), [str(self.base), "/missing"])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FFMPEG_DIRS", None)
            self.assertEqual(_env_dirs(), [])

    def test_search_finds_executable_in_nested_dir(self):
        exe = self._touch("tools/bin/ffmpeg.exe")
        self.assertEqual(_search(self.base), [str(exe)])

    def test_search_accepts_file_entry_and_ignores_missing(self):
        exe = self._touch("custom/ffmpeg")
        self.assertEqual(_search(exe), [str(exe)])
        self.assertEqual(_search(self.base / "nope"), [])

    def test_env_globs_are_expanded(self):
        self._touch("JianyingPro/App/ffmpeg.exe")
        pattern = str(self.base / "JianyingPro" / "*")
        self.assertEqual([p.name for p in _expand(pattern)], ["App"])
        self.assertEqual(len(_expand(str(self.base / "missing*"))), 1)

    def test_env_dirs_are_searched_before_builtin_dirs(self):
        exe = self._touch("mine/bin/ffmpeg.exe")
        env = {"FFMPEG": "", "FFMPEG_DIRS": str(self.base / "mine"), "PATH": ""}
        with mock.patch.dict(os.environ, env, clear=False):
            found = _candidates()
        # 前两位固定是 FFMPEG 环境变量与 PATH；FFMPEG_DIRS 的结果必须紧跟其后，先于所有内置目录
        self.assertEqual(found[2], str(exe))


if __name__ == "__main__":
    unittest.main()
