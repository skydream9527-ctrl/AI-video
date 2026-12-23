# AI-video 协作入口

- 生产任务先读 [唯一主 Skill](skills/ai-video-production/SKILL.md)，从 [批量命令](skills/ai-video-production/references/批量命令.md) 找对应步骤，再按阶段加载资料。接续开发先查 [开发清单](开发计划与进度.md)。
- Mac 适合看图、规划、编译和离线测试。Windows 生产前运行 `python pipeline/bridge.py check`，核对 ComfyUI、模型、ffmpeg（含 libass）和字幕字体。正式成片由 ffmpeg 渲染，剪映只用于可选的人工精修。单台 GPU 串行，同一集同时只由一台机器写入。
- 门店事实写 store_profile.json，角色写 cast_bible.json，企划写 campaign_plan.json，剧本和修复写 episode.json。跨门店灵感在 library/，改写后才进入 creative_pool.json。编译产物由工具生成，运行结果由 state.json、runs 和验收清单记录。旧项目直接用 shots.json 的路径仍保留。
- 生产确认点为门店事实、总企划和试片。用户已明确确认的同一版本可直接记录。首帧由 Agent 检查，切换用户打开的其他剪映草稿前须获授权。不得虚构批准或替用户发布。
- 故障先检查状态、日志和已提交任务，避免重复提交。只重做受影响的镜头。保留原图和历史交付，不在正式项目上做破坏性测试。
- 修改后运行 `python -m unittest discover -s tests`。更新技能后重建和校验分发包。实机结论要附实跑证据，模拟结果单列。
