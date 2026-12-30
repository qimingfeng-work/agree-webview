## agree webview 构建指引（Chromium M159）

面向场景：**一台全新的 Ubuntu 云主机，从零开始，手动一步步编出交付用的 5-AAR 套件。**

每一步都给出：做什么 → 命令 → 怎么验证成功 → 失败了怎么办。

| 变量 | 本文取值 | 说明 |
|---|---|---|
| Chromium 根 | `$HOME/chromium159` | 放 `.gclient` 与 `src/` |
| 源码树 | `$HOME/chromium159/src` | 后面所有 `git apply` / `gn gen` 都在这里 |
| depot_tools | `$HOME/depot_tools` | 按本文位置克隆，别放别处 |
| 定制仓库 | `$HOME/agree-webview` | `qimingfeng-work/agree-webview` |
| 构建输出 | `$HOME/chromium159/src/out/AarRelease` | 单 out 双 ABI |
| 交付目录 | `$HOME/dist` | 只放最终 AAR |

> 时间与磁盘预期（先看清再开工）：源码 sync 约 1–3 小时（视带宽）、全量编译在 8 核/15 GB 机器上实测约 24 小时（`-j10`，其中 arm64 / arm32 两次 ThinLTO 链接各约 5.5–6 小时）、`out/` 峰值约 30 GB、源码树约 38 GB。**磁盘准备 ≥ 100 GB，内存 ≥ 16 GB 并配 16 GB swap（链接阶段 ld.lld 峰值 RSS 约 13 GB）。**

### 与 M138 手册的差异一览（先看这张表再往下读）

| 项 | M138 | M159 |
|---|---|---|
| 版本号 | `138.0.7204.310` | `159.0.8154.112` |
| 源码树目录 | `$HOME/chromium138` | `$HOME/chromium159` |
| patch 数 | 2 个（`001`、`002`） | **2 个**（`001.java_port.patch`、`002.build_gn.patch`） |
| patch 变更文件数 | 73（66 Java + 5 GN + `dist_aar.py` + `rules.gni`） | **72**（65 Java + 5 GN + `dist_aar.py` + `rules.gni`），+522 / −396 |
| gn args | 需 `clang_use_default_sample_profile=false` | 同（6 个参数不变） |
| gn gen 目标数 | `75383 targets from 4014 files` | `92310 targets from 4799 files` |
| 最低 API / `.note.android.ident` | 26 / `0x1a`（Android 8） | **29 / `0x1d`**（Android 10） |
| `WebViewChromiumAwInit` | 本地 `startChromium` 流程 | 按上游 **`StartupController` / `StartupCallSite`** 重写（旧方法已删） |
| 上游 `WebViewDelegate` | 改 `WebViewDelegateWrapper` | 继续降级：`isNativeWebViewZygoteEnabled`→false、`getSelectionActionMenuClient`→null、`getStartupTimestamps` 上游无此方法 |
| `VERSION_CODES` 常量 | 已换整数字面量（到 33/35/36） | 同（continue 用字面量） |
| aapt2 / android.jar | build-tools `36.0.0` / `android-36` | build-tools `37.0.0` / `android-37.2`；**compile_resources 须用 CIPD aapt2**（`third_party/android_build_tools/aapt2/cipd/aapt2`，SDK 的 37.0.0 不认 `-Othroughput`） |
| 第 9 章 build_config | 字段在顶层，含 `dependency_zips` | **拆成 3 个文件**；`dist_aar` 的 dependency_zips 是未编译 `*.res.sources` 清单（见 §9.2 / §9.3） |
| 全量 edge 数 | 101,424 | **111,849** |
| 宿主 `minSdk` | 26 | **29** |

### 第 0 章　开工前硬性检查（3 分钟，能省掉几小时的返工）

#### 0.1　host 必须是 Linux

Chromium 官方 `docs/android_build_instructions.md` 明确写：**Windows/macOS 上构建 Android 目标不受支持，也跑不通。** 症状是 `gclient sync` 拉 CIPD NDK 包时在 `prebuilt/linux-x86_64/...` 报 `no such file`，`SYNC_EXIT=1`。这不是配置问题，换参数无解——所以本文假定你的新机器就是 Ubuntu。建议 22.04 / 24.04。

#### 0.2　系统体检

```bash
cat /etc/os-release | head -3          # Ubuntu
nproc && free -g && df -h $HOME       # ≥8 核（-j8 用）、内存+swap ≥ 24G、可用磁盘 ≥100G
python3 --version                      # 记录一下，稍后要换成 3.11
```

#### 0.3　swap（sync 阶段会被 OOM 杀，必须先加）

```bash
sudo fallocate -l 16G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
free -g    # Swap 行应为 16
```

#### 0.4　apt 依赖

```bash
sudo apt-get update
sudo apt-get install -y build-essential git curl unzip python3 pkg-config \
  libglib2.0-dev libnss3-dev libdbus-1-dev
```

**第一组：基础构建依赖（必装）**

| 包 | 作用 | 谁需要它 |
|---|---|---|
| `build-essential` | 提供 `gcc`/`g++`/`make`/`libc6-dev` | **§0.6 编译 gperf 必需**；少数 host 工具也要 |
| `git` | 拉源码、clone depot_tools、应用 patch | 全流程 |
| `curl` | 下载 gperf、uv 安装脚本、CIPD 包 | §0.5 / §0.6 |
| `unzip` | 第 10 章验收时拆 AAR 取 `libwebviewchromium.so` 查 API level | §10 |
| `python3` | Chromium 所有构建脚本都是 Python（`gn`/`ninja` 驱动层、`compile_resources.py`、CIPD 客户端） | 必装，**但版本必须 3.8–3.11**，见 §0.5 |
| `pkg-config` | `gn gen` 用它探测 host 库；headless 服务器最容易缺 | `gn gen` |
| `libglib2.0-dev` | GLib 是 Chromium 基础库（消息循环、容器类型），`base/` 层直接依赖 | 编译期头文件 |
| `libnss3-dev` | NSS 加密库（TLS、证书链），`crypto/` 依赖 | 编译期头文件 |
| `libdbus-1-dev` | D-Bus IPC。Android 目标不链 D-Bus，但 host 端脚本/工具链会探测它 | 编译期 |

**第二组：32 位（armeabi-v7a）专用**

Ubuntu 24.04+ 默认只装 64 位库源，必须先开 i386 架构，否则整个 `apt-get install` 调用 rc=100 失败——连第一组也一起装不上：

```bash
sudo dpkg --add-architecture i386
sudo apt-get update
sudo apt-get install -y libc6-i386 lib32gcc-s1
```

| 项 | 作用 |
|---|---|
| `dpkg --add-architecture i386` | 不是包，是**开关**：打开 i386 库源。漏了这一步，上面整条 install 直接 rc=100 |
| `libc6-i386` | 32 位 glibc 运行库。构建会在 host 上跑 `clang_x86_v8_arm` 这套 32 位交叉编译工具（V8 的 arm32 host 侧产物），它们是 x86 的 32 位 ELF——缺了会报 `No such file or directory`，但 `ls` 明明能看到那个文件 |
| `lib32gcc-s1` | 32 位 libgcc。同上，缺了在链 `clang_x86_v8_arm/*` 时报找不到 `.so.1` |

#### 0.5　Python 必须 3.8–3.11（不能是 3.12+）

M159 的构建脚本在 Python 3.14 上会在 `jinja_template.py` 报
`TypeError: %i format: a real number is required, not dict`，且部分 gyp 工具依赖 3.11 时代的语法。
系统是 3.12/3.13/3.14 的话，构建跑到一半才炸。

先看当前版本：

```bash
python3 --version
```

