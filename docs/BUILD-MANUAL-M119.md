# agree WebView AAR 手动构建指引（Chromium M119 / Ubuntu 新服务器）

面向场景：**一台全新的 Ubuntu 云主机，从零开始，手动一步步编出交付用的 5-AAR 套件。**

每一步都给出：做什么 → 命令 → 怎么验证成功 → 失败了怎么办。命令里的路径按下面约定，自己的目录不同就整体替换。

| 变量 | 本文取值 | 说明 |
|---|---|---|
| Chromium 根 | `/root/chromium119` | 放 `.gclient` 与 `src/` |
| 源码树 | `/root/chromium119/src` | 后面所有 `git apply` / `gn gen` 都在这里 |
| depot_tools | `/root/depot_tools` | 按本文位置克隆，别放别处 |
| 定制仓库 | `/root/agree-webview` | `qimingfeng-work/agree-webview` |
| 构建输出 | `/root/chromium119/src/out/AarRelease` | 单 out 双 ABI |
| 交付目录 | `/root/dist` | 只放最终 AAR |

> 时间与磁盘预期（先看清再开工）：源码 sync 约 1–3 小时（视带宽）、全量编译 2–6 小时、`out/` 峰值约 24 GB、源码树约 34 GB。**磁盘准备 ≥ 100 GB，内存 ≥ 16 GB 并配 16 GB swap。**

---

## 0. 开工前硬性检查（3 分钟，能省掉几小时的返工）

### 0.1 host 必须是 Linux

Chromium 官方 `docs/android_build_instructions.md` 明确写：**Windows/macOS 上构建 Android 目标不受支持，也跑不通。** 症状是 `gclient sync` 拉 CIPD NDK 包时在 `prebuilt/linux-x86_64/...` 报 `no such file`，`SYNC_EXIT=1`。这不是配置问题，换参数无解——所以本文假定你的新机器就是 Ubuntu。建议 22.04 / 24.04。

### 0.2 系统体检

```bash
cat /etc/os-release | head -3          # Ubuntu
nproc && free -g && df -h /root       # ≥8 核（-j8 用）、内存+swap ≥ 24G、可用磁盘 ≥100G
python3 --version                      # 记录一下，稍后要换成 3.11
```

### 0.3 swap（sync 阶段会被 OOM 杀，必须先加）

```bash
sudo fallocate -l 16G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
free -g    # Swap 行应为 16
```

### 0.4 apt 依赖

```bash
sudo apt-get update
sudo apt-get install -y git curl python3 python3-pip pkg-config \
  libglib2.0-dev libnss3-dev libdbus-1-dev libatk1.0-dev \
  libgtk-3-dev libpango1.0-dev
```

**32 位（armeabi-v7a）构建额外需要**——Ubuntu 24.04+ 必须先开 i386 架构，否则整个 apt 调用 rc=100，连前面列的包也一起装不上：

```bash
sudo dpkg --add-architecture i386
sudo apt-get update
sudo apt-get install -y libc6-i386 lib32gcc-s1
```

### 0.5 Python 必须 3.8–3.11（不能是 3.12+）

M119 的构建脚本用 `imp` 模块，Python 3.12 已移除。系统是 3.12/3.13/3.14 的话，构建跑到两万多个 edge 才炸 `ModuleNotFoundError: No module named 'imp'`。这里先用 `uv` 装 3.11（depot_tools 自带 uv，装完 depot_tools 后再回来做第 0.6 步；或者现在 `sudo apt install python3.11` 也行）。

### 0.6 gperf 必须 3.1

blink 的 `color_data.gperf` 生成必需，apt 的 3.3 会破坏生成。ftp.gnu.org 常被墙，用交大镜像：

```bash
cd /tmp
curl -LO https://mirror.sjtu.edu.cn/gnu/gperf/gperf-3.1.tar.gz
tar xzf gperf-3.1.tar.gz && cd gperf-3.1
./configure --prefix=/usr/local && make -j8 && sudo make install
/usr/local/bin/gperf --version    # 应输出 3.1
```

