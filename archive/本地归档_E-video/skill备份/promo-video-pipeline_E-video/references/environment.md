# 本机环境与接入方式

换电脑、重装应用或 WorkBuddy 升级后，对照本文恢复。

## 路径一览（2026-12-09 实测）

| 项目 | 位置 / 取值 |
|---|---|
| GPU | NVIDIA RTX 3080 12GB |
| Comfy Desktop 1.1.7 | `E:\comfyui\Comfy Desktop\` |
| ComfyUI v0.47.4 代码 + 运行环境 | `E:\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI\`（Python 在其下 `.venv\`） |
| 模型 / 输入 / 输出 | `E:\Comfy-Desktop\ComfyUI-Shared\{models,input,output}` |
| ComfyUI 服务 | `http://127.0.0.1:8188`，**由 Comfy Desktop 启动** |
| Comfy Desktop 模型路径配置 | `C:\Users\Zz\AppData\Roaming\Comfy Desktop\instance-model-paths\inst-1791870626314.yaml` |
| 剪映专业版 11.9.3 | `E:\JianyingPro\`，草稿在 `E:\JianyingPro Drafts\`（**加密**） |
| 剪映 MCP 日志 | `C:\Users\Zz\AppData\Local\JianyingHubMCP\<pid>\` |
| MCP 配置 | `C:\Users\Zz\.workbuddy\mcp.json` |
| comfy-mcp 虚拟环境 | `C:\Users\Zz\.workbuddy\mcp-servers\comfy-mcp\venv\`（comfy-mcp 0.11.0、comfy-cli 1.29.0） |
| ffmpeg | 该虚拟环境里的 `Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg*.exe`（脚本自动查找） |
| 视频工作区 | `E:\video` |

机器上还有几份旧的 ComfyUI 残留（`C:\comfyui`、`E:\comfy`、`E:\comfyui`），都不是 Desktop 在用的，不要往里面装模型。

## mcp.json 内容

```json
{
  "mcpServers": {
    "jianying-mcp": {
      "command": "C:\\Users\\Zz\\.workbuddy\\binaries\\node\\versions\\<版本目录>\\npx.cmd",
      "args": ["--yes", "--package=@capcut/jianying-mcp@0.8.98", "--registry=https://registry.npmjs.org/", "jianying-mcp"]
    },
    "comfy-mcp": {
      "command": "C:\\Users\\Zz\\.workbuddy\\mcp-servers\\comfy-mcp\\venv\\Scripts\\comfy-mcp.exe",
      "env": {"COMFY_BIN": "C:\\Users\\Zz\\.workbuddy\\mcp-servers\\comfy-mcp\\venv\\Scripts\\comfy.exe"}
    }
  }
}
```

两者都是官方第一方 MCP（剪映 npm 包 `@capcut/jianying-mcp`，ComfyUI 的 PyPI 包 `comfy-mcp`）。实测握手：剪映 27 个工具，ComfyUI 41 个。

## 在新机器上配置（一次性）

1. 安装并打开一次 Comfy Desktop（让它装好 ComfyUI 和 Python 环境），在 Desktop 里打开 ComfyUI 窗口确认 `127.0.0.1:8188` 可访问。
2. 安装并登录剪映专业版，保持运行。
3. 建 comfy-mcp 虚拟环境并注册 Desktop 那套 ComfyUI：

```bash
python -m venv "%USERPROFILE%\.workbuddy\mcp-servers\comfy-mcp\venv"
"%USERPROFILE%\.workbuddy\mcp-servers\comfy-mcp\venv\Scripts\python.exe" -m pip install comfy-mcp "comfy-cli>=1.14.0"
"%USERPROFILE%\.workbuddy\mcp-servers\comfy-mcp\venv\Scripts\comfy.exe" set-default "E:\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI"
```

   清华镜像当时没同步 comfy-mcp；官方源或阿里云镜像可以（网络慢时放后台并写日志）。
4. 预取剪映 MCP：`npx --yes --package=@capcut/jianying-mcp@0.8.98 --registry=https://registry.npmjs.org/ jianying-mcp --help`。
5. 按上面的内容写 `mcp.json`（**注意是 `mcp.json`，不是 `.mcp.json`**）。
6. 在 WorkBuddy 连接器管理页右上角「自定义连接器」里对两个服务点「信任」，然后开新会话才会加载。
7. 改 `scripts/machine_config.json` 里的路径。

## 日常检查

```bash
curl -s http://127.0.0.1:8188/system_stats                 # ComfyUI 是否在跑
python SKILL_DIR/scripts/comfy_run.py status               # 同上，含显卡信息
python SKILL_DIR/scripts/mcp_bridge.py comfy --list        # comfy-mcp 可用
python SKILL_DIR/scripts/mcp_bridge.py jianying --list     # jianying-mcp 可用
python SKILL_DIR/scripts/jianying_flow.py state            # 剪映编辑器 / Agent 是否就绪
```

## WorkBuddy 升级后

- `mcp.json` 里的 `npx.cmd` 路径带 Node 版本目录（当时是 `22.23.4-6`），Node 升级后要改成新目录。
- 虚拟环境基于 WorkBuddy 自带 Python（建时是 3.13.12，之后观察到升到了 3.13.14）。原解释器目录被删时虚拟环境会失效，按上面第 3 步重建。
- 本 skill 的脚本只用标准库、按 `mcp.json` 找服务，不受升级影响。