落在 3.8–3.11 之间就可跳过本节（Ubuntu 22.04 自带 3.10 已满足）；是 3.12+ 则装一个独立的 3.11：

```bash
# 用 uv 装一个独立 3.11（不影响系统 python3）
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv python install 3.11

# 找到它并链到 /usr/local/bin/python3（构建单元 PATH 里 /usr/local/bin 优先）
PY311=$(uv python find 3.11)
echo "$PY311"
sudo ln -sf "$PY311" /usr/local/bin/python3
/usr/local/bin/python3 --version    # 必须是 3.11.x
/usr/local/bin/python3 -c "import sys; print(sys.version)"   # 确认是 3.11.x
```

> 判断标准只有一条：**`/usr/local/bin/python3 --version` 落在 3.8–3.11 之间（3.12+ 会让构建脚本出错）**。
> 构建时 PATH 必须把 `/usr/local/bin` 放前面（`PATH=/usr/local/bin:/usr/bin:/bin:$HOME/depot_tools`），
> 否则 `gn gen` / ninja 的 python 会落到系统 3.14。

#### 0.6　gperf 必须 3.1

blink 的 `color_data.gperf` 生成必需，apt 的 3.3 会破坏生成。ftp.gnu.org 常被墙，用交大镜像：

```bash
cd /tmp
curl -LO https://mirror.sjtu.edu.cn/gnu/gperf/gperf-3.1.tar.gz
tar xzf gperf-3.1.tar.gz && cd gperf-3.1
./configure --prefix=/usr/local && make -j8 && sudo make install
/usr/local/bin/gperf --version    # 应输出 3.1
```

### 第 1 章　装 depot_tools

```bash
cd $HOME
git clone https://chromium.googlesource.com/chromium/tools/depot_tools.git
export PATH=$HOME/depot_tools:$PATH
export DEPOT_TOOLS_UPDATE=0
```

`DEPOT_TOOLS_UPDATE=0` 装出来的 depot_tools 没有 bootstrap，`gn gen` 会报 `python3_bin_reldir.txt not found`，补一步：

```bash
cd $HOME/depot_tools && ./ensure_bootstrap
```

验证：`which gclient gn ninja` 三个都能找到。

把 `export` 写进 `~/.bashrc`，后面每次开新 shell 都不用手动加：

```bash
cat >> ~/.bashrc <<EOF
export PATH=\$HOME/depot_tools:\$HOME/.local/bin:\$PATH
export DEPOT_TOOLS_UPDATE=0
EOF
```

### 第 2 章　拉取 Chromium M159 源码

#### 2.1　生成 .gclient（固定 159.0.8154.112 快照）

```bash
mkdir -p $HOME/chromium159 && cd $HOME/chromium159
cat > .gclient <<'EOF'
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
```

`managed=False` + `@159.0.8154.112` = 钉死版本快照，不跟分支漂移。**版本号必须精确到这个 tag，不能写 `159`。**

#### 2.2　跑 sync（必须脱离会话，防止 SSH 掉线中断）

sync 会被 OOM 杀、也会被 SSH 掉线杀。用 `nohup setsid` 脱离会话跑，全程以当前用户身份运行（**不要加 `sudo`**，否则几十 GB 文件会变成 root 所有，后面 `git apply` / `gn gen` 全部权限报错）。

需要代理才能访问 `chromium.googlesource.com`（直连不通）：

```bash
cd $HOME/chromium159
export PATH=$HOME/depot_tools:$PATH
export DEPOT_TOOLS_UPDATE=0
export http_proxy=http://10.20.3.100:7897 https_proxy=http://10.20.3.100:7897
export no_proxy=localhost,127.0.0.1,::1

nohup setsid gclient sync --no-history --nohooks --jobs 8 > sync.log 2>&1 < /dev/null &
echo "PID: $!"
```

四个要点：

- `setsid` 让进程脱离当前终端会话，SSH 断开不会收到 SIGHUP
- `nohup` 兜底挡掉挂断信号
- `export PATH` 必须在**同一个 shell** 里先执行——`setsid` 启动的子进程继承的是启动它的那个 shell 的环境，换个终端窗口跑就找不到 `gclient`
- **`--no-history` + `--nohooks`**：M159 只拉这个 tag 的源码（depth=1），不拉 git 历史，省掉约 70 GiB / 3000 万对象；hooks 在 sync 之后单独跑（见 2.3）

查看进度：

```bash
tail -f $HOME/chromium159/sync.log
du -sm $HOME/chromium159/src           # 数字在涨 = 正常下载
ps -ef | grep -E "gclient|cipd" | grep -v grep
```

`du` 隔 10 分钟对比一次，数字增长即正常；完全不变超过 20 分钟才算卡住。

**完成判据**（三项都满足）：

```bash
# 1) 无同步进程
ps -ef | grep -E "gclient|cipd" | grep -v grep || echo "无同步进程"

# 2) 日志有收尾输出
grep -E "Syncing projects: 100%|finished" $HOME/chromium159/sync.log | tail -3

# 3) 源码树版本正确（不要拿 .gclient_entries 判完成，它会提前写）
cat $HOME/chromium159/src/chrome/VERSION   # MAJOR=159 MINOR=0 BUILD=8154 PATCH=112
```

> M159 的树：`src/` 约 38 GB（176 个 git 依赖）。
> CIPD NDK 是精简版，完整性以 `sysroot/usr/include` 存在为准。

#### 2.3　sync 完成后跑 hooks

`--nohooks` 跳过的 hook 要补上（生成 `build/util/LASTCHANGE` 等产物，缺了 `gn gen` 会报缺文件）：

```bash
cd $HOME/chromium159
export PATH=$HOME/depot_tools:$PATH DEPOT_TOOLS_UPDATE=0
export http_proxy=http://10.20.3.100:7897 https_proxy=http://10.20.3.100:7897
gclient runhooks
```

#### 2.4　sync 失败/中断怎么办

直接续跑，**不要删 src**（已下的 git 对象全部可复用）：

```bash
# 先确认没有残留进程
ps -ef | grep -E "gclient|cipd" | grep -v grep    # 有输出说明还在跑

# 清掉 gclient 的完成标记（它会提前写，导致误判）
rm -f $HOME/chromium159/.gclient_entries

# 重跑 2.2 的 nohup setsid 命令即可
```

反复在同一个大 dep 上被杀（典型元凶 `VK-GL-CTS`）→ 先单独手工拉那个 dep 再续跑。细节见仓库技能包 `skills/references/sync-recovery.md`。

gclient 报 `Conflicting directory ... moved to .../_bad_scm/...` 是**自动改名保存**（WARNING 不是失败），之后会重新 clone 干净树；不需要人工处理。

### 第 3 章　拉取 agree-webview 定制仓库

```bash
cd $HOME
git clone https://github.com/qimingfeng-work/agree-webview.git
cd agree-webview && git log --oneline -1     # 记下这次构建用的 commit
```

**M159 的修正已全部固化在仓库里**（2 个 patch + 自研源码），clone 下来就能直接用，不需要自己再改源码。

#### 3.1　把打包脚本取出来

打包脚本（补 assets、切辅助 AAR）在 `skills/scripts/` 下，reference 在 `skills/references/`：

```bash
cd $HOME/agree-webview
mkdir -p $HOME/scripts $HOME/references
cp -r skills/scripts/* $HOME/scripts/
cp -r skills/references/* $HOME/references/
ls $HOME/scripts/
```

预期看到：`add_aar_assets.py assemble_aar.py make_res_aars.py make_res_aars_m159.py merge_aars.py recompress_aar.py rebuild_res.py ...`

