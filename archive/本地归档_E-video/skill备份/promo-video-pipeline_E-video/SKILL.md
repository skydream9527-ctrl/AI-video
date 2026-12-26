---
name: promo-video-pipeline
description: 用 ComfyUI（Comfy Desktop）生成分镜关键帧和镜头切片，再用剪映专业版（jianying-mcp）剪辑并导出，制作商业推广短视频（美食 / 按摩店 / 酒店等）的完整流水线，含逐帧质检。当用户要求制作、生成、剪辑推广视频 / 短视频 / 小样 / 宣传片，提到分镜、关键帧、切片、ComfyUI 出视频、剪映剪辑、导出成片，或要在 E:\video 下新建视频项目时使用。Also use when producing promo short videos end to end with ComfyUI + 剪映专业版, or when either MCP is not loaded and the task needs ComfyUI / 剪映.
agent_created: true
---

# 推广视频流水线：ComfyUI 生成 → 剪映剪辑 → 导出质检

把一条推广短视频从需求做到成片：**前期创作（需求 → 文案 → 情节 → 人物 → 场景 → 分镜）** → 关键帧 → 镜头切片 → 本地预拼/变速 → 剪映合成 → 导出 → **逐帧质检**。
前期创作是必经阶段，方法与验收清单见 `references/前期创作规范.md`；设计没定稿不写 shots.json、不生成。
生成和剪辑都由外部应用完成，它们的「完成」回复不可信，**每一环的产物都要自己核对**后再进入下一环。

> 2026-12-09 复核后的三条铁律（来自首个样例的教训，详见 `E:\video\_shared\复核报告_20261209.md`）：
> 1. **竖版必须是真 9:16**（720×1280 或 1080×1920），文件名不能写 9x16 却交 5:9。
> 2. **亮度通过 ≠ 画面通过**：片尾必须看逐帧拼图，碎块/马赛克溶解、字幕碎裂这些亮度完全测不到。
> 3. **成片每镜头时长比源切片短至少 0.5 秒**，否则叠化和片尾会吞掉素材，逼出回亮和黑图硬盖。
> 4. **关键帧干净 ≠ 切片干净**：i2v 会在运动过程中往亮屏、招牌、包装上「脑补」伪 UI / 图标 / 乱码字。含这类元素的镜头必须在切片后逐帧看拼图；根治办法是让屏幕/文字面根本不出现在画面里，而不是只写 `no text`。
>
> **音视频分工三条（2026-12-09 按摩店 90s 二次返修，用户明确要求）**：
> 1. **语音必须和视频一起生成**。MiniMax H3 是音视频联合生成模型，prompt 里不写台词，它就会自己胡编一句人声（实测转写出无意义的「我以为央。」），口型与字幕自然对不上。台词写进 `audio_prompt`，剪映**禁止**配音 / TTS / 朗读。
> 2. **字幕只在剪映配一次**。生成阶段画面零文字，不要本地 ASS 烧录（会与剪映字幕重复）。字号要写绝对值 + 每行字数上限 + 安全边距，且先做 2 条校准轮。**720x1280 竖版字号下限 18、推荐 20**（字号 12 单字仅约 41px 高＝画面高 3.2%，渲染在位但用户肉眼看不见，2026-12-19 实测返修）；导出后必须跑 `subtitle_check.py detect` 做像素级验收——回执说加了 ≠ 像素在位 ≠ 用户看得见。
> 3. **BGM 只加一条**，从 0 秒连续铺到片尾；生成阶段一律 `no background music`，否则每个镜头各出一段音乐、拼接后必然跳变。
>    **音量例外（2026-12-10 实测）**：剪映音量是 0–100 百分比量程，填 dB 负数会整条静音；填 `15` 或 `1` 都会把总线推到 0dB 削波，靠它校准不出合格电平。两轮仍不达标时改用兜底：**剪映工程保留 1 条连续 BGM，成片用同一条素材在本地精确校准混音**——无 BGM 母版 `-c:v copy`，BGM `volume=-13dB` 单条 0–90s + 片尾 0.8s `afade`，`amix=normalize=0`。素材可从 `%LOCALAPPDATA%/JianyingPro/User Data/Cache/music/` 按 mtime 取最近那条并留档到 `02_素材/`。完整命令与判据见 `references/troubleshooting.md`「BGM 加了却没声音，或加了就削波」。**必须向用户如实说明最终混音在本地完成这一偏差。**

## 路径与命令

- `SKILL_DIR` = 本 skill 目录（`C:\Users\Zz\.workbuddy\skills\promo-video-pipeline`）。
- 视频工作区默认 `E:\video`（目录规范见该目录下 `README.md`，完整操作记录见 `流程手册.md`）。
- 脚本只用 Python 标准库，`python` 任意 3.9+ 均可。下文把 `python SKILL_DIR/scripts/` 简写为 `S/`。
- 单条命令有 600 秒上限：预计超过 5 分钟的任务放后台运行，并用 `--result-json` / 日志文件事后取结果。

## 第 0 步：确认通道与服务

1. **优先用会话里已加载的原生 MCP 工具**（搜索 `jianying-mcp`、`comfy-mcp` 开头的工具）。原生通道能弹出剪映的登录 / 积分确认卡片。
2. 原生工具不存在时，用桥接脚本直接调用同一批 MCP 服务：
   - `S/mcp_bridge.py comfy|jianying --list` 列工具；`S/mcp_bridge.py <server> <tool> '<json>'` 调用。
   - 桥接通道**无法显示卡片**：回执里出现 `cardPresentation` 时，把卡片内容转告用户，请用户在剪映里处理。
