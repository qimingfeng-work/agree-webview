# agree · Chromium M159 适配 patch

本目录是 agree 面向 **Chromium M159（159.0.8154.112）** 的移植 patch 集。

> 本仓库只保留 M159 版本。M138 的 2 个旧 patch（以及更早 M119 的 6 个 patch）已在 M159 移植完成后删除
> （需要时从 git 历史取回）。

## 与 M138 版的差异（M159 的 patch 是重新生成的，不是 M138 的延续）

| 项 | M138 | M159 | 影响 |
|---|---|---|---|
| `WebViewChromiumAwInit` | 本地 `startChromium` / `initPlatSupportLibrary` | 上游删除旧方法，改 `StartupController.triggerAndWaitForChromiumStarted(StartupCallSite)` + `SharedStatics` / `ProfileStore` | 整文件重写（约 152 行） |
| 上游 `WebViewDelegate` | 改名 `WebViewDelegateWrapper` 即可 | 多个上游接口收 `android.webkit.WebViewDelegate`，agree 侧只有 `WebViewDelegateWrapper` → 必须降级 | `AconfigFlaggedApiDelegate.isNativeWebViewZygoteEnabled` → 直接 `false`；`getSelectionActionMenuClient()` → `null`；`getStartupTimestamps()` 上游已无此方法 → `startupTimestamps = null` |
| `AwContents` | `mAwContents` | 改名 `AwWebContent`（含 `setTextClassifier(TextClassifier)`、`createPrintDocumentAdapter(String)`） | glue 里所有 `mAwContents` 调用改 `mAwWebContent` |
| `setTextClassifier` | `Object` 形参 + 强转 | 保留 `Object`（agree `WebViewProvider` 接口），内部 `mAwWebContent.setTextClassifier((TextClassifier) textClassifier)` | 同 M138 修法 |
| draw fn 函数表 | `AconfigFlaggedApiDelegate`/自有 factory | `StartupDelegateImpl.getDrawFnFunctionTable()` → `MyDrawFunctor`；`WebViewChromium/*` 保留 `MyDrawFnAccess` + 自有 draw functor factory | — |
| `CompatQuirks` | 用 `WebSettings.ENABLE_USER_AGENT_REDUCTION` 等常量 | agree 副本里无这些常量 | 对应 quirk 直接 `true` |
| `WebViewChromiumFactoryProviderForQ/R/S/T` | 构造参数 Wrapper | 同（保留 M159 体） | — |
| `GlueApiHelperForQ` 等 helper | 有 `@RequiresApi` | 删 `@RequiresApi(N)` / 多余 `import android.os.Build`；`WebkitToSharedGlueConverter` 补 `import android.os.Looper` | — |
| draw_fn 原生层（不在 001 内，随 `android_webview/agree/` 拷入） | Skia/Vulkan API 迁移 | `android_info.h` + `android_info::sdk_int()`；static 裸指针（`-Werror,-Wexit-time-destructors`）；`base::DoNothing()`；`device_queue_->GetSkiaVkMemoryAllocator()`；末尾 `DEFINE_JNI(MyDrawFunctor)` | — |

## 文件清单

| 文件 | 覆盖内容 |
|---|---|
| `001.java_port.patch` | **65 个 Java 文件**（+429 / −387）：`android.webkit.*` → `agree.webkit.*` 改名、`WebViewDelegate` → `WebViewDelegateWrapper`、`VERSION_CODES` 整数字面量、`CompatChanges` 降级、agree 定制（WebSettings 默认值 / `MyDrawFnAccess` / `InternalAccessAdapter` 转发 / 宿主 packageInfo / `MyDrawFunctor` 初始化 / 注释 `R.onResourcesLoaded`）、M159 专属修复（`WebViewChromiumAwInit` 重写、`StartupDelegateImpl`/`FactoryStartupTimings`、`setTextClassifier(Object)`、`createPrintDocumentAdapter` 走 `mAwWebContent`、`CompatQuirks` 降级、agree Java 层 3 个 unchecked 警告修复） |
| `002.build_gn.patch` | **7 个文件**（+93 / −9）：`android_webview/BUILD.gn`（`agree_draw_fn_native` source_set + `remove_uncalled_jni=false`）、`glue/BUILD.gn`、`support_library/BUILD.gn`、`support_library/boundary_interfaces/BUILD.gn`、`support_library/callback/BUILD.gn`（均加 `//android_webview/agree:webkit_glue_java` dep）、`build/android/gyp/dist_aar.py` + `build/config/android/rules.gni`（`--abi-mapping` 双 ABI 单 AAR） |

