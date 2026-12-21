#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ep_01 r01 手动桥接：目标工程已由 open_project 打开并 bind 后，把 r01 需求作为续轮 submit_task 提交。

场景：confirm-switch 拿到的是切换问询而非 ready 回执，session 丢了 pending_switch 且未记 projectId；
用户已确认切换草稿，工程也已打开，此处按 SKILL 规范用 submit_task 续接，不调用 create_and_submit_task 重建。
"""
import sys
from pathlib import Path

sys.path.insert(0, 'D:/video/pipeline')
import jy_flow  # noqa: E402

REQ = Path('D:/video/stores/顺风顺水休闲洗浴/campaigns/202612_动物来客5条/'
           'episodes/ep_01_动物园小猫·隔着栏杆闻到热水/06_剪映工程/rounds/r01_request.json')


def main():
    req = jy_flow.load_request(REQ)
    session = jy_flow.load_session(req)
    if not session.get('projectId'):
        raise SystemExit('[resume] 未绑定 projectId，先跑 jy_flow.py bind')
    prompt, files = jy_flow._prompt_and_files(req)
    rid, res = jy_flow._submit_followup(req, session, prompt, files)
    jy_flow.summarize(res)
    jy_flow._finish(req, session, rid, res, 540, 'edit')


if __name__ == '__main__':
    main()