---

## 1. 装 depot_tools

```bash
cd /root
git clone https://chromium.googlesource.com/chromium/tools/depot_tools.git
export PATH=/root/depot_tools:$PATH
export DEPOT_TOOLS_UPDATE=0
```

`DEPOT_TOOLS_UPDATE=0` 装出来的 depot_tools 没有 bootstrap，`gn gen` 会报 `python3_bin_reldir.txt not found`，补一步：

```bash
cd /root/depot_tools && ./ensure_bootstrap
```

验证：`which gclient gn ninja` 三个都能找到。

**Python 3.11（回到 0.5 这条）**：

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
```

> 也可以走 distro 包：Ubuntu 22.04 自带 3.10（**已满足 3.8–3.11，这一步可跳过**）；24.04 自带 3.12（不满足，必须装 3.11）。判断标准只有一条：**`/usr/local/bin/python3 --version` 落在 3.8–3.11 之间**。

把 `export` 写进 `~/.bashrc`，后面每次开新 shell 都不用手动加：

```bash
cat >> ~/.bashrc <<'EOF'
export PATH=/root/depot_tools:$HOME/.local/bin:$PATH
export DEPOT_TOOLS_UPDATE=0
EOF
```

---

## 2. 拉取 Chromium M119 源码

### 2.1 生成 .gclient（固定 119.0.6045.214 快照）

```bash
mkdir -p /root/chromium119 && cd /root/chromium119
cat > .gclient <<'EOF'
solutions = [
  {
    "name": "src",
    "url": "https://chromium.googlesource.com/chromium/src.git@119.0.6045.214",
    "deps_file": "DEPS",
    "managed": False,
    "custom_deps": {},
    "custom_vars": {},
  },
]
target_os = ["android"]
EOF
```

`managed=False` + `@119.0.6045.214` = 钉死版本快照，不跟分支漂移。**版本号必须精确到这个 SHA-tag，不能写 `119`。**

### 2.2 跑 sync（必须放 systemd 里跑）

sync 会被 OOM 杀、也会被 SSH 掉线杀。用 systemd 单元跑，脱离会话：

```bash
cd /root/chromium119
sudo systemd-run --unit=chromium-sync --collect \
  --property=StandardOutput=append:/root/chromium119/sync.log \
  --property=StandardError=append:/root/chromium119/sync.log \
  --property=Environment=PATH=/root/depot_tools:/usr/local/bin:/usr/bin:/bin \
  /bin/bash -c 'cd /root/chromium119 && gclient sync -D --no-history -j8; echo SYNC_EXIT=$?'
