---
name: agree-webview-aar-build
description: "Use when building the agree WebView AAR on Chromium M138."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [chromium, webview, aar, agree, android, gclient, ninja]
---

# agree 定制 WebView AAR 构建全流程（Chromium M138 基线）

把官方 Chromium **138.0.7204.310** 变成可集成进任意 App 的 WebView AAR SDK（非系统 WebView provider）：
内核 `libwebviewchromium.so` 打进 AAR 的 `jni/<abi>/`，宿主 App 直接加载；API 包为 `agree.webkit.*`
（import 替换 `android.webkit.*`）。交付形态是 5-AAR 拆包：主 AAR（arm64+arm 双 ABI 单包）+ 4 个辅助纯资源 AAR。
目标最低 Android 8（API 26，与 M138 的 `default_min_sdk_version=26` 以及内核 `.note.android.ident=0x1a` 一致）。

**本仓库只保留 M138 版本**：M119 的 6 个旧 patch 在 138 树上 `git apply --check` 只有 1 个能过，
已被重新生成的 M138 patch 取代（见 `patches/README.md` 与 `references/baseline-build.md`）。
升大版本时按约定新建独立技能，不改写本技能。

## When to Use

- **在 Chromium 138 源码树上构建/重建 agree WebView AAR**（改代码、改版本号、换机器）
- 排查 M138 产物缺陷（缺 assets、R.txt 空、无 res/、32 位崩溃）
- 用户问「M138 的 patch 和 M119 差在哪」「为什么 M119 patch 套不上」 → 直接读 `references/baseline-build.md`
- 运行期问题（JS 对话框、请求校验、装机黑屏）→ 先用 `references/runtime-js-dialog-chain.md`
  与 `references/runtime-request-verification.md`，它们与 Chromium 版本无关
- 其他（包名重命名、API 下限、双 ABI、资源 AAR）→ 本技能的 `references/` 与 M119 版同构，
  但**基线数据要按 M138 重新核对**（判据命令都在 `references/baseline-build.md`）

## 产物与关键路径

- 源码树：`/home/agree/chromium138`（`.gclient` 固定 `138.0.7204.310`，`managed=False`，`target_os=["android"]`）
- 定制仓库：`/home/agree/agree-webview`（分支 `chromium_138.0.7204.310`）
- 构建目录：`out/Default`（**单 out 双 ABI**：`target_cpu="arm64"` + `webview_aar` 的 `abi_mapping`
  一次产出 arm64-v8a + armeabi-v7a）
- 打包脚本：技能 `scripts/` 为权威副本（add_aar_assets.py / assemble_aar.py / make_res_aars.py /
  rebuild_res.py / merge_aars.py）
- 最终产物（预期）：
  - `out/Default/agree.webkit.webview-v1.0.0.aar`（双 ABI：`jni/arm64-v8a` + `jni/armeabi-v7a` + assets）
  - `agree-res-ui.aar` / `agree-res-content.aar` / `agree-res-android_webview.aar` /
    `agree-res-embedder_support.aar`

## 步骤 1：拉取 Chromium M138 源码并初始化环境

```bash
# .gclient（managed=False = 固定版本快照，不跟踪分支）
cat > /home/agree/chromium138/.gclient <<'EOF'
solutions = [
  {
    "name": "src",
    "url": "https://chromium.googlesource.com/chromium/src.git@138.0.7204.310",
    "deps_file": "DEPS",
    "managed": False,
    "custom_deps": {},
    "custom_vars": {},
  },
]
target_os = ["android"]
EOF

export PATH=/home/agree/depot_tools:$PATH
export http_proxy=http://10.20.3.100:7897 https_proxy=http://10.20.3.100:7897
export no_proxy=localhost,127.0.0.1,::1
export DEPOT_TOOLS_UPDATE=0
cd /home/agree/chromium138
gclient sync --no-history --nohooks --jobs 8 --no-bootstrap
gclient runhooks
```

环境要点（M138 实测）：
- **只需 `--no-history`（depth=1）**：只拉这个 tag 的源码，不拉 git 历史，省掉 ~70 GiB/3000 万对象。
  用户明确要求「只拉取对应 tag 的源码，不要历史」
