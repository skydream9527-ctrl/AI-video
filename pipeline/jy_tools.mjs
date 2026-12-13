#!/usr/bin/env node
// 查看剪映 MCP 工具清单与输入 schema（替代 _work 下的一次性探查脚本）。
// 用法:
//   node jy_tools.mjs                 列出全部工具名与简介
//   node jy_tools.mjs <toolName>      打印指定工具的 inputSchema
import { createClient } from './jy_runtime.mjs';

const want = process.argv[2];
const client = createClient({ timeoutMs: 30000 });

try {
  await client.handshake();
  const tools = await client.listTools();
  if (!want) {
    for (const t of tools) {
      console.log(t.name + ' :: ' + (t.description || '').slice(0, 160).replace(/\n/g, ' '));
    }
  } else {
    const t = tools.find(x => x.name === want);
    if (!t) {
      console.error(`工具不存在: ${want}`);
      process.exit(1);
    }
    console.log(JSON.stringify(t.inputSchema || {}, null, 2));
  }
} catch (err) {
  console.error('ERROR: ' + err.message);
  process.exit(1);
} finally {
  client.kill();
}
