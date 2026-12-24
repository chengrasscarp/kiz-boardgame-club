#!/usr/bin/env python3
"""把 js/data.js 引用的全部游戏封面镜像到仓库本地 img/covers/<游戏id>.<扩展名>。

背景：BGG 的 cf.geekdo-images.com 在部分网络（如国内手机流量）不可达，
      导致线上封面部分/全部加载不出来；镜像到本仓库后随 GitHub Pages 同源分发。
- 封面来源优先级与前端 `getGameThumb()` 完全一致：
  ownedThumb → urlThumb → copies[0].urlThumb，并同样排除 `previewthumb` 预览图。
- BGG 缩略图混有 JPEG 与 PNG（实测 74 / 34），按文件头真实格式落盘为 .jpg/.png。
- 已存在则跳过；失败不会删文件（对应游戏前端仍回退原外链，不阻塞其它游戏）。
- 需要本机代理可访问 cf.geekdo-images.com；--force 才重下。
用法：
    python tools/mirror_covers.py [--force] [--workers 8] [--timeout 20]
"""

import argparse
import concurrent.futures
import json
import os
import shutil
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 仓库根目录（tools 的上一级）
DATA_PATH = os.path.join(ROOT, "js", "data.js")                      # 站点数据（只读）
OUT_DIR = os.path.join(ROOT, "img", "covers")                        # 镜像封面输出目录
ALLOWED_EXTS = (".jpg", ".png", ".webp")                             # 生成器会按此顺序查找本地封面


def valid_url(u):
    """与前端 getGameThumb 的 valid() 一致：只接受 BGG CDN 外链或本地相对路径。"""
    if not u or "previewthumb" in u:   # 空值 / BGG 低清预览图都不用
        return ""
    if u.startswith("https://cf.geekdo-images.com/"):   # BGG 官方 CDN 缩略图
        return u
    if not u.startswith("http"):       # 本地相对路径（如 img/xxx.jpg）
        return u
    return ""                          # 其它第三方 http 链接不用


def pick_source(game):
    """按前端优先级挑出该游戏当前实际使用的封面来源 URL/路径。"""
    copies = game.get("copies") or []
    cands = [game.get("ownedThumb"), game.get("urlThumb"), (copies[0].get("urlThumb") if copies else "")]
    for u in cands:
        v = valid_url(u or "")
        if v:
            return v
    return ""


def sniff_ext(data):
    """按文件头判断真实图片格式，返回扩展名；不认识则返回空串。"""
    if data[:3] == b"\xff\xd8\xff":                 # JPEG: SOI 标记
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":            # PNG 签名
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":   # WebP: RIFF....WEBP
        return ".webp"
    return ""


def existing_path(gid):
    """该游戏若已有本地镜像，返回路径（按约定后缀查）；否则 None。"""
    for ext in ALLOWED_EXTS:
        p = os.path.join(OUT_DIR, f"{gid}{ext}")
        if os.path.isfile(p) and os.path.getsize(p) > 500:   # 大于 500B 视为有效文件
            return p
    return None


def fetch_bytes(url, timeout):
    """下载 URL 内容；带普通浏览器 UA 与站点 Referer，最多重试 1 次（共 2 次）。"""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Referer": "https://chengrasscarp.github.io/"}
    last = None
    for attempt in (1, 2):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()                     # 整张缩略图很小（3–25 KB），直接读入内存
        except Exception as e:                         # noqa: BLE001 —— 记录后重试
            last = e
            if attempt == 1:
                time.sleep(1.0)                        # 首次失败稍等重试
    raise last                                         # 两次都失败则抛给调用方


def mirror_one(game, force, timeout):
    """处理单款游戏：已存在→skip；本地源→复制；外链→下载。返回结果元组。"""
    gid = game["id"]
    if not force and existing_path(gid):
        return ("skip", gid, "", 0)                    # 已有镜像，默认不重下
    src = pick_source(game)
    if not src:
        return ("nosrc", gid, "", 0)                   # 没有任何可用封面来源
    if src.startswith("img/covers/"):
        return ("skip", gid, src, 0)                   # 源已是镜像自身（已迁移过的数据），无需再处理
    if src.startswith("http"):
        data = fetch_bytes(src, timeout)               # 外链：走本机代理下载
    else:
        data = open(os.path.join(ROOT, src), "rb").read()   # 本地旧图（如 img/三国杀欢乐斗地主.jpg）：直接读
    ext = sniff_ext(data)
    if not ext:                                        # 不是可识别的图片 → 不落盘
        return ("badfmt", gid, src, len(data))
    dest = os.path.join(OUT_DIR, f"{gid}{ext}")
    tmp = dest + ".tmp"
    with open(tmp, "wb") as f:                         # 先写临时文件再原子改名，避免半截文件
        f.write(data)
    os.replace(tmp, dest)
    return ("ok", gid, ext, len(data))


def main():
    ap = argparse.ArgumentParser(description="镜像游戏封面到 img/covers/")
    ap.add_argument("--force", action="store_true", help="已有的镜像也重新下载/覆盖")
    ap.add_argument("--workers", type=int, default=6, help="并发下载线程数（默认 6，避免压垮 BGG）")
    ap.add_argument("--timeout", type=float, default=20.0, help="单张下载超时秒数（默认 20）")
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)                # 确保输出目录存在
    raw = open(DATA_PATH, encoding="utf-8").read()     # data.js 是单行 JS：window.KIZ_DATA = {...}
    data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])   # 只取 JSON 主体解析
    games = data.get("games", [])                      # 全部页面上会出现的游戏
    print(f"games={len(games)} → {OUT_DIR}")

    counts = {"ok": 0, "skip": 0, "nosrc": 0, "badfmt": 0, "fail": 0}   # 结果计数
    total_bytes = 0                                    # 本轮新写入的总字节
    failed = []                                        # 失败明细（用于退出码与排查）
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(mirror_one, g, args.force, args.timeout): g for g in games}
        for fut in concurrent.futures.as_completed(futs):  # 哪个任务先完成先收
            g = futs[fut]
            try:
                res, gid, info, nbytes = fut.result()  # 解包 single 任务结果
            except Exception as e:                     # noqa: BLE001 —— 网络/解析失败不中断其它
                counts["fail"] += 1
                failed.append((g.get("id"), g.get("name"), repr(e)[:160]))
                continue
            counts[res] = counts.get(res, 0) + 1       # 计入对应结果
            total_bytes += nbytes
            if res == "ok":
                print(f"  ok   #{gid:>4} {info:<5} {nbytes:>7}B  {g.get('name','')[:36]}")
            elif res in ("nosrc", "badfmt"):           # 需要关注的异常项
                failed.append((gid, g.get("name"), res))

    print("\n=== 汇总 ===")
    print("  " + " / ".join(f"{k}: {v}" for k, v in counts.items()))
    print(f"  新写入: {total_bytes / 1048576:.2f} MB")
    if failed:                                         # 失败列表
        print("  失败/异常:")
        for item in failed:
            print("   -", item)
        sys.exit(1)                                    # 有任何失败 → 非零退出，方便 CI/人工注意
    sys.exit(0)


if __name__ == "__main__":
    main()
