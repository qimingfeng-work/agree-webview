#!/usr/bin/env node
/**
 * cdp_eval.js — 通过 Chrome DevTools Protocol 在设备 WebView 里执行 JS 并打印结果。
 *
 * 用法:
 *   node cdp_eval.js <webSocketDebuggerUrl> <js-expression>
 *
 * 例:
 *   node cdp_eval.js "ws://127.0.0.1:9555/devtools/page/XXX" \
 *     "document.title"
 *
 * 依赖: npm i ws   （在脚本所在目录执行一次）
 *
 * 前置:
 *   PID=$(adb -s <dev> shell "pidof <pkg>" | tr -d '\r ')
 *   adb -s <dev> forward tcp:9555 localabstract:webview_devtools_remote_$PID
 *   curl -s http://127.0.0.1:9555/json    # 取 webSocketDebuggerUrl
 */
const WebSocket = require('ws');

const [, , wsUrl, expr] = process.argv;
if (!wsUrl || !expr) {
  console.error('usage: node cdp_eval.js <webSocketDebuggerUrl> <js-expression>');
  process.exit(2);
}

// 不要传 origin 选项：Chromium 119 的 CDP 会拒绝带 Origin 头的握手。
const ws = new WebSocket(wsUrl);
let id = 0;
const send = (method, params) => ws.send(JSON.stringify({ id: ++id, method, params }));

ws.on('open', () => send('Runtime.enable'));

ws.on('message', (data) => {
  const msg = JSON.parse(data.toString());
  if (msg.id === 1) {                       // Runtime.enable 的响应到了，再求值
    send('Runtime.evaluate', {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    return;
  }
  if (msg.id === 2) {
    if (msg.error) { console.error('CDP error:', JSON.stringify(msg.error)); process.exit(1); }
    const v = msg.result && msg.result.result ? msg.result.result.value : msg.result;
    console.log(typeof v === 'string' ? v : JSON.stringify(v, null, 2));
    ws.close();
    process.exit(0);
  }
});

ws.on('error', (e) => { console.error('ws error:', e.message); process.exit(1); });
setTimeout(() => { console.error('timeout'); process.exit(1); }, 20000);
