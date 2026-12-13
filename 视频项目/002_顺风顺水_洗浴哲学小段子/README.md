# 顺风顺水休闲洗浴 · 「洗浴哲学」小段子（第 2 条视频）

30 秒竖版宣传片：**3 个 10 秒片段（ComfyUI / MiniMax H3 图生视频，门店实拍作首帧）→ 剪映拼接成片**。
形式为两人一问一答的哲学小段子，对位 `视频项目/示例视频/` 的口播结构，
卖点只取自示例视频台词、用户给的「外星人 × 老板」提示词示例与 9 张门店实拍素材。

## 剧情（3 段 × 10s）
| 段 | 场景 | 段子 |
|---|---|---|
| 01 道理在哪 | 蓝色马赛克大浴池 | 甲「师父，人生的道理在哪儿？」/ 乙「书上太干，得下水泡一泡。」 |
| 02 怎么就顺了 | 暖木 SPA 房、扇形灯 | 甲「泡一泡，就能顺了？」/ 乙「云舒意境七十分钟，累全揉开。」 |
| 03 我悟了 | 木质桑拿房 | 甲「我悟了，想不开就先洗。」/ 乙「两百多，随时退，还能送兄弟。」 |

店名「顺风顺水休闲洗浴」放在最后一条字幕第三行（24.8–29.0s），不编造地址/电话/价格/优惠数字。

## 目录
| 目录 | 内容 |
|---|---|
| `01_需求与脚本/` | 需求 brief、口播脚本、`示例参考.md`（示例视频 ASR 全文 + 9 张素材内容解析） |
| `02_素材/` | `kf_01~03.jpg`（544×960 竖版首帧）、门头实拍、剪映素材库 BGM 留档 |
| `03_分镜/` | 分镜表、`qa/` 抽帧拼图与 16k 音轨 |
| `04_切片视频/` | `shot_01~03.mp4`（ComfyUI 产物） |
| `05_ComfyUI工作流/` | `shots.json`（唯一数据源）、API 工作流、试跑记录（生成脚本统一为 `pipeline/build_workflows.py`） |
| `06_剪映工程/` | 剪辑需求、请求与工程状态、`字幕表.json` |
| `07_交付/` | 最终成片、`_过程稿/`、质检报告 |

## 复现命令
```bash
P="/d/video/视频项目/002_顺风顺水_洗浴哲学小段子"
# 1) 由 shots.json 生成三段 API 工作流（--i2v 走门店实拍首帧）
python /d/video/pipeline/build_workflows.py --shots "$P/05_ComfyUI工作流/shots.json" --i2v
# 2) 首帧图先 stage 到 ComfyUI input/，再逐段串行提交（显存只够一次一条）
for n in kf_01 kf_02 kf_03; do python /d/video/pipeline/bridge.py stage "$P/02_素材/$n.jpg"; done
for i in 01 02 03; do python /d/video/pipeline/bridge.py run \
  "$P/05_ComfyUI工作流/wf_h3_i2v_shot_${i}_api.json" --out "$P/04_切片视频" --timeout 5400; done
# 3) 剪映按 06_剪映工程/剪辑需求_001.md 拼接并导出「无字幕干净画面」
# 4) 本地收尾：按 ASR 实测时间烧 6 条字幕、片尾淡出、720×1280 修正、电平校准
python /d/video/pipeline/local_finish.py \
  "$P/07_交付/_过程稿/clean_no_subtitle.mp4" \
  "$P/06_剪映工程/字幕表.json" \
  "$P/07_交付/final_顺风顺水_洗浴哲学_720P.mp4" \
  --fade-start 29.0 --fade-duration 0.5 --gain=-2.5dB --fontsize 44 --boxalpha 0.45
```

## 关键参数
544×960 / 24fps / **243 帧（17k+5 网格，10.125s）** / 6 步 turbo LoRA / res_multistep /
H3 int8 FL2VA + qwen3vl nvfp4 + 视频/音频双 VAE；台词写进提示词原生出声，生成阶段无 BGM。
剪映成片每段裁 0–10.0s，10.0s / 20.0s 各 0.2s 叠化，合计 30.0s。

> 字幕排版与片尾淡出由 `pipeline/local_finish.py` 负责（v1/v2 已合并，沿用 001 项目验证过的混合兜底：
> 剪映负责剪辑，本地负责字幕与片尾）。字幕时间按 ASR 实测语音排，不照抄 `audio_prompt` 的预定时间（H3 约晚 1.1s）。
