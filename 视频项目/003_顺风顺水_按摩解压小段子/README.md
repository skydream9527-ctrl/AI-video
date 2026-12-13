# 顺风顺水休闲洗浴 · 按摩 + 泡澡解压解乏小段子（第 3 条视频）

30 秒竖版宣传片：**3 个 10 秒片段（ComfyUI / MiniMax H3 图生视频，门店实拍作首帧）→ 剪映拼接成片**。
同系列第 3 条，重点讲**按摩服务**与「按摩加泡澡很解压很解乏」，形式仍是两位灰浴袍男子一问一答的短段子。

**与上一条（002）的流程差异**：本条**字幕与 BGM 都由剪映出**，不做本地 drawtext 烧录、不本地叠 BGM；
台词仍由视频模型原生出声（保证口型与语音对齐），剪映禁止配音/TTS/变声/静音原声。

**v2 修订**：用户反馈首版段 2 是同事互按，改为**两位同事并排各躺一张床、各由一位深灰制服专业技师按肩背、边被按边对话**。
只重生成 `shot_02_v2.mp4`，剪映工程内替换 10–20s 中段后重新导出；
成片 `07_交付/final_顺风顺水_按摩解压_720P_v2.mp4`，报告见 `07_交付/质检报告_v2.md`。

**v3（当前交付）**：应要求在片尾追加门店实拍门头尾卡（`02_素材/门头尾卡_720x1280.jpg`，
招牌「顺风顺水休闲洗浴」清晰），BGM 同一条延伸到 32.5s。
最终成片 `07_交付/final_顺风顺水_按摩解压_720P_v3.mp4`（32.52s），报告见 `07_交付/质检报告_v3.md`。

## 剧情（3 段 × 10s）
| 段 | 场景 | 段子 |
|---|---|---|
| 01 乏在哪 | 浅蓝按摩床排 + 淋浴隔间 | 甲「睡一觉，这身乏能好吗？」/ 乙「睡是关机，得先泡开再按散。」 |
| 02 怎么按（v2） | 两张按摩床并排，两位制服技师各按一人 | 甲「按哪儿才算到位？」/ 乙「七十分钟专业手法，乏全揉开。」 |
| 03 然后呢 | 蓝色马赛克大浴池 | 甲「哎，整个人轻飘飘的。」/ 乙「别急着走，泡完你舍不得走。」 |

## 目录
| 目录 | 内容 |
|---|---|
| `01_需求与脚本/` | 需求 brief、口播脚本（示例/素材解析见 002 项目 `01_需求与脚本/示例参考.md`） |
| `02_素材/` | `mkf_01b/mkf_02/mkf_03.jpg` 与 v2 的 `mkf_02b.jpg`（544×960 竖版首帧，已 stage 到 ComfyUI input/） |
| `03_分镜/` | 分镜表、`qa/` 抽帧拼图与 16k 音轨 |
| `04_切片视频/` | `shot_01~03.mp4`（ComfyUI 产物） |
| `05_ComfyUI工作流/` | `shots.json`（唯一数据源）、API 工作流、试跑记录（生成脚本统一为 `pipeline/build_workflows.py`） |
| `06_剪映工程/` | 剪辑需求、请求与工程状态 |
| `07_交付/` | 最终成片、`_过程稿/`、质检报告 |

