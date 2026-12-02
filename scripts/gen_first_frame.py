#!/usr/bin/env python
"""首帧生成器：给视频模型造"符合物理常识 / 真实质感"的首帧图。

为什么需要它：视频模型对首帧有强依赖——
  · 散件摆拍图当安装首帧 -> 电批压在躺着的螺栓上（违反物理）
  · 让视频模型凭空发明手 -> 橡胶假人手（本项目实测翻车）
正确做法：先用文生图把"正确的静态画面"定死，视频模型只负责让它动。

    python scripts/gen_first_frame.py --kind install
    python scripts/gen_first_frame.py --kind detail
    python scripts/gen_first_frame.py --prompt "自定义描述" --out out/clean/xx.png

走百炼 qwen-image 系列（dashscope.gen_image），单张约几毛钱。
密钥从项目根 secrets.local.json 的 bailian_api_key 读取。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ecom_video.providers import make  # noqa: E402

# 实测有效的首帧提示词（install 为定稿采用版；detail 为待验证版，见 HANDOFF）
PRESETS: dict[str, str] = {
    "install": (
        "白色影棚背景产品摄影，侧前方45度视角：一块拉丝铝合金板平放，板中央一个圆形预钻孔，"
        "一颗银色不锈钢平头螺栓竖直插在孔中——螺栓头部是扁平圆盘状沉头（顶部带内六角孔），"
        "头部底面贴近板面但尚未拧平，螺杆垂直没入孔内，看不到六角螺母外形，"
        "画面只有铝板和这一颗螺栓，柔和均匀布光，纯白背景，高清商业产品图"
    ),
    "detail": (
        "真实摄影微距照片：一只成年人的手，自然肤色，皮肤可见毛孔、细纹与指节褶皱，"
        "指甲干净修剪整齐；拇指与食指竖直捏住一颗银色304不锈钢平头内六角螺栓的中段，"
        "螺栓头部朝上、螺纹清晰可见；纯白影棚背景，柔和均匀布光，浅景深，"
        "商业产品微距摄影质感；禁止塑料感、假人模特手、CGI渲染感、多余手指"
    ),
}


def main() -> int:
    ap = argparse.ArgumentParser(description="文生图首帧生成器")
    ap.add_argument("--kind", choices=sorted(PRESETS), help="使用内置预设提示词")
    ap.add_argument("--prompt", help="自定义提示词（与 --kind 二选一）")
    ap.add_argument("--out", default="", help="输出路径，默认 out/clean/<kind>_first_frame.png")
    ap.add_argument("--size", default="1080*1440", help="生成尺寸，默认竖版 3:4")
    args = ap.parse_args()

    prompt = args.prompt or (PRESETS[args.kind] if args.kind else "")
    if not prompt:
        ap.error("需要 --kind 或 --prompt")
    out = Path(args.out) if args.out else ROOT / "out" / "clean" / f"{args.kind or 'custom'}_first_frame.png"
    out.parent.mkdir(parents=True, exist_ok=True)

    p = make("dashscope", {})
    p.gen_image(prompt, out, size=args.size)
    print(f"首帧已生成: {out}  ({out.stat().st_size} bytes)")
    print("下一步: 人工/视觉检查首帧 -> 把 job 对应 segment.image 指向它 -> --force-seg 重生成该段")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
