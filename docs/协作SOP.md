# 协作 SOP：Mac 开发 → Windows 实跑 → Mac Review

> 核心原则：**Git 是唯一同步通道**。代码、Skill、shots.json、运行记录全部走 git；
> 媒体（mp4/wav/大图）不进 git，成品视频走云盘，报告里贴链接。
> 配套文档：`docs/机器与分工.md`（机器注册表与环境变量）。

## 1. 标准迭代循环

```
Mac：开发/改 Skill → 单测 65/65 → commit+push → 填 Windows 提示词（附录模板）
Win：git pull → 单测 → 环境自检 → 实跑 → 记录回写 → commit+push
Mac：git pull → Review（见第 3 节）→ 开下一轮
```

### Mac 端（开发）

1. `git pull origin main`——先拿到 Windows 回写的运行记录再动手；
2. 改代码/Skill，跑 `python -m unittest discover -s tests`，必须全绿；
3. 改动 Skill 后重新打包：`cd skills && zip -r ai-video-production.zip ai-video-production/ -x '*/__pycache__/*'`（promo-video-pipeline 同理）；
4. commit + push，commit message 写清「改了什么、需要 Windows 验证什么」；
5. 按附录模板填一份 `Windows执行提示词_YYYYMMDD.md`，连同代码一起 push。

### Windows 端（执行）

1. `git status -sb`（有未提交改动先 stash 或提交）→ `git pull origin main`；
2. `python -m unittest discover -s tests` 全绿才继续；
3. `python pipeline/bridge.py check` 环境自检；
4. 按提示词清单实跑。**run-project 会自动落运行记录**（见第 2 节），不用手工抄日志；
5. 结论与经验写进该项目 `05_ComfyUI工作流/试跑记录.md`（run.json 记事实，试跑记录记结论）；
6. `git add -A && git commit -m "test: <本轮验证结论>" && git push origin main`；
7. `git rev-parse HEAD` 与 `git rev-parse origin/main` 一致才算完成。

### 冲突与红线

- Windows 上**只允许**新增执行记录、回写实测修复（小改+单测）；核心逻辑改动先记录现象报回 Mac，确认后由 Mac 改；
- 任何机器开工前必 `git pull`，收工前必 `git push`；push 被拒先 `git pull --rebase` 再推，不许 `--force`；
- 同一项目同一时间只在一台 Windows 上跑（shots.json 会被回写，双机同跑必冲突）。

## 2. 运行记录（run.json + console.log + 抽帧小图）

每次 `run-project` 自动在 `<项目>/05_ComfyUI工作流/runs/YYYYMMDD_HHMMSS_<机器ID>/` 落：

| 文件 | 内容 | 进 git |
|---|---|---|
| `run.json` | 机器 ID、hostname、GPU、commit hash、起止时间、耗时、参数、逐段 seed/prompt_id/verdict/失败原因、变速段结果、最终状态（success/failed/interrupted） | ✅ |
| `console.log` | 完整控制台输出（含 ASR 逐句时间），失败复盘不用重跑 | ✅ |
| `03_分镜/qa/<段>_sheet.jpg` | **通过版**抽帧拼图压缩 jpg（≤280KB，自动降分辨率/质量） | ✅ |
| `03_分镜/qa/<段>_sheet.png`、`.asr.json` | 原始过程稿 | ❌（留本机） |

- 失败/中断（含 Ctrl+C）也会落 run.json，`status` 与 `error` 字段写明原因；
- 同秒重复执行会报目录已存在（防覆盖），属预期；
- fail 段不出 jpg 只有 png——**git 里看到的图全部是通过版**，Review 时注意 fail 段要看 run.json 的 reasons。

## 3. Mac Review 清单（pull 之后）

1. **看状态**：最新 `runs/*/run.json` 的 `status`、`machine`、`commit`——是不是基于你刚推的 commit 跑的；
2. **看逐段**：每段 `verdict`、`reasons`、重出次数（attempt>1 说明质检拦过一次，看 note/reasons 是否反复同因）；
3. **看图**：`03_分镜/qa/*_sheet.jpg` 逐段核对构图、人物服装一致性、有无乱码文字——这是远程发现「同事互按」类问题的关键手段；
4. **看结论**：试跑记录.md 的实测耗时、VAD 对照、异常处置；
5. **看成品**：07_交付/质检报告.md + 云盘成片链接；
6. 发现问题 → 开下一轮（改代码或改提示词），回到第 1 节循环。

## 4. 成品与大素材通道

- 成片/干净画面 mp4：Windows 导出后传云盘（或微信文件），链接贴进该项目 `07_交付/质检报告.md`；
- 首帧实拍、BGM 等**源素材**（jpg/mp3，非生成物）本来就在 git 里，双机自动同步；
- 备机接手项目时，生成物 mp4 不需搬（可按 run.json 的 seed 重出或续跑），只需保证 git 同步 + 源素材齐全。

## 附录：Windows 执行提示词模板

> 复制整段给 Windows 上的 AI 编码助手（豆包/Trae 等），替换尖括号内容。

```text
你现在在 <WIN-4090D / WIN-3080> 上操作 AI-video 视频流水线仓库（本地路径 <D:\video>，
远程 https://github.com/skydream9527-ctrl/AI-video.git，main 分支）。
Mac 端刚推送了提交 <hash>：<一句话说明改动>。你的任务是
「同步代码 → 环境自检 → 按清单实跑 → 记录回写 → 提交推送」。
全程遵守 skills/ai-video-production/SKILL.md 三条铁律与 docs/协作SOP.md。

第 0 步：git status -sb → git pull origin main → git log --oneline -3 确认到 <hash>
第 1 步：python -m unittest discover -s tests 必须全绿
第 2 步：python pipeline/bridge.py check 四项自检；setx 的 AIVIDEO_MACHINE_ID 应已被读到
         （python -c "import sys; sys.path.insert(0,'pipeline'); import runlog; print(runlog.machine_id())"）
第 3 步：实跑清单（逐项打勾，失败写现象）：
         <具体验证项，逐条列出命令与预期>
第 4 步：记录与同步
         - run-project 已自动落 runs/<时间>_<机器ID>/run.json 与 console.log，确认存在且 status 正确
         - 通过版抽帧小图 03_分镜/qa/*_sheet.jpg 应可被 git 跟踪（git status 能看到）
         - 结论写进 <项目>/05_ComfyUI工作流/试跑记录.md（run.json 记事实，这里记结论）
         - git add -A && git commit -m "test: <结论>" && git push origin main
         - git rev-parse HEAD 与 origin/main 一致才算完成

红线：不许并行提交 ComfyUI；不许生成阶段加速（只靠 speedup.factor）；
不许手算叠化点/字幕时间（以 edit_plan.py 实测为准）；不许配音/TTS；
核心逻辑改动先报告，等 Mac 确认。
```
