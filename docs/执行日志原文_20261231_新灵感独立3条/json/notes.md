JSON 文件命名前缀 ep_01 / ep_02 / ep_03 对应三集。
- `*_run.json` / `*_console.log`：bridge.run_project 的 runlog 记录（含每次生成 seed、generation_sec、prompt_id 和听写文本）。
- `*_state.json`：项目 state.json，记录各镜 H3 尝试历史、selected_seed 和 speed 变速与听写结论。
- `*.asr.json`：原速（shot_XX）与变速后（fast_XX）的听写结果，字幕时间轴以 fast 为准。
- `*.visual.json`：21 份逐镜画面复核回执（绑定原片与变速片哈希）。
- `*_final_verify.md` / `final_request.json`：ffmpeg 正式成片渲染的逐项验收报告与请求参数。
- `*_delivery.json` / `*_质检报告.md`：07_交付 打包回执与质检报告。
- `production_stats.json`：汇总的生成耗时、倍率、验收结论与全部非 OK（WARN）项。
- `strips/`：三集正式成片所有字幕（含尾卡）的 2 倍放大验收条带，供不下载 mp4 的机器直接看图复核。
