#!/usr/bin/env node
// 跟踪剪映 MCP 任务直到终态。
// 用法: node jy_follow.mjs <taskId> [kind] [cursor] [maxSeconds]
// 退出码：0 到达终态；1 调用/进程错误；2 达到 deadline 仍未终态（供自动化判别）。
import { createClient } from './jy_runtime.mjs';

const taskId = process.argv[2];
const kind = process.argv[3] || 'editor';
let cursor = Number(process.argv[4] || 1);
const maxSeconds = Number(process.argv[5] || 600);
if (!taskId) {
  console.error('usage: node jy_follow.mjs <taskId> [kind] [cursor] [maxSeconds]');
  process.exit(2);
}

const client = createClient({ timeoutMs: 30000 });
const sleep = ms => new Promise(r => setTimeout(r, ms));

try {
  await client.handshake();
  const deadline = Date.now() + maxSeconds * 1000;
  let last = '';
  // 迭代上限按 deadline 与最小轮询间隔(1s)推导，不再用固定 400 次让 maxSeconds 形同虚设
  const maxIters = Math.ceil(maxSeconds) + 10;
  for (let i = 0; i < maxIters && Date.now() < deadline; i++) {
    const sc = await client.callTool('get_task', { kind, taskId, cursor });
    const events = (sc.events || [])
      .map(e => `${e.status || ''}:${e.message || ''}`)
      .join(' | ');
    const line =
      `status=${sc.status || '?'} terminal=${sc.terminal} cursor=${sc.cursor ?? cursor} ${events}`.slice(0, 900);
    if (line !== last || i % 15 === 0) {
      console.log(`[${new Date().toLocaleTimeString()}] ${line}`);
      last = line;
    }
    if (sc.terminal || ['completed', 'failed', 'error', 'cancelled'].includes(sc.status)) {
      console.log('FINAL: ' + JSON.stringify(sc, null, 2).slice(0, 6000));
      process.exit(0);
    }
    if (sc.nextAction || sc.manualAction || sc.cardPresentation || sc.browserAction) {
      console.log(
        'ACTION REQUIRED: ' +
          JSON.stringify(
            {
              nextAction: sc.nextAction,
              manualAction: sc.manualAction,
              cardPresentation: sc.cardPresentation,
              browserAction: sc.browserAction,
            },
            null,
            2,
          ).slice(0, 6000),
      );
    }
    const hb = sc.heartbeat || {};
    cursor =
      (hb.arguments && hb.arguments.cursor) || (sc.cursor != null ? sc.cursor : cursor + 1);
    await sleep(Math.max(1000, Math.min(hb.pollAfterMs || 2000, 10000)));
  }
  console.error('STOP: deadline or iteration limit reached, last cursor=' + cursor);
  process.exit(2);
} catch (err) {
  console.error('ERROR: ' + err.message);
  process.exit(1);
} finally {
  client.kill();
}
