# 运行期请求校验与「黑屏」：子资源缺 `x-requested-with`

Use when 换 agree 内核后页面黑屏/白屏、H5 容器挂载但 Vue/qiankun 未初始化、
或用户说「系统 WebView 分支正常、换了 agree 内核就不行」时。

## 机制：本地 HTTP 服务校验的是「每一个请求」，不只是主文档

ABC SDK 的离线页面由 App 内置的本地 HTTP 服务（`lib_httpserver` 模块）提供。该服务对**每个请求**
做来源校验（`VerificationException`）：

- 请求必须携带一个 `ServerRequestUtil.verifyRequest` 认可的 header，且其值**包含包名**；
- 同时 `User-Agent` 不能为空。

不满足 → 直接返回 84 字节的拒绝文本，请求根本到不了资源文件：

```
Your access request has been forbidden, and you have not used AgreeWebview to access
```

**主文档能过、子资源过不了**：主文档由 `loadUrl(url, headers)` 带上了 header，而
`<script src>` / `<link>` / `fetch` / `XHR` 这些**子资源请求不继承** `loadUrl` 的 headers。

- 系统 WebView 会为子资源自动补 `X-Requested-With`（Android WebView 的历史行为）→ 系统内核分支一切正常；
- agree M119 内核实测**不会**为子资源补这个 header。

> 内核侧为什么丢失这个行为未深究（推测与改包名后 AOSP 的自动补头逻辑未生效有关）。
> 结论只依赖实测：**agree 内核的子资源请求不带 `x-requested-with`**。

## 症状（与内核渲染无关）

- 页面容器挂上了（`<div id="micro_web_main_app">` 存在），但页面无任何内容；
- 微前端主应用没渲染任何内容 → 视觉上就是黑屏/白屏；
- 用 CDP `fetch()` 直接取 `index.js`：默认返回 84 字节拒绝文本；
  手动加 `x-requested-with: <包名>` 后返回正常 JS。

> 排查中常见的一个**误导性观测**：测全局对象得到 `Vue` / `microApp` / `qiankun` 全 `undefined`，
> 很容易据此判「脚本没执行」。**这不是故障证据**（原因见下文「症状分层」），别把它写进结论。

**这不是内核渲染 bug，别去查内核。** 内核日志（`draw_functor`、Vulkan surface 创建）可以完全正常，
进程也不崩 —— 崩溃/渲染链路的排查方向在这里全是死路。

## 诊断步骤

### 0. 先修掉「加载中断无重试」的放大效应

子资源被拦时页面停在半加载状态且**不会重试**：容器挂上了、入口 `index.js` 报 `err: null`（webpack 包体不会抛错），但入口的后续阶段全没执行。

**用 CDP 把脚本重新 fetch + `eval` 一遍，即可把页面从「半加载」恢复成完整状态**（这次会话里页面就是这么恢复的：`eval` 后 `#micro_web_main_app` 出现 `micro-main-body-container`，`__VUE__` / `__VUE_HMR_RUNTIME__` / `qiankunStarted` 全部存在）。恢复后再判断还剩哪一层没起来。

> 教训：排查早期看到 `err: null` + 容器空，容易误判成「脚本没执行」；实际是「只执行到一半，剩下的阶段再也不会自己跑」。

### 1. 定位到具体是哪个子资源被拦

```bash
PID=$(adb -s <dev> shell "pidof <pkg>" | tr -d '\r ')
adb -s <dev> forward tcp:9555 localabstract:webview_devtools_remote_$PID
curl -s http://127.0.0.1:9555/json      # 取 webSocketDebuggerUrl
node scripts/cdp_eval.js "<ws>" "
  fetch('http://127.0.0.1:<port>/node_modules/.../index.js')
    .then(r => r.text()).then(t => t.slice(0,120))
"
# 再带 header 取一次对比
```

判据：**带 header 能取到正常 JS、不带就是 84 字节拒绝文本** → 确认是请求校验拦截。

### 2. 判断「是不是只有部分子资源被拦」

