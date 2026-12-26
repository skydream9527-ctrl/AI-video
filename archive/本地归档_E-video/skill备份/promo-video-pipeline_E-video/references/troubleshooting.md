# 故障排查：现象 → 原因 → 处理

## 2026-12-19 用户反馈「没有字幕」——字号 12 渲染在位但肉眼不可见

**现象**：35s 成片交付后用户反馈没有字幕。剪映回执明确列了 8 条字幕（时间/内容/样式齐全），只读排查轮 Agent 也确认 8 条全在 Track 3、未隐藏未禁用。
**排查**（客观像素检测，看图通道不可用时的标准手法）：
1. 按回执字色 `#F8F9FA=(248,249,250)` 精确匹配（±15）统计字幕带像素：8 条全部有 3000–7000 字色像素、两行结构齐全 → **字幕其实全部渲染在位**，回执没撒谎。
2. 量单字尺寸：字号 12 → 单字高约 41px / 画面高 1280px = **3.2%**，手机全屏约 2.5mm；且桑拿/休息厅段背景大面积高亮，白字对比度进一步下降。
3. 高亮场景下「与无字幕版 diff」会失效（背景本来就白），要用**精确字色匹配 + 行结构 + 逐列字符块投影**判定，必要时 ASCII 灰度图读字形。
**结论**：「回执说加了」≠「像素在位」≠「用户看得见」，三层都要验。
**返修**：一轮 followup 把 8 条字号 12→20（其余全部写死不动），导出 v3：单字高约 75px（5.9%），`subtitle_check.py detect` 8 条全 OK；`diff` 带外 0 像素、片头/尾卡无差异、音轨 AAC MD5 与 v2 逐字节一致。
**固化**：720x1280 竖版两行字幕字号推荐 20、下限 18、禁止 12；每轮字幕导出后必跑 `scripts/subtitle_check.py detect`（字色像素 ≥2000/条 + 行结构 + 单字高 ≥60px），`TOO-SMALL` 直接触发放大返修，不等用户反馈。旧口径「36→12」只适用于单行超长字幕防裁切场景。

## 2026-12-18 实测补充（35s 流程实测项目）

- **云端 AudioTranscribe 连续超时（900s×5）**：改用本地离线 ASR。`E:\video\_qa_temp\asr-env` 已装 faster-whisper 1.2.1（阿里云镜像源装成功，官方源卡死）；模型 `Systran/faster-whisper-small` 经 `HF_ENDPOINT=https://hf-mirror.com` 下载缓存。**两个坑**：① av 19 与 faster-whisper 的 `decode_audio(metadata_errors=...)` 不兼容——用标准库 `wave`+numpy 读 16k 单声道 wav 直接喂 `model.transcribe(ndarray)`；② 模型已缓存时再加载会联网校验撞代理 502——设 `HF_HUB_OFFLINE=1`。whisper-small 中文同音字误差（蒸→征/按→案/躺→唐）属转写器误差，验「逐字完整」时按句对结构，不苛求同音字。
- **`submit_task` 不接受 `name` 字段**：`project_switch_required` 续接时，blockedRequest.arguments 里的 `name` 必须去掉（工程已建），否则报 `Invalid tool or arguments`。保留 kind/projectId/requestId/hostConversationId/prompt/attachments，补 contextVersion/agentSessionId。
- **手动桥接续接后 state 未绑定**：`jianying_flow.py export` 报「还没有绑定剪映工程」——先 `bind --project-id ... --name ... --timeline-id ... --host-id ...`（值从 open_project/get_agent_sessions 回执取）。
- **H3 不保证台词在 4.2s 前说完**：桑拿段实际语音 4.66–10.04s（提示词写了 finishes before 4.2s）。只要取用长度（--clip）覆盖到语音结束 + 预拼后整轨 ASR 无吞字即可接受；字幕时间一律以变速后 ASR 实测为准，不信提示词锚点。
- **尾卡淡出要单独一轮**：粗剪自带片尾淡出，但剪映尾卡（门头静帧）默认不淡出，`cuts --tail` 会报「片尾未淡出到黑（亮度75）」。补充要求只写尾卡最后 0.8s 线性透明度淡出，diff 验证差异仅落在尾卡区间。

## 连接与环境

