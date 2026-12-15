#!/usr/bin/env node
// 轮询剪映 export_video 直到导出终态。
// 用法: node jy_export.mjs <requestJson> [maxSeconds]
// 退出码：0 到达终态；1 调用/进程错误；2 达到 deadline 仍未终态（供自动化判别）。
import { readFileSync } from 'node:fs';
import { createClient } from './jy_runtime.mjs';

const reqPath = process.argv[2];
if (!reqPath) {
  console.error('usage: node jy_export.mjs <requestJson> [maxSeconds]');
  process.exit(2);
}
const req = JSON.parse(readFileSync(reqPath, 'utf8'));
const maxSeconds = Number(process.argv[3] || 300);

const client = createClient({ timeoutMs: 30000 });
const sleep = ms => new Promise(r => setTimeout(r, ms));

try {
  await client.handshake();
  const deadline = Date.now() + maxSeconds * 1000;
  let last = '';
  // 迭代上限按 deadline 与最小轮询间隔(1s)推导，不再用固定 200 次截断长导出
  const maxIters = Math.ceil(maxSeconds) + 10;
  for (let i = 0; i < maxIters && Date.now() < deadline; i++) {
    const sc = await client.callTool('export_video', req);
    const line =
      `status=${sc.status || '?'} phase=${sc.phase || '?'} progress=${sc.progress ?? '?'} terminal=${sc.terminal}`.slice(0, 400);
    if (line !== last || i % 10 === 0) {
      console.log(`[${new Date().toLocaleTimeString()}] ${line}`);
      last = line;
    }
    if (sc.terminal || ['completed', 'failed', 'error', 'cancelled'].includes(sc.status)) {
      console.log('FINAL: ' + JSON.stringify(sc, null, 2).slice(0, 8000));
      process.exit(0);
    }
    const hb = sc.heartbeat || {};
    if (hb.arguments) Object.assign(req, hb.arguments);
    await sleep(Math.max(1000, Math.min(hb.pollAfterMs || 3000, 8000)));
  }
  console.error('STOP: deadline reached');
  process.exit(2);
} catch (err) {
  console.error('ERROR: ' + err.message);
  process.exit(1);
} finally {
  client.kill();
}
