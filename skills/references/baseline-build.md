# M138 基线构建（patches/ 两个 patch + 单 out 双 ABI）

面向 **Chromium 138.0.7204.310**、Android 8 API 26（`default_min_sdk_version=26`，内核 `.note.android.ident=0x1a`）。本文件是 M138 的基线与验收清单；
通用流程（sync、assets、资源 AAR）见 SKILL.md 主体。M119 的旧 patch 已从仓库移除，
下文的「M119」仅作差异对照。

## patch 集与预期结果

- `patches/001.java_port.patch`：**66 个 Java 文件**
  - 包名替换 `android.webkit.*` → `agree.webkit.*`（按 agree 仓库 `java/src/agree/webkit/` 的类名清单，只换有 agree 对应物的类）
  - `WebViewDelegate` → `android.webkit.WebViewDelegateWrapper`（glue 层 13 个文件，含 `WebViewChromiumFactoryProviderFor{O,OMR1,P,Q,R,S,T}`）
  - `Build.VERSION_CODES.{O,O_MR1,P,Q,R,S,TIRAMISU,VANILLA_ICE_CREAM,BAKLAVA}` → 整数字面量（26/27/28/29/30/31/33/35/36）
  - `CompatChanges`（API 31+）降级：`(SDK_INT >= 33) ? CompatChanges.isChangeEnabled(...) : targetSdkVersion >= 33` → `targetSdkVersion >= 33`，并删 `import android.app.compat.CompatChanges`
  - agree 定制：`WebViewChromium`（WebSettings 默认值、`MyDrawFnAccess`、`InternalAccessAdapter` 转发、注释掉 `onWebViewClientUpdated` + `ApiImplementationLogger` 两处）、`WebViewChromiumAwInit`（`MyDrawFunctor` 初始化、注释 `R.onResourcesLoaded`）、`WebViewChromiumFactoryProvider`（宿主 packageInfo 查法、去掉 `getStartupTimestamps`）
  - M138 专属：`setTextClassifier(Object)`（agree `WebViewProvider` 签名是 Object）、去掉 `autofill`/`onProvideAutofillVirtualStructure` 的 `@Override`
- `patches/002.build_gn.patch`：**7 个文件**
  - `android_webview/BUILD.gn`：`source_set("agree_draw_fn_native")` + `remove_uncalled_jni = false`
  - `glue/BUILD.gn`、`support_library/BUILD.gn`、`support_library/boundary_interfaces/BUILD.gn`、`support_library/callback/BUILD.gn`：加 `//android_webview/agree:webkit_glue_java` dep
  - `build/android/gyp/dist_aar.py` + `build/config/android/rules.gni`：`--abi-mapping`（双 ABI 单 AAR）
- 应用后 `git status --short | wc -l` = **73**（66 Java + 5 GN + dist_aar.py + rules.gni），约 +529 / −426 行

## 与 M119 patch 的差异（为什么 M119 patch 直接套不上）

实测 M119 patch 在 M138 树上 `git apply --check`：只有 `004.callback_java` 通过，其余 5 个全失配
（001 有 85 处错误、002 6 处、003 2 处、005 2 处、006 4 处）。

| 差异点 | M119 | M138 |
|---|---|---|
| `GlueApiHelperForO.java` | 存在（被 001 改 3 个 hunk） | **已删**，只剩 `GlueApiHelperFor{OMR1,P,Q,R}` |
| glue 文件数 | 46 | 58（新增 `ApiImplementationLogger`、`ProfileStore`、`SharedStatics`、`WebViewCachedFlags`、`PrefetchParams` 等） |
| `WebViewChromium.setWebViewClient` | `client` 直接传入 | 多 `mAwContents.onWebViewClientUpdated(client)` 与 `ApiImplementationLogger.logWebViewClientImplementation(client)`，两处形参是 `android.webkit.WebViewClient` → 与 `agree.webkit.WebViewClient` 类型不兼容，必须注释 |
| `setTextClassifier` | `TextClassifier` 形参 | agree `WebViewProvider` 接口是 `Object`，形参改 `Object` + 强转（同 006 patch 的修法） |
| `VERSION_CODES` 新常量 | 到 `S`(31) | 多了 `TIRAMISU`(33)、`VANILLA_ICE_CREAM`(35)、`BAKLAVA`(36) |
| `WebViewChromiumAwInit` 暗色模式 | `BuildInfo.isAtLeastT() ? CompatChanges… : targetsAtLeastT()` | `(SDK_INT >= 33) ? CompatChanges… : targetSdkVersion >= 33` |
| `SharedWebViewContentsClientAdapter.onPageCommitVisible` | `ApiHelperForM.onPageCommitVisible(...)`（需 006 patch） | 已是直接调用，无需修 |
| boundary 接口 | 8 个带 `android.webkit.*` | 13 个（新增 `WebViewBuilderBoundaryInterface` 等 5 个，且新增文件也 import `android.webkit.*`） |
| `android_webview/java/src` | 无 | 无；但 `SupportLibWebViewBuilderAdapter.java` 是 M138 新文件，也要改名 |

