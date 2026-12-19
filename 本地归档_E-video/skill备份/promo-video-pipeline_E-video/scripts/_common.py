"""Shared helpers for the promo-video-pipeline scripts (stdlib only)."""
import glob
import json
import os
import shutil
import sys
from pathlib import Path
from urllib import request

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = SKILL_DIR / "scripts" / "machine_config.json"


def setup_stdout() -> None:
    """Make Chinese output safe under Git Bash / pipes."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def load_config() -> dict:
    """Load machine_config.json (overridable via $PROMO_VIDEO_CONFIG) and fill generic defaults."""
    path = Path(os.environ.get("PROMO_VIDEO_CONFIG", DEFAULT_CONFIG))
    cfg = {}
    if path.exists():
        cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg.setdefault("comfy_url", "http://127.0.0.1:8188")
    cfg.setdefault("ffmpeg", "")
    cfg["_path"] = str(path)
    return cfg


def find_ffmpeg(cfg: dict = None) -> str:
    """Locate ffmpeg: config -> PATH -> imageio-ffmpeg bundled with the comfy-mcp venv."""
    cfg = cfg or load_config()
    candidates = []
    if cfg.get("ffmpeg"):
        candidates.append(cfg["ffmpeg"])
    on_path = shutil.which("ffmpeg")
    if on_path:
        candidates.append(on_path)
    pattern = str(Path.home() / ".workbuddy/mcp-servers/comfy-mcp/venv/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg*.exe")
    candidates += sorted(glob.glob(pattern), reverse=True)
    for c in candidates:
        if Path(c).is_file() or shutil.which(c):
            return c
    raise SystemExit("找不到 ffmpeg：请在 scripts/machine_config.json 的 \"ffmpeg\" 里填绝对路径")


def http_json(url: str, data=None, timeout: float = 30):
    """GET (data=None) or POST JSON to a local HTTP endpoint. Proxies are disabled on purpose."""
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = request.Request(url, data=body, headers=headers, method="POST" if data is not None else "GET")
    opener = request.build_opener(request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def find_project(start=None) -> Path:
    """Walk up from `start` (default cwd) to the folder holding 00_项目说明.md."""
    cur = Path(start or os.getcwd()).resolve()
    for p in [cur] + list(cur.parents):
        if (p / "00_项目说明.md").exists():
            return p
    raise SystemExit("找不到项目文件夹（需包含 00_项目说明.md）：请用 --project 指定")
