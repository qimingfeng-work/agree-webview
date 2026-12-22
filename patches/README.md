# agree · Chromium 适配 patch

按 Chromium 大版本分目录，各版本互不混用：

| 目录 | 基线 | 内容 |
|---|---|---|
| `m119/` | Chromium 119.0.6045.214 | 6 个 patch：`001.java_port.patch` ~ `006.glue_javac.patch`（详见 `m119/README.md`） |
| `m138/` | Chromium 138.0.7204.310 | 2 个 patch：`001.java_port.patch`、`002.build_gn.patch`（详见 `m138/README.md`） |

M138 的 patch 不是 M119 的直接可用版本——M138 源码树重构过（`GlueApiHelperForO` 已删、
`setWebViewClient` 多了 `onWebViewClientUpdated`、`VERSION_CODES` 多了 33/35/36 等），
M119 那 6 个 patch 在 138 树上 `git apply --check` 只有 `004.callback_java` 能过。

应用方法见各版本目录里的 `README.md`。
