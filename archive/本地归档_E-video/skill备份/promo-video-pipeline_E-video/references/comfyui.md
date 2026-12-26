# ComfyUI：模型、工作流与踩坑

## 已有模型（`E:\Comfy-Desktop\ComfyUI-Shared\models\`）

| 用途 | 文件 |
|---|---|
| 关键帧 扩散模型 | `diffusion_models/z_image_turbo_bf16.safetensors` |
| 关键帧 文本编码器 | `text_encoders/qwen_3_4b.safetensors`（`lumina2`） |
| 关键帧 VAE | `vae/ae.safetensors` |
| 切片 扩散模型 | `minimax_h3_fl2va_pruned_int8_convrot.safetensors`（约 19.5GB，int8） |
| 切片 加速 LoRA | `minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors`（8 步） |
| 切片 文本编码器 | `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`（`minimax`） |
| 切片 视频 / 音频 VAE | `minimax_h3_video_vae_fp16.safetensors` / `minimax_h3_audio_vae_fp32.safetensors` |

## 关键帧工作流（Z-Image Turbo）

`UNETLoader → ModelSamplingAuraFlow(shift 3.0)`；每个镜头一条分支：
`CLIPTextEncode(kf_prompt) → ConditioningZeroOut(负向) → EmptySD3LatentImage(720×1280) → KSampler(8 步, cfg 1, res_multistep, simple) → VAEDecode → SaveImage`。
所有分支共用模型，一次提交出全部关键帧。实测 4 张 720×1280 共 48 秒（含加载模型），单张重出约 20 秒。

## 切片工作流（MiniMax H3 图生视频，API 格式 18 节点）

```
1 UNETLoader(h3 int8) → 2 LoraLoaderModelOnly(turbo 8 步, strength 1.0) ─┐
3 CLIPLoader(minimax) ─┐                                                   │
4 视频VAE ────────────┼→ 9 MiniMaxH3ImageToVideo(prompt, width/height, length=124, first_frame, clip, vae) → 11 BasicGuider → 14 SamplerCustomAdvanced(10 RandomNoise, 12 res_multistep, 13 BasicScheduler simple 8 步)
5 音频VAE ────────────────────────────────────────────────→ 16 VAEDecodeAudio ┐
6 LoadImage(shot_01.png) → 7 ImageScaleToTotalPixels(0.415MP, 步长 32) → 8 GetImageSize ┘（给 9 提供宽高）
14 → 15 VAEDecode → 17 CreateVideo(fps 24, audio) → 18 SaveVideo
```

- 实测 480×864 × 124 帧 × 8 步：**约 122 秒/镜头**（采样约 10.7 秒/步），输出自带音轨。

### 原生音频（务必写 `audio_prompt`）

MiniMax H3 是 **omni-modal 联合生成**：视频与 stereo 音频（对白 / 音效 / 音乐）在**同一次前向**里产出，不是后期叠加。官方模板 `video_minimax_h3_t2v.json` / `video_minimax_h3_i2v.json` 的 MarkdownNote 明确写：

> describe the shots, motion, and the accompanying audio (dialogue, SFX, music) in one block

所以 `MiniMaxH3ImageToVideo` 的 `prompt` 里**只写画面 = 让它自由发挥配音**。2026-12-09 实测：旧切片 shot_05 的提示词没写台词，音轨被 ASR 转写出一句无意义的中文「我以为央。」，这正是「口型和语音对不上」的根因。

`build_workflows.py` 会把 `shots.json` 的 `audio_prompt` 自动拼到 `motion_prompt` 后。推荐模板：

```text
# 有人说话
 Audio: Woman A (...) speaks exactly one short line in Mandarin Chinese, clearly and naturally,
only once: 走，去按个摩. The line begins around 0.6s and finishes before 4.2s, lips move in sync
with the words. No other speech, no mumbling, no gibberish, no second voice, no whispering.
Only very low-level <场景> ambience underneath.
No on-screen text, no subtitles, no captions, no logos, no watermark.
No background music, no score, no singing.

# 空镜 / 局部 / CTA
 Audio: Absolutely no speech, no voice, no whisper, no mumbling, no vocal sounds of any kind.
Only quiet low-level <场景> ambience. <同上两行>
```

- **2026-12-09 单镜实测**：0.522MP / 124 帧 / 165 秒，提示词写「走，去按个摩」，音轨 ASR 转写「走去按个摩。」逐字正确，10 格抽帧里嘴部随时间自然开合。中文台词可直接写，无需翻译。
- 台词要**避开镜头首尾各 0.5 秒**：`preassemble.py` 用 0.2s `acrossfade`，段首 0–0.2s 会被渐入压低，实测不写起始时间时模型常从 0.07s 就开口，容易吞掉第一个字。
- `no background music` 必写：否则每个镜头各生成一段音乐，20 段拼起来风格必然跳变。BGM 由剪映用**一条**素材连续铺满。
- `no on-screen text / no subtitles` 必写：字幕只在剪映配，画面里烧字会重复。
- 音频质检：抽 wav → 语音转写，逐段核对台词逐字、有无乱语/第二人声、无人声镜应为空、时间戳在 0.3–4.4s。

> 官方模板里还有 `api_minimax_h3_max_lipsync.json`（`MinimaxHailuo03MaxLipSyncNode`），那是**联网调 MiniMax 官方 API** 的节点，不是本地模型，本机流程用不上。
- 不加 LoRA 用 20 步、10 秒的历史运行花了 15 分钟。

## 参数约束（来自节点定义，勿凭记忆猜）