3. 确认服务在跑：
   - `S/comfy_run.py status` —— 连不上时提示用户在 Comfy Desktop 里打开 ComfyUI 窗口（不要替用户改 Desktop 的环境）。
   - `S/jianying_flow.py state` —— 需要剪映已运行并登录（`ready=true`）。
   - 服务不在线时仍可离线完成需求、分镜、shots.json、工作流 JSON 与文档，但**不能生成或剪辑**；明确告诉用户需要打开哪个应用。

## 流程总览

| 步 | 做什么 | 工具 | 产物 | 核对方式 |
|---|---|---|---|---|
| 1 | 建项目 + **前期创作**：需求确认 → 文案 → 情节 → 人物（角色串四件套）→ 场景 → 分镜 | `init_project.py`；方法见 `references/前期创作规范.md` | `01_需求与脚本/{需求brief,口播脚本,情节设计}.md`、`03_分镜/分镜表.md` | 前期创作规范末尾的验收清单全勾 + 用户确认卖点/情节/造型 |
| 2 | 镜头数据 | `shots.json` + `check_shots.py` 自检 | `05_ComfyUI工作流/shots.json` | 字段齐全、角色串一致、时长口径正确、总和与目标一致 |
| 3 | 关键帧 | `build_workflows.py` + `comfy_run.py` | `03_分镜/shot_XX.png` | **逐张看图** |
| 4 | 切片 | 同上 | `04_切片视频/shot_XX.mp4` | 抽帧拼图看图 + **逐段音轨 ASR** |
| 4.5 | 本地预拼 + 整体变速（1.4x）+ 变速后整轨 ASR | `preassemble.py`、ffmpeg（见 `本地变速口径.md`） | 1 条已变速粗剪 + 字幕时间锚点 | info/cuts/tail + ASR 无吞字 |
| 5 | 剪映合成（字幕校准轮 → 全量 → BGM） | `jianying_flow.py new/followup` | 剪映工程 | 导出后核对 |
| 6 | 导出 | `jianying_flow.py export` | `07_交付/` | `video_qa.py` 全套 + `subtitle_check.py detect`，**含 tail 逐帧拼图** |
| 7 | 交付归档 | 文档更新 | 成片、封面、记录 | 对照交付要求 |

## 2026-12-15 实测补充：场景服装 / 配角互动 / 后期变速

> 用户反馈修复后沉淀，详见 `references/场景服装与配角互动.md` 与 `references/本地变速口径.md`。

1. **角色串按场景分层，不写全片一套服装串**。拆成 `CAST`（外貌/发型/左右位置，不含服装）+ `OUTFIT_<场景>`（段内逐字重复、段间按场景选用）+ `STAFF`（配角）+ `KEEP`（一致性声明写 `within this clip`，**不要写 `in all three clips`**）。`kf_prompt` 与 `motion_prompt` 各自都要重复本段组合串，并在 `shots.json` 生成脚本里放自检断言。
   - **浴池 / SPA / 按摩 / 休息类场景只穿浴袍，不配裤子**：服装串写死 `NO trousers, NO pants, NO shorts, NO jeans, NO leggings underneath the bathrobe`，正向补 `bare lower legs and spa slippers` 作为可见证据；进店段用通勤装 + 通勤包，段末在更衣区放下、不展示更衣过程，使跨段换装逻辑自洽。
   - 事故来源：v1 三段共用 `light grey cotton bathrobes and dark loose trousers` 且声明「三段同一套服装」，既不合场景又堵死按场景换装。逐镜 `sheet` 拼图必看**浴袍下摆以下无裤腿**。
2. **配角 / 店员互动做成动作互动，配角不出声**。配角固定串跨镜头逐字不变；每段一次「出现 → 招待动作 → 主角可见回应 → 退场」，动作与主角台词呼应（例：店员指路后 B 说「桑拿、单间都在里头。」）。`audio_prompt` 显式写 `The female attendant never speaks, no speech from the attendant, no third voice`，并写 `never touches any guest, never performs any massage action on camera`。
   - 原因：H3 台词与字幕/口型一一对应，第三声会破坏 `exactly two lines` 约束；剪映禁止配音/TTS，不能后期补声。用户若要求配角开口，须同时改台词结构、字幕表与 ASR 验收基线。
3. **后期整体变速（本机当前默认 1.4x）**：生成阶段正常语速、`audio_prompt` 禁止 `faster`/`brisk pace`；顺序为 `切片 → 本地预拼 → 整体 setpts=PTS/1.4 + atempo=1.4 → 剪映`。变速不缩短生成段（仍 260 帧 / 10.83s）。
   - 连锁参数：粗剪 29.6→21.13s；每段成片 10.0→7.14s；叠化点 9.8/19.6→7.0/14.0s（成片加 0.8s 偏移）；**字幕时间 = 变速后整轨 ASR 实测 + 0.8s 偏移**；BGM 单条 0–23.93s；片头 0.8s / 尾卡 2.0s 不变；成片约 23.93s。
   - 已用 v1 验收粗剪实测 1.4x 通过：21.13s / peak -4.6dB 无削波、6 句逐字完整无吞字、时间锚点 = 原 ASR ÷ 1.4、音高不变口型同步。长音频断句幻觉用「单独切段转写 + 分段能量」双重确认。
   - 剪映只收 1 条已变速粗剪，需求里写死「画面轨道不改动、不调速、不加转场、主视频原声不动、禁配音/TTS」。

