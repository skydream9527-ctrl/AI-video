---
name: ai-video-production
description: 将真实门店照片和宣传重点转为单条或批量短视频，涵盖企划、角色、分镜、本地 ComfyUI、ffmpeg 成片渲染、可选的剪映精修与成片验收。用于门店宣传制作与已有项目续跑。
---

# 门店短视频制作

在 AI-video 根目录工作。先识别门店、批次、集及当前阶段，检查已有记录。若用户只要求企划或审阅，到需求边界停止。

新批量项目使用 `python pipeline/aiv.py`，命令及交付边界见 [批量命令](references/批量命令.md)。写入前读状态，三次确认分别绑定门店、企划和试片。只有用户确认当前版本后才记录审批。

## 生产顺序

1. [门店分析](references/01_门店分析.md)　用 store 导入，review 复核。
2. [创意策划](references/02_创意策划.md)　先读 brief 和已确认场景，再查灵感库，按目标数量的 1.5～2 倍提出创意。
3. [剧本创作](references/03_剧本创作.md)　每条先写人物为什么来、遇到什么阻碍、如何由体验改变想法、最后记住什么。
4. [角色设计](references/04_角色设计.md)　角色 ID 在门店内稳定。
5. [分镜设计](references/05_分镜设计.md)　按顺序写目的、画面、景别、机位、动作、视线和转场。
6. [首帧生成](references/06_首帧生成.md)　firstframe 出候选，Agent 逐镜看图后 pick。
7. [视频生成](references/07_视频生成.md)　Windows 自检后按批次或指定集生成。看原片和变速片，核对画面和声音。含 h3_action 的集逐镜用 review-shot 留下复核依据。
8. [剪辑与成片](references/08_剪映剪辑.md)　run --stage edit 按变速后实测音频排时间线，用 ffmpeg 渲染并验收正式成片。剪映只做可选精修。
9. [质量验收](references/09_质量验收.md)　技术检查覆盖规格、声轨、峰值、字幕时序、转场。
10. [异常处理](references/10_异常处理.md)　退出码 5 查 state.json 失败镜头。

## 审批和恢复

- 三次用户确认依次为门店事实、整批企划及试片成片。保存确认对应的版本。分镜和首帧由 Agent 检查，用户另有要求时交给用户。
- 以 campaign_plan.json 确定选片，以 episode.json 维护剧本及 overrides。shots.json 和 story_cards.json 由编译器管理。运行状态查 state.json、质检 JSON 与 runs。
- 模板和速度按视频选择。既有案例的人物、行业、门头顺序和时长仅适用于对应案例。禁止把店名交给生成模型绘制，使用实拍或文字轨。
- 旧 shots 项目按仓库 README 中的兼容命令执行。旧参考资料只用于历史复盘。
- 交付汇报区分已通过、等待复核、媒体缺失及已交付。列出失败原因和下一步。
