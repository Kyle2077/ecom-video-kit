"""零成本运镜层：不调任何 API，用 ffmpeg zoompan 把静图变成有呼吸感的片段。

作用有两个：
1. 没配 API key 时直接出样片，先跟客户对方向，不花一分积分。
2. 配了 key 之后，仍可用它给"安装使用"这类不需要 AI 的段落补画面，
   以及给 AI 生成失败的段落兜底，保证一条视频不会因单段失败而整体报废。

运镜手法（对应电商主图视频的常规镜头语言）：
    push_in     缓推——把视线压到产品上，开场/卖点段用
    pull_out    缓拉——展示全貌/多规格，收尾段用
    pan_right   横移——表现长度、螺纹走向
    detail_scan 推近+微移——细节段用，模拟特写扫过
"""
from __future__ import annotations

from pathlib import Path

from . import ffx

# 每种运镜的 zoompan 参数：z=缩放表达式，x/y=取景偏移（s=输入宽高，zoom=当前倍率）
MOVES: dict[str, dict[str, str]] = {
    "push_in": {
        "z": "min(zoom+0.0009,1.16)", "x": "iw/2-(iw/zoom/2)", "y": "ih/2-(ih/zoom/2)",
    },
    "pull_out": {
        "z": "if(eq(on,1),1.16,max(zoom-0.0009,1.0))",
        "x": "iw/2-(iw/zoom/2)", "y": "ih/2-(ih/zoom/2)",
    },
    "pan_right": {
        "z": "1.10", "x": "(iw-iw/zoom)*on/{N}", "y": "ih/2-(ih/zoom/2)",
    },
    "pan_left": {
        "z": "1.10", "x": "(iw-iw/zoom)*(1-on/{N})", "y": "ih/2-(ih/zoom/2)",
    },
    "detail_scan": {
        "z": "min(zoom+0.0012,1.30)", "x": "(iw-iw/zoom)*on/{N}",
        "y": "ih/2-(ih/zoom/2)",
    },
    "static": {"z": "1.0", "x": "iw/2-(iw/zoom/2)", "y": "ih/2-(ih/zoom/2)"},
}


def build_clip(image: str | Path, out: str | Path, *, w: int, h: int, fps: int,
               seconds: float, move: str = "push_in", tag: str = "") -> Path:
    """静图 -> 带运镜的 mp4。分辨率/帧率在此处就锁死，合成层只做对齐。

    zoompan 必须显式给 out_size，否则会沿用上采样后的大尺寸导致编码极慢。
    """
    mv = MOVES.get(move) or MOVES["push_in"]
    frames = max(1, round(seconds * fps))
    # {N} = 用于线性归一的帧数跨度，Python 侧算好再插进表达式
    mv = {k: v.replace("{N}", str(max(1, frames - 1))) for k, v in mv.items()}
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)

    vf = (
        f"scale={w * 2}:{h * 2}:flags=lanczos,"          # 先超采样 2 倍，推拉时才不会糊
        f"zoompan=z='{mv['z']}':x='{mv['x']}':y='{mv['y']}':"
        f"d={frames}:s={w}x{h}:fps={fps},"
        f"format=yuv420p"
    )
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
           "-loop", "1", "-i", str(image), "-t", f"{seconds:.3f}",
           "-vf", vf, "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "18", "-pix_fmt", "yuv420p", "-y", str(out)]
    ffx.run(cmd, tag=tag or f"motion:{move}")
    return out