| 现象 | 原因 | 处理 |
|---|---|---|
| 会话里找不到剪映 / ComfyUI 的 MCP 工具 | 新加的 MCP 还没被「信任」，或没开新会话 | 用 `mcp_bridge.py` 桥接继续干活；提醒用户在连接器管理页信任后开新会话 |
| `mcp_bridge.py` 报 `MCP 服务 '…' 不在 … mcp.json 里` | 配置缺失或服务名写错 | 服务名是 `jianying-mcp` / `comfy-mcp`（脚本也接受 `jianying` / `comfy`），按 `environment.md` 补配置 |
| 剪映 MCP 启动报 `npm error 502 Bad Gateway` / `initialize failed` | npx 每次启动都要回 registry 校验，registry 不通就整条桥接挂掉，即使本地已有精确版本的包 | `mcp_bridge.py` 已内置离线回退：版本被 `@x.y.z` 固定且 npm `_npx` 缓存里有同版本包时，直接用 `node <缓存>/bin/jianying-mcp.cjs` 启动，绕过 registry。日志会打印 `[mcp_bridge] 使用本地缓存的 …`。设 `PROMO_MCP_NO_OFFLINE=1` 可强制走原 npx |
| 剪映 MCP 启动很慢或失败 | npx 还没缓存该包，或 Node 路径变了 | 先手动跑一次 `npx --yes --package=@capcut/jianying-mcp@0.8.98 ... jianying-mcp --help`；检查 `mcp.json` 里的 `npx.cmd` 路径；网络恢复后缓存一次即可长期走离线回退 |
| `comfy_run.py status` 连不上 8188 | Comfy Desktop 停在仪表盘，ComfyUI 窗口没开 | 请用户在 Comfy Desktop 里打开 ComfyUI 窗口 |
| ComfyUI 启动报 `comfy_kitchen.int8_decode` 找不到 | Desktop 升级了代码、依赖没装完 | 让用户重新打开 Desktop 窗口完成更新 |
| 用桌面控制点不到 Comfy Desktop / 剪映 | WorkBuddy 的桌面控制在隔离桌面里运行 | 不用它驱动这两个应用，走 MCP |
| 找不到 ffmpeg | PATH 里没有，comfy-mcp 虚拟环境也没了 | 在 `scripts/machine_config.json` 的 `ffmpeg` 填绝对路径 |

## 生成

| 现象 | 原因 | 处理 |
|---|---|---|
| `comfy_run.py` 提交即退出码 2 | 工作流校验不过，输出里列到具体节点和字段 | 按提示改图；常见是 `first_frame`、`SaveVideo` 的 `format.codec` |
| `LoadImage` 报找不到图片 | 关键帧没放进 ComfyUI 的 input 目录 | `comfy_run.py stage 03_分镜/shot_*.png` |
| 等了很久没有文件 | 任务还在服务端队列里 | `comfy_run.py queue` 看队列；`comfy_run.py wait <prompt_id> --out …` 继续等 |
| 调用 comfy-mcp `run_workflow(wait=true)` 报超时，但文件其实出来了 | comfy-cli 约 110 秒静默超时 | 以输出文件为准；改用 `comfy_run.py` |
| 关键帧 / 切片里出现乱码文字 | 画面里有招牌、书法、包装等元素 | 改提示词和构图，`--tag v2 --seed <新种子>` 重出，看图确认 |
| **关键帧是干净白屏，切片里手机屏却长出蓝色按钮、图标、彩色图片、乱码小字，还逐帧变化** | i2v 在运动过程中会往亮的屏幕区域脑补 UI；`no readable content` / `no text` 这类否定词在动态生成里拦不住 | 不要用「拍发光屏幕」的构图：改成**屏幕背对镜头 / 朝下，只拍哑光背壳 + 手指 + 边缘漏光**，并在 `motion_prompt` 里写 `the screen stays completely hidden throughout with no UI no icons no letters ever appearing`。返修流程：备份旧 mp4 → 改 `shots.json` 的 `kf_prompt` + `motion_prompt` → `--kf-only --tag v2` 重出关键帧看图 → 覆盖正式图并 `stage` → 重生成 i2v 工作流 → 重跑切片 → **必须再看一次切片拼图** |
| 镜头低于 5 秒画面不稳 | 低于模型训练范围（124–362 帧） | 一律生成 124 帧，剪辑时裁 |
| 显存不足 | 模型常驻显存（空闲时也占约 11GB） | 降低 `--megapixels`；在 Comfy Desktop 里释放模型；一次只跑一个图 |

