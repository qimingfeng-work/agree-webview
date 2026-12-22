# agree · Chromium M138 适配 patch

本目录是 agree 面向 **Chromium M138（138.0.7204.310）** 的移植 patch 集，
与 `patches/m119/` **并行、互不混用**：M119 patch 的上下文在 M138 源码树上
已大面积失配（实测 `git apply --check` 只有 `004.callback_java` 一个能过），
所以 M138 重新生成了一套。

## 与 M119 版的差异（为什么不能直接套 M119 patch）

| 项 | M119 | M138 | 影响 |
|---|---|---|---|
| `GlueApiHelperForO.java` | 存在 | **已删除**（M133+ 清理了 API 26 以前的 helper） | M119 patch 里针对它的 3 个 hunk 无对应文件 |
| glue 文件数 | 46 | 58 | 新增 `ApiImplementationLogger`、`ProfileStore`、`SharedStatics`、`WebViewCachedFlags` 等 |
| `WebViewChromium.setWebViewClient` | 直接传 `client` | 多了 `mAwContents.onWebViewClientUpdated(client)` + `ApiImplementationLogger.logWebViewClientImplementation(client)` | 两处形参都是 `android.webkit.WebViewClient`，与 `agree.webkit.WebViewClient` 不兼容 → M138 要额外注释掉 |
| `WebViewChromium.setTextClassifier` | `TextClassifier` 形参 | 同名同签名，但 agree `WebViewProvider` 接口是 `Object` | 同 M119 的修复方式：形参改 `Object` + 强转 |
| `VERSION_CODES` 常量 | 只到 `S`(31) | 新增 `TIRAMISU`(33)、`VANILLA_ICE_CREAM`(35)、`BAKLAVA`(36) | 全部换整数字面量；否则 API 24 的 android.jar 编译失败 |
| `WebViewChromiumAwInit` 暗色模式 | `BuildInfo.isAtLeastT() ? CompatChanges… : targetsAtLeastT()` | `(SDK_INT >= 33) ? CompatChanges… : targetSdkVersion >= 33` | 降级为 `targetSdkVersion >= 33`，去掉 `CompatChanges` import |
| `SharedWebViewContentsClientAdapter.onPageCommitVisible` | `ApiHelperForM.onPageCommitVisible(...)` | 已是直接调用 | M119 patch 的 `006` 在该文件上的 hunk 已不需要 |
| `support_library` boundary 接口 | `WebViewClientBoundaryInterface` 等 8 个 | 13 个（新增 `WebViewBuilderBoundaryInterface` 等 5 个），且新增文件也 `import android.webkit.WebView` | 需要一并改名并补 `webkit_glue_java` dep |
| `WebViewDelegate` 初始 API | `WebViewChromiumFactoryProviderForO` 起 | 只到 `ForOMR1` 起有 `create(WebViewDelegate)`；`ForO` 也还在 | 改名范围覆盖 `ForT` |
| `android_webview/java` 下的 `res_webkit` | 无 | 无（agree 仓库自带 `java/res_webkit`，拷到 `android_webview/java/`） | M138 的 `android_webview/BUILD.gn` 已有「agree 定制」的 4 个资源 target？否 → 仍需 `m138` 方案 |

## 文件清单

| 文件 | 覆盖内容 |
|---|---|
| `001.java_port.patch` | **66 个 Java 文件**：`android.webkit.*` → `agree.webkit.*` 改名、`WebViewDelegate` → `WebViewDelegateWrapper`、`VERSION_CODES` 整数字面量（含 33/35/36）、`CompatChanges` 降级、agree 定制（WebSettings 默认值 / `MyDrawFnAccess` / `InternalAccessAdapter` 转发 / 宿主 packageInfo / `MyDrawFunctor` 初始化 / 注释 `R.onResourcesLoaded`）、M138 新增的 2 处类型不兼容修复（`onWebViewClientUpdated` 注释掉、`setTextClassifier(Object)`） |
| `002.build_gn.patch` | **7 个文件**：`android_webview/BUILD.gn`（`agree_draw_fn_native` source_set + `remove_uncalled_jni=false`）、`glue/BUILD.gn`、`support_library/BUILD.gn`、`support_library/boundary_interfaces/BUILD.gn`、`support_library/callback/BUILD.gn`（均加 `//android_webview/agree:webkit_glue_java` dep）、`build/android/gyp/dist_aar.py` + `build/config/android/rules.gni`（`--abi-mapping` 双 ABI 单 AAR） |

