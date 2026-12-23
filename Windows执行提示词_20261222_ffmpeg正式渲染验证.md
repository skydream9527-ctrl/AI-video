# WIN-4090D 执行提示词：ffmpeg 正式渲染验证

> 目标：用 ffmpeg 产出 v3 第一批正式 MP4，并核对只有 Windows 才能验证的字幕烧录。
> 不出新片、不提交 ComfyUI、不操作剪映。预计只用 CPU。

## 1　同步与自检

```powershell
git status -sb
git fetch origin
git switch main
git pull --ff-only
Test-Path pipeline/render_ffmpeg.py
python -m unittest discover -s tests
python pipeline/bridge.py check
```

- `Test-Path` 须为 True。为 False 说明渲染器还没合入 main，停下并回报。
- 本机 ffmpeg 含 libass，单测里 `test_burned_subtitle_passes_the_export_check` 必须真正执行并通过，不能是 skipped。
- 自检第 [5] 段须显示 `AIVideoTools` 下的 ffmpeg 和字幕字体（预期 `C:\Windows\Fonts\msyh.ttc`），不缺任何能力。剪映未启动不影响结论。

## 2　渲染三条线

沿用 12-23 复测副本 `pipeline/_work/accept_20261223_103358/isolated/` 里的 T01、ep_01、ep_05，不改正式目录。EP 换成实际路径。

```powershell
python pipeline/aiv.py render "EP"
```

- 三条线的剪映会话都停在 confirm_switch，渲染不应受影响，也不应改动 `rounds/session.json`（渲染前后各记一次 SHA-256）。
- 返回 `waiting=review_delivery` 即通过技术验收。失败时保留 `06_剪映工程/render/` 下的报告原样回传，不改阈值。
- 若提示剧本、门店或源片不匹配当前输入，记录原文并停在该集，不要手改 `inputs.json`。

## 3　必须看图和听声

每条片子逐项记录，看不清就写看不清。

| 项目 | 看什么 |
|---|---|
| 字幕 | `render/final_verify/` 全部条带图：字体为雅黑、无方框或缺字、两行不裁边、单字高约 75px、在画面 70%～82% |
| 字幕对时 | 每条字幕与对白同时出现和消失，不提前跨到下一镜 |
| 尾卡 | 招牌完整，尾卡字幕在招牌下方，不遮招牌文字 |
| 叠化 | 每个剪辑点前后 0.3 秒逐帧看，无黑场、无跳帧，口型不错位 |
| 声音 | 对白不缺头尾，镜头衔接处无爆音，环境声切换是否突兀 |
| 配乐 | 手机外放能否听见。`final_verify.md` 若提示偏轻，记下数值和主观感受 |

ep_05 已知有角色标志物漂移和画内自发字幕，照实记录，不作为渲染失败。

## 4　交付

只对三项审阅都合格的片子执行，依据写真实观察，不代替用户确认试片：

```powershell
python pipeline/aiv.py deliver "EP" --video "EP/06_剪映工程/render/final.mp4" --visual "…" --content "…" --promotion "…"
```

核对 `07_交付/` 六项文件齐全，`delivery.json` 的 renderer 为 ffmpeg。

## 5　回传

1. 三条线各自的：渲染耗时、实测时长与计划差、验收结论、WARN 原文、字幕条带图、交付状态。
2. `render/render.json`、`final_request.json`、`final_verify.json`、`final_verify.md`。
3. 单测总数与 skipped 数、`bridge.py check` 全文。
4. 分清实机通过、失败、未测试。mp4 不进 Git。
