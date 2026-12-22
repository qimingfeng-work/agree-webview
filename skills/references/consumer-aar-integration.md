# 消费端集成：把重建的 AAR 换进 App 并装机验证

用户说「我重新编译了 AAR，导入工程编译验证」时用这份。构建侧流程见本技能正文，本文只讲消费端。

## 第 0 步：先确认 App 引用的到底是哪份 AAR

App 的 `libs/` 里可能躺着**旧 AAR**，而新产物在另一个目录。不核对就编译验证 = 白跑一轮，还会得出「修了但没效果」的错误结论。

```bash
ls -la <app>/libs/          # mtime / size
ls -la <new-aar-dir>/
```

identity 用 `.so` 的 **build-id** 判定（比文件名/大小可靠，重编必然变）：

```bash
READELF=$(ls ~/Library/Android/sdk/ndk/*/toolchains/llvm/prebuilt/darwin-*/bin/llvm-readelf | head -1)
unzip -o -q <aar> "jni/*/libwebviewchromium.so" -d /tmp/x
"$READELF" -n /tmp/x/jni/arm64-v8a/libwebviewchromium.so | grep -A1 "Build ID"
```

把新旧 build-id / size / md5 列个表，确认差异是真实的。

## 第 1 步：替换 AAR 与依赖声明

- 主 AAR + 4 个辅助资源 AAR 一起换（辅助 AAR 的 manifest package 仍是 `org.chromium.*`，文件名常带 `-res-`）。
- **别漏 `compileOnly`**：消费端常有模块用 `compileOnly(name: '...', ext: 'aar')` 只引编译期类（如 `lib_common` 的 JSUtil 直接操作 WebView 类型）。只改 `implementation` 会漏，编译期才暴露。

## 第 2 步：内核包改名的 import 涟漪

内核 API 包改名（如 `org.chromium.android_crwebview.webkit.*` → `agree.webkit.*`）会波及消费端全部 import。

- **用「旧前缀 → 新前缀」的整串 `sed` 单遍替换（锚定父包，不要逐段拼）**：包名改名的全部命中都是同一对前缀，一次替换天然不会把新前缀再替换一遍。踩过的失败做法是"先替换 `org.chromium.android_crwebview` → `agree`，再替换 `android.webkit` → `webkit`"——两段各自都对，连起来产出 `agree.webkit.webkit` 双份段。逐段替换在拼接边界上必然出错，而整串替换在语义上就是对的。
- **替换后必须实际读一个文件确认结果，不能凭命令"成功"下结论**：`sed` 退出码 0 只说明命令跑完，不说明结果对。抽查一个改动文件的 import 块 + grep 可疑双份段（`webkit.webkit`、`agree.agree`）是最低成本的双重确认；本次是读了文件才发现要回退重做。
- 替换后 grep **两种形式**：点号 `org.chromium.android_crwebview.webkit` 与斜杠 `org/chromium/android_crwebview/webkit`（javadoc/字符串里可能有）。
- 再 grep 可疑双份段：`webkit.webkit`、`agree.agree`。
- 全量编译，让编译器找出漏改处。

## 第 3 步：确认 APK 真的打包了新 .so

`assembleDebug` 全绿 ≠ 新 .so 进去了——输入没变时任务全 UP-TO-DATE。

```bash
unzip -o -q <apk> "lib/armeabi-v7a/libwebviewchromium.so" -d /tmp/apkso
"$READELF" -n /tmp/apkso/lib/armeabi-v7a/libwebviewchromium.so | grep -A1 "Build ID"
# 必须等于新 AAR 的 build-id
```

## 第 3.5 步：先分清崩溃属于 APK 还是内核 AAR

**重装一个新构建的 APK 不能规避内核崩溃**——内核 `libwebviewchromium.so` 来自 AAR，APK 版本
与它是两个独立交付物。实测：覆盖安装最新 APK 后崩溃**位置、时间间隔、线程完全一致**
（例：`DoCreate vulkan_surface_` 成功 → 数秒后 `CrashpadMain` → `am_proc_died`），
说明 Java 层与资源状态都不是变量，问题在内核 AAR。判定方法：