## 剪映

| 现象 | 原因 | 处理 |
|---|---|---|
| `get_jianying_state` 的 `ready=false` 或 Agent 未就绪 | 剪映没开、没登录，或没打开工程 | 请用户打开剪映并登录 |
| 建工程后片段数比预期多、时间线错位 | `--slices-dir` 用 `glob("shot_*.mp4")`，返修留档的 `shot_XX_v1_弃用.mp4` 也被当成正式镜头 | 把弃用 mp4 / v2 过程稿移进 `_弃用/` 子目录（glob 不递归）；提交前打印 glob 结果核对数量与顺序 |
| 一次提交 20 段切片报「每批最多传入10个附件」，任务 `not_submitted` | jianying-mcp `attachmentSchema.maxItems=10`，`validateAttachments` 超限直接抛错；`new` 和 `followup` 都受限 | **推荐用 `scripts/preassemble.py` 本地预拼**：20 段 → 1 条粗剪，只交「1 粗剪 + 1 黑图」= 2 个附件；叠化 / 片尾 / 时长由 ffmpeg 精确控制，也避开 Agent 拼 20 段的不可靠性。或按 MCP 回执 `next` 的指引分批：`new` 带 10 段 → `followup` 带 10 段 → `followup` 带黑图，每批独立 requestId、逐批核对受理结果、不重复提交同一批 |
| 提交报 `task_text_too_long`（单次要求需少于 3000 字符） | `TASK_TEXT_MAX_LENGTH = 2999`，按 `Array.from(prompt).length` 计，中文一字算 1 | 需求文件写完后先 `python -c "print(len(Path('...').read_text(encoding='utf-8')))"` 核对。20 段时间表 + 19 处衔接点 + 字幕表的完整需求约 4000 字符，必然超限 → 用预拼版需求（只描述「1 条粗剪 + 20 条字幕 + BGM + 导出」，约 1400 字符），或拆成多轮 followup 分批给要求 |
| `new` 报 `editor_document_text_required` | editor 多轨场景禁止 .md/.txt/.pdf 等文档附件 | `--prompt-file` 是把内容读进 prompt 文本、不是附件，不受影响；不要把需求文件放进 `--attachments` |
| 预拼片尾淡出后最后 2–3 帧仍有淡影 | ffmpeg `fade` 要到时间线最后一帧才降到 0，实测残留 luma≈20、倒数第 3 帧还有人影 | `preassemble.py` 已让淡出提前 0.2s 收尾（`tail_d = tail_fade - 0.2`），末尾 5 帧纯黑（luma 14 ≈ YUV 黑电平），逐帧拼图确认无回亮 |
| 本机 `path` 附件被报字节超限 | 256MiB / 512MiB 上限**只约束 HTTPS 下载**，不约束本机文件 | 传原始绝对路径即可，不要为了限额压缩或裁剪视频 |
| 预拼粗剪峰值 0.0dB 削波 | 均值很低的片段可能有短促脉冲（实测 shot_09 均值 -37.6dB、峰值 -1.3dB）；只按均值补 3dB 增益就把脉冲推到 +1.7dB。另外 `alimiter=level=disabled` 不是合法布尔值，auto level 默认 true 会把整体抬回 limit | `--volumes` JSON 带 `{"mean":…, "peak":…}`，`preassemble.py` 用 `PEAK_CEILING=-3.0` 二次约束增益；链尾用 `alimiter=limit=0.794:level=false` 硬顶。实测峰值 -0.0dB → **-2.9dB** |
| `cuts` 报 `DIM`（亮度降到基线 80% 以下但没到黑场） | 两个镜头本身亮度差较大，叠化时正常变暗 | 抽该衔接点前后帧看图：应能看到两个画面交叉溶解的过渡态、无黑场无碎块。亮度阈值 45 以下是真黑场，80–90 属于正常 |
| `get_task` 返回 `Invalid scene arguments` | 带了 `waitSeconds` | 去掉它 |
| `submit_task` 返回 `not_submitted` + `editor_request_id_conflict` | requestId 重复 | 换新编号（脚本自动递增） |
| `followup` 取不到 `contextVersion` | 工程绑定不对，或 `hostConversationId` 与建工程时不一致 | `jianying_flow.py state` 看当前工程；用 `bind` 修正绑定和 hostConversationId |
| 回执出现 `cardPresentation` | 需要登录 / 积分确认 | 原生通道会弹卡片；桥接通道转告用户去剪映里处理，再 `poll --task-id` |
| 回复说做了，导出里没有 | Agent 回复不可靠 | 以导出文件为准，把缺项写成补充要求 |
| 转场是闪黑 / 马赛克 | 类型没写死，或它自己换了类型 | 补充要求里只改该处：类型「叠化」、0.2 秒 |
| 片尾淡出后最后几帧又出现画面 | 片尾淡出盖不住片段结尾；**根因常是切片不够长**（5.17s 素材要用 5.0s + 0.2s 叠化） | 用 `assets/black_720x1280.png` 作附件，放叠加轨道从淡出结束盖到结尾；同时把成片每镜头缩短至少 0.5s |
| 片尾亮度平滑下降但画面是碎块/网格溶解、字幕碎裂退场 | 剪映给片尾挂了转场或动画特效，亮度曲线完全正常，测不出来 | `video_qa.py tail` 看逐帧拼图；补充要求里写「删除所有转场/特效/动画，只用不透明度关键帧线性淡出」 |
| 「黑场」导出是灰色带噪点的横版画面 | 它从素材库找了视频素材 | 同上，自己提供纯黑图片 |
| 修一处、坏另一处 | Agent 批量删改了相邻元素 | 每轮 `video_qa.py diff` 对比上一版；把回归点列入下一轮补充要求 |
| 导出目录里没有文件 | 导出任务未结束或失败 | 看 `artifacts[].status` 是否 `ready`；`status=completed` 再找文件 |
| 07_交付 里的文件改名失败 | 文件正被播放器占用 | 让用户关掉预览后再改名 |

