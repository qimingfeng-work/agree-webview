# M159 基线构建（patches/ 两个 patch + 单 out 双 ABI）

面向 **Chromium 159.0.8154.112**、Android 10 API 29（`default_min_sdk_version=29`，内核 `.note.android.ident=0x1d`）。
本文件是 M159 的基线与验收清单；通用流程（sync、assets、资源 AAR）见 SKILL.md 主体。
M138 的旧 patch 已从仓库移除，下文的「M138」仅作差异对照。

## patch 集与预期结果

- `patches/001.java_port.patch`：**65 个 Java 文件**（+429 / −387）
  - 包名替换 `android.webkit.*` → `agree.webkit.*`（按 agree 仓库 `java/src/agree/webkit/` 的类名清单，只换有 agree 对应物的类）
  - `WebViewDelegate` → `android.webkit.WebViewDelegateWrapper`（glue 层）
  - `Build.VERSION_CODES.*` → 整数字面量（26/27/28/29/30/31/33/35/36 等）
  - `CompatChanges`（API 31+）降级为 `targetSdkVersion >= 33`
  - agree 定制：`WebViewChromium`（WebSettings 默认值、`MyDrawFnAccess`、`InternalAccessAdapter` 转发）、
    `WebViewChromiumAwInit`（`MyDrawFunctor` 初始化、`R.onResourcesLoaded` 注释）、
    `WebViewChromiumFactoryProvider`（宿主 packageInfo 查法）
  - M159 专属：见下表「M159 适配要点」
- `patches/002.build_gn.patch`：**7 个文件**（+93 / −9）
  - `android_webview/BUILD.gn`：`source_set("agree_draw_fn_native")` + `remove_uncalled_jni = false`
  - `glue/BUILD.gn`、`support_library/BUILD.gn`、`support_library/boundary_interfaces/BUILD.gn`、`support_library/callback/BUILD.gn`：加 `//android_webview/agree:webkit_glue_java` dep
  - `build/android/gyp/dist_aar.py` + `build/config/android/rules.gni`：`--abi-mapping`（双 ABI 单 AAR）
- 两个 patch 合计 **72 个文件**（65 Java + 5 GN + `dist_aar.py` + `rules.gni`），+522 / −396 行

## 与 M138 patch 的差异（为什么 M138 的两个 patch 直接套不上）

M159 重构了 glue 与 draw_fn 原生层，M138 的 001 大量 hunk 失配、002 锚点失效：

| 差异点 | M138 | M159 |
|---|---|---|
| `WebViewChromiumAwInit` | 本地 `startChromium` / `initPlatSupportLibrary` 流程 | 上游删掉旧方法，改 `StartupController.triggerAndWaitForChromiumStarted(StartupCallSite)` + `SharedStatics` / `ProfileStore`，整文件重写（~152 行） |
| 上游 `WebViewDelegate` | 改 `WebViewDelegateWrapper` 即可 | 多个上游接口收 `android.webkit.WebViewDelegate`，agree 侧只有 Wrapper → `AconfigFlaggedApiDelegate.isNativeWebViewZygoteEnabled(delegate)` 直接 `false`；`getSelectionActionMenuClient()` → `null`；`getStartupTimestamps()` 上游无此方法 → `startupTimestamps = null` |
| `AwContents` | `mAwContents` | 改名 `AwWebContent`；`setTextClassifier(TextClassifier)`、`createPrintDocumentAdapter(String)` |
| draw fn 函数表 | `AconfigFlaggedApiDelegate`/自有 factory | `StartupDelegateImpl.getDrawFnFunctionTable()` → `MyDrawFunctor`；`WebViewChromium/*` 保留 `MyDrawFnAccess` + 自有 draw functor factory |
| `setTextClassifier` | `Object` 形参 + 强转 | 保留 `Object` 形参（agree `WebViewProvider` 接口），内部 `mAwWebContent.setTextClassifier((TextClassifier) textClassifier)` |
| `CompatQuirks` | 用 `WebSettings.ENABLE_USER_AGENT_REDUCTION` 等常量 | agree 副本无这些常量 → 对应 quirk 直接 `true` |
| draw_fn 原生层 | Skia/Vulkan API 迁移（`CreateSkiaVulkanMemoryAllocator` 等） | `base/android/build_info.h` → `base/android/android_info.h` + `android_info::sdk_int()`；static `unique_ptr` 改裸指针（`-Werror,-Wexit-time-destructors`）；`base::DoNothingAs` → `base::DoNothing()`；`gpu::CreateSkiaVulkanMemoryAllocator` 删除 → `device_queue_->GetSkiaVkMemoryAllocator()`；末尾必须 `DEFINE_JNI(MyDrawFunctor)` |
| build_config | 字段在顶层（含 `dependency_zips` / `extra_package_names`） | 拆成 `webview_aar.build_config.json`（dex/assets）、`.res.build_config.json`（`dependency_zips` + `dependency_zip_overlays`，是未编译 `*.res.sources` 清单）、`.rtxt.build_config.json`；无 `extra_package_names` |
| 编译/打包工具 | build-tools 36.0.0 / android-36 | build-tools 37.0.0 / **android-37.2**；compile_resources 用 CIPD aapt2（SDK 的 aapt2 不认 `-Othroughput`） |