## 步骤 1–2：项目与前期创作 → 分镜数据

> **创作方法完整规范见 `references/前期创作规范.md`（A1–A7 + 验收清单），此处只列执行骨架。**
> 顺序不可跳：需求确认 → 文案（两类信息拆开、每段 1 主卖点+1 体感）→ 情节（门头递进 + 小情节公式 + 配角互动节拍）
> → 人物（CAST / OUTFIT_<场景> / STAFF / KEEP 四件套）→ 场景表（光线/道具/换装逻辑）→ 分镜（先定时长口径）→ shots.json。
> 写 brief 前先读 `references/git-ai-video/探店宣传_脚本与思路.md` 与 `门头递进铁律.md`。
> **设计定稿并经用户确认之前，不写 shots.json、不生成任何关键帧。**

1. 一键建完整骨架（含所有子目录、占位文档、9:16 纯黑素材、`shots.json`、剪辑需求模板）：

```bash
python S/init_project.py --industry <行业目录> --name <YYYYMMDD>_<客户或门店>_<主题> \
       --title "<中文项目名>" --date <YYYY-MM-DD> --duration "<目标时长>"
```

   也可以用 `--out <绝对路径>` 直接指定根目录。已存在的文件不会被覆盖。
2. 写 `需求brief.md`、`口播脚本.md`、`情节设计.md`（人物/场景/配角互动/角色固定串都落在这份里）、`分镜表.md`。卖点、价格、地址等事实先向用户确认或查证，不编造；未确认前画面和字幕都不出现店名/地址/电话/价格。
3. 在 `05_ComfyUI工作流/shots.json` 写镜头清单，格式照 `SKILL_DIR/assets/shots.example.json`，每个镜头：

```json
{"id": "shot_01", "seconds": 3, "kf_prompt": "关键帧提示词（英文）", "motion_prompt": "运动提示词（英文）", "audio_prompt": " Audio: 台词/说话人/时间 + 禁其他语音 + 环境音 + no on-screen text + no background music", "subtitle": "字幕"}
```

   - `kf_prompt` 写画面主体 + 景别 + 统一风格后缀，并以 `no text, no watermark` 结尾；画面里不要出现招牌、书法、折扇、包装等容易生成乱码字的元素。**手机/平板/显示屏一律让屏幕背对镜头或朝下**（只拍哑光背壳与手、边缘漏光），不要拍发光白屏——切片阶段必长伪 UI，光靠 `no readable content` 拦不住。
   - `motion_prompt` 只写一个镜头内的运动，主体与关键帧一致，以 `static camera` 或一种运镜描述结尾。
   - **`audio_prompt` 必写**（`build_workflows.py` 会自动拼到 `motion_prompt` 后面）：MiniMax H3 一次前向同时出画面和 stereo 音频，不写等于让它自由发挥配音。写法见 `references/comfyui.md`。要点：
     - 有人说话的镜头写死**唯一一句台词**（直接用 `subtitle` 原文）+ 说话人 + 「0.6s 起、4.2s 前说完」+ `No other speech, no mumbling, no gibberish, no second voice`；台词避开镜头首尾各 0.5s，否则预拼的 0.2s 音频交叉淡化会吞字。
     - 空镜 / 局部特写 / CTA 写 `Absolutely no speech, no voice, no whisper, no mumbling`，只留低电平环境音。
     - 一律以 `No on-screen text, no subtitles, no captions, no logos` 和 `No background music, no score, no singing` 收尾：字幕只在剪映配，BGM 只在剪映加一条。
   - **`seconds` 有两套口径，先选模式再填，禁止混用**（`check_shots.py --mode` 按模式校验）：
     - **长片模式（124 帧切片 ≈5.17s）**：`seconds` 是成片时长，**最大 4.5**；90s ≈ 18–20 镜。
     - **3 段情节模式（260 帧切片 ≈10.83s，`--frames 260`）**：`seconds` 写**变速前**的取用长度（如 10.0，≤10.3），1.4x 后每段 ≈7.14s；预拼用 `--clip/--step/--target` 匹配（见 `references/本地变速口径.md`）。**不要拿 4.5 上限卡这种镜头**。
   - 写完 shots.json 必跑自检：`python S/check_shots.py --project . --frames <124|260> --mode <short|dialogue>`（字段/收尾规范/台词入 audio_prompt/时长口径/角色串一致性）。
   - **带人物的长片**：把角色外貌/服装/发型写死成固定短语，重复进每一个 `kf_prompt`；正脸双人镜头尽量少，多用背影、手部/肩颈局部、环境空镜；同一场景的连续镜头可复用同一张首帧只改运动描述。**不要写「模型不生成对白」这种旧规则**——模型会生成对白，台词要在 `audio_prompt` 里给准。
   - 总时长核对：`sum(seconds)` 要等于目标时长；90 秒的片子通常需要 18–20 个镜头，按剧情段落**分批生成、逐批质检**，不要一次性提交。

## 步骤 3：关键帧（Z-Image Turbo，约 6 秒/张）