## 质检结果怎么读

- `cuts` 的 `DIP-TO-BLACK`：衔接处亮度掉到 45 以下 → 经过黑场。`DIM`：亮度降到基线的 80% 以下但没到黑场 → 抽帧看是叠化过程中的正常变暗还是别的问题。
- `cuts` 的片尾「淡出后又回亮」：画面变黑（亮度 < 20）之后又出现亮度 > 40 的帧 → 不合格。
- `diff` 列出的时间段：PSNR 低于 35 dB 的帧。40 dB 以上基本看不出差别，20 dB 以下一定看得出来。
- `info` 的「音频可能削波」：峰值 ≥ -0.5 dB。东方墨兰样片峰值 0.0 dB，属于需要告诉用户、由用户决定是否调音量的情况。
- `info` 的 `aspect_warning`：竖版不是 9:16（如 1080×1944 = 5:9）。东方墨兰样片就踩了这个坑，文件名写 `9x16` 但实际不是；文件名不能替代规格检查。
- **`cuts` 的片尾「淡出到黑 OK」只代表亮度，不代表画面合格**。必须再跑 `video_qa.py tail` 看逐帧拼图：确认没有碎块/网格/马赛克溶解、字幕不是碎裂退场、字幕没有浮在纯黑上、变黑后不回亮。东方墨兰样片亮度 133→18 平滑下降却仍有 3 帧碎块特效，就是这么漏掉的。
- **关键帧看图通过，不代表切片通过**。规格（`info`）+ 首帧看图都查不出「生成过程中新长出来的东西」：伪 UI、招牌文字突然清晰、物体凭空出现、服装逐帧漂移。每个切片都要跑 `sheet` 并看拼图，含屏幕/文字面的镜头尤其要看每一格。2026-12-09 按摩店项目 shot_04 就是这样漏到切片才发现的。

## 剪映字幕尺寸失控 → 2 条校准轮（当前标准做法）

**现象**：v1 把 20 条字幕做成单行大字号，长句首尾汉字被左右边缘裁掉（47.25s 只剩「…肩躺着，聊着聊着就安静…」），位置还在画面正中横穿人物；写「缩小字号」的补充要求后 v2 反而放大字号，回执却自称合格。`info` / `cuts` / `tail` / 亮度曲线全测不出来，**只有 `frames` 全分辨率抽帧能发现**。

**根因**：Agent 对「缩小 / 放大 / 合适」这类相对描述理解不可靠，一次配 20 条再返修会整片返工。

**当前标准做法**（用户要求字幕只在剪映里配，不要本地烧录，避免重复做）：