- **必须用代理** `http://10.20.3.100:7897`（chromium.googlesource.com 直连不通）
- gclient 遇到冲突目录会 `Conflicting directory ... moved to .../_bad_scm/...`（自动改名保存），
  日志里是 WARNING 不是失败；之后它会重新 clone 干净树
- `DEPOT_TOOLS_UPDATE=0` 避免 depot_tools 自更新；git 2.43 < 建议 2.46 的警告可忽略
- **Python 必须 3.8–3.11**：M138 的 `jinja_template.py` 在 3.14 上报
  `TypeError: %i format: a real number is required, not dict`。本机 `/usr/local/bin/python3` → 3.11，
  所以构建 PATH 必须含 `/usr/local/bin`
- 同步完成的判据：`gclient sync` 进程退出 + exit 0 + `src/` 里 `chrome/VERSION` 是 `MAJOR=138`；
  不要拿 `.gclient_entries` 判完成
- M138 树大小：`src/` ~35 GB（含 168 个 git 依赖 + 169 个 CIPD 包）

## 步骤 2：同步 agree 补丁与布局

M138 用仓库 **`patches/`** 两个 patch（不是 M119 的六个）：

- `patches/001.java_port.patch`：**66 个 Java 文件**
  - 包名替换 `android.webkit.*` → `agree.webkit.*`（span 按 agree 仓库 `java/src/agree/webkit/` 的类名清单）
  - `WebViewDelegate` → `android.webkit.WebViewDelegateWrapper`
  - `Build.VERSION_CODES.*` → 整数字面量（含 M138 新常量 33/35/36）
  - `CompatChanges`（API 31+）降级为 `targetSdkVersion >= 33`
  - agree 定制（WebSettings 默认值、`MyDrawFnAccess`、`InternalAccessAdapter` 转发、
    宿主 packageInfo 查法、`MyDrawFunctor` 初始化、注释 `R.onResourcesLoaded`）
  - M138 专属：`setTextClassifier(Object)`、去掉 `autofill` 的 `@Override`、注释掉
    `mAwContents.onWebViewClientUpdated(client)` 与 `ApiImplementationLogger` 两处调用
- `patches/002.build_gn.patch`：**7 个文件**
  - `android_webview/BUILD.gn`：`source_set("agree_draw_fn_native")` + `remove_uncalled_jni=false`
  - `glue/BUILD.gn`、`support_library/BUILD.gn`、`support_library/boundary_interfaces/BUILD.gn`、
    `support_library/callback/BUILD.gn`：加 `//android_webview/agree:webkit_glue_java` dep
  - `build/android/gyp/dist_aar.py` + `build/config/android/rules.gni`：`--abi-mapping`（双 ABI 单 AAR）

```bash
cd /home/agree/chromium138/src

# 0. 确认干净树
git status --short | grep -v '^??' | wc -l    # 应为 0

# 1. 两处拷贝（缺一 gn gen 报缺文件）
rm -rf android_webview/agree && mkdir -p android_webview/agree
cp -r /home/agree/agree-webview/{BUILD.gn,java,AndroidManifest.xml,proguard.flags} \
      android_webview/agree/
cp -r /home/agree/agree-webview/java/res_webkit/* android_webview/java/

# 2. 两个 patch
git apply --check /home/agree/agree-webview/patches/001.java_port.patch
git apply         /home/agree/agree-webview/patches/001.java_port.patch
git apply --check /home/agree/agree-webview/patches/002.build_gn.patch
git apply         /home/agree/agree-webview/patches/002.build_gn.patch

# 3. 校验：应为 73 个文件变更（66 Java + 5 GN + dist_aar.py + rules.gni），~ +529 / -426
git diff --shortstat
```

**布局说明（两处拷贝）**：
1. 仓库整体 → `src/android_webview/agree/`（`BUILD.gn`、`java/`、`AndroidManifest.xml`、`proguard.flags`）
   —— `draw_functor.cc` 的 `#include` 写死 `"android_webview/agree/java/src/draw_fn/xxx.h"`，
   JNI 头 `#include "android_webview/agree/draw_fn_impl_jni_headers/MyDrawFunctor_jni.h"`
2. `java/res_webkit/` → `src/android_webview/java/`
3. **不要整目录覆盖合并 `java/`**：仓库 `java/src/org/chromium/android_webview/ProductConfig.java`
   （以及 `BuildConfig.java`/`NativeLibraries.java`）由 agree 的 `BUILD.gn` 显式列出，
   必须拷到 `android_webview/agree/` 下