## 验收分三层（同 M119 纪律）

1. **gn gen**：`PATH=/usr/local/bin:$PATH ./buildtools/linux64/gn gen out/Default --args='target_os="android" target_cpu="arm64" is_debug=false is_official_build=true chrome_pgo_phase=0 use_gio=false clang_use_default_sample_profile=false'`
   - **M138 必须加 `clang_use_default_sample_profile=false`**：M138 的 `build/config/compiler/BUILD.gn` 在 `is_official_build + chrome_pgo_phase=0` 下会尝试下载 `chrome/android/profiles/afdo.prof`（PGO/AFDO profile），拉不到树里不存在 → ninja 报 `afdo.prof, needed by ... missing and no known rule`。关掉默认 profile 即可。
   - 用 `./buildtools/linux64/gn`，不用 depot_tools 的 gn；PATH 放 `/usr/local/bin` 确保 python3 是 3.11（3.14 会让 `jinja_template.py` 的 argparse help 字符串炸）
2. **javac**：`./third_party/ninja/ninja -C out/Default -j8 android_webview/glue:glue_java__compile_java android_webview/support_library:support_lib_glue_java__compile_java android_webview/support_library/boundary_interfaces:boundary_interface_java__compile_java android_webview/support_library/callback:callback_java__compile_java android_webview/agree:webkit_glue_java__compile_java android_webview/agree:draw_fn_impl_java__compile_java android_webview/agree:copy_webkit_java__compile_java`
3. **ninja 全量**：`webview_aar`（M138 实测 101,424 edge；双 ABI 链接 + dist_aar 约 10 小时）
4. **打包后验收**（M138 实测值）：assets 87 项（含 `snapshot_blob_64.bin` + `snapshot_blob_32.bin`）；R.txt 2716 行（array/layout 67 条）；四个辅助 AAR 的 res = 180/104/100/97 项；主 AAR 307 MB（含 assets），压缩版 136 MB

## M138 实测过的坑

- **`MyDrawFunctor.java` 的注解包改了**：M138 的 `@JNINamespace` / `@NativeMethods` 在 `org.jni_zero.*`，不是 M119 的 `org.chromium.base.annotations.*`。仓库 `java/src/agree/webkit/MyDrawFunctor.java` 已改成 `org.jni_zero`；仓库 `BUILD.gn` 的 deps 也从 M119 三件套（`//base:jni_java`、`//third_party/jni_zero:test_mocker_java`）换成 `//third_party/jni_zero:jni_zero_java`。
- **`mk` 的 `api24` 兼容仍要**：`VERSION_CODES` 常量换成字面量后，`@RequiresApi(Build.VERSION_CODES.X)` 注解参数也要换（同 M119）。
- **不能在已 patch 的树上重复跑 `m138_gen.py`**：它是「按锚点一次性重放」的脚本，重复跑会因锚点已改而报 ANCHOR MISS。要重来必须 `git checkout -- .` 回干净树。
- **`android_webview/agree/` 是拷贝的**，不在 git 里（untracked），所以 `git checkout -- .` 不会动它；重跑前 `rm -rf android_webview/agree` 再拷。

## 目录布局（两处拷贝）