- 导航类请求（`index.html`）由 `loadUrl(url, headers)` 发出，**必然带 header**，所以主文档总是正常；
- 被拦的是 `<script src>` / `<link>` / `fetch` / `XHR` 这类子资源。
- **拒绝是间歇性的、不是稳定复现**：主文档/同一子资源重取一次可能就返回完整内容（校验结果会随请求时序波动）。**别把一次拒绝当成稳定拦截，也别把一次成功当成问题不存在**——以「带 header 能取到完整 JS」作为判据，两边各取多次。

## 症状分层：黑屏 ≠ 内核渲染问题

**先看截图前的 DOM，别看截图**：截图全白/全黑在这类自渲染内核上不可靠（见 android-device-tooling 的截图坑），判渲染用 CDP 读 DOM。

容器已挂载但子应用没起来时，**全局对象判断是错的入口**：qiankun / Vue 微前端入口脚本把 `Vue` / `microApp` / `qiankun` 当**模块内 import 绑定**用，本来就不挂到 `window`。测全局对象会得到 `undefined`，但这不是故障证据。

正确的判据是读 DOM 与 webpack 运行状态：

```js
(()=>{
  const c=document.querySelector('#micro_web_main_app');
  return JSON.stringify({
    containerExists: !!c,
    containerHTML: c?.innerHTML.slice(0,200) || '',
    containerChildren: c?.children.length || 0,
    globals: Object.keys(window).filter(k=>/micro|vue|qiankun|app/i.test(k)).slice(0,20),
    hash: location.hash,
    scripts: Array.from(document.scripts).map(s=>s.src.split('/').pop())
  });
})()
```

`containerHTML` 里出现 `micro-main-body-container` + `#micro-container`、且 `globals` 含 `__VUE__` / `qiankunStarted` = **主应用与 qiankun 都已启动**，故障在子应用层（`#micro-container` 空、子应用入口没加载/没挂载），与内核渲染无关。

**再补两条读 DOM 时容易踩的判据**：

- **`document.body.children` 的顶层标签序列里出现多个 `<script>` / `<style>` 是正常的**（页面内联或注入），
  不要把 `bodyChildren=7` 这类计数当成异常；要看的是**关键容器节点的 innerHTML 长度**（空 vs 有内容）。
- **`document.querySelector('#app').innerHTML` 非空 ≠ 整个微前端起来了**。自研页面（非微前端）同样会有
  自己的 `#app` 并渲染内容（如登录页背景图 `TEClientFM/static/img/login/*.png`）。判「哪一层没起来」要
  对准故障现象对应的那个容器 id，别拿任意一个有内容的容器当作全链路正常的证据。

`containerChildren` 为 1 而内层容器空 = 子应用挂载失败。此时再查子应用入口（qiankun 的 `import()` / 脚本注入 / `fetch` / XHR 拦截），而不是查内核。

## 修复方向（方案 C 已实测可用；A/B 未落地）

| 方案 | 位置 | 代价 | 状态 |
|---|---|---|---|
| **C. 走 `file://`，绕开本地 HTTP 服务** | `manifest.json` 的 `launchPath` 保持**相对路径** | 零改动、立即生效 | **已实测通过**（见下） |
| A. App 侧给所有请求补 header | `shouldInterceptRequest` | 小 | 未验证 |
| B. 内核侧自动补 `X-Requested-With` | agree 内核源码 + 重编双 ABI | 数小时 | 未验证 |

**方案 C 是唯一被端到端验证过的修法**：`launchPath` 用相对路径时，`launchUrl = getWWWPath() + "/" + launchPath`
= `file:///.../files/www/workspace/TEClient/index.html`，页面直读本地文件，**完全不经过本地 HTTP 服务**，
校验链自然不参与。相对路径写法本就是 `launchPath` 的规范形式（写 `file://`/绝对路径会被拼成
`www/file:///...` 直接 not found，见 `abc-sdk-repo-recon` 的资源同步 references）。

**file:// 与 http:// 实测对照**（同一设备、同一份 H5 资源）：