1. 首轮 `new` **只加 2 条最长字幕**（如 15 字与 12 字句），需求里给确定性数值：字号 = 剪映「字号」**36**（不用默认/花字/标题预设）、**每行 ≤8 汉字**、左右各 **≥80px** 安全边距、单行宽 **≤560px**、字幕块底部约画面 **78%**、白字宋体 + 轻阴影、无动画。
2. 字幕表用「时间 / 第一行 / 第二行」**三列**：第二行有内容 = 同一字幕条内换行，不拆两条、不拼回一行。这样即使字号偏大，宽度也有硬上限。
3. 导出校准版 → `video_qa.py frames` 在 2 条字幕中点全分辨率逐字核对首尾汉字、位置、是否被裁。不合格只提**一次**字号/位置的 `followup`（附证据帧），不要重做整片。
4. 通过后 `followup` 补齐其余 18 条，明确「已有 2 条完全不动、沿用同一字号样式」，最后一轮再加 **1 条 BGM** 连续铺满 0–90s。
5. 成片导出后仍要跑 `frames` 全 20 条中点逐字核对。

## 剪映字幕字号失控 → 本地 ASS 烧录（**历史兜底，已不推荐**）

> ⚠️ 2026-12-09 用户明确要求「字幕不需要重复做，视频生成阶段不做，剪映里配」。本地 ASS 会把字幕烧进画面，与剪映工程里的字幕重复，违反该要求。**只有在用户另行同意改用本地方案时**才可用；当前一律走上面的「2 条校准轮」。以下保留作技术档案。

**现象**：剪映 v1 把 20 条字幕做成单行大字号，长句首尾汉字被画面左右边缘裁掉（47.25s「并肩躺着，聊着聊着就安静了」只剩「…肩躺着，聊着聊着就安静…」），且位置在画面正中横穿人物；按「缩小字号 + 下移到 75% + 左右留 60px」写补充要求后，v2 反而把字号放大，回执自称「40 号字单行可完整显示」。`info` / `cuts` / `tail` / 亮度曲线全部正常，**只有 `video_qa.py frames` 全分辨率抽帧能发现**。

**判定**：剪映 Agent 对自己字号单位的理解不可靠，两轮不合格就别再赌第三轮。

**做法**（保留剪映的 BGM，字幕完全本地化）：

1. 从剪映导出的任意一版成片提取音轨：`ffmpeg -i vN.mp4 -vn -c:a copy audio.m4a`（实测 90.0s / AAC 44.1kHz stereo / peak -3.0dB）。
2. 写 `06_剪映工程/subtitles.ass`：
   - `PlayResX/Y = 720/1280`、`WrapStyle=2`（不自动换行）
   - `Style: Default,SimSun,36,&H00FFFFFF,...,Outline=1.5,Shadow=1.2,Alignment=2,MarginL=70,MarginR=70,MarginV=300,1`
   - `MarginV=300` 让字幕中心约在画面 75% 高度；36 号在 720 宽下最长 15 字句（≈540px）仍在 580px 可用宽度内
   - 每条文本前缀 `{\fad(200,200)}`，只做不透明度淡入淡出；最后一条在 89.0s 结束，不进片尾淡出
3. 先单帧预检再全量：
   `ffmpeg -i 粗剪.mp4 -vf "ass=subtitles.ass,select='eq(n,54)+eq(n,1134)'" -fps_mode passthrough -frames:v 2 test_%02d.png`
   看中文是否正常、首尾是否完整、位置是否居中偏下。
4. 合成（**在 ass 文件所在目录执行，用相对路径绕开 Windows 盘符转义**）：
   ```text
   ffmpeg -i 粗剪_90s.mp4 -i audio.m4a -vf "ass=subtitles.ass" \
          -map 0:v:0 -map 1:a:0 -c:v libx264 -preset medium -crf 18 \
          -pix_fmt yuv420p -r 24 -c:a copy -t 90.0 -movflags +faststart 07_交付/final_竖版720P.mp4
   ```
5. 质检：`info` / `tail` / `sheet` / `frames`（每条字幕中点全分辨率抽帧，逐字核对）/ `diff` 对粗剪（差异应只落在字幕各自的显示区间，证明画面底层无回归）。