- `MiniMaxH3ImageToVideo`：首帧输入名是 **`first_frame`**；`length` 单位是 24fps 帧数，须落在 17k+5 网格上，**训练范围约 124–362 帧（5–15 秒）**，更短未经验证。合法值：124/141/158/175/192/209/226/243/260/277/294/311/328/345/362。`build_workflows.py` 已加校验。默认仍生成 124 帧，**成片每镜头最多取 4.5s**（留 0.67s 给叠化和片尾）。
- `ImageScaleToTotalPixels`：参数是 `megapixels` + `resolution_steps`（不是 `multiple_of`）。
  - **0.522 → 约 544×960（9:16，当前默认，推荐）**，源关键帧 720×1280 本身就是 9:16。
  - `0.9216` → 约 720×1280（原生 720P），像素量是 0.415 档的 2.2 倍。**2026-12-09 实测**：RTX 3080 12GB 跑通，实际输出 **736×1312**（`resolution_steps=32` 取整，比例 0.561），单镜 124 帧耗时 **403 秒 ≈ 6.7 分钟**，无 OOM、无崩坏，画质明显优于 0.522 档。批量前仍建议先跑 1 镜验证；成片导出 720×1280 时素材按「填充 / 裁切」缩放，避免留黑边。
  - `0.415` → 480×864（5:9），首个样例用过，**已弃用**：被放大 2.25 倍导出且画幅不对。
  - 实际输出尺寸由 ComfyUI 按 `resolution_steps=32` 取整，跑完用 `video_qa.py info` 核对，不要只信估算。
- `SaveVideo`：`format`、`format.codec`、`codec` 三个都要给。
- 节点定义查询：`curl -s http://127.0.0.1:8188/object_info > object_info.json`，按节点名读 `input.required / optional`、枚举值和 tooltip。写新工作流前先查。

## 运行方式

- 提交：`POST /prompt`，图体是 API 格式（`{"节点id": {"class_type", "inputs"}}`）。校验不过时返回 `error` + `node_errors`，`comfy_run.py submit` 会打印到具体节点和字段。
- 轮询：`GET /history/<prompt_id>`，出现条目即结束；`status.status_str == "error"` 时看 `status.messages`。
- 产物路径在 `history.outputs.<节点>.images[].{filename, subfolder}`（视频也在 `images` 里），根目录是 ComfyUI 的 output 目录。
- `comfy_run.py` 就是按上面两步实现的。不要用 comfy-mcp 的 `run_workflow(wait=true)` 跑长任务：comfy-cli 有约 110 秒的服务端静默超时，2 分钟的切片会在客户端报错，但服务端照常完成。
- comfy-mcp 里仍好用的工具：`validate_workflow`（预检）、`search_models` / `search_templates` / `get_template`（找资源）、`server_info`。

## 工作流文件从哪来

- 自带模板（`standalone-env\Lib\site-packages\comfyui_workflow_templates*\templates\` 下的 `image_z_image_turbo.json`、`video_minimax_h3_i2v.json`）用**子图**封装，是界面格式，不能直接当 API 图提交。
- ComfyUI 导出的 mp4 元数据里内嵌了完整 API 图：`ffmpeg -i x.mp4 -f ffmetadata meta.txt`，取 `prompt=` 那一行反转义后就是 JSON。
- 现成的 API 格式图在视频工作区 `_shared\ComfyUI工作流库\`，或直接用 `build_workflows.py` 生成。

## 提示词经验

- 关键帧：`主体 + 景别. 统一风格串（风格、竖版构图、光线、配色、景深）, no text, no watermark`。同一条片子的风格串保持一致，镜头之间才有整体感。
- 画面里出现折扇、招牌、包装、书法这类元素时几乎必出乱码字，提示词写 `no calligraphy, no writing` 也不保险，**必须看图**；出了就改构图把这些元素换掉。
- 运动提示词：只描述这个镜头里发生的事，主体和关键帧一致，结尾写 `static camera` / `Camera slowly pushes in` 之类。

## 踩坑记录

| 现象 | 原因 | 处理 |
|---|---|---|
| ComfyUI 起不来，`ModuleNotFoundError: comfy_kitchen.int8_decode` | Comfy Desktop 自动升级了 ComfyUI 代码，Python 依赖没装完 | 让用户重新打开 Desktop 的 ComfyUI 窗口，由 Desktop 自己装完；不要手工 `pip install` 进它的环境 |
| 自己按 Desktop 参数启动服务失败 | 路径 / 依赖问题，且会和 Desktop 抢环境 | 不要手工启动，等 Desktop 拉起 |
| 日志里 ComfyUI-Manager 连不上 GitHub | 网络超时，只影响拉节点列表 | 忽略 |
| 客户端 110 秒后报超时但文件已生成 | comfy-cli 静默超时 | 用 `comfy_run.py`（异步提交 + 轮询） |
| 首帧输入报缺字段 | 输入名不是 `start_image` 而是 `first_frame` | 用 `build_workflows.py` 生成的图 |
| SaveVideo 校验不过 | 缺 `format.codec` / `codec` | 同上 |
| 关键帧上有乱码字 | 模型在「像文字」的纹理上补出伪字 | 改提示词和构图，换种子重出 |
| 音轨里冒出莫名其妙的人声，口型/字幕对不上 | H3 联合生成音频，prompt 没写台词，模型自由发挥 | 每镜写 `audio_prompt` 指定唯一台词 + `No other speech`；空镜写 `Absolutely no speech` |
| 拼接后背景音乐风格每段都变 | 每镜各自生成了音乐 | `audio_prompt` 统一 `No background music`，剪映只加一条 BGM 铺满全片 |
| 台词开头被吞字 | 模型 0.07s 就开口，撞上预拼 0.2s 音频交叉淡化 | 提示词写「begins around 0.6s / finishes before 4.2s」，逐段核对 ASR 时间戳 |