**gn gen 是验收关口 #1**：

```bash
cd /home/agree/chromium138/src
export PATH=/usr/local/bin:/usr/bin:/bin:/home/agree/depot_tools DEPOT_TOOLS_UPDATE=0
./buildtools/linux64/gn gen out/Default --args='target_os="android" target_cpu="arm64" \
is_debug=false is_official_build=true chrome_pgo_phase=0 use_gio=false \
clang_use_default_sample_profile=false'
```

- **`clang_use_default_sample_profile=false` 是 M138 必需的**（M119 不需要）：
  `is_official_build + chrome_pgo_phase=0` 时 M138 的 `build/config/compiler/BUILD.gn` 会去要
  `chrome/android/profiles/afdo.prof`，树里没有 → ninja 报 `afdo.prof, needed by ... missing`
- 用 `./buildtools/linux64/gn`（树内自带），不要用 depot_tools 的 gn
- 成功输出：`Done. Made 75383 targets from 4014 files`

**javac 是验收关口 #2**：

```bash
./third_party/ninja/ninja -C out/Default -j8 \
  android_webview/glue:glue_java__compile_java \
  android_webview/support_library:support_lib_glue_java__compile_java \
  android_webview/support_library/boundary_interfaces:boundary_interface_java__compile_java \
  android_webview/support_library/callback:callback_java__compile_java \
  android_webview/agree:webkit_glue_java__compile_java \
  android_webview/agree:draw_fn_impl_java__compile_java \
  android_webview/agree:copy_webkit_java__compile_java
```

**ninja 全量是验收关口 #3**：`webview_aar`（见步骤 3）。

## 步骤 3：编译（单 out 双 ABI）

```bash
cd /home/agree/chromium138/src && export PATH=/usr/local/bin:/usr/bin:/bin:/home/agree/depot_tools DEPOT_TOOLS_UPDATE=0
./third_party/ninja/ninja -C out/Default -j8 webview_aar
```

要点：
- 一个 out（arm64）即可：`enable_agree_arm`（默认 true）+ `abi_mapping` 一次产出双 ABI AAR；
  M138 的 `android_secondary_abi_toolchain` 对 arm64 同样无条件定义
- 构建前验证双 ABI 在图里：
  `./third_party/ninja/ninja -C out/Default -t targets all | grep libwebviewchromium`
  应同时看到 `libwebviewchromium.so: solink` 和 `android_clang_arm/libwebviewchromium.so: android_clang_arm_solink`
- `is_official_build=true` 才是 release；`chrome_pgo_phase=0` 跳过 PGO；
  `clang_use_default_sample_profile=false` 跳过 AFDO profile（M138 必需）
- 全量 edge 数（M138）：`webview_aar` **101,424** edge（加了 `clang_use_default_sample_profile=false` 后的实际值；首轮未加时是 105,781）；可续跑（ninja 记录已完成的 edge）
- 产物：`out/Default/agree.webkit.webview-v1.0.0.aar`（该阶段只有 classes.jar + jni/ 双 ABI，
  R.txt 0 字节、无 assets/、无 res/ —— dist_aar 特性，正常）
- 长构建的存活检查与完成确认看 `m138_build.log` 的 `[N/M]` 与退出码；`[N/M]` 的 N 是启动计数
  不是完成计数（`N ≈ 已完成 + 8`）

## 步骤 4：assets 打包

同 M119（脚本与机制与版本无关）：`python3 scripts/add_aar_assets.py
--aar out/Default/agree.webkit.webview-v1.0.0.aar --out out/Default`。
补 `chrome_100_percent.pak`、`resources.pak`、`icudtl.dat`、`stored-locales/*.pak`（STORE 不压缩）；
重编 webview_aar 后 AAR 会掉回 7 个条目（无 assets），必须重跑本步；
快照按 `target_cpu`（arm64 → `snapshot_blob_64.bin`，32 位另需 `snapshot_blob_32.bin`）。
详见 `references/aar-assets-packaging.md`。

## 步骤 5：打包 4 个辅助资源 AAR