**注意**：libass 在 Windows 可能回退到系统中文字体（无衬线），和需求里写的「宋体风格」略有出入，清晰度反而更好，如实记录即可。内置 `imageio_ffmpeg` 的 ffmpeg 9.0.2 带 `--enable-libass` / `--enable-libfreetype`；`-vsync` 已被移除，用 `-fps_mode passthrough`。

**另外两个提交拦截（同一项目实测）**：
- `editor_request_id_conflict`：`jianying_flow.py` 的 requestId 按本项目 state 计数，剪映端却全局唯一，跨项目会撞 → `new --request-id pv-edit-<项目名>-<日期>-a1`。
- `project_switch_required`：当前打开的是别的草稿时，MCP 明确要求先向用户说明「切换会按剪映保存流程关闭当前草稿」并**获得确认**，再按回执 `resumeAction` 调 `open_project({confirmed:true, switchFromProjectId, projectId, hostConversationId})`，最后原样续接 `blockedRequest.arguments`（保持原 requestId，不重新建工程）。`jianying_flow.py follow` 只打印摘要、不处理 `resumeAction`，需用 `mcp_bridge.call_mcp` 手动桥接。

## 口型 / 语音对不上（2026-12-09 按摩店 90s 二次返修）

**现象**：画面里人物在说话，音轨却是含混无关的中文（ASR 转写旧切片 shot_05 得到「我以为央。」），字幕、口型、语音三者对不上。

**根因**：MiniMax H3 是音视频**联合生成**模型，官方模板说明 voice / SFX / music 都在一次前向里产出。旧流程的 `motion_prompt` 只写画面，模型就自由发挥配音。这不是「后期配音没对齐」，不能靠剪映配音或 TTS 修。

**做法**：台词写进 `shots.json` 的 `audio_prompt`，随 i2v 一起生成；剪映禁止配音、只保留主视频原声。单镜实测：写「走，去按个摩」→ ASR「走去按个摩。」逐字正确，抽帧嘴部自然开合。详见 `references/comfyui.md`「原生音频」节。

**逐段核对**：`-vn -ac 1 -ar 16000` 抽 wav → 语音转写，检查台词逐字、无乱语/第二人声、无人声镜为空、时间戳 0.3–4.4s。台词撞上预拼 0.2s `acrossfade` 会被吞首字，提示词要写「begins around 0.6s」。

## BGM 每段都变 / 拼接后风格跳变

**做法**：生成阶段每镜 `audio_prompt` 统一带 `No background music, no score, no singing`；剪映只加 **1 条**纯音乐，连续铺满 0.0–90.0s，不分段、不换曲、不在镜头切换处重新起播，音量约 -24dB 低于对白，片尾随画面淡出。导出后确认只有一条音乐轨、镜头衔接处无重新起播的断点。

## 剪映回执 / state 与导出成片不一致（2026-12-10 实测）

**现象**：`followup` 提交「18 条字幕 + 描边 + BGM」返回 `native_bridge_unavailable`，`jianying_state.json` 里也查不到该轮任务；但 2 分钟后剪映按需求里写的绝对路径导出了成片，逐帧检查发现 **18 条字幕和黑描边已经生效**，只有 BGM 漏做。

**结论**：剪映 Agent 的回复、`outcome=unverified`、`state.tasks` 都不能作为「任务是否落地」的依据。唯一可信依据是导出成片：字幕用 `video_qa.py frames` 全分辨率逐字核对；BGM 用 `volumedetect` 逐点对比成片与粗剪在空镜区间的电平（AAC 重编码会让音轨 MD5 完全不同，**不要用音轨 hash 判断 BGM**；逐点 mean 差 ≤0.5dB、空镜仍 -42/-61dB 即等同未加）。

**恢复后的正确做法**：不要原样重提含「新增 N 条字幕」的需求，会重复添加。写幂等轮：先让 Agent 报时间线现有字幕条数，不符就停下不自作主张；只补真正缺的那一项，并写死「不新增 / 不删除 / 不改字幕」。半成品不要以 `final_*.mp4` 留在交付目录，归档到 `_过程稿/` 并改名标注缺项。

## native_bridge_unavailable

剪映客户端进程 `Responding=True` 也可能桥接断开（长时间空闲后会话失效）。MCP 回执的 `userGuidance` 要求：保留草稿和原任务、待连接恢复后查询原状态，**不自动唤醒或重启剪映、不重新提交任务**。轻量重连（`open_project` / `get_jianying_state`）通常也失败。正确做法：请用户手动打开 / 激活剪映的 MCP 桥接并明确回复「已恢复」→ 单次 `jianying_flow.py state` 探测 → 再提交。不要挂长轮询空等。

