---
name: agree-webview-aar-build
description: "Use when building the agree WebView AAR on Chromium M159."
version: 1.1.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [chromium, webview, aar, agree, android, gclient, ninja]
---

# agree 定制 WebView AAR 构建全流程（Chromium M159 基线）

把官方 Chromium **159.0.8154.112** 变成可集成进任意 App 的 WebView AAR SDK（非系统 WebView provider）：
内核 `libwebviewchromium.so` 打进 AAR 的 `jni/<abi>/`，宿主 App 直接加载；API 包为 `agree.webkit.*`
（import 替换 `android.webkit.*`）。交付形态是 5-AAR 拆包：主 AAR（arm64+arm 双 ABI 单包）+ 4 个辅助纯资源 AAR。
目标最低 Android 10（API 29，与 M159 的 `default_min_sdk_version=29` 以及内核 `.note.android.ident=0x1d` 一致）。

**本仓库只保留 M159 版本**：M138 的 2 个 patch 在 159 树上 `git apply --check` 大面积失配
（glue 被重构：`AwWebContents`→`AwWebContent`、`WebViewChromiumAwInit` 改 `StartupController`、draw_fn API 迁移），
已被重新生成的 M159 patch 取代（见 `patches/README.md` 与 `references/baseline-build.md`）。
升大版本时按约定新建独立技能，不改写本技能。

## When to Use

- **在 Chromium 159 源码树上构建/重建 agree WebView AAR**（改代码、改版本号、换机器）
- 排查 M159 产物缺陷（缺 assets、R.txt 空、无 res/、32 位崩溃）
- 用户问「M159 的 patch 和 M138 差在哪」「为什么 M138 patch 套不上」 → 直接读 `references/baseline-build.md`
- 运行期问题（JS 对话框、请求校验、装机黑屏）→ 先用 `references/runtime-js-dialog-chain.md`
  与 `references/runtime-request-verification.md`，它们与 Chromium 版本无关
- 其他（包名重命名、API 下限、双 ABI、资源 AAR）→ 本技能的 `references/` 与旧版同构，
  但**基线数据要按 M159 重新核对**（判据命令都在 `references/baseline-build.md`）

## 产物与关键路径

- 源码树：`/home/agree/chromium159`（`.gclient` 固定 `159.0.8154.112`，`managed=False`，`target_os=["android"]`）
- 定制仓库：`/home/agree/agree-webview`（分支 `chromium_159.0.8154.112`）
- 构建目录：`out/Default`（或 `out/AarRelease`；**单 out 双 ABI**：`target_cpu="arm64"` + `webview_aar` 的 `abi_mapping`
  一次产出 arm64-v8a + armeabi-v7a）
- 打包脚本：技能 `scripts/` 为权威副本（add_aar_assets.py / make_res_aars_m159.py / make_res_aars.py /
  recompress_aar.py …）
- 最终产物（预期）：
  - `out/Default/agree.webkit.webview-v1.0.0.aar`（双 ABI：`jni/arm64-v8a` + `jni/armeabi-v7a` + assets）
  - `agree-res-ui.aar` / `agree-res-content.aar` / `agree-res-android_webview.aar` /
    `agree-res-embedder_support.aar`
  - 可选压缩版 `agree.webkit.webview-v1.0.0.compressed.aar`（`.so` DEFLATE，assets STORE）

## 步骤 1：拉取 Chromium M159 源码并初始化环境

```bash
# .gclient（managed=False = 固定版本快照，不跟踪分支）
cat > /home/agree/chromium159/.gclient <<'EOF'
solutions = [
  {
    "name": "src",
    "url": "https://chromium.googlesource.com/chromium/src.git@159.0.8154.112",
    "deps_file": "DEPS",
    "managed": False,
    "custom_deps": {},
    "custom_vars": {},
  },
]
target_os = ["android"]
EOF

export PATH=/home/agree/depot_tools:$PATH
export http_proxy=http://127.0.0.1:17897 https_proxy=http://127.0.0.1:17897   # 见下方代理说明
export no_proxy=localhost,127.0.0.1,::1
export DEPOT_TOOLS_UPDATE=0
cd /home/agree/chromium159
gclient sync --no-history --nohooks --jobs 8 --no-bootstrap
gclient runhooks
```

