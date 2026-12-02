#!/usr/bin/env python
"""任意产品起单器：给一张（或几张）商品图 + 一句产品描述，自动生成三段式任务配置。

    python new_job.py --images 图1.jpg 图2.jpg --product "银色304不锈钢平头螺栓" \
        --brand 固万基 --tagline 紧固件 --install tool --name guwanji

结构固定为参考视频的三段：展示(转台旋转) -> 细节(手持翻转微距) -> 安装(装配动作)。
图片只有一张时，三段共用它（AI 按各段动作模板生成不同画面）；
有多张时按 展示/细节/安装 顺序分配，多余的图自动加一段展示。
安装段没有实拍时走 AI 动作模板；有实拍素材用 --install-video 指定，最可信。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

INSTALL_KEY = {"tool": "install_tool", "hand": "install_hand", "place": "install_place"}


def main() -> int:
    ap = argparse.ArgumentParser(description="任意商品图 -> 三段式主图视频任务配置")
    ap.add_argument("--images", nargs="+", required=True, help="商品图路径（1~N 张）")
    ap.add_argument("--product", required=True, help="产品描述，注入动作模板，如：银色304不锈钢平头螺栓")
    ap.add_argument("--name", default="new_product", help="项目名/输出文件名前缀")
    ap.add_argument("--brand", default="", help="品牌名（顶栏红字）")
    ap.add_argument("--tagline", default="", help="品类小字（顶栏灰字）")
    ap.add_argument("--install", choices=["tool", "hand", "place"], default="hand",
                    help="安装动作类型：tool=工具拧入 hand=手工装配 place=摆放挂装")
    ap.add_argument("--install-video", default="", help="安装段实拍视频路径（可选，最可信）")
    ap.add_argument("--detail-video", default="", help="细节段实拍视频路径（可选）")
    ap.add_argument("--seconds", type=int, default=28, help="目标总时长（含尾版3秒）")
    ap.add_argument("--sub-display", default="", help="展示段字幕（不填用占位文案，交付前必须改）")
    ap.add_argument("--sub-detail", default="", help="细节段字幕")
    ap.add_argument("--sub-install", default="安装使用", help="安装段标签文字")
    args = ap.parse_args()

    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    copied: list[str] = []
    for i, src in enumerate(args.images):
        sp = Path(src)
        if not sp.exists():
            raise FileNotFoundError(f"找不到图片: {src}")
        dst = assets / f"{args.name}_{i:02d}{sp.suffix.lower()}"
        if sp.resolve() != dst.resolve():
            dst.write_bytes(sp.read_bytes())
        copied.append(f"assets/{dst.name}")

    n = len(copied)
    body = max(10, args.seconds - 3)
    # 三段基础时长 5/7/6，按目标缩放；多图时追加展示段
    base = [("display", "display_rotate", 5), ("detail", "detail_hand_macro", 7),
            ("install", INSTALL_KEY[args.install], 6)]
    extra = max(0, n - 3)
    plan = base + [("display", "display_rotate_group", 5)] * extra
    total = sum(p[2] for p in plan)
    scale = body / total

    segs = []
    for i, (act, key, secs) in enumerate(plan):
        img = copied[min(i, n - 1)] if act != "display" or i < n else copied[-1]
        if act == "display" and i >= 3:
            img = copied[(i - 3) % n]
        seg = {
            "id": f"{act}_{i:02d}", "act": {"display": "展示", "detail": "细节",
                                           "install": "安装"}[act],
            "image": img, "seconds": max(3, round(secs * scale)),
            "move": {"display": "push_in", "detail": "detail_scan",
                     "install": "pull_out"}[act],
            "prompt_key": key, "video": "",
            "subtitle": {"display": args.sub_display or "【展示卖点 待填】",
                         "detail": args.sub_detail or "【细节卖点 待填】",
                         "install": args.sub_install}[act],
            "subtitle_pos": {"display": "top" if i else "bottom",
                             "detail": "bottom", "install": "chip"}[act],
            "emphasis": act != "install",
        }
        if act == "install" and args.install_video:
            seg["video"] = args.install_video
        if act == "detail" and args.detail_video:
            seg["video"] = args.detail_video
        segs.append(seg)

    job = {
        "project": args.name, "product": args.product,
        "brand": {"name": args.brand, "tagline": args.tagline, "logo": "", "bar": bool(args.brand)},
        "font": "", "provider": "motion",
        "canvas": {"width": 1080, "height": 1440, "fps": 30, "first_frame_size": [1080, 1440]},
        "transition": {"seconds": 0.5},
        "subtitle_style": {"fontsize": 54, "fontsize_emphasis": 64, "color": "0x2B2B2B",
                           "color_emphasis": "0xD81E1E", "y_expr": "h-text_h-0.15*h",
                           "inset": 0.5, "fade": 0.25, "box": True, "box_alpha": 0.62,
                           "box_border": 24, "line_spacing": 10},
        "endcard": {"enabled": True, "seconds": 3.0, "text": args.tagline or args.product},
        "bgm": "", "bgm_duck": {"fade_in": 0.8, "fade_out": 1.2, "volume": 0.28},
        "exports": [{"name": "3x4", "width": 1080, "height": 1440},
                    {"name": "1x1", "width": 1080, "height": 1080},
                    {"name": "9x16", "width": 1080, "height": 1920}],
        "providers": {
            "seedance": {"key_env": "ECOM_ARK_KEY", "model": "doubao-seedance-2-0-mini",
                         "resolution": "720p", "fps": 24, "cost_per_sec": 0.5},
            "dashscope": {"key_env": "DASHSCOPE_API_KEY", "model": "wan2.7-i2v",
                          "resolution": "720P", "use_last_frame": True,
                          "prompt_extend": False, "cost_per_sec": 0.6},
        },
        "segments": segs,
    }
    out = ROOT / "jobs" / f"{args.name}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成任务配置: {out}")
    print(f"下一步: python build_video.py --job jobs/{args.name}.json")
    print("（默认 motion 零成本对方向；定稿把 provider 改成 seedance/dashscope 并配好 key）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