- **归因判据 = 换 APK 后崩溃是否变化。** 不变 → 内核层，去查 AAR 的渲染路径/设备 GPU 能力；
  变 → 才是 App 层（minSdk、abiFilters、初始化参数）。
- 反过来同样成立：**「APK 换了但崩溃一模一样」不构成「APK 没问题」的证明**，
  也不构成「资源没问题」的证明——它只把变量收敛到 AAR。
- 配合设备侧 GPU 能力读（`adb shell getprop | grep -iE 'gpu|vulkan|opengl'`）与
  同机系统 WebView A/B（见正文与 `references/min-sdk-and-platform-support.md`）。

## 第 4 步：装机验证

```bash
adb -s <dev> logcat -c
adb -s <dev> install -r <apk>
adb -s <dev> shell monkey -p <pkg> 1        # 或 am start 到真实启动 Activity
sleep 20
adb -s <dev> shell "ps -A | grep <pkg>$"    # 进程活着
adb -s <dev> logcat -d | grep -aE "Fatal signal|SIGTRAP|SIGSEGV|FATAL"
adb -s <dev> logcat -d | grep -a "cr_WVCFactoryProvider"   # Loaded version=... minSdkVersion=...
```

启动 Activity 用 `dumpsys package` 查，别猜名字。

## 第 5 步：用 CDP 读 DOM 判断是否真渲染

**截图白屏 ≠ 页面白屏**：多次出现截图全白而 DOM 完全正常（`readyState: complete`、几十万字符 HTML、body 有文本）。截图采集在自渲染内核上不可靠，判渲染用 DevTools 协议读 DOM。

```bash
PID=$(adb -s <dev> shell "pidof <pkg>" | tr -d '\r ')
adb -s <dev> forward tcp:9555 localabstract:webview_devtools_remote_$PID
curl -s http://127.0.0.1:9555/json        # 取 webSocketDebuggerUrl
node scripts/cdp_eval.js "<webSocketDebuggerUrl>" \
  "JSON.stringify({readyState:document.readyState,title:document.title,bodyLen:document.body?document.body.innerText.length:0,childCount:document.body?document.body.children.length:0,htmlLen:document.documentElement.outerHTML.length,visible:document.visibilityState})"
```

CDP 的坑：**不要发 Origin 头**（Chromium 119 拒绝带 Origin 的握手）；带空 Origin 的 curl/websocket-client 可能握手成功但收不到响应。用 `ws` 库 + 显式 `Runtime.enable` 再 `Runtime.evaluate` 最稳（脚本已封装）。

**CDP 的 `webSocketDebuggerUrl` 会随页面 reload 变化**：页面 reload 后旧的 WS 地址失效（`ECONNRESET` / 收不到响应）。每次排查前先 `curl -s http://127.0.0.1:9555/json` 取最新地址，别复用上一轮的。

**CDP 会话是单向的，一次 `Runtime.evaluate` 只回一个值**：把多个探测点合并进一个 JS 表达式（返回 `JSON.stringify({...})`），别为每个探测点新建一次 WS 连接。

**要重放脚本时用 `fetch + (0,eval)` 而不是注入 `<script>`**：注入脚本标签会触发页面的 CSP / 加载时序，且无法拿到返回值。在页面上下文里 `fetch` 脚本文本后 `(0,eval)(text)` 能拿到执行结果与异常，适合做「脚本本身能不能跑完」的判定。

## 已知运行期限制：prompt 通道 10240 字符截断

`JSBridge.exec` 借 `onJsPrompt` 通道传参，单条消息在 **10240 字符**处被截断 → `JSONException: Unterminated string at character 10240`，大 JSON（如 combo 配置）数据丢失。

- 与内核版本无关，换 AAR 不会修好。
- App 侧兜底（catch 里补 `confirmPromptOnFailure(result, e)`，见 references/runtime-js-dialog-chain.md 守卫 1 段）能避免白屏，但**数据已经丢了**——要彻底解决需在 JS 侧分片或改走异步通道。

该兜底应作为**独立提交**进各内核分支（系统 WebView 分支同样需要），别只留在换内核的分支上：`JsPromptResult` 的 `confirm/cancel` 语义与内核来源无关。