> 更早的 M119 六个旧 patch（`001~006`）已在 M138 并入 `001`/`002`：
> - `003`（boundary_interfaces dep）→ `002` 里 `boundary_interfaces/BUILD.gn` 的 hunk
> - `004`（callback dep）→ `002` 里 `callback/BUILD.gn` 的 hunk
> - `005`（`WebViewDelegateWrapper` import）→ 改名步骤里直接 `import android.webkit.WebViewDelegateWrapper;`
> - `006`（glue javac 修复）→ 并入 `001`（`setTextClassifier(Object)`、去掉 autofill `@Override`）
>
> 应用 `001` 后，**draw_fn 的 native 实现**仍由 `002.build_gn.patch` 的 `agree_draw_fn_native` 编译；
> 但 `agree` 仓库整体必须拷到 `src/android_webview/agree/`（不是只拷 Java 目录），
> 因为 `draw_functor.cc` 的 `#include` 写死了 `"android_webview/agree/java/src/draw_fn/xxx.h"`。
> 资源 `java/res_webkit/{layout,menu}` 拷到 `src/android_webview/java/`。

## 为什么仍然只要两个 patch

patch 按「同一批语义改造」重新生成成两个面：001（Java 源码面）和 002（构建配置面）。
它们必须一起应用；拆得更细只会多出「只应用了一部分」的失败模式。

M159 与 M138 的文件面变化：
- 少了 M138 的一些 hunk（上游重构后不再存在，如 `onWebViewClientUpdated` 注释、`WebViewChromiumAwInit` 旧流程）
- 多了 M159 专属修复（见上表及 001 清单）
- Java 文件 66→65：M159 少了 `DrawGLFunctor`、`GlueApiHelperFor{OMR1,P}`、`WebViewChromiumFactoryProviderFor{O,OMR1,P}`
  6 个，新增 `FactoryStartupTimings`、`StartupDelegateImpl`、`WebChromeClientBoundaryInterface`、
  `SupportLibWebChromeClientAdapter`、`SupportLibHeaderInterceptorAdapter` 5 个

## 应用方法

```bash
cd /path/to/chromium159/src

# 1. 确认处于干净的 M159 源码树
git status --short          # 应为空（只允许 untracked 的 android_webview/agree/ 等）

# 2. 布局：agree 仓库 -> android_webview/agree/，资源 -> android_webview/java/
rm -rf android_webview/agree && mkdir -p android_webview/agree
cp -r /path/to/agree-webview/{BUILD.gn,java,AndroidManifest.xml,proguard.flags} \
      android_webview/agree/
cp -r /path/to/agree-webview/java/res_webkit/* android_webview/java/

# 3. 依次应用
git apply --check /path/to/agree-webview/patches/001.java_port.patch
git apply         /path/to/agree-webview/patches/001.java_port.patch

git apply --check /path/to/agree-webview/patches/002.build_gn.patch
git apply         /path/to/agree-webview/patches/002.build_gn.patch
```

验证应用结果：应当 **72 个文件变更**（65 Java + 5 GN + dist_aar.py + rules.gni），
约 +522 / −396 行（`git diff --shortstat`）。

## 已知限制

- `WebViewChromiumFactoryProviderForO.java`（只有 `ForOMR1` 之后的版本带 `WebViewDelegate` 参数；
  `ForO` 是无参 `create()`），改的只是 `create`/构造签名。
- M159 的 `android_webview/BUILD.gn` 里没有额外的 agree 资源 target；agree 自己的三个资源 target
  由仓库根 `BUILD.gn` 的 `webkit_glue_resources` 提供。
- `remove_uncalled_jni=false` 这次只关了 `libwebviewchromium_tmpl` 的那一处。
- 打包链（第 9 章）在 M159 有变化（build_config 拆分 / `*.res.sources` 映射 / CIPD aapt2 /
  `make_res_aars_m159.py`），见 `docs/BUILD-MANUAL-M159.md` 与 `skills/references/baseline-build.md`。
