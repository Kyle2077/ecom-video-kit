#!/usr/bin/env python
"""电商主图视频生成工具链 命令行入口。

    python build_video.py --job jobs/guwanji.json              # 全流程
    python build_video.py --job jobs/guwanji.json --only prep  # 只跑预处理
    python build_video.py --job jobs/guwanji.json --force-seg detail  # 只重跑某一段
    python build_video.py --job jobs/guwanji.json --provider dashscope

片段级缓存默认开启：改字幕/转场/导出规格不会重新调用付费 API。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ecom_video import ffx, pipeline  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="图片 -> AI 片段 -> 代码合成 30 秒主图视频")
    ap.add_argument("--job", required=True, help="任务配置 json 路径")
    ap.add_argument("--only", choices=["prep", "gen", "compose"], help="只跑到某一步")
    ap.add_argument("--force", action="store_true", help="强制重新生成所有片段（会重复计费）")
    ap.add_argument("--force-seg", action="append", default=[],
                    help="只重跑指定 id 的段，可多次传入")
    ap.add_argument("--provider", help="覆盖 job 里的生成通道：motion/seedance/dashscope/kling")
    args = ap.parse_args()

    job_path = Path(args.job).resolve()
    if args.provider:
        import json
        data = json.loads(job_path.read_text(encoding="utf-8-sig"))
        data["provider"] = args.provider
        job_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已把 provider 改为 {args.provider}")

    outs = pipeline.run(job_path, only=args.only, force=args.force,
                        force_segs=set(args.force_seg))
    if outs:
        print("\n交付文件：")
        for p in outs:
            print(f"  {p}  ({ffx.duration(p):.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