```

查看进度（不要用 `.gclient_entries` 判断，`gclient` 在同步**开始前**就把这份文件写好了，会误报完成）：

```bash
du -sm /root/chromium119/src          # 每 10 分钟看一次，18GB+ 且还在涨就是没完
tail -5 /root/chromium119/sync.log
pgrep -f "gclient sync" && echo still running
```

**完成判据是三者齐**（缺一不可）：

```bash
grep SYNC_EXIT= /root/chromium119/sync.log     # 必须是 SYNC_EXIT=0
systemctl show chromium-sync -p Result        # Result=success
ls /root/chromium119/src/third_party/android_toolchain/ndk/sysroot/usr/include | head -3
```

> M119 的 CIPD NDK 是**精简版**（约 913 MB，`bin/` 里只有 lldb 没有 clang——编译器用树内 llvm-build），这是正常形态。**完整性判据是 `sysroot/usr/include` 存在**，不要用 `bin/clang*` 判断。

### 2.3 sync 失败/中断怎么办

直接续跑，**不要删 src**（已下的 git 对象全部可复用）：

```bash
sudo systemctl reset-failed chromium-sync
rm -f /root/chromium119/.gclient_entries
# 重跑 2.2 的 systemd-run 命令即可
```

反复在同一个大 dep 上被杀（典型元凶 `VK-GL-CTS`）→ 先单独手工拉那个 dep 再续跑。细节见仓库技能包 `references/sync-recovery.md`。

---

## 3. 拉取 agree-webview 定制仓库

```bash
cd /root
git clone https://github.com/qimingfeng-work/agree-webview.git
cd agree-webview && git log --oneline -1     # 记下这次构建用的 commit
```

仓库内容速览：

```
patches/               6 个 M119 patch（001–006）
java/                  自研 Java 源码（agree.webkit.* / draw_fn C++ / 手写 stub）
java/res_webkit/       自研资源
BUILD.gn               仓库自己的构建目标（会被整体拷进源码树）
AndroidManifest.xml    AAR 的 manifest（exported / 多服务等定制）
proguard.flags         混淆规则（闭源交付必需）
skills/                打包好的构建技能包（含 scripts/ 与 references/）
```

**M119 的修正已全部固化在仓库里**（patch + 自研源码），clone 下来就能直接用，不需要自己再改源码。

### 3.1 把打包脚本取出来

打包脚本（补 assets、切辅助 AAR）不在仓库根目录，在技能包里：

```bash
cd /root/agree-webview
mkdir -p /root/scripts
tar xzf skills/agree-webview-aar-build-m119.tar.gz -C /tmp/
cp -r /tmp/agree-webview-aar-build-m119/scripts/* /root/scripts/
cp -r /tmp/agree-webview-aar-build-m119/references /root/references/
ls /root/scripts/
```

预期看到：`add_aar_assets.py assemble_aar.py make_res_aars.py merge_aars.py recompress_aar.py rebuild_res.py ...`

**只需要这 4 个**：`add_aar_assets.py`（补 assets）、`make_res_aars.py`（切 4 个辅助资源 AAR）、`assemble_aar.py` / `recompress_aar.py`（可选，本文主线不用）。

---

## 4. 应用补丁

### 4.1 先确认树是干净的

```bash
cd /root/chromium119/src
git status --short        # 必须为空
git rev-parse HEAD        # 记录一下
```

### 4.2 六个 patch 依次 `--check` + `apply`

```bash
cd /root/chromium119/src
P=/root/agree-webview/patches

for f in 001.java_port.patch \
         002.build_gn.patch \
         003.boundary_interfaces.BUILD.gn.patch \
         004.callback_java.BUILD.gn.patch \
         005.webview_delegate_wrapper_import.patch \
         006.glue_javac.patch; do
  echo "=== $f ==="
  git apply --check "$P/$f" && git apply "$P/$f" && echo "OK $f" || echo "FAILED $f"
done
```

> `001` 是 64 个 Java 文件的大补丁（约 100 KB），`git apply --check` 会跑几秒，正常。

### 4.3 验证：应当正好 71 个文件变更

```bash
git status --short | wc -l      # 期望 71
```

71 = 64 个 Java + 5 个 BUILD.gn + `dist_aar.py` + `rules.gni`。差一个就说明有 patch 没打上，回看 4.2 的哪个 FAILED。

| patch | 干的事 |
|---|---|
| 001 | 64 个 Java：`android.webkit.*` → `agree.webkit.*` 包名替换、`WebViewDelegate` → `WebViewDelegateWrapper` 抽象、API 26 兼容（`VERSION_CODES` 常量换数字、`CompatChanges` 降级） |
| 002 | `android_webview`/`glue`/`support_library` 三个 BUILD.gn、`dist_aar.py`、`rules.gni`（双 ABI 的 `--abi-mapping`） |
| 003 | `boundary_interface_java` 补 `webkit_glue_java` dep |
| 004 | `callback_java` 补 `webkit_glue_java` dep |
| 005 | `WebViewChromiumFactoryProvider` 补 `WebViewDelegateWrapper` 的 import |
| 006 | glue 的 javac 修复（`setTextClassifier` 形参、去掉 `@Override`、`onPageCommitVisible`） |

---

## 5. 布置 agree 源码到源码树（两处拷贝，缺一 `gn gen` 报缺文件）

### 5.1 仓库整体拷到 `android_webview/agree/`

```bash
cd /root/chromium119/src
mkdir -p android_webview/agree
cp -r /root/agree-webview/{BUILD.gn,java,AndroidManifest.xml,proguard.flags} android_webview/agree/
ls android_webview/agree/    # BUILD.gn java AndroidManifest.xml proguard.flags
```

> 路径不能自己改。`draw_functor.cc` 里的 include 写死了 `"android_webview/agree/java/src/draw_fn/xxx.h"`，jni 头写死了 `"android_webview/agree/draw_fn_impl_jni_headers/MyDrawFunctor_jni.h"`。

### 5.2 `java/res_webkit/` 并入 `android_webview/java/`

```bash
cp -r /root/agree-webview/java/res_webkit/* /root/chromium119/src/android_webview/java/
```

> **不要整目录覆盖合并 `java/`。** 仓库的 `java/src/org/chromium/android_webview/ProductConfig.java` 会和树内生成逻辑冲突（M119 树该目录没有它）。只做 `res_webkit`→`java/` 这一份资源拷贝。

### 5.3 确认 draw_fn 已带 M119 适配

```bash
grep -l "gr_vk_memory_allocator_impl.h" /root/chromium119/src/android_webview/agree/java/src/draw_fn/*.cc
```

有输出 = 仓库里的 draw_fn 是 M119 适配版（`gpu/ganesh/*`→`gpu/*`、`GrVkBackendContext`、5 字段函数表等 8 处差异已改好）。**这一步不用你做，仓库里已经是改好的**，只是确认一下没有拷错版本。

---

## 6. gn gen（第一道验收关口，几秒出结果）

```bash
cd /root/chromium119/src
export PATH=/root/depot_tools:$PATH DEPOT_TOOLS_UPDATE=0

gn gen out/AarRelease --args='target_os="android" target_cpu="arm64" is_official_build=true chrome_pgo_phase=0 use_gio=false'
```

参数含义：

- `target_os="android"` —— 必填。不写默认构 host（Linux 桌面），headless 服务器会挂在 pkg-config/atk
- `target_cpu="arm64"` —— **只要一个 out**。`enable_agree_arm` 默认 true + `abi_mapping` 会在同一次构建里产出 arm64-v8a + armeabi-v7a 双 ABI
- `is_official_build=true` —— 这才是 release（同时 `is_debug=false`）
- `chrome_pgo_phase=0` —— 跳过 PGO
- `use_gio=false` —— 少 host 依赖
- **不要加** `android_static_analysis`。M119 官方构建默认就是 `"off"`，显式设置没有收益
- **不要改** `default_min_sdk_version`。M119 默认就是 24，原生支持 Android 7

### 6.1 验证双 ABI 在图里

```bash
./third_party/ninja/ninja -C out/AarRelease -t targets all | grep libwebviewchromium
```

**必须同时看到两条**：

```
libwebviewchromium.so: solink
android_clang_arm/libwebviewchromium.so: android_clang_arm_solink
```

只有一条 = 双 ABI 没生效，别开始编译（会白等几小时才发现只有单 ABI）。

---

## 7. 编译（第二道关口，2–6 小时）

### 7.1 必须用 systemd 跑

原因：Hermes/普通终端后台跑 ninja 有 4 GiB cgroup 硬顶，会被 OOM 杀；SSH 掉线也会 SIGTERM。systemd 的 `system.slice` 没有这些限制。

```bash
sudo systemd-run --unit=agree119 --collect \
  --property=StandardOutput=append:/root/chromium119/aar_build.log \
  --property=StandardError=append:/root/chromium119/aar_build.log \
  --property=Environment=PATH=/root/depot_tools:/usr/local/bin:/usr/bin:/bin \
  /root/chromium119/src/third_party/ninja/ninja \
    -C /root/chromium119/src/out/AarRelease -j8 webview_aar
```

**PATH 里必须有 `/usr/local/bin`**——gperf 3.1 装在那里，unit 不继承你的 shell PATH，漏了会在第一个 FAILED 上看到 `FileNotFoundError: 'gperf'`。

### 7.2 看进度

```bash
tail -f /root/chromium119/aar_build.log
systemctl is-active agree119
```

ninja 的状态行 `[N/M]` 里 **N 是「已启动」的 edge 数，不是「已完成」**，任意时刻 `N ≈ 已完成 + 8`。全量约 88,555 个 edge。看到 `N` 已接近 `M` 但命令还在跑是正常的。

### 7.3 判完成：三件套

```bash
systemctl show agree119 -p Result                     # Result=success
/root/chromium119/src/third_party/ninja/ninja -C /root/chromium119/src/out/AarRelease -n | tail -2
                                                      # 期望 "ninja: no work to do."
ls -lh /root/chromium119/src/out/AarRelease/agree.webkit.webview-v1.0.0.aar
```

日志尾 **不能有** `FAILED:` / `ninja: build stopped`。

### 7.4 失败怎么办

ninja 支持续跑，修好问题直接重跑 7.1 的命令（进度会重计数：88555 → 84737 表示已完成 3818）。重跑失败单元前先：

```bash
sudo systemctl reset-failed agree119
```

大部分失败是环境问题，按报错对症：

| 报错 | 原因 | 处理 |
|---|---|---|
| `FileNotFoundError: 'gperf'` | 没装 3.1 或 PATH 里没有 /usr/local/bin | 回 0.6 |
| `ModuleNotFoundError: No module named 'imp'` | Python 是 3.12+ | 回 0.5，把 `/usr/local/bin/python3` 指到 3.11 |
| `FileNotFoundError ... clang_x86_v8_arm/*` | 缺 32 位运行库 | 回 0.4 的 i386 那两条 |
| `Killed` / OOM | swap 不足或 `-j8` 太高 | 加 swap，或降到 `-j4` |
| `Assignment had no effect` | gn 参数 M119 不吃 | 删掉那个参数 |

**ThinLTO 链接阶段内存峰值最高。** 如果链接反复 OOM，把 `-j8` 临时降到 `-j2` 重跑（增量，只重跑剩下的 edge）。

### 7.5 这一步的产物说明

`out/AarRelease/agree.webkit.webview-v1.0.0.aar` 此时**只有** `classes.jar` + `jni/` 双 ABI。`R.txt` 是 0 字节、**没有 `assets/`、没有 `res/`、没有 R 类**——这是 `dist_aar` 模板的设计使然，不是失败。**不要删除这个 out 目录**，后面补 assets 要用里面的源文件。

---

## 8. 补 assets（不补则 App 启动即崩）

`dist_aar` 不打包 `android_assets`，产物缺 `resources.pak` / `icudtl.dat` / `locales` / V8 快照。`aw_resource_bundle.cc` 硬编码读取 `assets/resources.pak`，缺了启动直接崩。

```bash
cd /root/chromium119/src
python3 /root/scripts/add_aar_assets.py \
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
import zipfile
z = zipfile.ZipFile("/root/chromium119/src/out/AarRelease/agree.webkit.webview-v1.0.0.aar")
print("testzip:", z.testzip())
a = [n for n in z.namelist() if n.startswith("assets/")]
print("assets 条目数:", len(a))
for need in ["assets/resources.pak","assets/icudtl.dat","assets/chrome_100_percent.pak",
             "assets/snapshot_blob_64.bin","assets/snapshot_blob_32.bin"]:
    print(("OK  " if need in z.namelist() else "MISS"), need)
print("jni:", sorted({n.split('/')[1] for n in z.namelist() if n.startswith("jni/")}))
PY
```

期望：`testzip None`、assets 约 86 项、`jni: ['arm64-v8a', 'armeabi-v7a']`。

> **幂等**：脚本跳过已存在的条目，重跑安全。ninja 一旦重新产 AAR，assets 就没了，必须重跑这一步。

---

## 9. 生成 4 个辅助资源 AAR

### 9.1 为什么需要它们

主 AAR 的 R.txt 是 0 字节、没有 `res/`、`classes.jar` 里没有 R 类（`dist_aar` 不跑 `aapt2 link`）。而内核代码 `getstatic` 引用了多个 `org.chromium.*` 的 R 包。**AGP 集成 AAR 时只为一个 AAR 生成一个 R 类包**（包名取自该 AAR 的 manifest package），与 R.txt 里列了多少包无关——所以单 AAR 结构上不可能覆盖全部，必须 5-AAR 拆包。

| 辅助 AAR | manifest package |
|---|---|
| `agree-res-ui.aar` | `org.chromium.ui` |
| `agree-res-content.aar` | `org.chromium.content` |
| `agree-res-android_webview.aar` | `org.chromium.android_webview` |
| `agree-res-embedder_support.aar` | `org.chromium.components.embedder_support.delegate` |

### 9.2 先产一份全量真实 R.txt（aapt2 link 一次）

R.txt 与 CPU 无关，做一次即可。**必须在 out 目录里执行**（路径都相对 out），且 **必须用 3.11 的 python3**：

```bash
cd /root/chromium119/src/out/AarRelease

/usr/local/bin/python3 ../../build/android/gyp/compile_resources.py \
  --aapt2-path ../../third_party/android_sdk/public/build-tools/34.0.0/aapt2 \
  --android-manifest ../../android_webview/agree/AndroidManifest.xml \
  --include-resources ../../third_party/android_sdk/public/platforms/android-34/android.jar \
  --dependencies-res-zips "@FileArg(gen/android_webview/agree/webview_aar.build_config.json:deps_info:dependency_zips)" \
  --dependencies-res-zip-overlays "@FileArg(gen/android_webview/agree/webview_aar.build_config.json:deps_info:dependency_zip_overlays)" \
  --extra-res-packages "@FileArg(gen/android_webview/agree/webview_aar.build_config.json:deps_info:extra_package_names)" \
  --min-sdk-version 24 --target-sdk-version 34 \
  --arsc-path /tmp/agree.arsc --r-text-out /tmp/agree_R.txt --srcjar-out /tmp/agree_R.srcjar
```

**M119 用 build-tools `34.0.0` + `android-34`，不是 35。** build_config 的路径在 `gen/android_webview/agree/` 下（多了 `agree/` 一层）。

验证：

```bash
wc -l /tmp/agree_R.txt                                   # 应有上千行
grep -c "int array\|int layout" /tmp/agree_R.txt         # > 0
```

> 如果 `python3` 用的是系统 3.12+，会报 `'NoneType' object is not subscriptable`（`parallel.py` 的兼容问题）——所以这里显式写 `/usr/local/bin/python3`。
> 输出里 `Found abs path in depfile` 的警告无害。

### 9.3 生成 4 个辅助 AAR

```bash
mkdir -p /root/dist
cd /root/chromium119/src
python3 /root/scripts/make_res_aars.py \
  --out out/AarRelease \
  --r-txt /tmp/agree_R.txt \
  --dist /root/dist
```

脚本从 `gen/android_webview/agree/webview_aar.build_config.json` 的 `dependency_zips` 按 `obj/ui/`、`obj/content/`、`obj/android_webview/`、`obj/components/embedder_support/` 分组拆 res，再用全量 R.txt 筛出各包的资源清单。

**脚本里硬编码了原构建机的路径** `/root/dist/agree-res-*.aar`（作为"作者参考 AAR"兜底资源名）。新服务器上没有这些文件，脚本会打印：

```
[WARN] 作者参考 AAR 不存在: /root/dist/agree-res-ui.aar，改用 res 目录资源名
```

**这个 WARN 可以忽略**——它自动退回到用重组后的 `res/` 目录资源名，效果等价。不要为了消警告去手工改脚本常量。

预期输出：

```
[INFO] agree-res-content.aar: 跨模块补齐 N 个资源: [...]
OK: agree-res-ui.aar  package=org.chromium.ui  res=NNN  R.txt=NNN 行
OK: agree-res-content.aar  package=org.chromium.content  ...
OK: agree-res-android_webview.aar  package=org.chromium.android_webview  ...
OK: agree-res-embedder_support.aar  package=org.chromium.components.embedder_support.delegate  ...
```

### 9.4 验证辅助 AAR

```bash
python3 - <<'PY'
import zipfile, os
for f in ["agree-res-ui.aar","agree-res-content.aar",
          "agree-res-android_webview.aar","agree-res-embedder_support.aar"]:
    p = "/root/dist/" + f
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

### 9.5 主 AAR 放到交付目录

```bash
cp /root/chromium119/src/out/AarRelease/agree.webkit.webview-v1.0.0.aar /root/dist/
ls -lh /root/dist/
```

---

## 10. 验收清单（交付前逐条过）

```bash
cd /root/dist

# 1) 主 AAR：双 ABI + assets 齐全 + zip 完整
python3 - <<'PY'
import zipfile
p = "/root/dist/agree.webkit.webview-v1.0.0.aar"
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

# 2) 内核 NDK api level 必须是 24（0x18）；若是 0x1a(26) 说明 args 被覆盖过
cd /tmp && rm -rf abc && mkdir abc && cd abc
unzip -o -q /root/dist/agree.webkit.webview-v1.0.0.aar 'jni/arm64-v8a/*'
readelf -x .note.android.ident jni/arm64-v8a/libwebviewchromium.so | head -5

# 3) 文件清单
ls -lh /root/dist/*.aar
```

期望 `/root/dist` 里正好 5 个文件（主 AAR + 4 个辅助）。**交付目录只放产物**——中间目录（`_res_ui/` 之类）如果也在里面，删掉。

### 装机验证（有设备时）

```bash
adb install -r your-app.apk
adb logcat | grep -E "cr_WVCFactoryProvider|cr_LibraryLoader"
```

应看到：

```
I cr_WVCFactoryProvider: Loaded version=119.0.6045.214 minSdkVersion=24 isBundle=false ...
I cr_LibraryLoader: Successfully loaded native library
```

宿主 App 侧两项**必须**配（否则白屏/崩溃，与本 AAR 无关但一定会踩）：

```gradle
android {
    androidResources { noCompress 'bin', 'pak', 'dat' }   // icudtl 是 .dat，只配 bin/pak 不够
}
dependencies { implementation 'com.google.protobuf:protobuf-javalite:3.21.12' }
```

完整集成要求见仓库 `README.zh-CN.md` 第 3 节。

---

## 11. 常见坑速查

| 现象 | 根因 | 处理 |
|---|---|---|
| `SYNC_EXIT=1`，报 `prebuilt/linux-x86_64/... no such file` | 在 macOS 上编 Android | 换 Linux host，参数无解 |
| sync 被 `Killed` | swap 不足 | 加 16G /swapfile，`-j8`→`-j4` |
| 以为 sync 完了其实没完 | 看了 `.gclient_entries` | 用三者齐判据（§2.2） |
| `gn gen` 报 `undefined identifier 'is_wasm'` | skia dep 标签写错 | 应是 `//skia` 而非 `//third_party/skia`；**别去定义 is_wasm** |
| `gn gen` 报 `Assignment had no effect` | 用了 M119 模板不消费的变量 | 删掉（如 `android_sdk_version`、空 `srcjars`） |
| `gn gen` 报缺 `xxx__header` | deps 指向 `group()` | 改成直接指向 `android_library` / `java_library` 目标 |
| javac 报 `could not resolve webkit` | patch 改了 import 但没加 dep | 检查 003/004 是否打上（§4.3 应为 71 文件） |
| 编译中 `FileNotFoundError: 'gperf'` | 没装 3.1 或 PATH 漏 /usr/local/bin | §0.6 + unit 的 `--property=Environment=PATH=...` |
| 编译中 `No module named 'imp'` | Python ≥3.12 | §0.5 |
| ninja 进度到 M 但命令还在跑 | `[N/M]` 中 N 是启动数不是完成数 | 等，看 `systemctl is-active` |
| 打出来的 AAR 缺 assets | 忘了跑 `add_aar_assets.py` | §8，且每次重编都要重跑 |
| 32 位设备启动 `FATAL: Error loading V8 startup snapshot file` | 缺 `snapshot_blob_32.bin` | §8 的脚本会自动补，验证 assets 清单 |
| `ClassNotFoundException: org.chromium.content.R$array` | 辅助 AAR 的 R.txt 没覆盖该资源类型 | §9.4 检查 array/layout 计数 |
| 改了源码但产物没变 | ninja 启动时就把计划算完了，构建中改的源码不进本次 | 等构建结束再跑增量 ninja，然后重跑 §8–9 |
| 32 位崩溃 / `.so` 加载失败 | 只产出单 ABI | §6.1 的目标列表检查 |

---

## 12. 全流程一页速览

```bash
# ── 环境 ─────────────────────────────────────────
# 0.1 Linux host；0.3 swap 16G；0.4 apt 依赖(+i386)；0.5 python3.11；0.6 gperf 3.1
# 1   git clone depot_tools → PATH；DEPOT_TOOLS_UPDATE=0；ensure_bootstrap
# ── 源码 ─────────────────────────────────────────
# 2   .gclient(@119.0.6045.214, managed=False, target_os=["android"])
#     systemd-run 跑 gclient sync -D --no-history -j8
#     完成判据：SYNC_EXIT=0 + Result=success + ndk/sysroot/usr/include 存在
# 3   git clone agree-webview；tar 解 skills/ 取 scripts/ → /root/scripts
# ── 打补丁 ───────────────────────────────────────
# 4   git apply 001..006  → git status --short | wc -l  == 71
# ── 布源码 ───────────────────────────────────────
# 5   cp -r agree-webview/{BUILD.gn,java,AndroidManifest.xml,proguard.flags} \
#         src/android_webview/agree/
#     cp -r agree-webview/java/res_webkit/* src/android_webview/java/
# ── 编译 ─────────────────────────────────────────
# 6   gn gen out/AarRelease --args='target_os="android" target_cpu="arm64" \
#        is_official_build=true chrome_pgo_phase=0 use_gio=false'
#     ninja -t targets all | grep libwebviewchromium   → 两条都在
# 7   systemd-run ninja -C out/AarRelease -j8 webview_aar
#     完成：Result=success + "ninja: no work to do." + AAR 存在
# ── 打包 ─────────────────────────────────────────
# 8   add_aar_assets.py --aar <AAR> --out out/AarRelease      → assets ~86 项 + 双快照
# 9   compile_resources.py ... → /tmp/agree_R.txt
#     make_res_aars.py --out out/AarRelease --r-txt /tmp/agree_R.txt --dist /root/dist
#     cp <主AAR> /root/dist/
# 10  验收：zip 完整 + 双 ABI + assets 齐 + R.txt array/layout>0 + note.android.ident=0x18
```

---

## 附：与自动化构建的差异

本文是手动流程，用的是直接 `systemd-run` 调 ninja。原构建环境里这些步骤都是等价的，只是脚本化/服务化了。两点差异要知道：

1. **原环境用 `/root/chromium119` 作为源码树根目录**（`.gclient` 与 `src/` 同级），本文保持一致，粘命令即可用。
2. **`merge_aars.py` 用不到**——那是 M132 双 out 时代的产物。M119 单 out 双 ABI，一次产出两个 ABI，不需要合并。同理 `assemble_aar.py` / `rebuild_res.py` 是单 AAR 时代的方案，本文走 5-AAR 拆包，主线不需要。

更深入的排查材料在 `/root/references/`（从技能包拷出来的）：`sync-recovery.md`（sync 中断恢复）、`aar-assets-packaging.md`（assets 机制与快照命名）、`m119-baseline-build.md`（patch 逐条解析与 gn gen/javac 阻断清单）、`tree-migration-to-build-host.md`（换机器该带什么）。