环境要点（M159 实测）：
- **只需 `--no-history`（depth=1）**：只拉这个 tag 的源码，不拉 git 历史，省掉 ~70 GiB/3000 万对象
- **必须走代理**（chromium.googlesource.com 直连不通）。本机用 SSH 反向隧道 `http://127.0.0.1:17897`
  （旧地址 `10.20.3.100:7897` 已失效）；CIPD 需要显式 `https_proxy`
- gclient 遇到冲突目录会 `Conflicting directory ... moved to .../_bad_scm/...`（自动改名保存），
  日志里是 WARNING 不是失败；之后它会重新 clone 干净树
- `DEPOT_TOOLS_UPDATE=0` 避免 depot_tools 自更新；git 版本警告可忽略
- **Python 用 3.11**（`/usr/local/bin/python3`）。系统/venv 的 3.14 会让 `jinja_template.py` 报
  `TypeError: %i format: a real number is required, not dict`
- 同步完成的判据：`gclient sync` 退出 0 + `src/chrome/VERSION` 是 `MAJOR=159 MINOR=0 BUILD=8154 PATCH=112`；
  不要拿 `.gclient_entries` 判完成
- M159 树大小：`src/` ~38 GB（176 个 git 依赖）
- sync 后常见缺件（M159 实测）：`third_party/devtools-frontend/src/node_modules/@types/filesystem` 缺 →
  `gclient sync --nohooks` 补（531 个包）；`third_party/devtools-frontend/src/third_party/esbuild/esbuild` 缺 →
  `cipd ensure -root third_party/esbuild`（`infra/3pp/tools/esbuild/linux-amd64 version:3@0.28.2.chromium.2`，走代理）
- 若 `gclient sync` 后 8 个 dep 仓库为空：单独 `git checkout -f FETCH_HEAD` 补上

## 步骤 2：同步 agree 补丁与布局

M159 用仓库 **`patches/`** 两个 patch：

- `patches/001.java_port.patch`：**65 个 Java 文件**（+429 / −387）
  - 包名替换 `android.webkit.*` → `agree.webkit.*`（按 agree 仓库 `java/src/agree/webkit/` 的类名清单）
  - `WebViewDelegate` → `android.webkit.WebViewDelegateWrapper`
  - `Build.VERSION_CODES.*` → 整数字面量
  - `CompatChanges` 降级
  - agree 定制（WebSettings 默认值、`MyDrawFnAccess`、`InternalAccessAdapter` 转发、宿主 packageInfo 查法）
  - M159 专属：`WebViewChromiumAwInit` 按 `StartupController` / `StartupCallSite` 整文件重写；
    `StartupDelegateImpl` / `FactoryStartupTimings` 用 `WebViewDelegateWrapper`；
    `isNativeWebViewZygoteEnabled`→false、`getSelectionActionMenuClient`→null、`getStartupTimestamps` 无此方法；
    `setTextClassifier(Object)`、`createPrintDocumentAdapter` 走 `mAwWebContent`；
    `CompatQuirks` 缺常量处降级为 true
- `patches/002.build_gn.patch`：**7 个文件**（+93 / −9）
  - `android_webview/BUILD.gn`：`source_set("agree_draw_fn_native")` + `remove_uncalled_jni=false`
  - `glue/BUILD.gn`、`support_library/BUILD.gn`、`support_library/boundary_interfaces/BUILD.gn`、
    `support_library/callback/BUILD.gn`：加 `//android_webview/agree:webkit_glue_java` dep
  - `build/android/gyp/dist_aar.py` + `build/config/android/rules.gni`：`--abi-mapping`（双 ABI 单 AAR）

```bash
cd /home/agree/chromium159/src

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

# 3. 校验：应为 72 个文件变更（65 Java + 5 GN + dist_aar.py + rules.gni），+522 / -396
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
4. draw_fn 的 C++ 修复（`android_info.h`、裸指针 static、`base::DoNothing()`、
   `GetSkiaVkMemoryAllocator()`、`DEFINE_JNI(MyDrawFunctor)`）在仓库 `java/src/draw_fn/` 里，
   不在 001 patch 内；改完树内代码要回写到仓库再重拷

**gn gen 是验收关口 #1**：

```bash
cd /home/agree/chromium159/src
export PATH=/usr/local/bin:/usr/bin:/bin:/home/agree/depot_tools DEPOT_TOOLS_UPDATE=0
./buildtools/linux64/gn gen out/Default --args='target_os="android" target_cpu="arm64" \
is_debug=false is_official_build=true chrome_pgo_phase=0 use_gio=false \
clang_use_default_sample_profile=false'
```

- **`clang_use_default_sample_profile=false` 必需**（M138 起）：`is_official_build + chrome_pgo_phase=0` 时
  会去要 `chrome/android/profiles/afdo.prof`，树里没有 → ninja 报 `afdo.prof, needed by ... missing`
- `agree/BUILD.gn` 的 `copy_snapshot_blob` 需显式依赖 `//v8:run_mksnapshot_default`（M159 仓库已带），
  否则 gn gen 报 `snapshot_blob.bin is listed as an input ... not generated by any dependencies`