**主线只需要这 4 个**：`add_aar_assets.py`（补 assets）、`make_res_aars_m159.py` + `make_res_aars.py`（M159 专用的包装脚本，内部 import 原脚本，两个一起拷）、`recompress_aar.py`（产压缩版）。`assemble_aar.py` / `rebuild_res.py` / `merge_aars.py` 主线不用。

> M159 的 `webview_aar.res.build_config.json` 里 dependency_zips 给的是未编译 `*.res.sources` 清单，原 `make_res_aars.py` 直接读会 `KeyError`，所以多了一个 `make_res_aars_m159.py` 包装脚本（见 §9.3）。

### 第 4 章　应用补丁

#### 4.1　先确认树是干净的

```bash
cd $HOME/chromium159/src
git status --short        # 必须为空（未跟踪的只有 sync 产生的 gen 产物）
git rev-parse HEAD        # 记录一下
```

#### 4.2　两个 patch 依次 `--check` + `apply`

M159 仍是 **2 个** patch（M138 起就是这个拆法）：

```bash
cd $HOME/chromium159/src
P=$HOME/agree-webview/patches

for f in 001.java_port.patch 002.build_gn.patch; do
  echo "=== $f ==="
  if git apply --check "$P/$f"; then
    git apply "$P/$f" && echo "OK $f" || { echo "APPLY FAILED $f"; break; }
  else
    echo "CHECK FAILED $f"; break
  fi
done
```

**必须是「检查 → 应用 → 下一个」的串行流程。** 任一 patch 失败立刻 `break`，不要继续往下打。

> `001` 是 65 个 Java 文件的大补丁（约 114 KB），`git apply --check` 会跑几秒，正常。

#### 4.3　验证：应当正好 72 个文件变更

**必须在做第 5 章之前验证**——第 5 章会把 `android_webview/agree/` 作为未跟踪目录塞进 `git status`，届时数字不再是 72。

```bash
git diff --stat | tail -1
```

期望：

```
 72 files changed, 522 insertions(+), 396 deletions(-)
```

72 = 65 个 Java + 5 个 BUILD.gn + `dist_aar.py` + `rules.gni`（两个 patch 合计 +522 / −396）。文件数差一个就说明有 patch 没打上，回看 4.2 的哪个 `FAILED`。

不要用 `git status --short | wc -l` 判断：它会把未跟踪目录按目录折叠成一行，且有新增文件时也计入，数字不可靠。

| patch | 干的事 |
|---|---|
| 001 | 65 个 Java：`android.webkit.*` → `agree.webkit.*` 包名替换、`WebViewDelegate` → `WebViewDelegateWrapper` 抽象、`VERSION_CODES` 常量换数字、`CompatChanges` 降级、agree 定制、M159 专属修复 |
| 002 | `android_webview`/`glue`/`support_library`/`support_library/boundary_interfaces`/`support_library/callback` 五个 BUILD.gn、`dist_aar.py`、`rules.gni`（双 ABI 的 `--abi-mapping`） |

**M159 的 001 里固化的 M159 专属修复**（编译期踩出来的，不要自己改回去）：

- `WebViewChromiumAwInit` 按 M159 上游结构整文件重写（`startChromium` / `initPlatSupportLibrary` 等已删）：
  改走 `StartupController.triggerAndWaitForChromiumStarted(StartupCallSite)` + `SharedStatics` / `ProfileStore`
- 上游 `WebViewDelegate` 形参改 `WebViewDelegateWrapper`；`AconfigFlaggedApiDelegate.isNativeWebViewZygoteEnabled(delegate)`
  → 直接 `false`；`getSelectionActionMenuClient()` → `null`；`getStartupTimestamps()` 上游已无此方法 → 启动耗时统计置 0
- `setTextClassifier(Object)` 保留 `Object` 形参并强转（agree `WebViewProvider` 接口签名是 `Object`）；
  `createPrintDocumentAdapter` 改走 `mAwWebContent`
- `draw fn` 函数表走 `StartupDelegateImpl.getDrawFnFunctionTable()` → `MyDrawFunctor`；
  `WebViewChromium/*` 保留 `MyDrawFnAccess` + 自有 draw functor factory
- `CompatQuirks` 降级：agree 副本里没有 `WebSettings.ENABLE_USER_AGENT_REDUCTION`、
  `WebChromeClient.FileChooserParams.ENABLE_FILE_SYSTEM_ACCESS` → 对应 quirk 直接 true
- `draw_fn` 原生层（`java/src/draw_fn/*`，随 agree 目录拷贝、不在 001 里）：
  `base/android/android_info.h` + `android_info::sdk_int()`、static 裸指针避开 `-Wexit-time-destructors`、
  `base::DoNothing()`、`device_queue_->GetSkiaVkMemoryAllocator()`、文件末尾 `DEFINE_JNI(MyDrawFunctor)`

> ⚠️ 不要重复应用 patch：`git checkout -- .` 回干净树再重来（`android_webview/agree/` 是 untracked，
> `git checkout` 不会清它，需手动 `rm -rf android_webview/agree`）。

### 第 5 章　布置 agree 源码到源码树（两处拷贝，缺一 `gn gen` 报缺文件）

#### 5.1　仓库整体拷到 `android_webview/agree/`

```bash
cd $HOME/chromium159/src
mkdir -p android_webview/agree
cp -r $HOME/agree-webview/{BUILD.gn,java,AndroidManifest.xml,proguard.flags} android_webview/agree/
ls android_webview/agree/    # BUILD.gn java AndroidManifest.xml proguard.flags
```

**`java` 这一层目录名必须保留。** `BUILD.gn` 里所有源文件路径都写成 `"java/src/agree/webkit/xxx.java"`、`"java/src/draw_fn/xxx.cc"` 这样的相对路径，`cp -r $HOME/agree-webview/java/* ...` 会剥掉 `java/` 这一层，`gn gen` 立刻报 `Unable to load ".../agree/BUILD.gn"` 里引用的 target 找不到。

预期结构：

```
android_webview/agree/
├── BUILD.gn
├── AndroidManifest.xml
├── proguard.flags
└── java/
    ├── res_webkit/
    └── src/
        ├── agree/webkit/
        ├── android/webkit/
        ├── draw_fn/          ← .cc/.h，编译时会真正被编进去
        └── org/chromium/
```

> 路径不能自己改。`draw_functor.cc` 里的 include 写死了 `"android_webview/agree/java/src/draw_fn/xxx.h"`，jni 头写死了 `"android_webview/agree/draw_fn_impl_jni_headers/MyDrawFunctor_jni.h"`。

#### 5.2　`java/res_webkit/` 并入 `android_webview/java/`

```bash
cd $HOME/chromium159/src
cp -r $HOME/agree-webview/java/res_webkit/* android_webview/java/
ls android_webview/java/ | head    # 应多出 layout/ menu/
```

这一步漏掉不会让 `gn gen` 失败（GN 不检查资源文件是否存在），但会在第 9 章产 R.txt 时暴露——资源条目缺失，辅助 AAR 打出来是空的。

> **不要整目录覆盖合并 `java/`。** 仓库的 `java/src/org/chromium/android_webview/ProductConfig.java`（以及 `BuildConfig.java`/`NativeLibraries.java`）由 agree 的 `BUILD.gn` 显式列出，必须拷到 `android_webview/agree/` 下——只做 `res_webkit`→`java/` 这一份资源拷贝。

#### 5.3　确认 draw_fn 与注解包已是 M159 适配版

```bash
grep -l "android_info.h" $HOME/chromium159/src/android_webview/agree/java/src/draw_fn/*.cc
grep -n "GetSkiaVkMemoryAllocator\|DEFINE_JNI" $HOME/chromium159/src/android_webview/agree/java/src/draw_fn/draw_functor.cc
grep -n "org.jni_zero" $HOME/chromium159/src/android_webview/agree/java/src/agree/webkit/MyDrawFunctor.java
```