1. 仓库整体 → `src/android_webview/agree/`（`BUILD.gn`、`java/`、`AndroidManifest.xml`、`proguard.flags`）
   - `draw_functor.cc` 的 `#include` 写死 `"android_webview/agree/java/src/draw_fn/xxx.h"`，JNI 头写死 `"android_webview/agree/draw_fn_impl_jni_headers/MyDrawFunctor_jni.h"`
   - 仓库的 `java/src/org/chromium/android_webview/ProductConfig.java` / `org/chromium/build/BuildConfig.java` 会被一起拷过去：`webkit_glue_java` 的 sources 显式列了它们，M138 树内没有（agree 的 AAR 场景需要，保留在 `android_webview/agree/` 下）
2. `java/res_webkit/` → `src/android_webview/java/`（`layout/js_prompt.xml`、`layout/webview_find.xml`、`menu/webview_find.xml`）

## M138 的「agree」与 M119 不同的两个点（别照抄 M119 的解决方案）

- **不用 `//android_webview:webkit_glue_java` 这个 label**：M138 的 agree target 在 `//android_webview/agree:webkit_glue_java`（M119 是 `//android_webview:...`，因为 agree 目录位置不同）。deps 都按 `//android_webview/agree:` 写。
- **skia dep 用 `//skia`**：M138 树里也是 `//skia`（不是 `//third_party/skia`）。

## 已修编译问题清单（M138 实测，均已并入 001/002）

| # | 症状 | 修复 |
|---|---|---|
| 1 | `org.chromium.base.annotations.NativeMethods` symbol not found | `MyDrawFunctor.java` 改 `org.jni_zero.*`；`BUILD.gn` dep 改 `jni_zero_java` |
| 2 | `agree.webkit.WebViewClient cannot be converted to android.webkit.WebViewClient`（`mAwContents.onWebViewClientUpdated`） | 注释掉该调用与两处 `ApiImplementationLogger.log*Implementation` |
| 3 | `method does not override ...` on `setTextClassifier` | 形参改 `Object` + 强转（agree `WebViewProvider` 签名） |
| 4 | `method does not override ...` on `autofill` / `onProvideAutofillVirtualStructure` | 去掉 `@Override` |
| 5 | `boundary_interface_java` 缺 `agree.webkit.*` | boundary_interfaces/BUILD.gn dep 加 `webkit_glue_java` |
| 6 | `callback_java` 缺 `agree.webkit.*` | callback/BUILD.gn dep 加 `webkit_glue_java` |
| 7 | `glue_java` 缺 `agree.webkit.*` | glue/BUILD.gn dep 加 `webkit_glue_java` |
| 8 | `afdo.prof missing` | args 加 `clang_use_default_sample_profile=false` |
| 9 | `TypeError: %i format: a real number is required, not dict`（jinja_template.py） | `PATH=/usr/local/bin:$PATH` 用 python3.11 |
| 10 | `gpu/vulkan/init/gr_vk_memory_allocator_impl.h file not found`（draw_functor.cc） | M138 的 Skia/Vulkan API 换了：include 改 `gpu/vulkan/skia_vk_memory_allocator_impl.h` / `gpu/ganesh/*` / `gpu/vulkan/{VulkanBackendContext,VulkanExtensions}.h`，`GrVkBackendContext`→`skgpu::VulkanBackendContext`，`CreateGrVkMemoryAllocator`→`CreateSkiaVulkanMemoryAllocator`，`GrDirectContext::MakeVulkan`→`GrDirectContexts::MakeVulkan`，`GrBackendSemaphore::initVulkan`→`GrBackendSemaphores::MakeVk`，`MutableTextureState()`→`MutableTextureStates::MakeVulkan`；并加 `#ifdef UNSAFE_BUFFERS_BUILD #pragma allow_unsafe_buffers`（`rgbaToArgb` 裸下标被 `-Wunsafe-buffer-usage -Werror` 拦）。仓库 `java/src/draw_fn/draw_functor.cc` 已改好 |
| 11 | `webview_aar.build_config.json` 取 `deps_info` 报 KeyError | M138 `write_build_config` 把字段铺在顶层（无 `deps_info`），脚本 make_res_aars.py / rebuild_res.py 用 `bc.get("deps_info", bc)` 兼容 |