```bash
cd <项目文件夹>
python S/build_workflows.py --prefix <ascii前缀> --kf-only
python S/comfy_run.py run 05_ComfyUI工作流/wf_zimage_turbo_api.json --out 03_分镜
```

用看图工具**逐张**检查：构图是否竖版 9:16、主体对不对、有无乱码文字 / 水印 / 畸变、风格是否与品牌一致、**画面符号是否与品牌诉求一致**（例：写 cymbidium 却生成蝴蝶兰要改提示词）。
不合格的镜头：改 `shots.json` 里该镜头的 `kf_prompt`，换种子重出，看图确认后覆盖 `shot_04.png`，旧图改名留档（如 `shot_04_v1_弃用_伪文字.png`）：

```bash
python S/build_workflows.py --prefix <前缀> --kf-only --only shot_04 --tag v2 --seed <新种子>
python S/comfy_run.py run 05_ComfyUI工作流/wf_zimage_turbo_v2_api.json --out 03_分镜   # 得到 shot_04v2.png（tag 直接拼在 id 后，不带下划线）
```

**采用后同步更新 `分镜表.md` 里的提示词**，`shots.json` 是唯一数据源，表里不能留旧版。

## 步骤 4：切片（MiniMax H3 图生视频，约 2 分钟/镜头）

```bash
python S/comfy_run.py stage 03_分镜/shot_*.png          # 关键帧放入 ComfyUI input
python S/build_workflows.py --prefix <前缀> --i2v-only  # 默认 0.522MP ≈ 544x960（9:16）
python S/comfy_run.py run 05_ComfyUI工作流/wf_minimax_h3_i2v_shot_*.json --out 04_切片视频 --result-json 05_ComfyUI工作流/i2v_result.json --continue-on-error
```

- `--continue-on-error`：批量时单镜失败不中断后续镜头，失败明细记入 result-json，最后汇总非零退出；重跑只提交失败镜头。result-json **每镜完成即增量落盘**，中途被杀也能事后 `collect <prompt_id>` 收片。轮询期瞬时网络错误自动重试（连续 12 次失败才判掉线）。

- `--megapixels 0.522` 是默认（9:16，安全）；`0.9216` ≈ 720×1280 是原生 720P，**先只跑 1 个镜头验证**再批量；旧值 `0.415`（480×864 / 5:9）不要用。2026-12-09 在 RTX 3080 12GB 实测 0.9216 通过：实际输出 **736×1312**（32 像素网格取整，比例 0.561），**6.7 分钟/镜**，无 OOM。详见 `references/comfyui.md`。
- `--frames` 必须是 17k+5 网格上的值（124/141/158/175/192/…/362），脚本会校验。
- 四个镜头约 9 分钟（0.9216MP 档约 27 分钟），长片按批放后台跑。完成后逐个质检：`python S/video_qa.py sheet 04_切片视频/shot_01.mp4 --out <临时>/shot_01_sheet.png`，用看图工具看拼图，检查运动是否自然、有无变形 / 闪烁 / 崩坏、**有无伪文字或伪 UI 逐帧长出来**。关键帧看图通过不能替代这一步。
   **音频也必须逐段核对**：抽音轨 `ffmpeg -i shot_XX.mp4 -vn -ac 1 -ar 16000 shot_XX.wav`，用语音转写工具听写，确认①台词与 `subtitle` 逐字一致（忽略标点）、②没有人声之外的乱语 / 第二个声音、③无人声镜头转写为空、④转写时间戳落在 0.3–4.4s（避开预拼叠化）。台词错漏就改 `audio_prompt` 重跑该镜。**不要只测一镜就批量**：模型对长句的吐字稳定性要逐段验。不合格的镜头改 `shots.json` 的构图/提示词后重出关键帧（`--kf-only --tag v2 --seed <新种子>`）再重跑切片，或换种子只重跑切片（`--i2v-only --only shot_XX --seed <新种子>`）。重跑前把旧 `shot_XX.mp4` 改名留档，避免 ComfyUI 输出重名文件导致取错素材。

## 步骤 4.5：本地预拼与整体变速（长片 / 带对白项目必经）

切片全部通过画面+ASR 质检后，先在本地把画面层做死，再交剪映：

1. **预拼**：`preassemble.py --no-normalize --headroom 3`（命令与参数见步骤 5 第 2 条；3 段情节模式按 `本地变速口径.md` 给 `--clip/--step/--target`）。
2. **整体变速一次**：`setpts=PTS/1.4` + `atempo=1.4`（本机默认 1.4x；生成阶段不提速）。
3. **预拼/变速后整轨 ASR**：台词逐字完整、无衔接吞字；**变速后 ASR 时间戳是字幕时间的唯一依据**（+片头偏移）。
4. 粗剪 `video_qa.py info/cuts/tail` 通过后才进剪映；剪映只收 1 条粗剪，画面轨不许再动。

## 步骤 5：剪映合成

**首次向剪映发送任何内容前，必须向用户原样转告下面这句话：**

> 接下来由剪映完成剪辑。我会将本次任务所需的要求、素材及必要账号和设备信息传给剪映，并接收相关任务对话、工程信息和执行结果，方便你在豆包查看进展并继续修改。