有输出 = 仓库里的版本已经是 M159 适配的（`overlays_manager.cc` 用 `android_info.h`，
`draw_functor.cc` 用 `GetSkiaVkMemoryAllocator` + `DEFINE_JNI(MyDrawFunctor)`，
`MyDrawFunctor` 的 `@JNINamespace/@NativeMethods` 用 `org.jni_zero`）。**这一步不用你做，仓库里已经是改好的**，只是确认一下没有拷错版本。

#### 5.4　两处拷贝改完，才能进第 6 章

第 4、5 章都在改源码树，`gn gen` 只在两者都完成后跑一次即可。若先 gen 再补第 5 章，必须重跑第 6 章——GN 会缓存上一次的文件列表，新增的源文件不会自动出现在构建图里。

### 第 6 章　gn gen（第一道验收关口，几秒出结果）

```bash
cd $HOME/chromium159/src
export PATH=/usr/local/bin:/usr/bin:/bin:$HOME/depot_tools DEPOT_TOOLS_UPDATE=0

./buildtools/linux64/gn gen out/AarRelease --args='target_os="android" target_cpu="arm64" is_debug=false is_official_build=true chrome_pgo_phase=0 use_gio=false clang_use_default_sample_profile=false'
```

参数含义：

- `target_os="android"` —— 必填。不写默认构 host（Linux 桌面），headless 服务器会挂在 pkg-config/atk
- `target_cpu="arm64"` —— **只要一个 out**。`enable_agree_arm` 默认 true + `abi_mapping` 会在同一次构建里产出 arm64-v8a + armeabi-v7a 双 ABI
- `is_debug=false` + `is_official_build=true` —— release 构建
- `chrome_pgo_phase=0` —— 跳过 PGO
- `use_gio=false` —— 少 host 依赖
- **`clang_use_default_sample_profile=false` —— M138 起必需**：`build/config/compiler/BUILD.gn` 在
  `is_official_build + chrome_pgo_phase=0` 下会去要 `chrome/android/profiles/afdo.prof`（AFDO/PGO profile），
  源码树里没有这个文件 → ninja 报 `afdo.prof, needed by ... missing and no known rule`。关掉默认 profile 即可
- **不要加** `android_static_analysis`。M159 官方构建默认就是 `"build_server"`（PGO 关掉后不阻塞），显式设置没有收益
- **不要改** `default_min_sdk_version`（M159 原生 29，Android 10；`min_supported_sdk_version = 23`）。`agree` 的 `BuildConfig.MIN_SDK_VERSION = 29` 与内核 `.so` 的 `.note.android.ident = 0x1d (29)` 一致；要降到 26/24 属于另一项工作（gn args 传 `default_min_sdk_version=26` 后 `gn clean` 重编），别只改 Java 常量
- 若 `gn gen` 报 `//out/.../snapshot_blob.bin is listed as an input ... not generated by any dependencies`：`agree/BUILD.gn` 的 `copy_snapshot_blob` 缺 `//v8:run_mksnapshot_default` dep（M159 仓库已带）

- 用 `./buildtools/linux64/gn`（树内自带），不要用 depot_tools 的 gn

**成功输出**：

```
Done. Made 92310 targets from 4799 files in 19923ms
```

#### 6.1　验证双 ABI 在图里

```bash
./third_party/ninja/ninja -C out/AarRelease -t targets all | grep libwebviewchromium
```

**必须同时看到两条**：

```
libwebviewchromium.so: solink
android_clang_arm/libwebviewchromium.so: android_clang_arm_solink
```

只有一条 = 双 ABI 没生效，别开始编译（会白等几小时才发现只有单 ABI）。

#### 6.2　javac 关口（可选但强烈建议，几分钟出结果，能提前发现 Java 名引用问题）

```bash
./third_party/ninja/ninja -C out/AarRelease -j8 \
  android_webview/glue:glue_java__compile_java \
  android_webview/support_library:support_lib_glue_java__compile_java \
  android_webview/support_library/boundary_interfaces:boundary_interface_java__compile_java \
  android_webview/support_library/callback:callback_java__compile_java \
  android_webview/agree:webkit_glue_java__compile_java \
  android_webview/agree:draw_fn_impl_java__compile_java \
  android_webview/agree:copy_webkit_java__compile_java
```

7 个 target 全过 = Java 侧移植没问题；失败 → 回第 4 章看 001 是否漏打。

### 第 7 章　编译（第二道关口，8 核机器约 24 小时）

#### 7.1　脱离会话跑（不加 sudo）

编译产物必须归当前用户所有——加了 `sudo` 之后 `out/AarRelease/` 全变成 root 所有，后面第 8、9 章改 AAR 会全部权限拒绝。所以这里用和 §2.2 sync 相同的 `nohup setsid`（或 `systemd-run`）：

```bash
cd $HOME/chromium159/src
export PATH=/usr/local/bin:/usr/bin:/bin:$HOME/depot_tools DEPOT_TOOLS_UPDATE=0

nohup setsid bash -c '
cd $HOME/chromium159/src
export PATH=/usr/local/bin:/usr/bin:/bin:$HOME/depot_tools
third_party/ninja/ninja -C out/AarRelease -j8 webview_aar
echo "EXIT=$?"
' > $HOME/chromium159/aar_build.log 2>&1 < /dev/null &

echo "PID=$!"
```

`setsid` 脱离终端会话，SSH 掉线不收 SIGHUP；`nohup` 兜底。

`-j8` 按核数调：`nproc` 少于 8 就用 `-j$(nproc)`。内存 < 16 GB 且没配 swap 时降到 `-j4`。M159 在 8 核/15 GB 机器上实测 `-j10` 可用（`-j12` 没有收益，load 会到 13 并和链接抢内存）。**ThinLTO 链接（`clang++ -shared` → `ld.lld @/tmp/response-*.txt`）是本机内存峰值：RSS 约 13 GB、单次 5.5–6 小时、期间几乎无进度输出，不要当它卡死。**

#### 7.2　看进度

```bash
tail -f $HOME/chromium159/aar_build.log
ps -ef | grep ninja | grep -v grep
```

ninja 的状态行 `[N/M]` 里 **N 是「已启动」的 edge 数，不是「已完成」**，任意时刻 `N ≈ 已完成 + 10`。全量约 **111,849** 个 edge。看到 `N` 已接近 `M` 但命令还在跑是正常的（M159 最后 2 个 edge 是 arm32 链接完成后才出的 `dist_aar` 打包）。

编译期间会刷大量 `warning:`，Chromium 默认开得多，不影响结果。

#### 7.3　判完成：三件套

```bash
grep -E "^EXIT=|ninja: build stopped" $HOME/chromium159/aar_build.log | tail -3
                                                      # EXIT=0 且无 build stopped
$HOME/chromium159/src/third_party/ninja/ninja -C $HOME/chromium159/src/out/AarRelease -n webview_aar | tail -1
                                                      # 期望 "ninja: no work to do."
ls -lh $HOME/chromium159/src/out/AarRelease/agree.webkit.webview-v1.0.0.aar
```

日志尾 **不能有** `FAILED:` / `ninja: build stopped`。

#### 7.4　失败怎么办

ninja 支持续跑，修好问题直接重跑 7.1 的命令（进度会重计数）。

大部分失败是环境问题，按报错对症：

