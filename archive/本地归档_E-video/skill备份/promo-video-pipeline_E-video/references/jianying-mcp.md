# 剪映专业版 MCP：链路、回执与对策

剪辑由剪映内置的剪辑 Agent 执行；宿主只负责提交要求、跟随心跳、导出和核对。草稿文件已加密，不能绕过 Agent 读写。

## 工具链路（`kind="editor"`）

| 环节 | 工具 | 关键参数 | 说明 |
|---|---|---|---|
| 查状态 | `get_jianying_state` | `kind` | `ready` 工程就绪、`agentReady` / `agentSessionReady` 会话就绪；当前 `projectId`、`timelineId` |
| 找工程 | `list_projects` | `query`、`pageSize` | 返回 `project_id`、`draft_name`、`updated_at_iso` |
| 新建并制作 | `create_and_submit_task` | `kind`、`requestId`、`hostConversationId`、`prompt`、`attachments[{path,name}]`、`name` | 打开工程、导入素材、提交给 Agent |
| 续做 / 修改 | `get_agent_sessions` → `submit_task` | 前者取 `context.contextVersion` 和 `boundAgentSessionId`；后者带 `projectId`、`requestId`、`agentSessionId`、`contextVersion`、`hostConversationId`、`prompt`、可选 `attachments` | 必须交回**同一个绑定会话**；`contextVersion` 每轮都会变，每次重新取 |
| 查进度 | `get_task` | `kind`、`taskId`、`cursor`（来自上一条回执的 heartbeat） | **不要带 `waitSeconds`**，会被拒：`Invalid scene arguments` |
| 导出 | `export_video` | `projectId`、`requestId`、`confirmed`、`title`、`directory`、`resolution`、`format`、`frameRate` | 1080P / MP4 / 24；返回 heartbeat → 继续调 `export_video` 直到 `terminal`，产物在 `artifacts[]`、`videoPath` |
| 取消 | `cancel_task` | `kind`、`taskId`、`confirmed` | 仅在用户明确要求时 |

以上均已封装在 `scripts/jianying_flow.py`（`state / list / new / followup / bind / poll / export`）。

## 回执里要看什么

- `status`：`completed` / `not_submitted` / …；`terminal`：是否结束；`outcome`：`unverified` 表示剪映自己也没核实。
- `events[]`：`cursor` + `message`，是 Agent 的操作流水（「添加素材」「删除转场」「更新片段的开始时间和结束时间」…），用它判断它**实际做了什么**。
- `lastMessage`：Agent 的文字回复。**只能当线索，不能当结论**。
- `steps[]`：工具步骤标题；`context.messages[]`：会话消息。
- `projectId` / `timelineId` / `projectName`：工程绑定信息，记入 `jianying_state.json`。
- `cardPresentation`：需要用户处理的卡片（登录、积分等）。原生 MCP 通道会显示；桥接通道要转告用户去剪映里处理。
- `heartbeat`：`{tool, arguments, pollAfterMs}`，按它继续调用直到 `terminal`。
- `error` / `code`：例如 `editor_request_id_conflict`（请求编号已用于其它输入）——换一个新的 requestId 再提交，不会重复执行。

## 提示词写法

**首轮**用 `assets/剪辑需求模板.md`。要点：素材取用范围精确到 0.1 秒；转场把类型写死；字幕逐条给时间和原文；片尾用附件纯黑图片盖住；写明「不要添加本说明之外的元素」。

**后续轮次**（`followup`）：

1. 一轮只提一件事或一组强相关的事，写明「其它内容不要动」。
2. 附上导出核对的证据：哪一秒、什么现象（例：「15.70、15.75 秒这两帧在淡出之后又出现了原始画面」）。
3. 需要精确效果时给确定做法：具体时间点、具体素材、放在哪条轨道。需要纯色画面时**自己提供图片附件**，不让它去素材库找。
4. 要求它回复改动后的结构（片段起止、转场类型与时长），方便和导出结果对照。

## Agent 的已知毛病与对策（全部实测）

| 毛病 | 表现 | 对策 |
|---|---|---|
| 一轮只做一部分 | 首轮只拼了素材和转场，字幕、音乐没做 | 导出核对后把缺的项写成补充要求再提交 |
| 回复与实际不符 | 回复「已改为叠化」，导出是闪黑；回复「已恢复叠化」，导出是马赛克 | **必须导出核对**（`video_qa.py cuts` + 看帧） |
| 转场类型默认不对 | 不指明时给闪黑 | 写明「叠化（交叉溶解，不经过黑场）」 |
| 片尾淡出盖不住最后几帧 | 淡出到黑后，片段结束前 2–3 帧又露出原始画面；裁帧、加动画、加「黑场」都没解决 | 用**纯黑图片附件**放叠加轨道，从淡出结束盖到时间线结尾（一次成功） |
| 从素材库找的「黑场」不纯 | 带颗粒的灰色横版素材，上下有黑边 | 自己提供 `black_1080x1944.png` |
| 改一处带坏另一处 | 修片尾时把 11 秒的叠化改成了闪黑 / 马赛克 | 每轮导出后 `video_qa.py diff` 对比上一版，范围外的差异就是回归 |
| 多个转场一起删了重加 | 一次操作里「删除转场」×5、「添加转场」×4 | 补充要求里写「只改 X 处，其它不要动」，并逐处核对 |
| requestId 重复被拒 | `not_submitted` + `editor_request_id_conflict` | 用新编号；脚本自动递增 |
| 字幕字号自由发挥 | 单行大字号裁掉首尾汉字；要求「缩小」反而放大 | 给**绝对数值 36** + 每行 ≤8 汉字 + 左右 ≥80px；先做 2 条校准轮导出核对，通过后再补齐全量；字幕表用「第一行/第二行」三列 |
| 擅自配音 / 把原声静音 | 对白明明已随视频生成，Agent 仍调「智能配音」或压低原声 | 需求里明确禁止 TTS / 朗读 / 变声 / 静音，并写「对白已在主视频原声里」；导出后转写音轨核对 |
| BGM 加多段或换曲 | 每个镜头一段音乐，风格跳变 | 写死「只 1 条素材、0–90s 连续、不分段不换曲」；生成阶段 `no background music` |

## 导出后的固定核对清单

见 `SKILL.md` 步骤 6。要点：衔接处亮度（无黑场）、片尾逐帧（淡出后不回亮）、字幕逐字、`diff` 无范围外差异、规格与音轨。