> 说明：M119 的 `003/004/005/006` 四个补丁在 M138 里已并入 `001`/`002`，不再单独存在：
> - `003`（boundary_interfaces dep）→ `002` 里 `boundary_interfaces/BUILD.gn` 的 hunk
> - `004`（callback dep）→ `002` 里 `callback/BUILD.gn` 的 hunk
> - `005`（`WebViewDelegateWrapper` import）→ 改名步骤里直接 `import android.webkit.WebViewDelegateWrapper;`
> - `006`（glue javac 修复）→ 并入 `001`（`setTextClassifier(Object)`、去掉 autofill `@Override`）
>
> 应用 `001` 后，**draw_fn 的 native 实现**仍由 `002.build_gn.patch` 的 `agree_draw_fn_native` 编译；
> 但 `agree` 仓库整体必须拷到 `src/android_webview/agree/`（不是只拷 Java 目录），
> 因为 `draw_functor.cc` 的 `#include` 写死了 `"android_webview/agree/java/src/draw_fn/xxx.h"`。
> 资源 `java/res_webkit/{layout,menu}` 拷到 `src/android_webview/java/`。

## 为什么 M138 只要两个 patch（而 M119 要六个）

M119 的 6 个 patch 是按「生成时的修改批次」拆的，M138 合并成两个是因为整份是重新生成的：

| M119 patch | 拆分的理由 | M138 里的位置 |
|---|---|---|
| `001.java_port.patch` (64 files) | Java 改名 + 语义改动 | `m138/001.java_port.patch`（66 files） |
| `002.build_gn.patch` (5 files) | BUILD.gn / dist_aar.py / rules.gni | `m138/002.build_gn.patch`（7 files） |
| `003.boundary_interfaces.BUILD.gn.patch` | 后续构建才发现的 glue dep 缺失 | 并入 `002` 的 `boundary_interfaces/BUILD.gn` hunk |
| `004.callback_java.BUILD.gn.patch` | 同上，曾漏固化 | 并入 `002` 的 `callback/BUILD.gn` hunk |
| `005.webview_delegate_wrapper_import.patch` | 001 漏了 import，事后补 | 改名步骤里直接产出 `import android.webkit.WebViewDelegateWrapper;` |
| `006.glue_javac.patch` | 编译 glue 时才暴露的 javac 错 | 并入 `001`（`setTextClassifier(Object)`、去 autofill `@Override`） |

**「两个」不等于「只能两个」**：M138 不是照搬 M119 的六段式，而是把「同一批语义改造」
重新生成成 001（Java 源码面）和 002（构建配置面）两摊。要拆回六个文件在技术上也行
（按路径把 001/002 切分即可），只是没有必要——它们必须一起应用，拆开只会多出
「只应用了一部分」的失败模式。

**M138 少了两个 M119 文件**（不是漏掉，是 M138 树里已不存在）：
- `GlueApiHelperForO.java`（M133+ 删了 API 26 前的 helper；M119 里给它改了 3 个 hunk）
- `DrawFunctor.java`（M119 里只加了一行 `//TODO replace with sdk` 注释，无功能改动；M138 不再改它）

**M138 多了四个 M119 没有的文件**（138 新增且也引用 `android.webkit.*`，必须一起改名）：
`ApiImplementationLogger`、`WebViewBuilderBoundaryInterface`、
`SupportLibWebViewBuilderAdapter`、`SupportLibWebSettingsNoOpAdapter`。

## 应用方法

```bash
cd /path/to/chromium138/src

# 1. 确认处于干净的 M138 源码树
git status --short          # 应为空（只允许 untracked 的 android_webview/agree/ 等）

# 2. 布局：agree 仓库 -> android_webview/agree/，资源 -> android_webview/java/
rm -rf android_webview/agree && mkdir -p android_webview/agree
cp -r /path/to/agree-webview/{BUILD.gn,java,AndroidManifest.xml,proguard.flags} \
      android_webview/agree/
cp -r /path/to/agree-webview/java/res_webkit/* android_webview/java/

# 3. 依次应用
git apply --check /path/to/agree-webview/patches/m138/001.java_port.patch
git apply         /path/to/agree-webview/patches/m138/001.java_port.patch

git apply --check /path/to/agree-webview/patches/m138/002.build_gn.patch
git apply         /path/to/agree-webview/patches/m138/002.build_gn.patch
```

验证应用结果：应当 **73 个文件变更**（66 Java + 5 GN + dist_aar.py + rules.gni），
约 +529 / −426 行（`git diff --shortstat`）。

## 已知限制

- `WebViewChromiumFactoryProviderForO.java`（M138 只有 `ForOMR1` 之后的版本带 `WebViewDelegate` 参数；
  `ForO` 是 `public static WebViewChromiumFactoryProvider create()` 无参），改的只是它的 `create`/构造签名。
- M138 的 `android_webview/BUILD.gn` 里 **没有** M119 `002` 补丁那段「资源 target（agree_webui...）」——
  M138 的 `android_webview/java/res` 已由上游 `resources` target 管，agree 自己那三个资源 target
  由仓库根 `BUILD.gn` 的 `webkit_glue_resources` 提供（不重复加）。
- `remove_uncalled_jni=false` 这次只关了 `libwebviewchromium_tmpl` 的那一处；M138 的其它 shared_library
  不受影响。