- 用 `./buildtools/linux64/gn`（树内自带），不要用 depot_tools 的 gn
- 成功输出：`Done. Made 92310 targets from 4799 files in 19923ms`

**javac 是验收关口 #2**：

```bash
./third_party/ninja/ninja -C out/Default -j10 \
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
cd /home/agree/chromium159/src && export PATH=/usr/local/bin:/usr/bin:/bin:/home/agree/depot_tools DEPOT_TOOLS_UPDATE=0
./third_party/ninja/ninja -C out/Default -j10 -k 0 android_webview/agree:webview_aar
```

长构建要**脱离 Hermes 会话**（systemd user unit 或 `nohup setsid`）；见 `references/tree-migration-to-build-host.md`。

要点：
- 一个 out（arm64）即可：`enable_agree_arm`（默认 true）+ `abi_mapping` 一次产出双 ABI AAR
- 构建前验证双 ABI 在图里：
  `./third_party/ninja/ninja -C out/Default -t targets all | grep libwebviewchromium`
  应同时看到 `libwebviewchromium.so: solink` 和 `android_clang_arm/libwebviewchromium.so: android_clang_arm_solink`
- `is_official_build=true` 才是 release；`chrome_pgo_phase=0` 跳过 PGO；
  `clang_use_default_sample_profile=false` 跳过 AFDO profile
- 全量 edge 数（M159）：`webview_aar` **111,849** edge；8 核/15 GB 上 `-j10` 实测有效构建约 24 小时
  （其中 arm64 链接 01:39→07:14、arm32 链接 07:15→13:09，各约 5.5–6 小时；`ld.lld` 峰值 RSS ~13 GB）
- 可续跑（ninja 记录已完成的 edge）；重启后 `[N/M]` 的 M 是「剩余」不是总数
- 产物：`out/Default/agree.webkit.webview-v1.0.0.aar`（该阶段只有 classes.jar + jni/ 双 ABI，
  R.txt 0 字节、无 assets/、无 res/ —— dist_aar 特性，正常）
- 长构建进度看日志的 `[N/M]` 与退出码；`[N/M]` 的 N 是启动计数不是完成计数（`N ≈ 已完成 + 10`）
- C++ 单文件失败时用对象目标验证修复：`ninja -C out/Default obj/android_webview/agree_draw_fn_native/draw_functor.o`

## 步骤 4：assets 打包

`python3 scripts/add_aar_assets.py --aar out/Default/agree.webkit.webview-v1.0.0.aar --out out/Default`。
补 `chrome_100_percent.pak`、`resources.pak`、`icudtl.dat`、`stored-locales/*.pak`（STORE 不压缩）；
重编 webview_aar 后 AAR 会掉回 7 个条目（无 assets），必须重跑本步；
快照按 `target_cpu`（arm64 → `snapshot_blob_64.bin`，32 位另需 `snapshot_blob_32.bin`）。
M159 实测补完 **330** 个 assets 条目（324 个 `stored-locales`）。
详见 `references/aar-assets-packaging.md`。

## 步骤 5：打包 4 个辅助资源 AAR（M159 变了）

M159 的打包链与 M138 不同，第一次会直接踩：

1. `webview_aar.build_config.json` **不再含 `dependency_zips`**（只有 dex/assets 字段）；
   `dependency_zips` / `dependency_zip_overlays` 在 `webview_aar.res.build_config.json`，
   且 `dist_aar` 的 dependency_zips 里是**未编译的 `*.res.sources` 清单**（每行一个文件路径），不是 zip。