| 观测项 | 本地 HTTP 服务 | file:// |
|---|---|---|
| 加载 URL | `http://127.0.0.1:<port>/node_modules/@agree/ab-micro-main/index.html#/ABX5` | `file:///.../files/www/workspace/TEClient/index.html` |
| `title` | 空 | 正常标题 |
| `document.readyState` | — | `complete` |
| 主文档体积 | 428 字节（只有容器） | 数十万字节（完整 DOM） |
| 容器内容 | 空 | 有实际页面节点（如登录页背景图） |
| JS 错误 | 大量 | 0 |
| 视觉 | 黑屏 | 正常渲染 |

> 用相对 `launchPath` 走 file:// 会**放弃本地 HTTP 服务能提供的能力**（如 `mobileTradePath` 之类的
> 运行时改写）。选方案前先确认该能力是否被业务依赖。

> ⚠️ 落地后必须按下面的「验证方法」复测，别只看源码改了就当修好了。

## 下载没开始时：把数据目录恢复到「从未同步过」

改完 `launchPath` 或清过数据后，新设备/清空的设备**可能压根不触发下载**：不弹「资源更新中」、
`du` 体积不动、App 直接退 Launcher。**判据是「有没有开始」，不是「下完没有」**——更新弹窗为 0 且
体积无增量 = 没触发；这与「下得慢」是两回事。

两个原因，按代价从低到高：

1. **资源更新开关没开**（`manifest.json` 内嵌 `preference`）→ 改工程源文件 + 卸载重装。
2. **开关开着，但设备 `launchPath` 是 http 地址**（手动 push 或资源包下发留下的副本）→ App 去加载
   http 页面而本地服务资源还没下 → 空白/退 Launcher，**与「资源没到位」表象完全相同**。

第 2 种的恢复动作不是改 `launchPath`（改它只会触发一轮资源更新再被覆盖），而是把数据目录恢复成
「从未同步过」的状态：

```bash
adb push <工程>/TestApp/src/main/assets/www/manifest.json $DATA/manifest.json  # 恢复规范 launchPath
adb shell rm -rf $DATA/workspace/<残缺目录>                                     # 清掉下载了一半的内容
adb shell run-as $PKG rm -rf /data/data/$PKG/files/mmkv                          # 清 isInstalled 标记（debug 包）
adb shell am force-stop $PKG && adb shell am start -n $PKG/<启动Activity>
```

**`isInstalled` 标记存在 MMKV**（`/data/data/<pkg>/files/mmkv`）：`WebAppActivity` 用「`isInstalled` 为假
或 `versionCode` 变化」决定要不要删 `www`/`apps` 并从 assets 重拷。标记在 → 即使 `www/manifest.json`
已被删也不重拷（`getManifest()` 只拼路径、不负责拷贝），表现为「manifest 删了也不回来」。

**下载真开始的判据**（三条同时出现）：日志 `拷贝apps` + 更新弹窗 > 0 + `du -sm $DATA` 增长。

**完整机制、启动入口 Activity、以及「干净复现」的标准动作**见 `abc-sdk-repo-recon` 的
`references/runtime-app-resource-sync.md`；资源下载的失败模式与并发限制见同 skill 的
`references/resource-download-concurrency.md`。

## 验证方法：`adb uninstall` + `pm install` 全新装，不要改设备副本

改设备 `files/www/manifest.json` 里的 `launchPath` **只是临时探针**——资源更新任务会把它改写回服务端下发的值
（实测被改写成 `http://127.0.0.1:53008/node_modules/@agree/ab-micro-main/index.html#/ABX5`），
且改完会触发一次资源更新、期间设备不可用。要判断「工程源文件本身是否已经正确」，必须干净复现：

```bash
PKG=<pkg>; APK=<path>
adb shell am force-stop $PKG
adb uninstall $PKG                                   # 必须卸载：-r 保留数据目录
adb shell rm -rf /storage/emulated/0/Android/data/$PKG  # 清残留（外部存储目录有时不被卸载清掉）
adb push $APK /data/local/tmp/t.apk
adb shell pm install -r /data/local/tmp/t.apk          # 大 APK 走 push+pm install 更稳（见 android-device-tooling）
adb logcat -c && adb shell am start -n $PKG/<启动Activity>
```

