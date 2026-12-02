#!/usr/bin/env python
"""抽帧验收器：从视频均匀抽 N 帧拼成一张概览图，用于人工/视觉质检。

    python scripts/qa_frames.py --video out/final/xx_3x4.mp4 --n 8 --cols 4 --out qa.jpg
    python scripts/qa_frames.py --video out/clips/seg02_detail_hand.mp4 --n 3 --cols 3 --out qa_detail.jpg

本项目所有"验收通过"的结论都基于这种抽帧检查，接手后请保持同样习惯：
每次重生成后必须抽帧看动作/字幕/水印，不能只看命令退出码。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ecom_video import ffx  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="视频抽帧质检")
    ap.add_argument("--video", required=True)
    ap.add_argument("--n", type=int, default=8, help="抽帧数量")
    ap.add_argument("--cols", type=int, default=4, help="拼图列数")
    ap.add_argument("--width", type=int, default=250, help="单帧缩放宽度")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    video = Path(args.video)
    dur = ffx.duration(video)
    rows = (args.n + args.cols - 1) // args.cols
    # fps=N/时长 => 均匀抽 N 帧；tile 拼成 cols x rows
    vf = f"fps={args.n}/{dur:.3f},scale={args.width}:-1,tile={args.cols}x{rows}"
    ffx.run([ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(video),
             "-vf", vf, "-frames:v", "1", "-fps_mode", "vfr", "-y", str(args.out)],
            tag="qa_frames")
    print(f"质检图: {args.out}  ({args.n} 帧 / {dur:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
