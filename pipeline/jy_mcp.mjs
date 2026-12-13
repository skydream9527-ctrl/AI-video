#!/usr/bin/env node
// 剪映 MCP 直连客户端（单次工具调用）。
// 用法: node jy_mcp.mjs <toolName> '<JSON arguments 或 @json文件>' [timeoutSeconds]
// runtime 路径由 jy_runtime.mjs 自动发现，可用环境变量 JIANYING_MCP_SERVER 覆盖。
import { readFileSync } from 'node:fs';
import { createClient } from './jy_runtime.mjs';

const tool = process.argv[2];
if (!tool) {
  console.error('usage: node jy_mcp.mjs <tool> [@jsonFile|<json>] [timeoutSeconds]');
  process.exit(2);
}
const raw = process.argv[3] || '{}';
const args = raw.startsWith('@')
  ? JSON.parse(readFileSync(raw.slice(1), 'utf8'))
  : JSON.parse(raw);
const timeoutMs = Number(process.argv[4] || 90) * 1000;

const client = createClient({ timeoutMs });
try {
  await client.handshake();
  const result = await client.callTool(tool, args);
  console.log(JSON.stringify(result, null, 2));
  process.exit(0);
} catch (err) {
  console.error('ERROR: ' + err.message);
  process.exit(1);
} finally {
  client.kill();
}