启动后先等首次资源同步跑完（`dumpsys window windows | grep -c '资源更新中'`，>0 = 还在更新），
**再**用 CDP 读 `location.href` / `title` / `document.readyState` 判断。资源同步机制与监控见
`abc-sdk-repo-recon` 的 `references/runtime-app-resource-sync.md`。

**这次干净复现要回答的问题**：工程内 `manifest.json` 的 `launchPath` 是相对路径时，首次安装后
页面是否**直接**走 file:// 并正常渲染。若服务端下发的资源包把 `launchPath` 改写成 http 地址，
问题只出现在「资源更新之后」——这正是区分「工程配置错」与「资源包下发错」的分水岭。

**干净安装的完成判据是「内核版本号出现在日志里」，不是「装上了 + 进程活着」**：

```bash
adb logcat -d | grep -aoE '119\.0\.[0-9.]+' | head -3   # 内核真加载了
adb shell pidof <pkg>                                      # 进程活着
dumpsys activity activities | grep mResumedActivity          # 前台是谁
adb logcat -d | grep '开始加载页面'                          # 页面 URL 指向哪条链路
```

四条都要读：**装上了 ≠ 内核加载了 ≠ Activity 在前台 ≠ 页面走对链路**。
`mResumedActivity` 退到 Launcher 但 `pidof` 有值、无 `Fatal signal`，不是崩溃——
常见原因是入口 Activity（权限页）跳完就 finish、主 Activity 没起来，或页面 URL 指向一条会失败的链路
（比如又被资源包改写成 http）。此时去查 `开始加载页面` 的 URL 与资源下载进度，别重复怀疑内核兼容性。

**别用「弹窗计数归零」判同步完成**：把「资源更新中」窗口数轮询到 0 等下去，会在下载仍然进行时
就超时退出，然后误判成「卡死」。判据换成数据目录的**增量**：

```bash
adb shell du -sm /storage/emulated/0/Android/data/$PKG    # 隔 N 分钟再取一次，涨了就是在推进
```

全量资源是数百 MB 量级、需要几十分钟，25 分钟没下完是常态不是故障；连续多次采样数值不变才是
真卡住。同时用 `dumpsys package $PKG | grep -E 'versionName|versionCode'` 与 `pm path $PKG` 记录
装的是哪个版本（`versionCode` / `versionName` 是唯一可靠标识，界面上看不出来）。

## 排除干扰项：eval / CSP / 严格模式

脚本包体常见几百处 `eval()`（webpack 的 dev 模式产物），排查时**不要**把它当成 CSP 拦截的证据：

- 先实测：`new Function('return 1+1')()` 与严格模式 `eval('1+1')` 是否被拒；
- 再读响应头确认有没有 `Content-Security-Policy`（本地服务通常没有）；
- 两者都正常 → eval 方向是死路，别再往 CSP 上花时间。

真正的判据是 **`err: null` + 容器空 + 全局对象 `undefined`** 这个组合：脚本跑完没报错，但入口的后续阶段（`mount()`、`starMicroApp()`）没执行到——不是 eval 被拦，是加载被中断后没有重试。

## 同机 A/B 对照，别跨设备比

换内核这类问题，**必须同一台设备、同一份 H5 资源、同一次安装流程做 A/B**：

1. 装系统 WebView 分支 → 跑通 → 记录 DOM 结果；
2. 覆盖装 agree 内核分支（`adb install -r`，**不要卸载**，保留数据与已下载资源）→ 跑 → 记录；
3. 对比两边的 `document.readyState` / `body.innerText` / **容器 innerHTML**（不要拿全局对象对比，见上文）。

同机同资源才能把变量收敛到「内核」。跨设备/跨网络会混入资源下载进度、网络可达性等无关变量
（资源同步机制见 `abc-sdk-repo-recon` 的 `references/runtime-app-resource-sync.md`）。