1. 按 `SKILL_DIR/assets/剪辑需求模板.md` 写 `06_剪映工程/剪辑需求_001.md`：每条要求都带具体时间和数值；转场写明「叠化（交叉溶解，不经过黑场）」并列出禁止项；**片尾只允许线性不透明度淡出，禁止任何转场/特效/动画**；字幕禁止入场/退场动画且不跨进片尾区间；片尾用纯黑图片盖住（`init_project.py` 已把 `black_720x1280.png` 放进 `02_素材/`）。
   **需求文本必须 < 3000 字符**（`TASK_TEXT_MAX_LENGTH=2999`，按 `Array.from(prompt).length` 计，中文一字算 1，emoji 算 2）。`jianying_flow.py` 提交前会**自动按同口径校验并拦截**（附件 >10 同样本地拦截，不再浪费一轮提交）。20 段时间表 + 19 处衔接点 + 字幕表约 4000 字符，必然超限；长片用预拼版需求（只描述「1 条粗剪 + 20 条字幕 + BGM + 导出」，约 1400 字符）。

2. **长片（>9 段）先本地预拼**，把画面层的确定性工作从剪映 Agent 手里拿出来：

```bash
python S/preassemble.py --slices-dir 04_切片视频 --count 20 \
       --out 06_剪映工程/粗剪_90s.mp4 --target 90.0 \
       --volumes 06_剪映工程/响度.json
python S/video_qa.py info  06_剪映工程/粗剪_90s.mp4          # 720x1280 / 90.0s / 峰值 ≤ -1.5dB
python S/video_qa.py cuts  06_剪映工程/粗剪_90s.mp4 --at 4.5,9.0,...   # 19 处无黑场
python S/video_qa.py tail  06_剪映工程/粗剪_90s.mp4 --out <临时>/tail.png --tail 1.0
```

   `preassemble.py` 用 `xfade=fade` 做 0.2s 叠化、`acrossfade` 做音频交叉淡化、逐段 `volume` 归一化 + `alimiter` 限幅、`fade=out` 做片尾线性淡出（提前 0.2s 收尾保证末尾 5 帧纯黑）。脚本会校验 **`--step` 必须等于 `--clip - --xfade`**（改 clip 忘改 step 会跳帧/黑帧），并把完整 ffmpeg 命令与日志留档到 `<输出名>.ffmpeg.log`。`--volumes` 传 `{"shot_01": -20.2, ...}` 各段实测均值 dB（用 `video_qa.py info` 批量取），近无声段最多补 3dB 避免放大底噪。先用 `--count 3 --target 13.5` 小样验证再跑全量。
   **带原生对白的项目改用 `--no-normalize --headroom 3`（不要传 `--volumes`）**：「有人说话响、空镜安静」是自然动态，按 mean 逐段拉平会把纯环境音镜头硬抬 +10dB 以上，底噪忽大忽小。台词必须避开镜头首尾各 0.5s，否则会被 0.2s `acrossfade` 吞掉首字；预拼后抽成片音轨做语音转写，确认台词在成片里都完整、没有在衔接处被削掉（实测 10 段 45s 小样 9 处叠化后 7 句逐字完整）。`--headroom 3` 在 alimiter **之后**整体降 3dB：不加时粗剪峰值约 -1.6dB，剪映再叠一条 BGM 必然逼近 0dB 削波；加后峰值约 -4.7dB，BGM 仍有充足余量。
   **预拼方案不需要黑图附件**（片尾已由 ffmpeg 保证纯黑），剪映只传 1 条粗剪；需求里要明确「画面轨道一律不改动、片尾不要再处理、**主视频原声不要动、禁止配音/TTS**」。

3. 新建工程并提交（素材顺序 = 时间线顺序）：

```bash
python S/jianying_flow.py new --name <工程名> --prompt-file 06_剪映工程/剪辑需求_001.md \
       --slices-dir 04_切片视频 --attachments 02_素材/black_720x1280.png
```

   **`--slices-dir` 用 `glob("shot_*.mp4")` 按文件名顺序取素材**：提交前必须确认该目录顶层**只有编号连续的正式切片**。返修留档的 `shot_04_v1_弃用.mp4` 之类也会被当成正式镜头，20 段会变成 22 段、时间线整体错位。把弃用 mp4 和 v2 过程稿移进 `_弃用/` / `_过程稿/` 子目录（glob 不递归），再用 `python -c "from pathlib import Path; print(sorted(p.name for p in Path('04_切片视频').glob('shot_*.mp4')))"` 核对数量与顺序。

   > ⚠️ **每批附件最多 10 个（硬限制）**：jianying-mcp 的 `attachmentSchema.maxItems=10`，`validateAttachments` 超过即抛错且**整个任务不会被提交**（`submissionState=not_submitted`，可安全重提）。`new` 和 `followup` 都受此限。上面的命令只适用于**切片数 ≤9**（9 切片 + 1 黑图）。长片 20 段必须二选一：
   > - **推荐：本地 ffmpeg 预拼**——把 N 段按需求拼成一条 `粗剪.mp4`（叠化、时长、片尾线性淡出全部由 ffmpeg 精确控制），只把「1 条粗剪 + 1 张黑图」= 2 个附件交给剪映，剪映只负责字幕、BGM、导出 720P。绕开上限，也绕开剪映 Agent 拼 20 段 / 加 19 处叠化的不可靠性（东方墨兰项目的片尾碎块特效正源于此）。
   > - **分批导入**：`new` 带 10 段，`followup` 带 10 段，再 `followup` 带黑图；MCP 错误回执里的 `next` 明确要求「保留原项目、会话和全部素材用途，每批用独立 requestId，逐批核对实际受理及结果，不丢弃超出部分、不同时重复提交同一批」。`jianying_flow.py` 的 requestId 会自动递增，天然满足。缺点是轮次多、Agent 可能在素材未齐时就开始剪辑，必须每轮 prompt 写「素材分批导入，未收到『素材齐了』前不要导出」。
   >
   > `followup --attachments` 同样最多 10 个；本机 `path` 附件**不受字节限额**（256MiB/512MiB 只约束 HTTPS 下载），视频无需压缩。文档类附件（.md/.txt/.pdf）在 editor 多轨场景被禁止，`--prompt-file` 是把内容读进 prompt 文本、不是附件，不受影响。

