#!/usr/bin/env node
// 剪映 MCP 公共客户端：runtime 自动发现 + JSON-RPC 生命周期管理。
// 被 jy_mcp.mjs / jy_follow.mjs / jy_export.mjs 复用，不再各自硬编码 server 路径。
//
// runtime 解析优先级：
//   1. 环境变量 JIANYING_MCP_SERVER（显式指定 server.mjs，便于回退旧版）
//   2. %LOCALAPPDATA%/JianyingHubMCP/runtime-builds/ 下按修改时间最新且含 server.mjs 的目录
import { spawn } from 'node:child_process';
import { existsSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';

export function resolveServerPath() {
  const override = process.env.JIANYING_MCP_SERVER;
  if (override && existsSync(override)) return override;

  const root = join(process.env.LOCALAPPDATA || '', 'JianyingHubMCP', 'runtime-builds');
  if (!existsSync(root)) {
    throw new Error(`剪映 runtime-builds 目录不存在: ${root}（先完整启动一次剪映客户端）`);
  }
  const builds = readdirSync(root)
    .map(name => {
      const dir = join(root, name);
      return { dir, mtime: statSync(dir).mtimeMs };
    })
    .filter(b => existsSync(join(b.dir, 'server.mjs')))
    .sort((a, b) => b.mtime - a.mtime);
  if (!builds.length) {
    throw new Error(`${root} 下没有任何含 server.mjs 的 runtime（剪映可能未正确安装）`);
  }
  return join(builds[0].dir, 'server.mjs');
}

function unpack(res) {
  let sc = res?.structuredContent;
  if (!sc || (!('status' in sc) && !('cursor' in sc))) {
    try {
      sc = JSON.parse(res.content[0].text);
    } catch {
      /* 非结构化文本时保留原 res */
    }
  }
  return sc || res || {};
}

export function createClient({ timeoutMs = 90000 } = {}) {
  const server = resolveServerPath();
  const child = spawn(process.execPath, [server, '--standalone'], {
    stdio: ['pipe', 'pipe', 'pipe'],
  });

  let buf = '';
  let seq = 1;
  const pending = new Map();
  const stderrTail = [];
  let exited = null;

  function failAll(err) {
    for (const resolver of pending.values()) resolver({ __error: err });
    pending.clear();
  }

  child.on('error', err => failAll(new Error(`MCP 子进程启动失败: ${err.message}`)));
  child.on('exit', (code, signal) => {
    exited = { code, signal };
    failAll(new Error(
      `MCP 子进程提前退出 code=${code} signal=${signal}; ` +
      `stderr 尾部: ${stderrTail.join(' | ').slice(-500)}`,
    ));
  });
  child.stderr.on('data', d => {
    const s = d.toString();
    process.stderr.write('[mcp] ' + s.slice(0, 300));
    stderrTail.push(s);
    if (stderrTail.length > 20) stderrTail.shift();
  });
  child.stdout.on('data', d => {
    buf += d.toString();
    let i;
    while ((i = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line) continue;
      let j;
      try {
        j = JSON.parse(line);
      } catch {
        continue;
      }
      // 应答服务端 JSON-RIC ping（不应答可能被判定客户端失活）
      if (j.method === 'ping' && j.id != null) {
        send({ jsonrpc: '2.0', id: j.id, result: {} });
        continue;
      }
      if (j.id != null && pending.has(j.id)) {
        pending.get(j.id)(j);
        pending.delete(j.id);
      }
    }
  });

  function send(obj) {
    child.stdin.write(JSON.stringify(obj) + '\n');
  }

  function handshake() {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('initialize 握手超时（15s）')), 15000);
      pending.set(1, j => {
        clearTimeout(timer);
        if (j.__error) return reject(j.__error);
        if (j.error) return reject(new Error(JSON.stringify(j.error)));
        send({ jsonrpc: '2.0', method: 'notifications/initialized' });
        resolve();
      });
      send({
        jsonrpc: '2.0',
        id: 1,
        method: 'initialize',
        params: {
          protocolVersion: '2024-11-05',
          capabilities: {},
          clientInfo: { name: 'workbuddy-video', version: '2.0' },
        },
      });
    });
  }

  function rpc(method, params) {
    return new Promise((resolve, reject) => {
      const id = ++seq;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`${method} 超过 ${timeoutMs}ms 未响应`));
      }, timeoutMs);
      pending.set(id, j => {
        clearTimeout(timer);
        if (j.__error) return reject(j.__error);
        if (j.error) return reject(new Error(JSON.stringify(j.error)));
        resolve(j.result);
      });
      send({ jsonrpc: '2.0', id, method, params: params || {} });
    });
  }

  function callTool(name, args) {
    return rpc('tools/call', { name, arguments: args || {} }).then(unpack);
  }

  function listTools() {
    return rpc('tools/list', {}).then(r => r.tools || []);
  }

  function kill() {
    try {
      child.kill();
    } catch {
      /* 进程已退出 */
    }
  }

  return {
    server,
    handshake,
    callTool,
    listTools,
    kill,
    get exited() {
      return exited;
    },
  };
}
