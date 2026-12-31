"""Pinned, local CPU vision runtime for the Windows pilot. Never upload project media."""

import base64
import http.client
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path

from download_zimage import download_one
from machine_profile import LOCALAPPDATA
from state import file_sha256

MODEL = "Qwen3-VL-4B-Instruct-Q4_K_M"
VERSION = "b9000"
REPO = "Qwen/Qwen3-VL-4B-Instruct-GGUF"
REV = "1cd86afb9a95c410a6038ab3b40d8b578c892266"
SOURCES = [
    ("ModelScope", f"https://modelscope.cn/models/{REPO}/resolve/master/{{path}}"),
    ("Hugging Face", f"https://huggingface.co/{REPO}/resolve/{REV}/{{path}}"),
]
WEIGHTS = [
    ("Qwen3VL-4B-Instruct-Q4_K_M.gguf", 2497281664,
     "66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a"),
    ("mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf", 453974304,
     "30ba2c7dd3127a4561b6cba9d13d0f711c91bdb38742e2f56d73c8cb596bd06d"),
]
ARCHIVE = f"llama-{VERSION}-bin-win-cpu-x64.zip"
ARCHIVE_SIZE = 15918662
ARCHIVE_SHA = "8294e287933d3212aa93a32e1ceb800722bede14d9692d405679d4ba77cf05db"


def weights(cache):
    for name, size, digest in WEIGHTS:
        item = dict(key="review", subdir="", name=name, repo_path=name, size=size, sha256=digest)
        download_one(item, cache, 6, True, False, sources=SOURCES)
    return [cache / name for name, _, _ in WEIGHTS]


def win_archive(cache):
    path = cache / ARCHIVE
    if not path.is_file():
        url = f"https://github.com/ggml-org/llama.cpp/releases/download/{VERSION}/{ARCHIVE}"
        print(f"下载本地视觉运行包 {url}", flush=True)
        part = path.with_suffix(".part")
        for i in range(4):
            try:
                have = part.stat().st_size if part.exists() else 0
                if have == ARCHIVE_SIZE and file_sha256(part) == ARCHIVE_SHA:
                    part.replace(path)
                    break
                if have >= ARCHIVE_SIZE:
                    have = 0
                req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
                with urllib.request.urlopen(req, timeout=90) as resp:
                    mode = "ab" if have and resp.status == 206 else "wb"
                    with part.open(mode) as out:
                        shutil.copyfileobj(resp, out)
                if file_sha256(part) == ARCHIVE_SHA:
                    part.replace(path)
                    break
                if part.stat().st_size >= ARCHIVE_SIZE:
                    raise ValueError(f"请检查运行包校验值 {part}")
            except (OSError, http.client.HTTPException):
                if i == 3:
                    raise
            time.sleep(2)
    if not path.is_file() or file_sha256(path) != ARCHIVE_SHA:
        raise ValueError(f"运行包 SHA-256 不符，禁止启动。请检查 {path}")
    return path


def prepare():
    cache = Path(os.environ.get("AIVIDEO_REVIEW_CACHE") or LOCALAPPDATA / "AIVideoTools" / "review").resolve()
    cache.mkdir(parents=True, exist_ok=True)
    override = os.environ.get("AIVIDEO_LLAMA_SERVER")
    if override:
        runtime = Path(override).resolve(strict=True)
    elif sys.platform == "win32":
        runtime = win_archive(cache)
    else:
        raise ValueError("非 Windows 测试请用 AIVIDEO_LLAMA_SERVER 指向本机的 llama-server")
    return runtime, *weights(cache)


def _request(port, token, route, payload=None):
    # 只访问本进程的回环端口。禁用环境代理和 HTTP 重定向。
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=900 if payload else 3)
    try:
        body = json.dumps(payload, ensure_ascii=False).encode() if payload else None
        conn.request("POST" if body else "GET", route, body, {
            "Authorization": "Bearer " + token, "Content-Type": "application/json"})
        response = conn.getresponse()
        raw = response.read()
        if response.status == 503 and not payload:
            return {}
        if response.status != 200:
            raise ValueError(f"审片服务 HTTP {response.status} {raw[:360].decode(errors='replace')}")
        return json.loads(raw)
    finally:
        conn.close()


@contextmanager
def server(paths):
    runtime, model, projector = paths
    with tempfile.TemporaryDirectory(prefix="aiv-vlm-") as tmp:
        if runtime.name == ARCHIVE:
            if file_sha256(runtime) != ARCHIVE_SHA:
                raise ValueError("运行包校验失败")
            with zipfile.ZipFile(runtime) as archive:
                for name in archive.namelist():
                    if Path(name).name == name and (name.endswith(".dll") or name == "llama-server.exe"):
                        archive.extract(name, tmp)
            runtime = Path(tmp) / "llama-server.exe"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        token = secrets.token_hex(24)
        env = {k: v for k, v in os.environ.items() if not k.startswith("LLAMA_")}
        env["LLAMA_API_KEY"] = token
        log = Path(tmp) / "server.log"
        args = [str(runtime), "-m", str(model), "--mmproj", str(projector), "--no-webui",
                "--host", "127.0.0.1", "--port", str(port), "-ngl", "0", "--no-mmproj-offload",
                "-c", "8192", "-np", "1", "--jinja", "--alias", MODEL]
        print("启动本地视觉审阅 " + MODEL, flush=True)
        with log.open("wb") as stream:
            proc = subprocess.Popen(args, cwd=tmp, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        if _request(port, token, "/health").get("status") == "ok":
                            break
                    except OSError:
                        pass
                    time.sleep(.5)
                else:
                    raise ValueError("本地审片启动失败 " + log.read_bytes()[-1200:].decode(errors="replace"))

                def ask(prompt, images, schema):
                    if proc.poll() is not None:
                        raise ValueError("本地审片服务已退出")
                    content = []
                    for label, jpg in images:
                        uri = "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")
                        content.append({"type": "text", "text": label})
                        content.append({"type": "image_url", "image_url": {"url": uri}})
                    content.append({"type": "text", "text": prompt})
                    result = _request(port, token, "/v1/chat/completions", {
                        "model": MODEL, "temperature": 0, "max_tokens": 560,
                        "response_format": {"type": "json_object", "schema": schema},
                        "messages": [{"role": "user", "content": content}]})
                    choice = result["choices"][0]
                    if choice.get("finish_reason") != "stop":
                        raise ValueError("视觉模型回答不完整")
                    return json.loads(choice["message"]["content"])
                yield ask
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
