#!/usr/bin/env python3
"""M159 适配：make_res_aars.py 的 group_res_zips 在 M159 下读不到 dependency_zips。

M159 把 webview_aar 的 build_config 拆成 webview_aar.build_config.json（无 dependency_zips）
和 webview_aar.res.build_config.json（有 dependency_zips + dependency_zip_overlays）。
且 dist_aar 的 dependency_zips 里放的是「未编译的 res.sources 清单文件」而不是 .resources.zip。
本包装脚本把 .res.sources 物化成临时 zip（entry 名 res/<qualifier>/<file>），
再交给原脚本的 group/index/build 逻辑。

用法同 make_res_aars.py:
  make_res_aars_m159.py --out <build_out> --r-txt <R.txt> --dist <dir>
"""
import json
import os
import sys
import zipfile

sys.path.insert(0, "/home/agree/scripts")
import make_res_aars as m  # noqa: E402


def _classify_path(p):
    q = p.replace("gen/", "obj/", 1)
    return m.classify(q)


def _materialize_sources(out_dir, srcs_path, dst_zip):
    with open(os.path.join(out_dir, srcs_path)) as f:
        files = [l.strip() for l in f if l.strip()]
    with zipfile.ZipFile(dst_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            full = os.path.join(out_dir, rel)
            parts = rel.replace("\\", "/").split("/")
            # res files always live at <...>/res*/<qualifier>/<filename>
            try:
                idx = max(i for i, s in enumerate(parts[:-1]) if s == "res" or s.startswith("res_"))
            except ValueError:
                idx = max(len(parts) - 3, 0)
            sub = parts[idx + 1:]
            if len(sub) < 2:
                sub = [parts[-2], parts[-1]]
            z.write(full, arcname="/".join(["res"] + sub))


def group_res_zips(out_dir):
    bc_path = os.path.join(
        out_dir, "gen/android_webview/agree/webview_aar.res.build_config.json")
    bc = json.load(open(bc_path))
    entries = list(bc.get("dependency_zips", [])) + list(
        bc.get("dependency_zip_overlays", []))
    groups = {}
    for i, p in enumerate(entries):
        g = _classify_path(p)
        if not g:
            continue
        if p.endswith(".res.sources"):
            dst_dir = os.path.join(out_dir, f"obj/{g}")
            os.makedirs(dst_dir, exist_ok=True)
            zp = f"obj/{g}/_m159_{i}.zip"
            _materialize_sources(out_dir, p, os.path.join(out_dir, zp))
        else:
            zp = p
        groups.setdefault(g, []).append(zp)
    return groups


m.group_res_zips = group_res_zips
raise SystemExit(m.main())