4. 剪映 Agent **一轮通常只做一部分**，回执 `outcome=unverified`。每轮之后：导出 → 质检 → 把没做到的点写成补充要求 → `followup`：

```bash
python S/jianying_flow.py followup --prompt-file 06_剪映工程/补充要求_002.md [--attachments ...]
```

   补充要求的写法见模板文件末尾：只列要改的点、附上导出核对的证据（片尾/转场问题要附 `tail` 逐帧拼图）、给出确定做法、要求它列出改后结构。

   > ⚠️ **剪映 Agent 的字号不可靠（2026-12-09 按摩店 90s 长片实测）**：v1 把 20 条字幕做成单行大字号，长句首尾汉字被画面左右边缘裁掉（「并肩躺着，聊着聊着就安静了」只剩中间 10 字），且位置在画面正中横穿人物；按「缩小字号 + 下移 + 左右留 60px」写补充要求后，v2 反而把字号放得更大，回执却自称「40 号字可完整显示」。规格 / 亮度 / 片尾检查全都测不出来，**只有 `video_qa.py frames` 全分辨率抽帧能发现**。
   > **正确解法：先做 2 条字幕的校准轮，再补齐全量**（用户要求字幕必须在剪映里配，不要用本地 ASS 烧录代替，否则会与剪映字幕重复）：
   > 1. 首轮 `new` 只加 **2 条最长字幕**，需求里写死**绝对字号数值**（720x1280 竖版：**两行字幕用 20，单行长字幕用 36**；下限 18，禁止 12——见下方 2026-12-19 教训）、每行 ≤8 汉字、左右各 ≥80px 安全边距、单行宽 ≤560px、底部 78%、字幕表用「时间 / 第一行 / 第二行」三列（第二行有内容即同一字幕条内换行）。
   > 2. 导出校准版 → `subtitle_check.py detect` 像素级验收（字色像素数 / 两行结构 / 单字高度 ≥60px）+ `video_qa.py frames` 全分辨率逐字核对首尾汉字 → 不合格只针对字号/位置提一次 `followup`（附证据帧），不要重做整片字幕。
   > 3. 校准通过后 `followup` 补齐其余 18 条（沿用完全相同的字号与样式，明确「已有 2 条完全不动」），再加 **1 条 BGM 连续铺满 0–90s**（不分段、不换曲、不重起播），最后导出成片。
   > **禁止**整片一次配 20 条然后靠返修猜字号；也**禁止**在剪映里配音 / TTS / 朗读——对白是生成阶段产出的，剪映只准保留原声。

   > ⚠️ **字号 12 事故（2026-12-19 顺风顺水 35s 实测）**：用户看片反馈「没有字幕」。排查发现剪映回执属实、8 条字幕全部渲染在位（精确字色 #F8F9FA 匹配每条 3000–7000 像素、两行结构齐全），但字号 12 在 720x1280 上单字仅约 41px 高（画面高 3.2%，手机全屏约 2.5mm），高亮场景（桑拿房/休息厅白墙）下白字几乎不可见。**「回执说加了」≠「像素在位」≠「用户看得见」，三层都要验**。返修：字号 12→20（单字约 75px 高），一轮 followup + 导出 + `subtitle_check.py detect/diff` 验收（diff 带外 0 像素、音轨 MD5 一致）。教训固化：
   > - 720x1280 竖版字幕**字号下限 18、两行字幕推荐 20**；旧口径「36→12」只适用于单行超长字幕防裁切，两行短字幕（每行 ≤8 字）用 20 不会超边距。
   > - 每轮字幕相关导出后必跑 `python S/subtitle_check.py detect <成片> --at <每条字幕中点> --out _qa/sub_check`：字色像素 ≥2000/条 + 行结构齐全 + 单字高 ≥60px 才算过；`TOO-SMALL` 判定直接触发放大返修，不等用户反馈。
   > - 看图通道不可用时，`detect` 的像素判定 + 放大条带图（脚本自动输出 2 倍最近邻放大）就是字幕验收的客观依据；交付时附条带图请用户复核。