## M159 适配要点（均已并入 001 / 002 / 仓库源码）

- `WebViewChromiumAwInit` 重写为 `StartupController` / `StartupCallSite` 版本
- `StartupDelegateImpl` / `FactoryStartupTimings` / `WebViewContentsClientAdapter` / `SharedWebViewContentsClientAdapter`
  的 `WebViewDelegate` 字段/构造参数改为 `WebViewDelegateWrapper`
- `WebViewContentsClientAdapter` / `SharedWebViewContentsClientAdapter` import 换 `agree.webkit.*`；
  `SupportLibWebChromeClientAdapter`（support_library/callback）import 换 `agree.webkit.*`
- `WebViewChromiumFactoryProvider.initialize(WebViewDelegateWrapper)`；`WebViewChromiumFactoryProviderForQ/R/S/T` 构造参数 Wrapper
- `WebViewChromium.setTextClassifier(Object)` + 强转；`createPrintDocumentAdapter` 走 `mAwWebContent`
- `GlueApiHelperForQ` / `PacProcessorImpl` / `SafeBrowsingResponseAdapter` / `TracingControllerAdapter` /
  `WebViewRenderProcessAdapter` / `WebViewRenderProcessClientAdapter` / `WebkitToSharedGlueConverter`：
  去掉 `@RequiresApi(N)` 与多余 `import android.os.Build`；`WebkitToSharedGlueConverter` 补 `import android.os.Looper`
- agree Java 层修 3 个 unchecked 警告（`WebViewDelegateWrapper` / `UrlInterceptRegistry` / `WebViewFactory`），
  否则 `--warnings-as-errors` 编译失败
- `draw_fn` 原生层（`java/src/draw_fn/`，不属于 001）：见上表最后一行

## 验收分三层

1. **gn gen**：`PATH=/usr/local/bin:$PATH ./buildtools/linux64/gn gen out/Default --args='target_os="android" target_cpu="arm64" is_debug=false is_official_build=true chrome_pgo_phase=0 use_gio=false clang_use_default_sample_profile=false'`
   - 必须加 `clang_use_default_sample_profile=false`（M138 起）：否则 ninja 报 `afdo.prof missing`
   - `agree/BUILD.gn` 的 `copy_snapshot_blob` 必须依赖 `//v8:run_mksnapshot_default`（M159 仓库已带）
   - 用 `./buildtools/linux64/gn`；PATH 放 `/usr/local/bin` 确保 python3 是 3.11
   - 成功输出：`Done. Made 92310 targets from 4799 files in 19923ms`
2. **javac**：7 个 target 全过（见 SKILL.md 步骤 2）
3. **ninja 全量**：`android_webview/agree:webview_aar`（M159 实测 **111,849** edge；8 核/15 GB 上 `-j10`
   有效构建约 24 小时，两次 ThinLTO 链接各 5.5–6 小时，`ld.lld` 峰值 RSS ~13 GB）
4. **打包后验收**（M159 实测值）：assets **330** 项（324 个 `stored-locales`，含 `snapshot_blob_64.bin` + `snapshot_blob_32.bin`）；
   R.txt **2982** 行（array/layout **73** 条）；四个辅助 AAR 的 res = 446/348/355/346 项、R.txt = 896/81/45/61 行；
   主 AAR **303 MB**（317,288,021 B，含 assets），压缩版 **157 MB**；`.note.android.ident` = `0x1d`(29)

## M159 实测过的坑

- **`MyDrawFunctor` 注解包**：仍是 `org.jni_zero.*`（M138 起）；仓库 `BUILD.gn` dep 用 `//third_party/jni_zero:jni_zero_java`
- **构建时的 `awk`/grep 统计**：构建日志 append，重跑后旧错误仍在，别用 `grep -c 'error:'` 直接判失败
- **`make_res_aars.py` 在 M159 上 KeyError**：用 `make_res_aars_m159.py` 包装脚本（物化 `*.res.sources` → zip）
- **compile_resources 的 zips**：`*.res.sources` → `obj/<dir>/<name>.resources.zip`（优先 `*.compiled.resources.zip`）；
  overlays 必须传；aapt2 用 `third_party/android_build_tools/aapt2/cipd/aapt2`
- **不能在已 patch 的树上重复 `git apply`**：`git checkout -- .` 回干净树；`android_webview/agree/` 是 untracked，需手动 `rm -rf`
- **sync 缺 node_modules / esbuild**：`gclient sync --nohooks`；`cipd ensure -root third_party/esbuild ...`（走代理）
- **sync 后空仓库**：M159 sync 实测有 8 个 dep 仓库为空，单独 `git checkout -f FETCH_HEAD` 补齐