2. 先产全量 R.txt（第 9.2 步）：把 `gen/<dir>/<name>.res.sources` 映射回 `obj/<dir>/<name>.resources.zip`，
   grd target 优先用 `*.compiled.resources.zip`；overlays 必须带；aapt2 用 CIPD 的
   `third_party/android_build_tools/aapt2/cipd/aapt2`（SDK build-tools 的 aapt2 不认 `-Othroughput`）；
   `--min-sdk-version 29 --target-sdk-version 37`，platform 用 `android-37.2`。
   M159 实测 R.txt **2982 行 / 73 条 array+layout**。
3. 辅助 AAR 用 **`make_res_aars_m159.py`**（原 `make_res_aars.py` 的薄包装：读 `.res.build_config.json`，
   把 `*.res.sources` 物化成 `obj/<grp>/_m159_<i>.zip` 再调原脚本 `main()`）。
   四个 AAR 对应包：`org.chromium.ui` / `org.chromium.content` / `org.chromium.android_webview` /
   `org.chromium.components.embedder_support.delegate`；M159 实测 res / R.txt 行数 = 446/896、348/81、355/45、346/61。
4. 最后 `recompress_aar.py --aar dist/agree.webkit.webview-v1.0.0.aar -o dist/....compressed.aar`
   （M159 实测 303 MB → 157 MB）。

完整命令见 `docs/BUILD-MANUAL-M159.md` 第 8–10 章；机制与陷阱见
`references/rclass-package-mismatch.md`。

## 验证清单

- 主 AAR：`jni/arm64-v8a` + `jni/armeabi-v7a` 双目录、assets 齐全（330 项，含 snapshot_blob_64.bin +
  snapshot_blob_32.bin）、`zipfile.testzip()==None`
- 辅助 AAR：manifest package 正确、R.txt 里 `array/layout > 0`、`testzip()==None`
- 内核 NDK api level：`readelf -x .note.android.ident libwebviewchromium.so` 应为 **`0x1d`(29)**
  （与 `default_min_sdk_version=29`、`BuildConfig.MIN_SDK_VERSION=29` 一致）
- 压缩版：`.so` = ZIP_DEFLATED、`assets/*.pak` = ZIP_STORED
- 装机实测：`cr_WVCFactoryProvider: Loaded version=159.0.8154.112 minSdkVersion=29`
- **M159 专属**：应用 001+002 后 `git diff --shortstat` 是 72 files（+522/−396）、gn gen 输出
  `Made 92310 targets from 4799 files`、javac 7 个 target 全过

## Pitfalls

- **`--warnings-as-errors`**：M159 的 javac 会对 unchecked 警告报错（agree Java 层 3 个文件已修）；
  新改 Java 时注意。
- **M159 上游接口漂移**（`WebViewDelegate` 在 agree 侧只是 `WebViewDelegateWrapper`，不可直接传给
  上游收 `android.webkit.WebViewDelegate` 的接口）：`isNativeWebViewZygoteEnabled`→false，
  `getSelectionActionMenuClient`→null，`getStartupTimestamps`→无此方法。
- **M159 的 `AwContents` 已改名 `AwWebContent`**（含 `setTextClassifier(TextClassifier)`、
  `createPrintDocumentAdapter(String)`）；写 glue 时用新名。
- **`MyDrawFunctor.java` 的注解包**仍是 `org.jni_zero.JNINamespace` / `NativeMethods`，
  仓库 `BUILD.gn` 依赖 `//third_party/jni_zero:jni_zero_java`。
- **构建 PATH 必须含 `/usr/local/bin`**：python3 3.14 会让 `jinja_template.py` 炸；3.11 在 `/usr/local/bin/python3`。
- **不能重复应用 patch**：`git checkout -- .` 回干净树再重来；`android_webview/agree/` 是 untracked，
  需手动 `rm -rf android_webview/agree`。
- **`//android_webview/agree:webkit_glue_java` 不是 `//android_webview:webkit_glue_java`**。
- **`//skia` 不是 `//third_party/skia`**。
- **`git status` 里 untracked 的 3 个目录**：`android_webview/agree/`、
  `android_webview/java/layout/`、`android_webview/java/menu/` 是布局拷贝的产物，正常。
- **代理**：chromium.googlesource.com 直连不通；用 `127.0.0.1:17897`（旧 `10.20.3.100:7897` 已失效）。

## 支持文件

- `references/baseline-build.md`：**M159 与 M138 的差异表、三层验收、已修编译问题清单**（最新、M159 专属）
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