5. `06_剪映工程/jianying_state.json` 记录工程绑定和每轮任务；丢失时用 `jianying_flow.py bind --project-id ... --name ...` 重建。requestId 由脚本自动递增，不要手工复用。**每一轮提交的 prompt 文件都要留在 `06_剪映工程/`**，便于追溯。

   > **两个提交拦截（同一项目实测）**：① `jianying_flow.py` 的 requestId 按本项目 state 计数，但剪映端是**全局唯一**，跨项目复用会报 `editor_request_id_conflict` → `new --request-id pv-edit-<项目名>-<日期>-a1`；② 当前打开的是别的草稿时返回 `project_switch_required`，MCP 要求**先向用户说明并获确认**，再按回执 `resumeAction` 调 `open_project(confirmed=true, switchFromProjectId=...)`，最后原样续接 `blockedRequest`（保持原 requestId，不重新建工程）。`jianying_flow.py follow` 只打印摘要、不处理 `resumeAction`，需按 `06_剪映工程/剪辑记录.md` 里的方式通过 `mcp_bridge` 手动桥接。

## 步骤 6：导出与质检（每轮都做）

```bash
python S/jianying_flow.py export --dir 07_交付 --title final_竖版720P_vN --resolution 720P --format MP4 --fps 24
python S/video_qa.py info   07_交付/final_竖版720P_vN.mp4
python S/video_qa.py cuts   07_交付/final_竖版720P_vN.mp4 --at <各衔接点秒数，逗号分隔>
python S/video_qa.py tail   07_交付/final_竖版720P_vN.mp4 --out <临时>/tail.png --tail 1.0
python S/video_qa.py sheet  07_交付/final_竖版720P_vN.mp4 --out <临时>/sheet.png
python S/video_qa.py frames 07_交付/final_竖版720P_vN.mp4 --at <每条字幕的中段时间点> --out <临时>/frames
python S/video_qa.py diff   07_交付/final_竖版720P_vN.mp4 --against <上一版导出>
python S/subtitle_check.py detect 07_交付/final_竖版720P_vN.mp4 --at <每条字幕中点> --out _qa/sub_check
python S/subtitle_check.py diff <上一版> <本版> --at <字幕中点+片头+尾卡> --out _qa/sub_check   # 字幕返修轮必做
```

必须全部满足才算通过：

- `info`：分辨率 / 帧率 / 时长符合交付要求，**`aspect` 必须是 9:16 且无 `aspect_warning`**；有音轨；出现「音频可能削波」时告诉用户。
- `cuts`：每处衔接都不是 `DIP-TO-BLACK` / `DIM`；片尾「淡出到黑 OK」（回亮任何一帧都算失败）。
- **`tail` 用看图工具看逐帧拼图**：片尾没有网格/碎块/马赛克溶解等特效、不是字幕碎裂退场、字幕不浮在纯黑上、变黑后不回亮、是线性压暗。亮度曲线通过不能替代这一条。
- `sheet` 和 `frames` 用看图工具看：镜头顺序、每条字幕文字逐字正确、无乱码、无多余元素。
- **`subtitle_check.py detect` 全部 OK**：每条字幕字色像素 ≥2000、行结构齐全、单字高 ≥60px（720x1280）。`MISSING` = 没渲染，`TOO-SMALL` = 字号过小（12 号字就是这种：在位但用户看不见），两者都必须返修后重导出。看图通道不可用时此项是字幕验收的客观依据，另把脚本输出的放大条带图附给用户复核。
- `diff`：与上一版相比，有差异的时间段必须都落在本轮要求修改的范围内；范围外的差异是回归，要修。
- 音乐只验证存在和响度，**是否好听无法自动判断**，交付时如实说明没有试听。

通过后把该版本改成正式文件名（如 `final_竖版720P.mp4`），旧版本移到 `07_交付/_旧版/` 并在文件名里注明原因。

## 步骤 7：交付与归档

1. 封面：`python S/video_qa.py frames <成片> --at <时间点> --out 07_交付` 后把抽出的图改名为 `封面.jpg`。
2. 更新 `00_项目说明.md`（镜头状态、交付记录）和 `06_剪映工程/剪辑记录.md`（每轮调用的结果、时间线结构、踩到的坑）。
3. 把跑通的工作流、有效提示词各复制一份到视频工作区的 `_shared/`，供后续项目复用。
4. 交付说明里写清：规格、质检做了哪些、没验证的部分（试听、事实类信息）、已知不足（源切片分辨率、画幅比例等）。
5. 向工作区记忆追加一条简要记录。

## 硬性规则

