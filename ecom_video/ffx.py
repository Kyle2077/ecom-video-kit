"""ffmpeg 调用底座：定位可执行文件、转义 filtergraph 参数、跑命令、量时长。

全部使用 CPU 滤镜（zoompan / xfade / drawtext / overlay / libx264），
不依赖 GPU，因此 2GB 显存的笔记本同样能跑合成环节。
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path


def ffmpeg_exe() -> str:
    """优先用 PATH 上的 ffmpeg，其次用 imageio-ffmpeg 自带的静态包。"""
    for name in ("ffmpeg", "ffmpeg.exe"):
        for p in os.environ.get("PATH", "").split(os.pathsep):
            cand = Path(p) / name
            if cand.exists():
                return str(cand)
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "找不到 ffmpeg。请先 pip install imageio-ffmpeg，"
            "或设置环境变量 ECOM_FFMPEG=<ffmpeg 可执行文件绝对路径>"
        ) from exc


def ffprobe_exe() -> str | None:
    for name in ("ffprobe", "ffprobe.exe"):
        for p in os.environ.get("PATH", "").split(os.pathsep):
            cand = Path(p) / name
            if cand.exists():
                return str(cand)
    return None


def run(cmd: list[str], *, tag: str = "") -> None:
    """执行 ffmpeg 命令，失败时把 stderr 尾部抛出来，便于定位滤镜写错的地方。"""
    print(f"  [ffmpeg] {tag or cmd[-3] if len(cmd) > 3 else 'run'}")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or "").splitlines()[-25:])
        raise RuntimeError(f"ffmpeg 失败({tag}):\n{tail}")


def ffquote(value: str) -> str:
    """filtergraph 里把盘符冒号转义掉，避免 C:/ 被当成选项分隔符。"""
    return value.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def textfile(path: str | Path) -> str:
    """中文字幕走 textfile 传入，绕开 shell 引号与 UTF-8 乱码问题。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("", encoding="utf-8")  # 保证父目录存在
    return str(p)


def write_text(text: str, path: str | Path) -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return str(p)


def duration(path: str | Path) -> float:
    """读片段时长。imageio-ffmpeg 不带 ffprobe，所以退化成解析 ffmpeg 输出。"""
    p = ffprobe_exe()
    if p:
        out = subprocess.run(
            [p, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        try:
            return float(json.loads(out.stdout)["format"]["duration"])
        except Exception:
            pass
    exe = ffmpeg_exe()
    proc = subprocess.run([exe, "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (proc.stderr or "").splitlines():
        if "Duration" in line:
            hms = line.split("Duration:")[1].split(",")[0].strip()
            h, m, rest = hms.split(":")
            return int(h) * 3600 + int(m) * 60 + float(rest)
    raise RuntimeError(f"无法解析时长: {path}")


def sh(cmd: str) -> list[str]:
    """把命令行字符串切成参数列表（Windows 下用 posix=False 保留引号语义）。"""
    return shlex.split(cmd, posix=False)