| 报错 | 原因 | 处理 |
|---|---|---|
| `FileNotFoundError: 'gperf'` | 没装 3.1 或 PATH 里没有 /usr/local/bin | 回 0.6 |
| `ModuleNotFoundError: No module named 'imp'` | Python 是 3.12+ | 回 0.5，把 `/usr/local/bin/python3` 指到 3.11 |
| `TypeError: %i format: a real number is required, not dict` | python3 是 3.14（jinja_template.py） | 构建 PATH 前置 `/usr/local/bin`（见 0.5） |
| `FileNotFoundError ... clang_x86_v8_arm/*` | 缺 32 位运行库 | 回 0.4 的 i386 那两条 |
| `Killed` / OOM | swap 不足或 `-j8` 太高 | 加 swap，或降到 `-j4` |
| `afdo.prof ... missing and no known rule` | gn args 少了 `clang_use_default_sample_profile=false` | 回第 6 章补参数重 gen |
| `third_party/devtools-frontend/src/node_modules/@types/filesystem/index.d.ts ... missing` | sync 时 node_modules 没装全 | 在树根 `gclient sync --nohooks`（M159 实测补回 531 个包） |
| `third_party/devtools-frontend/src/third_party/esbuild/esbuild ... missing` | esbuild 未下载 | `cipd ensure -root third_party/esbuild -ensure-file <(echo 'infra/3pp/tools/esbuild/linux-amd64 version:3@0.28.2.chromium.2')`（需要代理，`https_proxy`） |
| `snapshot_blob.bin is listed as an input ... not generated by any dependencies`（gn gen） | `agree/BUILD.gn` 的 `copy_snapshot_blob` 缺 dep | 确认 `"//v8:run_mksnapshot_default"` 在 deps 里（M159 仓库已带） |
| `draw_functor.cc : error: no member named 'DoNothingAs'` / `'CreateSkiaVulkanMemoryAllocator'` / `'base/android/build_info.h' file not found` / `-Wexit-time-destructors` | 用了 M138 时代的 draw_fn 原生 API | 确认拷的是 M159 版仓库（见 §5.3）；这些是 M159 API 漂移 |
| `incompatible types: agree.webkit.WebViewClient cannot be converted` | 001 没打全（`onWebViewClientUpdated` 没注释） | 回 4.2 重打 001 |
| `method does not override ...` on `setTextClassifier` | 001 没打全 | 回 4.2 重打 001 |
| `Unresolved dependencies`（gn gen） | `BUILD.gn` 里还写着 `//base:jni_java` | 仓库已是 `//third_party/jni_zero:jni_zero_java`，确认 clone 的是 `chromium_159.0.8154.112` 分支 |

**ThinLTO 链接阶段内存峰值最高。** 如果链接反复 OOM，把 `-j8` 临时降到 `-j2` 重跑（增量，只重跑剩下的 edge）。

#### 7.5　这一步的产物说明

`out/AarRelease/agree.webkit.webview-v1.0.0.aar` 此时**只有** `classes.jar` + `jni/` 双 ABI。`R.txt` 是 0 字节、**没有 `assets/`、没有 `res/`、没有 R 类**——这是 `dist_aar` 模板的设计使然，不是失败。**不要删除这个 out 目录**，后面补 assets 要用里面的源文件。

### 第 8 章　补 assets（不补则 App 启动即崩）

`dist_aar` 不打包 `android_assets`，产物缺 `resources.pak` / `icudtl.dat` / `locales` / V8 快照。`aw_resource_bundle.cc` 硬编码读取 `assets/resources.pak`，缺了启动直接崩。

```bash
cd $HOME/chromium159/src
python3 $HOME/scripts/add_aar_assets.py \
  --aar out/AarRelease/agree.webkit.webview-v1.0.0.aar \
  --out out/AarRelease
```

脚本自动做四件事：

1. 补 `chrome_100_percent.pak`、`resources.pak`、`icudtl.dat`（全部 STORE 不压缩）
2. 补 `stored-locales/*.pak`
3. 按 `out/AarRelease/args.gn` 的 `target_cpu` 命名快照：arm64 → `snapshot_blob_64.bin`
4. **自动从 `out/AarRelease/android_clang_arm/snapshot_blob.bin` 补 `snapshot_blob_32.bin`**——单 out 双 ABI 下 32 位进程只读 `_32` 这个名字，缺了 32 位进程报 `FATAL: Error loading V8 startup snapshot file`

验证：

```bash
python3 - <<'PY'
import os, zipfile
z = zipfile.ZipFile(os.path.expanduser("~/chromium159/src/out/AarRelease/agree.webkit.webview-v1.0.0.aar"))
print("testzip:", z.testzip())
a = [n for n in z.namelist() if n.startswith("assets/")]
print("assets 条目数:", len(a))
for need in ["assets/resources.pak","assets/icudtl.dat","assets/chrome_100_percent.pak",
             "assets/snapshot_blob_64.bin","assets/snapshot_blob_32.bin"]:
    print(("OK  " if need in z.namelist() else "MISS"), need)
print("jni:", sorted({n.split('/')[1] for n in z.namelist() if n.startswith("jni/")}))
PY
```

期望（M159 实测）：`testzip None`、assets **330** 项（其中 324 个 `stored-locales/*.pak`，M138 只有 87 项是因为 locale 列表变长）、含 `snapshot_blob_64.bin` + `snapshot_blob_32.bin`、`jni: ['arm64-v8a', 'armeabi-v7a']`。

> **幂等**：脚本跳过已存在的条目，重跑安全。ninja 一旦重新产 AAR，assets 就没了，必须重跑这一步。

### 第 9 章　生成 4 个辅助资源 AAR

#### 9.1　为什么需要它们

主 AAR 的 R.txt 是 0 字节、没有 `res/`、`classes.jar` 里没有 R 类（`dist_aar` 不跑 `aapt2 link`）。而内核代码 `getstatic` 引用了多个 `org.chromium.*` 的 R 包。**AGP 集成 AAR 时只为一个 AAR 生成一个 R 类包**（包名取自该 AAR 的 manifest package），与 R.txt 里列了多少包无关——所以单 AAR 结构上不可能覆盖全部，必须 5-AAR 拆包。

| 辅助 AAR | manifest package |
|---|---|
| `agree-res-ui.aar` | `org.chromium.ui` |
| `agree-res-content.aar` | `org.chromium.content` |
| `agree-res-android_webview.aar` | `org.chromium.android_webview` |
| `agree-res-embedder_support.aar` | `org.chromium.components.embedder_support.delegate` |

#### 9.2　先产一份全量真实 R.txt（aapt2 link 一次）

R.txt 与 CPU 无关，做一次即可。**必须在 out 目录里执行**（路径都相对 out），且 **必须用 3.11 的 python3**：

M159 与 M138 有三点不同，照 M138 的命令会直接报错：

1. **build_config 拆成了 3 个文件**：`webview_aar.build_config.json` 只有 dex/assets 字段；
   `dependency_zips` + `dependency_zip_overlays` 在 **`webview_aar.res.build_config.json`**；
   没有 `extra_package_names`（去掉 `--extra-res-packages`）。
2. **`dist_aar` 的 dependency_zips 是未编译的 `*.res.sources` 清单**（每行一个资源文件路径），
   而 `compile_resources.py` 要的是 aapt2 compile 产出的 `.flat` 压缩包：
   把 `gen/<dir>/<name>.res.sources` 映射回 `obj/<dir>/<name>.resources.zip`，
   **若存在 `obj/<dir>/<name>.compiled.resources.zip` 则优先用它**（grd 字符串 target 的
   `.resources.zip` 是未编译 XML，aapt2 会报 `uncompiled XML file passed as argument`）。
   overlays（30 个 androidx 条目）同样映射且**必须带上**，否则 link 报
   `attr/colorControlActivated ... not found`。
3. **aapt2 必须用 CIPD 那个**：`third_party/android_build_tools/aapt2/cipd/aapt2`（2.20-16666295）。
   SDK 的 `build-tools/37.0.0/aapt2` 不认 M159 compile_resources 传的 `-Othroughput`
   （`unknown option '-Othroughput'`）。