## 目录布局（两处拷贝）

1. 仓库整体 → `src/android_webview/agree/`（`BUILD.gn`、`java/`、`AndroidManifest.xml`、`proguard.flags`）
   - `draw_functor.cc` 的 `#include` 写死 `"android_webview/agree/java/src/draw_fn/xxx.h"`，JNI 头写死 `"android_webview/agree/draw_fn_impl_jni_headers/MyDrawFunctor_jni.h"`
   - 仓库的 `java/src/org/chromium/android_webview/ProductConfig.java` / `org/chromium/build/BuildConfig.java` 会被一起拷过去：`webkit_glue_java` 的 sources 显式列了它们
2. `java/res_webkit/` → `src/android_webview/java/`（`layout/js_prompt.xml`、`layout/webview_find.xml`、`menu/webview_find.xml`）

## 与旧版不同的两个点（别照抄旧方案）

- **不用 `//android_webview:webkit_glue_java` 这个 label**：agree target 在 `//android_webview/agree:webkit_glue_java`。deps 都按 `//android_webview/agree:` 写。
- **skia dep 用 `//skia`**：不是 `//third_party/skia`。

## 已修编译问题清单（M159 实测，均已并入 001/002/仓库源码）

| # | 症状 | 修复 |
|---|---|---|
| 1 | `WebViewChromiumFactoryProvider.java:356 invalid method declaration` / `:1132 class, interface, enum expected` | 冲突块残留多余 `}`；按括号深度核对结构，别只改报错行 |
| 2 | `StartupDelegateImpl.java:160: incompatible types: WebViewDelegateWrapper cannot be converted to WebViewDelegate` | `shouldForceNativeSandboxedServices()` 改 `return false;`，删 `AconfigFlaggedApiDelegate` import |
| 3 | `WebViewContentsClientAdapter.java:161/491: agree.webkit.WebView cannot be converted to android.webkit.*` | support_library 侧 `SupportLibWebChromeClientAdapter` import 改 `agree.webkit.*`；两张 adapter 的 import 整份改名 |
| 4 | `AconfigFlaggedApiDelegate.isNativeWebViewZygoteEnabled(WebViewDelegate)` 类型不兼容 | 直接 `false`；`getSelectionActionMenuClient()` → `null`；`getStartupTimestamps()` → 无此方法 |
| 5 | `setTextClassifier` @Override 失败 | 形参改 `Object` + 强转 `(TextClassifier)`，调 `mAwWebContent.setTextClassifier(...)` |
| 6 | `boundary_interface_java` / `callback_java` / `glue_java` 缺 `agree.webkit.*` | 各自 BUILD.gn dep 加 `webkit_glue_java`（002） |
| 7 | `afdo.prof missing` | args 加 `clang_use_default_sample_profile=false` |
| 8 | `TypeError: %i format: a real number is required, not dict` | PATH 前置 `/usr/local/bin`（python3.11） |
| 9 | `gn gen` 报 `snapshot_blob.bin is listed as an input ... not generated by any dependencies` | `agree/BUILD.gn` 的 `copy_snapshot_blob` 加 `//v8:run_mksnapshot_default` |
| 10 | `overlays_manager.cc: base/android/build_info.h file not found` | 改 `#include "base/android/android_info.h"`，`base::android::android_info::sdk_int()` / `SDK_VERSION_S` |
| 11 | `draw_functor.cc: -Wexit-time-destructors`（static unique_ptr） | 改裸指针 + `.release()` / `new` |
| 12 | `draw_functor.cc: no member named 'DoNothingAs'` | 改 `base::DoNothing()` + `#include "base/functional/callback_helpers.h"` |
| 13 | `draw_functor.cc: no member named 'CreateSkiaVulkanMemoryAllocator'` | 改 `device_queue_->GetSkiaVkMemoryAllocator()` |
| 14 | `YouForgotToCallMacro_DEFINE_JNI_MyDrawFunctor` / `JNI_MyDrawFunctor_*` unused function | 文件末尾（namespace 外）加 `DEFINE_JNI(MyDrawFunctor)` |
| 15 | 编译到 `devtools-frontend/node_modules/@types/filesystem` 缺失 | `gclient sync --nohooks` |
| 16 | 编译到 `devtools-frontend/src/third_party/esbuild/esbuild` 缺失 | `cipd ensure -root third_party/esbuild -ensure-file <file>`（`infra/3pp/tools/esbuild/linux-amd64 version:3@0.28.2.chromium.2`，走代理） |
| 17 | `compile_resources.py` KeyError / `uncompiled XML` / `attr/colorControlActivated not found` / `unknown option '-Othroughput'` | 见 SKILL.md 步骤 5（映射 res.sources + overlays + CIPD aapt2） |
