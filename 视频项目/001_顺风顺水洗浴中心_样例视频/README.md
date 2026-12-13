# 顺风顺水洗浴中心 · 样例视频

30 秒竖版宣传样片：**2 个 15 秒片段（ComfyUI / MiniMax H3 文生视频）→ 剪映剪辑成片**。

## 目录约定
`D:/video/视频项目/` 下**每个子文件夹代表一条视频**，本项目是 `001_顺风顺水洗浴中心_样例视频`；
`002_顺风顺水_洗浴哲学小段子`、`003_顺风顺水_按摩解压小段子` 是同骨架的后续项目，新增视频复制骨架即可。

| 目录 | 内容 |
|---|---|
| `01_需求与脚本/` | 需求 brief、口播脚本 |
| `02_素材/` | BGM、首帧图等外部素材 |
| `03_分镜/` | 分镜表、抽帧质检图 |
| `04_切片视频/` | shot_01.mp4 / shot_02.mp4（ComfyUI 产物） |
| `05_ComfyUI工作流/` | `shots.json`（唯一数据源）、生成的 API 工作流、试跑记录（生成脚本已统一到 `pipeline/build_workflows.py`） |
| `06_剪映工程/` | 剪辑需求、剪映工程状态、`字幕表.json`、过程稿 |
| `07_交付/` | 最终成片 |
| `_弃用/` | 不合格重跑稿 |

## 复现命令
```bash
P="/d/video/视频项目/001_顺风顺水洗浴中心_样例视频"
# 1) 由 shots.json 生成两段 API 工作流（统一入口在 pipeline/）
python /d/video/pipeline/build_workflows.py --shots "$P/05_ComfyUI工作流/shots.json"
# 2) 逐段提交 ComfyUI（需 8188 服务在线；两段不能并行，显存只够一次一条）
python /d/video/pipeline/bridge.py run "$P/05_ComfyUI工作流/wf_h3_t2v_shot_01_api.json" --out "$P/04_切片视频" --timeout 5400
python /d/video/pipeline/bridge.py run "$P/05_ComfyUI工作流/wf_h3_t2v_shot_02_api.json" --out "$P/04_切片视频" --timeout 5400
# 3) 素材交给剪映，按 06_剪映工程/剪辑需求_001.md 制作并导出
# 4) 本地收尾：在剪映导出的「无字幕干净画面」上烧字幕、片尾淡出、720x1280 修正与电平校准
python /d/video/pipeline/local_finish.py "<干净画面.mp4>" "$P/06_剪映工程/字幕表.json" "$P/07_交付/final_顺风顺水_样例_720P.mp4"
```

> 字幕排版与片尾淡出由 `pipeline/local_finish.py` 负责（剪映 Agent 两轮返修都没做对，改为可控的本地兜底），
> 字幕内容来自 `06_剪映工程/字幕表.json`；拼接、叠化、BGM、原声仍由剪映完成。详见 `07_交付/质检报告.md`。

## 关键参数
544×960 / 24fps / **362 帧（17k+5 网格，15.083s）** / 6 步 turbo LoRA / res_multistep。
H3 int8 FL2VA + qwen3vl nvfp4 + 视频/音频双 VAE；台词写进提示词原生出声，生成阶段无 BGM。
