# 执行日志原文 · 2026-12-23 三条样片复测

小体积、可回传证据集（123 文件 / 约 4.2 MB）。已排除媒体大文件、凭据与个人信息；三条正式 MP4 仅留绝对路径与哈希，不复制入库。主报告：[Windows实机测试报告_V3_三条样片复测_20261223.md](../Windows实机测试报告_V3_三条样片复测_20261223.md)。

| 目录/文件 | 内容 |
|---|---|
| `reports/命令账本.md` | 31 条命令、退出码、耗时、GPU 提交清单与未执行命令 |
| `reports/验收数据.json` | 结构化汇总（环境、副本、三条线、统计、五类结论） |
| `reports/角色对照.md` | 人工目视角色对照（cast-review 受阻替代记录） |
| `logs/env/` | 337 项单测、字幕烧录专项、技能包、bridge、library、GPU/ffmpeg/滤镜/ComfyUI 队列与模型日志 |
| `logs/stage/` | 副本创建 stdout/stderr、哈希错误日志、初始 status/stats |
| `logs/t01/` | render、jy status、抽帧错误日志 |
| `logs/ep01/` | check_reuse、video、edit 日志 |
| `logs/ep05/` | firstframe、3 份 pick、video(EXIT 5) 日志与 `video.exit` |
| `logs/review/` | cast_review(EXIT 2)、最终 status/stats JSON |
| `json/` | T01 与 ep_01 的 render.json / final_verify.json / final_request.json |
| `frames/t01/` | 11 张关键帧（尾卡 24.38s、两处重影 WARN 8.91/11.15s、叠化 7.79s、字幕 2.69s 等） |
| `frames/ep01/` | 32 张逐秒帧、grid.jpg、5 张关键截图、6 张第二镜修补时段帧 |
| `frames/ep05/` | 两镜逐秒拼图、8 张原尺寸帧（液态金属伪影证据） |
| `strips/` | ep_01 的 7 张字幕条带图 |
| `audio/` | ep_01 原声、ep_05 fast_01/fast_02 原声（小体积 mp3） |
| `paths.txt` | $Base / $CAM / $T / $E1 / $E5 绝对路径 |
| `source_hashes_before.txt` / `after.txt` / `diff.txt` | 旧副本 41 文件复测前后 SHA-256（diff 为空） |

现场保全副本：`pipeline/_work/recheck_3egu1x5k/_recheck_evidence/`（命令账本、日志副本、哈希快照、路径与退出码）。新副本 `$Base` 内另有完整 `06_剪映工程/render` 产物、`05_ComfyUI工作流/runs` 运行记录与 `state.json`。

## 事后同步注记（2026-12-24）

用户核对 6 项任务全部完成后授权「整理日志、同步 GitHub」。本次复核总数为 123 文件（原记 119 已修正），按目录：`logs/` 34、`frames/` 65、`json/` 6、`strips/` 7、`audio/` 3、`reports/` 3、根目录 5；Markdown 链接全通。该归档与主报告一并纳入提交并推送 `origin/main`；复测当时的事实快照（含「未推送 GitHub」口径）不改写，详见主报告 §8。既有未跟踪素材与 `pipeline/_work/` 现场副本仍不入库。