## 复现命令
```bash
P="/d/video/视频项目/003_顺风顺水_按摩解压小段子"
python /d/video/pipeline/build_workflows.py --shots "$P/05_ComfyUI工作流/shots.json" --i2v
for n in mkf_01b mkf_02 mkf_03; do python /d/video/pipeline/bridge.py stage "$P/02_素材/$n.jpg"; done
for i in 01 02 03; do python /d/video/pipeline/bridge.py run \
  "$P/05_ComfyUI工作流/wf_h3_i2v_shot_${i}_api.json" --out "$P/04_切片视频" --timeout 5400; done
# 剪映按 06_剪映工程/剪辑需求_001.md 完成拼接、字幕、BGM 并导出
# 首轮片尾出场动画不合格（球形收缩/回亮），本地只做片尾定格淡出 + 电平校准
python /d/video/pipeline/local_tail_v2.py \
  "$P/07_交付/_过程稿/剪映首轮_字幕清晰_有片尾动画残影.mp4" \
  "$P/07_交付/final_顺风顺水_按摩解压_720P.mp4" \
  --fade-start 29.4 --fade-duration 0.5 --gain=-2dB --freeze

# ===== v2：只重生成段 2，再由剪映替换中段 =====
python /d/video/pipeline/build_workflows.py --shots "$P/05_ComfyUI工作流/shots.json" --only shot_02 --i2v --tag v2
python /d/video/pipeline/bridge.py stage "$P/02_素材/mkf_02b.jpg"
python /d/video/pipeline/bridge.py run \
  "$P/05_ComfyUI工作流/wf_h3_i2v_shot_02_v2_api.json" --out "$P/04_切片视频/v2" --timeout 5400
# 产物改名为 04_切片视频/shot_02_v2.mp4，按 06_剪映工程/补充要求_003.md 提交剪映替换
# 再 export_video，最后本地片尾收尾（不改字幕与 BGM 内容）
python /d/video/pipeline/local_tail_v2.py \
  "$P/07_交付/_过程稿/剪映导出_v2_片尾动画残影.mp4" \
  "$P/07_交付/final_顺风顺水_按摩解压_720P_v2.mp4" \
  --fade-start 29.4 --fade-duration 0.5 --gain=-2dB --freeze

# ===== v3：剪映追加门头尾卡（补充要求_004.md）后本地修净片尾 =====
FF=$(python /d/video/pipeline/ffmpeg_path.py)
"$FF" -hide_banner -loglevel error -i \
  "/d/video/视频项目/视频素材图-顺风顺水/20261213-182352.jpg" \
  -filter_complex "[0:v]split=2[b][f];[b]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,boxblur=24:2,eq=brightness=-0.12:saturation=0.8[bg];[f]scale=720:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p" \
  -frames:v 1 -q:v 2 -y "$P/02_素材/门头尾卡_720x1280.jpg"
# 剪映导出后（片尾动画仍有残影）:
python /d/video/pipeline/local_brandcard_v1.py \
  "$P/07_交付/_过程稿/剪映导出_v3_片尾动画残影.mp4" \
  "$P/02_素材/门头尾卡_720x1280.jpg" \
  "$P/07_交付/final_顺风顺水_按摩解压_720P_v3.mp4" \
  --cut 29.4 --dissolve 0.3 --total 32.5 --gain=-2dB
```

## 关键参数
544×960 / 24fps / **243 帧（17k+5 网格，10.125s）** / 6 步 turbo LoRA / res_multistep /
H3 int8 FL2VA + qwen3vl nvfp4 + 视频/音频双 VAE；台词写进提示词原生出声，生成阶段无 BGM。
剪映成片每段裁 0–10.0s，10.0s / 20.0s 各 0.2s 叠化，合计 30.0s。
剪映字幕时间按 ASR 实测语音排（H3 语音起始比 `audio_prompt` 预定的晚约 1.1s，段 2 晚约 2.5s）。

## 剪映工程流转记录
1. `create_and_submit_task` 返回 `project_switch_required`（当前还打开着 002 的草稿）→
   向用户说明并确认后 `open_project(confirmed=true, switchFromProjectId=...)` 切换 →
   `get_agent_sessions` 取 `agentSessionId` / `contextVersion` →
   `submit_task` 提交首轮制作（`wb-sf-massage-20261213-001`）。
   **`submit_task` 必传 agentSessionId + contextVersion，且不接受 name 字段**（否则 `Invalid tool or arguments`）。
2. 第二轮 `submit_task`（`wb-sf-massage-20261213-002`）尝试修字幕外观与删片尾动画，
   导出字幕半透明重影，未采用；最终以首轮清晰版为母版做本地片尾收尾。
   详见 `07_交付/质检报告.md`。
3. 第三轮 `submit_task`（`wb-sf-massage-20261213-003`）替换段 2 为 `shot_02_v2.mp4`：
   插入素材导致旧段 2/3 顺移、波纹删除连带删掉第 3、4 条字幕，Agent 已自行补回并校准时间；
   Agent 回报的导出路径实际无文件，需**显式调用 `export_video`**（参数不放 `kind`）才真正落盘。
   随后本地只做片尾定格淡出 + -2dB 电平校准。详见 `07_交付/质检报告_v2.md`。
4. 第四轮 `submit_task`（`wb-sf-massage-20261213-004`）在 30.0–32.5s 追加门头招牌静帧尾卡、
   BGM 同一条延伸到 32.5s；**这轮 Agent 确实导出了文件**，我额外调 `export_video` 反而生成了
   `(1)` 重复副本（已归档不用）。但片尾动画并未删净，新增 `D:/video/pipeline/local_brandcard_v1.py`
   以干净静帧做底座、0.3s 交叉溶解过渡到尾卡并做 -2dB 增益，字幕像素与 BGM 内容不动。
   详见 `07_交付/质检报告_v3.md`。