先把映射后的 zip 清单写成 JSON：

```bash
cd $HOME/chromium159/src/out/AarRelease
/usr/local/bin/python3 - <<'PY'
import json, os
bc = json.load(open("gen/android_webview/agree/webview_aar.res.build_config.json"))
def conv(lst):
    out = []
    for p in lst:
        if p.endswith(".res.sources"):
            p = p.replace("gen/", "obj/", 1).replace(".res.sources", ".resources.zip")
        c = p.replace(".resources.zip", ".compiled.resources.zip")
        out.append(c if os.path.exists(c) else p)
    return out
json.dump({"dependency_zips": conv(bc["dependency_zips"]),
           "dependency_zip_overlays": conv(bc.get("dependency_zip_overlays", []))},
          open("/tmp/agree_res_cfg.json", "w"))
PY
```

再 link：

```bash
/usr/local/bin/python3 ../../build/android/gyp/compile_resources.py \
  --aapt2-path ../../third_party/android_build_tools/aapt2/cipd/aapt2 \
  --android-manifest ../../android_webview/agree/AndroidManifest.xml \
  --include-resources ../../third_party/android_sdk/public/platforms/android-37.2/android.jar \
  --dependencies-res-zips "@FileArg(/tmp/agree_res_cfg.json:dependency_zips)" \
  --dependencies-res-zip-overlays "@FileArg(/tmp/agree_res_cfg.json:dependency_zip_overlays)" \
  --min-sdk-version 29 --target-sdk-version 37 \
  --arsc-path /tmp/agree.arsc --r-text-out /tmp/agree_R.txt --srcjar-out /tmp/agree_R.srcjar
```

**M159 用 build-tools `37.0.0` + `android-37.2`**（`ls $HOME/chromium159/src/third_party/android_sdk/public/{build-tools,platforms}/`
确认），但 aapt2 本身用上面的 CIPD 路径。

> `webview_aar.build_config.json` 是 ninja 构建第 7 章之后才生成的（构建到 AAR 打包阶段）。
> 如果这个文件还不存在，说明构建还没跑到最后，等第 7 章完成。

验证：

```bash
wc -l /tmp/agree_R.txt                                   # 应有上千行（M159 实测 2982）
grep -c "int array\|int layout" /tmp/agree_R.txt         # > 0（M159 实测 73）
```

> 如果 `python3` 用的是系统 3.12+，会报 `'NoneType' object is not subscriptable`（`parallel.py` 的兼容问题）——所以这里显式写 `/usr/local/bin/python3`。
> 输出里 `Found abs path in depfile` 的警告无害。

#### 9.3　生成 4 个辅助 AAR

```bash
mkdir -p $HOME/dist
cd $HOME/chromium159/src
python3 $HOME/scripts/make_res_aars_m159.py \
  --out out/AarRelease \
  --r-txt /tmp/agree_R.txt \
  --dist $HOME/dist
```

**M159 必须用 `make_res_aars_m159.py`**（不是 `make_res_aars.py`）：它是原脚本的薄包装，先读
`webview_aar.res.build_config.json` 的 `dependency_zips` + `dependency_zip_overlays`，
把每个 `*.res.sources` 清单物化成临时 zip（entry 名 `res/<qualifier>/<file>`，放在
`obj/<grp>/_m159_<i>.zip` 以驱动原脚本的 `classify()`），再调用原脚本的 `main()`。
原脚本直接跑会因为旧 `webview_aar.build_config.json` 里没有 `dependency_zips` 而 `KeyError`。

分组规则同 M138：按 `obj/ui/`、`obj/content/`、`obj/android_webview/`、`obj/components/embedder_support/`
前缀拆 res，再用全量 R.txt 筛出各包的资源清单。

**脚本里硬编码了作者参考 AAR 的路径** `/root/dist/agree-res-*.aar`（兜底资源名来源）。新服务器上没有这些文件，脚本会打印：

```
[WARN] 作者参考 AAR 不存在: /root/dist/agree-res-ui.aar，改用 res 目录资源名
```

**这个 WARN 可以忽略**——它自动退回到用重组后的 `res/` 目录资源名，效果等价。不要为了消警告去手工改脚本常量。

预期输出：

```
[INFO] agree-res-content.aar: 跨模块补齐 N 个资源: [...]
OK: agree-res-ui.aar  package=org.chromium.ui  res=446  R.txt=896 行
OK: agree-res-content.aar  package=org.chromium.content  res=348  R.txt=81 行
OK: agree-res-android_webview.aar  package=org.chromium.android_webview  res=355  R.txt=45 行
OK: agree-res-embedder_support.aar  package=org.chromium.components.embedder_support.delegate  res=346  R.txt=61 行
```

> 以上 res/R.txt 是 M159 实测值。res 文件数比 M138（180/104/100/97）多，因为 M159 的
> 每个 res.sources 清单各自带 values 文件、物化后不合并同名 values；R.txt 行数差异不大。

#### 9.4　验证辅助 AAR

```bash
python3 - <<'PY'
import zipfile, os
for f in ["agree-res-ui.aar","agree-res-content.aar",
          "agree-res-android_webview.aar","agree-res-embedder_support.aar"]:
    p = os.path.expanduser("~/dist/") + f
    z = zipfile.ZipFile(p)
    mani = z.read("AndroidManifest.xml").decode()
    pkg = mani.split('package="')[1].split('"')[0]
    rtxt = z.read("R.txt").decode()
    n_lines = len(rtxt.splitlines())
    n_res = len([n for n in z.namelist() if n.startswith("res/")])
    n_arr = len([l for l in rtxt.splitlines() if l.startswith("int array") or l.startswith("int layout")])
    print(f"{f:35s} pkg={pkg:50s} R.txt={n_lines:4d}行 res={n_res:4d} array/layout={n_arr:3d} testzip={z.testzip()}")
PY
```

**关键判据**：`array/layout > 0` 且 `res/` 里有对应文件。content 模块缺 `R$array` 会在运行期 `ClassNotFoundException` → JNI 注册失败 → 进程 abort（实测踩过）。

#### 9.5　主 AAR 放到交付目录

```bash
cp $HOME/chromium159/src/out/AarRelease/agree.webkit.webview-v1.0.0.aar $HOME/dist/
ls -lh $HOME/dist/
```

#### 9.6　产压缩版主 AAR（可选，体积约降到 40%）

`dist_aar` 产物全部是 STORE（不压缩），AAR 体积 = 各 entry 之和，M159 实测 **约 303 MB**（317,288,021 B，补 assets 后）。其中 `jni/*/libwebviewchromium.so`（arm64 199,887,432 B / arm32 90,826,444 B）和 `classes.jar` 占 95% 且都能大幅压缩。

**必须在 §8 补完 assets 之后再压**，否则压缩的是一个还没补 assets 的残缺包。

```bash
python3 $HOME/scripts/recompress_aar.py \
  --aar $HOME/dist/agree.webkit.webview-v1.0.0.aar \
  -o $HOME/dist/agree.webkit.webview-v1.0.0.compressed.aar
```

脚本只把 `.so` / `.jar` / `.dex` 改成 DEFLATE，`assets/*.pak|bin|dat` 保持 STORE（内核要 mmap 加载，压了会崩）。

预期输出：

```
OK: /home/agree/dist/agree.webkit.webview-v1.0.0.compressed.aar
    xxx.x MB -> xx.x MB
```

**两个版本内容一致，宿主二选一**：