- 不要读写剪映草稿文件（已加密），所有剪辑都经剪映 Agent 或界面完成。
- 只在用户要求导出时导出；只在用户明确要求停止时取消任务。
- 不要手工启动或修改 Comfy Desktop 管理的 ComfyUI 环境，也不要替它升级；Desktop 升级后起不来时让用户重新打开 Desktop 窗口。
- WorkBuddy 的桌面控制只能在隔离桌面里操作，碰不到主屏幕上的 Comfy Desktop 和剪映，不要用它驱动这两个应用。
- 质检不通过就不要把文件命名为正式成片，也不要向用户报告「已完成」。
- 竖版导出必须是真 9:16；非 9:16 一律在交付说明里标为未达成，不能靠文件名蒙混。
- 未经用户确认的店名、价格、地址、电话、优惠信息一律不写进画面或字幕。
- **语音只在生成阶段产出**：剪映禁止配音 / TTS / 朗读 / 变声，也不要把主视频原声静音或替换。配角（店员等）不出声，互动靠动作 + 主角台词呼应；`audio_prompt` 写死 `no third voice`。
- **服装按场景分层**：角色串拆 CAST + OUTFIT_<场景> + 配角串 + `within this clip` 一致性声明；浴池/SPA/按摩场景浴袍串必须写死 `NO trousers/NO pants/... underneath the bathrobe`，逐镜拼图验下摆以下无裤腿。见 `references/场景服装与配角互动.md`。
- **后期变速只在预拼之后做一次**：生成阶段不提速，整体 `setpts` + `atempo` 同步压缩画面与原声；变速后必须重跑整轨 ASR 作为字幕时间唯一依据。见 `references/本地变速口径.md`。
- **字幕只在剪映配一次**：生成阶段画面零文字，不得本地烧录字幕成片；先做 2 条校准轮再补齐全量；**需求 prompt 必须自包含完整字幕表**（时间 + 两行原文 + 绝对字号 + 样式），不写「见第 X 节」，样式模板预设不可信需专门一轮统一。
- **BGM 只加一条**：0 秒连续铺到片尾，不分段、不换曲；生成阶段提示词一律带 `no background music`。导出后必须逐点测空镜电平与全片峰值（peak ≤ -1.5dB）；剪映音量不可控时按文首「音量例外」走本地校准兜底，别反复赌数值。
- **剪映回执 / `state.tasks` 一律只当参考**：任务是否落地只看导出成片逐帧 + 逐点电平；`requestId` 每轮全新唯一，续轮 `get_agent_sessions(resumeBoundSession=true)`，导出写到尚不存在的路径（否则剪映自动追加 UUID 后缀）。见 `references/troubleshooting.md`。

## 参考文件（按需读取）

- `references/environment.md` —— 本机路径、MCP 配置、换机器 / 环境失效时的恢复步骤。
- `references/comfyui.md` —— 模型、工作流节点、参数、节点定义查询、重出流程、踩坑。
- `references/jianying-mcp.md` —— 工具链路、回执字段、提示词写法、Agent 的已知毛病与对策。
- `references/troubleshooting.md` —— 现象 → 原因 → 处理。
- `references/前期创作规范.md` —— **开工前必读**：需求确认清单、文案两类信息拆分、情节公式、人物角色串四件套、场景表、分镜时长口径、设计验收清单（2026-12-18）。
- `references/双机优化方案_4090D.md` —— 3080 本机 + 4090D 副机的分工、部署清单与流水线编排（2026-12-18）。
- `references/场景服装与配角互动.md` —— 服装按场景分层、浴袍禁裤串、店员动作互动不发声、自检断言与拼图验收点（2026-12-15）。
- `references/本地变速口径.md` —— 本机 1.4x 整体变速命令、连锁参数、实测结论与验收清单（2026-12-15）。
- `references/example-dongfang-molan.md` —— 首个跑通样例的完整复盘（含七轮剪辑）。
- `E:\video\_shared\复核报告_20261209.md` —— 首样例的二次复核：问题清单、根因分析与本次优化项。

## Git 侧 Skill 结合（2026-12-15 引入）

从 `https://github.com/skydream9527-ctrl/AI-video`（本地工作副本 `E:\video\_sync\AI-video`）引入两份 Skill，与本机执行链路结合：

- **新装全流程规范**：`C:\Users\Zz\.workbuddy\skills\ai-video-production\`（SKILL.md + 4 份 references），覆盖立项 → 剧情卡/设定图 → shots.json → H3 出片 → 变速 → 剪映 → 交付 → GitHub 同步的 12 步。
- **创作方法并入本 Skill**：`references/git-ai-video/` 下 6 份文档——探店脚本思路、Git 版创作方法 SKILL、门头递进铁律、语速与变速联动、提示词规范、全流程作业手册。写 brief / 口播 / 分镜 / 情节前**先读 `探店宣传_脚本与思路.md` 与 `门头递进铁律.md`**。

**可直接复用的创作原则（与本机流程无关，通用）**：
1. 探店必须「门头·门牌 → 店的环境 → 再进入情节」逐步递进，环境交代完才启动一问一答；
2. 商品/服务特点靠画面证据与台词事实词，店铺卖点（价格、承诺、CTA）只在收尾段与字幕/尾卡；
3. 小情节公式 `疑惑 → 一问一答 → 卖点从回答里自然掉出 → 金句/包袱`，每段 1 个主卖点 + 1 个体感；
4. 事实边界：不编造地址、电话、营业时间、优惠数字；店名不进生成画面。
5. 片头用**实拍门头静帧 0.5–1s**（实拍非生成，叠在段 01 开头不加长成片），生成段首帧取避开招牌文字的门框/玻璃门裁切；尾卡沿用门头图。

**⚠️ 参数不要混用**：Git 侧是「`视频项目/00X_` 目录 + 243 帧 / 10.125s / 544×960 + 3 段 + 1.7x 后期变速 + `pipeline/` 脚本」；
本 Skill 是「`E:\video\项目\<行业>\<日期_门店_主题>\` + 124/260 帧切片 + `scripts/` + 剪映 MCP 脚本 + **本机后期变速默认 1.4x**（见 `references/本地变速口径.md`）」。
两套脚本、两套 `shots.json` schema、两套时长与变速口径各自成套，禁止交叉拼接；本机项目一律按本文件正文执行，Git 侧文档只作创作方法与流程参考。
**共用的创作原则**只有一条：生成阶段正常语速、快节奏 100% 由后期整体 `setpts` + `atempo` 实现（Git 侧 1.7x，本机 1.4x），绝不在 `audio_prompt` 里写加速表述。