同 M119：`scripts/make_res_aars.py` 从 `gen/android_webview/agree/webview_aar.build_config.json`
的 dependency_zips 按 `obj/` 前缀分组（**M138 的 build_config 字段在顶层，没有 `deps_info` 子对象**，脚本已兼容两种形态）（ui / content / android_webview / embedder_support）拆 res，
配空 manifest + R.txt + public.txt 打包。四个 AAR 分别对应包：
`org.chromium.ui` / `org.chromium.content` / `org.chromium.android_webview` /
`org.chromium.components.embedder_support.delegate`。
机制与陷阱（R 内部类缺失 → `ClassNotFoundException: ...R$X` → JNI 注册失败 abort）见
`references/rclass-package-mismatch.md` 与技能内步骤 5 的四个资源名来源。

## 验证清单

- 主 AAR：`jni/arm64-v8a` + `jni/armeabi-v7a` 双目录、assets 齐全（含 snapshot_blob_64.bin）、
  `zipfile.testzip()==None`
- 辅助 AAR：manifest package 正确、R.txt 资源名无缺失、`testzip()==None`
- 内核 NDK api level：`readelf -x .note.android.ident libwebviewchromium.so` 应为 **`0x1a`(26)**（与 `default_min_sdk_version=26`、`BuildConfig.MIN_SDK_VERSION=26` 一致）
- 装机实测：32 位进程不再 FATAL；宿主 App `build.gradle` 必须设
  `androidResources { noCompress 'bin', 'pak' }`
- **M138 专属**：确认 `git diff --shortstat` 是 73 files（应用 001+002 后）、gn gen 输出
  `Made 75383 targets`、javac 7 个 target 全过

## Pitfalls

- **不要把 M119 的 patch 用到 M138**：`git apply --check` 只有 `004.callback_java` 能过，
  其余 5 个大面积失配（`GlueApiHelperForO.java` 已被删、`setWebViewClient` 多了
  `onWebViewClientUpdated`、`VERSION_CODES` 多了 33/35/36）
- **`MyDrawFunctor.java` 的注解包**：M138 用 `org.jni_zero.JNINamespace` / `org.jni_zero.NativeMethods`，
  不是 M119 的 `org.chromium.base.annotations.*`；仓库 `BUILD.gn` 的 dep 从 M119 三件套换成
  `//third_party/jni_zero:jni_zero_java`
- **`clang_use_default_sample_profile=false` 不能省**：否则 ninja 报 `afdo.prof missing`
- **构建 PATH 必须含 `/usr/local/bin`**：python3 3.14 会让 `jinja_template.py` 的 argparse 炸；
  3.11 在 `/usr/local/bin/python3`
- **不能重复应用 patch/重放脚本**：`git checkout -- .` 回干净树再重来；`android_webview/agree/`
  是 untracked，`git checkout` 不会清它，需手动 `rm -rf android_webview/agree`
- **`//android_webview/agree:webkit_glue_java` 不是 `//android_webview:webkit_glue_java`**：
  M138 的 agree target 在 `android_webview/agree/` 下
- **`//skia` 不是 `//third_party/skia`**：M138 树里 skia 集成在根 `//skia`
- **代理**：chromium.googlesource.com 直连不通，必须 `http_proxy=http://10.20.3.100:7897`
- **`git status` 里 untracked 的 3 个目录**：`android_webview/agree/`、
  `android_webview/java/layout/`、`android_webview/java/menu/` 是布局拷贝的产物，正常

## 支持文件

- `references/baseline-build.md`：**M138 与 M119 的差异表、三层验收、已修编译问题清单**
  （最新、M138 专属）
- `references/evaluating-external-build-repos.md`：新版本 patch 的生成流程与三方扫描
- `references/min-sdk-and-platform-support.md`：API 下限诊断（BuildConfig vs .note.android.ident）
- `references/package-rename.md` / `references/rclass-package-mismatch.md` / `references/aar-assets-packaging.md`：
  包名、R 类、assets
- `references/fat-multi-abi-builds.md` / `references/aar-size-reduction.md`：双 ABI 与瘦身
- `references/sync-recovery.md` / `references/tree-migration-to-build-host.md`：sync 恢复、换机
- `references/runtime-js-dialog-chain.md` / `references/runtime-request-verification.md`：
  运行期排查（与版本无关）
- `references/consumer-aar-integration.md` / `references/installing-webview-apks.md`：
  消费侧集成与装机
- `references/repo-docs-maintenance.md`：仓库文档维护规则