| 版本 | 体积 | 宿主额外配置 |
|---|---|---|
| `agree.webkit.webview-v1.0.0.aar` | **303 MB** | 无 |
| `agree.webkit.webview-v1.0.0.compressed.aar` | **157 MB** | **必需** `androidResources { useLegacyPackaging true }`（或 manifest 的 `android:extractNativeLibs="true"`） |

压缩版把 `.so` 改成 DEFLATE 后 APK 里它也是压缩的，系统无法直接 mmap APK 内的 `.so`，必须让 AGP 在安装时解压出来。漏配的表现是启动即 `UnsatisfiedLinkError`。

> 不要用 `-o` 之外的写法——不传 `-o` 会原地覆盖未压缩版，两个交付文件就只剩一个了。

### 第 10 章　验收清单（交付前逐条过）

```bash
cd $HOME/dist

# 1) 主 AAR：双 ABI + assets 齐全 + zip 完整
python3 - <<'PY'
import os, zipfile
p = os.path.expanduser("~/dist/agree.webkit.webview-v1.0.0.aar")
z = zipfile.ZipFile(p)
names = z.namelist()
assert z.testzip() is None, "zip 损坏"
abis = sorted({n.split('/')[1] for n in names if n.startswith("jni/")})
assert abis == ["arm64-v8a","armeabi-v7a"], f"ABI 不全: {abis}"
for a in ["assets/resources.pak","assets/icudtl.dat",
          "assets/snapshot_blob_64.bin","assets/snapshot_blob_32.bin"]:
    assert a in names, f"缺 {a}"
print("主 AAR OK  assets条目=%d  ABI=%s" % (len([n for n in names if n.startswith("assets/")]), abis))
PY

# 2) 内核 NDK api level 必须是 29（0x1d）；若看到 0x1a(26)/0x18(24) 说明构建配置被覆盖过
cd /tmp && rm -rf abc && mkdir abc && cd abc
unzip -o -q $HOME/dist/agree.webkit.webview-v1.0.0.aar 'jni/arm64-v8a/*'
readelf -x .note.android.ident jni/arm64-v8a/libwebviewchromium.so | head -5
# 期望：Android ABI: 29  →  0x1d

# 3) 压缩版：.so 变 DEFLATE、assets 仍是 STORE、zip 完整
python3 - <<'PY'
import os, zipfile
p = os.path.expanduser("~/dist/agree.webkit.webview-v1.0.0.compressed.aar")
if not os.path.exists(p):
    print("SKIP 压缩版未生成"); raise SystemExit
z = zipfile.ZipFile(p)
assert z.testzip() is None, "zip 损坏"
so = z.getinfo("jni/arm64-v8a/libwebviewchromium.so")
pak = z.getinfo("assets/resources.pak")
assert so.compress_type == zipfile.ZIP_DEFLATED, "压缩版 .so 仍是 STORE"
assert pak.compress_type == zipfile.ZIP_STORED, "assets 被压了，内核 mmap 会失败"
print("压缩版 OK  %.1f MB" % (os.path.getsize(p)/1048576))
PY

# 4) 文件清单
ls -lh $HOME/dist/*.aar
```

期望 `$HOME/dist` 里 5–6 个文件：主 AAR + 4 个辅助资源 AAR（+ 可选的压缩版主 AAR）。**交付目录只放产物**——中间目录（`_res_ui/` 之类）如果也在里面，删掉。

#### 装机验证（有设备时）

```bash
adb install -r your-app.apk
adb logcat | grep -E "cr_WVCFactoryProvider|cr_LibraryLoader"
```

应看到：

```
I cr_WVCFactoryProvider: Loaded version=159.0.8154.112 minSdkVersion=29 isBundle=false ...
I cr_LibraryLoader: Successfully loaded native library
```

宿主 App 侧两项**必须**配（否则白屏/崩溃，与本 AAR 无关但一定会踩）：

```gradle
android {
    androidResources { noCompress 'bin', 'pak', 'dat' }   // icudtl 是 .dat，只配 bin/pak 不够

    // 仅用压缩版主 AAR 时需要：.so 是 DEFLATE，必须让 AGP 安装时解压出来
    // androidResources { useLegacyPackaging true }
}
dependencies { implementation 'com.google.protobuf:protobuf-javalite:3.21.12' }
```

完整集成要求见仓库 `README.zh-CN.md` 第 3 节。

### 第 11 章　常见坑速查

| 现象 | 根因 | 处理 |
|---|---|---|
| `SYNC_EXIT=1`，报 `prebuilt/linux-x86_64/... no such file` | 在 macOS 上编 Android | 换 Linux host，参数无解 |
| sync 被 `Killed` | swap 不足 | 加 16G /swapfile，`-j8`→`-j4` |
| sync 直连超时 / 403 | 没走代理 | 加 `http_proxy=http://10.20.3.100:7897`（§2.2） |
| 以为 sync 完了其实没完 | 看了 `.gclient_entries` | 用三者齐判据（§2.2），看 `chrome/VERSION` |
| `gn gen` 报 `Unresolved dependencies`（缺 `//base:jni_java`） | 仓库 `BUILD.gn` 是旧版 dep 写法 | 确认 clone 的是 `chromium_159.0.8154.112` 分支（`//third_party/jni_zero:jni_zero_java`） |
| `gn gen` 报 `Assignment had no effect` | 用了 M159 模板不消费的变量 | 删掉那个参数 |
| `gn gen` 报缺 `xxx__header` | deps 指向 `group()` | 改成直接指向 `android_library` / `java_library` 目标 |
| javac 报 `could not resolve webkit` | patch 改了 import 但没加 dep | 检查 002 是否打上（§4.3 应为 72 文件） |
| javac 报 `incompatible types: agree.webkit.WebViewClient` / `WebViewDelegateWrapper cannot be converted to WebViewDelegate` | 001 没打上，或上游 M159 新接口未降级（§4.3 的 M159 修复） | 重打 001（§4.2） |
| javac 报 `method does not override` on `setTextClassifier` | 001 的 `setTextClassifier(Object)` hunk 没打上 | 重打 001（§4.2） |
| javac 报 `org.chromium.base.annotations.NativeMethods` 找不到 | `MyDrawFunctor.java` 还是旧注解包 | 仓库应是 `org.jni_zero.*`，确认没拷到旧版 |
| `gn gen` 报 `Unable to load ".../agree/BUILD.gn"` | 复制时剥掉了 `java/` 这一层 | 按 §5.1 用花括号形式复制，保留 `java` 目录名 |
| 第 9 章 R.txt 为空 / 辅助 AAR 没资源 | 漏了 §5.2 的 `res_webkit` 拷贝 | 补做 §5.2 后重跑第 9 章 |
| 编译中 `FileNotFoundError: 'gperf'` | 没装 3.1 或 PATH 漏 /usr/local/bin | §0.6 + unit 的 `--property=Environment=PATH=...` |
| `./configure` 报 `no acceptable C compiler found in $PATH` | 没装 `build-essential`（gcc/make 都缺） | §0.4 装 build-essential，然后 `rm -rf gperf-3.1` 解压重来（残留 config.status 会让重试继续失败） |
| 编译中 `No module named 'imp'` / py3.14 的 argparse help 报 `%i format` | Python ≥3.12 | §0.5，把 `/usr/local/bin/python3` 指到 3.11 |
| `TypeError: %i format: a real number is required, not dict` | python3 是 3.14 | 构建 PATH 前置 `/usr/local/bin` |
| `afdo.prof ... missing and no known rule` | gn args 少了 `clang_use_default_sample_profile=false` | 回第 6 章加参数重 gen |
| ninja 进度到 M 但命令还在跑 | `[N/M]` 中 N 是启动数不是完成数 | 等，看 `ps -ef \| grep ninja` |
| 打出来的 AAR 缺 assets | 忘了跑 `add_aar_assets.py` | §8，且每次重编都要重跑 |
| 用压缩版 AAR 启动即 `UnsatisfiedLinkError` | `.so` 是 DEFLATE，宿主没让 AGP 解压 | 宿主加 `useLegacyPackaging true`（§9.6） |
| 压缩版压完 `assets/*.pak` 也是 DEFLATE | 用了通用 zip 压缩而非 `recompress_aar.py` | 必须用 §9.6 的脚本，它只压 `.so/.jar/.dex` |
| 32 位设备启动 `FATAL: Error loading V8 startup snapshot file` | 缺 `snapshot_blob_32.bin` | §8 的脚本会自动补，验证 assets 清单 |
| `ClassNotFoundException: org.chromium.content.R$array` | 辅助 AAR 的 R.txt 没覆盖该资源类型 | §9.4 检查 array/layout 计数 |
| 改了源码但产物没变 | ninja 启动时就把计划算完了，构建中改的源码不进本次 | 等构建结束再跑增量 ninja，然后重跑 §8–9 |
| 32 位崩溃 / `.so` 加载失败 | 只产出单 ABI | §6.1 的目标列表检查 |
| 想套 M138 的 patch | M159 重构了 glue（`AwWebContents`→`AwWebContent`、`WebViewChromiumAwInit` 改 `StartupController`、draw_fn 函数表/new API），check 大量失配 | 用仓库 M159 重新生成的 2 个 patch（§4.2） |
| 第 9 章 `compile_resources.py` 报 `KeyError: 'dependency_zips'` | M159 的 `webview_aar.build_config.json` 已不含该字段 | 读 `webview_aar.res.build_config.json`，并按 §9.2 把 `*.res.sources` 映射成 `.resources.zip` |
| 第 9 章 aapt2 报 `unknown option '-Othroughput'` | 用了 SDK 的 `build-tools/37.0.0/aapt2` | 用 `third_party/android_build_tools/aapt2/cipd/aapt2`（§9.2） |
| 第 9 章 aapt2 报 `uncompiled XML file passed as argument` | 映射时不存在的 grd target 只有 `.resources.zip`（未编译） | 优先用同目录 `*.compiled.resources.zip`（§9.2 的 `conv()`） |
| 第 9 章 aapt2 报 `attr/colorControlActivated ... not found` | 漏传 `--dependencies-res-zip-overlays` | 映射后的 overlays 一起传（§9.2） |
| `make_res_aars.py` 报 `KeyError: 'dependency_zips'` | M159 的 dist_aar build_config 结构与 M138 不同 | 用 `make_res_aars_m159.py`（§9.3） |
| 链接阶段 `ld.lld` 长时间无输出 / load 13 | 正常，ThinLTO 链接（每 ABI 5.5–6 小时、RSS ~13 GB） | 看 `ld.lld` 的 CPU/RSS 在涨就别打断 |
| 想省时间把 `-j` 提到 12 | 8 核/15 GB 上 `-j12` 无收益且和链接抢内存 | 用 `-j10`（8 核实测上限），链接阶段降 `-j2` |