**重启判据（2026-12-10 实测）**：MCP 靠 `%TEMP%/infinite-canvas-native-bridge.json` 发现本地服务（内容含 `app/pid/port/token/version`）。用户说「剪映我打开了」但只是把旧窗口调到前台时，这个文件不会重建、所有进程 StartTime 还是前一天 → 仍 `native_bridge_unavailable`。**必须完全退出全部 `JianyingPro` 进程再重开**；重开后文件出现、`state` 立即 `ready=true`。剪映自己的 MCP 日志会写 `Infinite Canvas native bridge discovery does not exist` → `native_compatibility_failed`。

## BGM 加了却没声音，或加了就削波（2026-12-10 实测两轮）

**现象 A**：需求写「音量 -28dB」，Agent 回报完成，导出成片音轨与上一版**逐采样差值 RMS=0.0**，空镜仍 -42/-56dB → BGM 完全静音。
**原因**：剪映音量是 **0–100 百分比量程**，填 dB 负数被当成 0。

**现象 B**：改填 `15`，BGM 出声了但空镜抬到 -9.7dB、全片 `peak 0.0dB` 削波；改填 `1`，空镜 -21dB、peak 仍 0.0dB。**剪映音量映射非线性且下限受限，靠它校准不出合格电平。**

**判据**：导出后逐点 `volumedetect` 对比成片与粗剪空镜区间，并测全片 `max_volume`。差值 ≤0.5dB = 没混进去；peak ≥ -0.5dB = 削波，两版都不能交付。

**兜底（推荐，一次达标）**：本地其实有素材——剪映下载的音乐在 `C:/Users/Zz/AppData/Local/JianyingPro/User Data/Cache/music/*.mp3`（按 mtime 取最近那条），复制进 `02_素材/` 留档。用剪映导出的**无 BGM 母版**做画面/字幕/对白源，视频流直接 copy，只重混音轨：

```bash
ffmpeg -y -i 无BGM母版.mp4 -i BGM.mp3 \
  -filter_complex "[1:a]atrim=0:90,asetpts=PTS-STARTPTS,aresample=48000,volume=-13dB,afade=t=out:st=89.2:d=0.8[bgm];[0:a][bgm]amix=inputs=2:duration=first:normalize=0[aout]" \
  -map 0:v -map "[aout]" -c:v copy -c:a aac -b:a 192k -t 90.0 成片.mp4
```

`normalize=0` 必须加，否则 `amix` 把主视频原声减半。实测 peak -2.9dB、空镜 -33/-41dB、对白段不变、整轨 ASR 逐字完整、`video_qa.py diff` 对母版 2160 帧 PSNR=inf（画面零回归）。剪映工程里仍保留那条连续 BGM，只是成片电平在本地校准——**要向用户如实说明这个偏差**。

## 续轮提交连续被拦：撞号 / 上下文变化 / 导出文件名

- **`editor_request_id_conflict` / `requestId already belongs to different input`**：剪映端 requestId 全局唯一，且 Agent 内部拓展工具会消耗同一 stem 下的编号（`-002` 也会撞）。`jianying_flow.py::next_request_id()` 已改为**每轮 uuid+时间戳全新编号**，不要再用「固定 stem + 递增」。冲突时查原任务（`get_task`）确认是「原生实例已重启、结果未知」后，用**新编号**提交新任务，不重发旧输入。
- **`agent_context_changed`**：失败/中断轮会往会话里写消息，`contextVersion` 一直变（实测 :1→:63→:102→:148→:220）。`cmd_followup` 已改为 `get_agent_sessions(resumeBoundSession=true)` 恢复原绑定并回读最新上下文，再传 `agentSessionId` + `contextVersion`。
- **导出自动加 UUID 后缀**：目标文件已存在时剪映不覆盖、不报错，而是导出成 `xxx_69280835-....mp4`（一轮能产生多个）。需求里写到**尚不存在**的新路径，或提交前先移走目标文件；导出后 `find -newermt` 找实际文件再验收，别只测旧路径那个文件。
- **上游流中断 `failed to receive stream chunk`**：任务明确 `failed`（非未知），可用新编号重试；不要挂长轮询空等。