### 第 12 章　全流程一页速览

```bash
# ── 环境 ─────────────────────────────────────────
# 0.1 Linux host；0.3 swap 16G；0.4 apt 依赖(+i386)；0.5 python3.11；0.6 gperf 3.1
# 1   git clone depot_tools → PATH；DEPOT_TOOLS_UPDATE=0；ensure_bootstrap
# ── 源码 ─────────────────────────────────────────
# 2   .gclient(@159.0.8154.112, managed=False, target_os=["android"])
#     带 http_proxy 跑 nohup setsid gclient sync --no-history --nohooks -j8
#     补 gclient runhooks；判据：chrome/VERSION 是 159.0.8154.112
# 3   git clone agree-webview（分支 chromium_159.0.8154.112）
#     cp -r skills/scripts/* skills/references/* → $HOME/{scripts,references}
# ── 打补丁 ───────────────────────────────────────
# 4   git apply 001.java_port.patch 002.build_gn.patch（逐个 check→apply，失败即停）
#     git diff --stat | tail -1  == 72 files changed, +522 / -396
# ── 布源码 ───────────────────────────────────────
# 5   cp -r agree-webview/{BUILD.gn,java,AndroidManifest.xml,proguard.flags} \
#         src/android_webview/agree/        （java/ 这一层必须保留）
#     cp -r agree-webview/java/res_webkit/* src/android_webview/java/
#     两处拷贝做完才能进第 6 章
# ── 编译 ─────────────────────────────────────────
# 6   ./buildtools/linux64/gn gen out/AarRelease --args='target_os="android" \
#        target_cpu="arm64" is_debug=false is_official_build=true \
#        chrome_pgo_phase=0 use_gio=false clang_use_default_sample_profile=false'
#     → Done. Made 92310 targets from 4799 files
#     ninja -t targets all | grep libwebviewchromium   → 两条都在
# 7   nohup setsid ninja -C out/AarRelease -j8 webview_aar（不加 sudo）
#     完成：EXIT=0 + "ninja: no work to do." + AAR 存在
# ── 打包 ─────────────────────────────────────────
# 8   add_aar_assets.py --aar <AAR> --out out/AarRelease      → assets 330 项 + 双快照
# 9   compile_resources.py（CIPD aapt2 + android-37.2 + 映射后的 res zip 清单）→ /tmp/agree_R.txt
#     make_res_aars_m159.py --out out/AarRelease --r-txt /tmp/agree_R.txt --dist $HOME/dist
#     cp <主AAR> $HOME/dist/
# 9.6 recompress_aar.py --aar <主AAR> -o <主AAR>.compressed.aar  → 303MB 降到 157MB
# 10  验收：zip 完整 + 双 ABI + assets 齐 + R.txt array/layout>0 + note.android.ident=0x1d
#     压缩版额外验：.so=DEFLATE + assets=STORE
```

### 附录　与自动化构建的差异

本文是手动流程，用 `nohup setsid` 直接调 ninja，全程以当前用户身份运行。原构建环境里这些步骤都是等价的，只是脚本化/服务化了。两点差异要知道：

1. **源码树根目录 `$HOME/chromium159`**（`.gclient` 与 `src/` 同级）是本文约定；换机器或换用户时只改 `$HOME` 这一层即可。
2. **`merge_aars.py` 用不到**——那是 M132 双 out 时代的产物。M159 单 out 双 ABI，一次产出两个 ABI，不需要合并。同理 `assemble_aar.py` / `rebuild_res.py` 是单 AAR 时代的方案，本文走 5-AAR 拆包，主线不需要。

更深入的排查材料在 `$HOME/references/`（或仓库 `skills/references/`）：
`sync-recovery.md`（sync 中断恢复）、`aar-assets-packaging.md`（assets 机制与快照命名）、
`baseline-build.md`（M159 与 M138 的差异表、patch 逐条解析与已修编译问题清单）、
`tree-migration-to-build-host.md`（换机器该带什么）。

---

> 本手册由 `docs/BUILD-MANUAL-M138.md` 改写。M159 与 M138 的差异集中在：patch 文件数 73→72
> （65 Java + 5 GN + `dist_aar.py` + `rules.gni`）、最低 API 26→29（`.note.android.ident` 0x1a→0x1d）、
> `WebViewChromiumAwInit` 按上游 `StartupController` 重写、draw_fn 原生层 API 迁移
> （`android_info.h`/`GetSkiaVkMemoryAllocator`/`base::DoNothing`/`DEFINE_JNI`）、第 9 章
> `build_config` 拆分 + `*.res.sources` 映射 + CIPD aapt2、`android-37.2`、全量 edge 数 111,849、
> assets 330 项、AAR 303 MB / 压缩 157 MB。
