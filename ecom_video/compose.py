"""第三层：代码合成。把这堆片段变成一条能直接传千牛的成片。

    归一化 -> xfade 转场链 -> 分段中文字幕 -> 品牌角标 -> BGM 淡入淡出 -> 多规格导出

设计要点：
1. 先归一化再转场。AI 回来的片段分辨率/帧率/时基常不一致（720P 24fps vs 运镜层
   1080x1440 30fps），直接 xfade 会报"输入流不匹配"，必须先统一 SAR/fps/尺寸/时基。
2. 中文字幕必须显式 fontfile，否则出方框；文本走 textfile 传入，绕开 shell 引号。
3. 一次产出 3:4 / 1:1 / 16:9 三个规格，分别对应淘宝主图、1688 与详情页头图位，
   不必为每个规格重跑生成，只在导出时用 pad/crop 适配。

这一段全程 CPU（libx264），2GB 显存的机器也跑得动。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import ffx


def _norm(src: Path, dst: Path, *, w: int, h: int, fps: int, dur: float | None = None) -> Path:
    """归一化：统一尺寸、帧率、像素格式、时基、SAR，并可选裁到精确时长。

    用 scale+pad（保持比例补黑/白边）而不是直接拉伸，避免产品变形。
    """
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(src)]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=white,"
          f"setsar=1,fps={fps},format=yuv420p")
    cmd += ["-vf", vf, "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "18", "-an", "-y", str(dst)]
    ffx.run(cmd, tag=f"norm:{dst.name}")
    return dst


def xfade_chain(clips: list[Path], out: Path, *, fade: float, fps: int) -> Path:
    """把 N 个片段用淡入淡出串起来。

    xfade 的 offset 是"相对输出流起点"的累计值：第 k 个转场的
    offset = (前 k 段总时长) - k * fade。算错会导致黑屏或时长对不上。
    """
    if len(clips) == 1:
        return clips[0]

    durs = [ffx.duration(p) for p in clips]
    inputs: list[str] = []
    for p in clips:
        inputs += ["-i", str(p)]

    parts: list[str] = []
    prev = "[0:v]"
    acc = durs[0]
    for i in range(1, len(clips)):
        offset = max(0.0, acc - fade)
        label = f"[v{i}]" if i < len(clips) - 1 else "[vx]"
        parts.append(f"{prev}[{i}:v]xfade=transition=fade:duration={fade}:"
                     f"offset={offset:.3f}{label}")
        prev = label
        acc = acc + durs[i] - fade

    fc = ";".join(parts)
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", *inputs,
           "-filter_complex", fc, "-map", prev, "-r", str(fps),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-pix_fmt", "yuv420p", "-an", "-y", str(out)]
    ffx.run(cmd, tag="xfade")
    return out


def _subtitle_filters(cues: list[dict], total: float, tmp: Path, font: str,
                      style: dict, *, label: str = "[sub]", height: int = 1440) -> tuple[str, str]:
    """生成 drawtext 滤镜链。返回 (滤镜串, 说明)。

    cues 每项：{"text":..., "from":秒, "to":秒, "emphasis":bool}
    强调行用品牌红（与卖点红字一致），普通行用深灰，符合参考视频的层级。
    """
    fs = style.get("fontsize", 52)
    fs_em = style.get("fontsize_emphasis", 62)
    color = style.get("color", "0x333333")
    color_em = style.get("color_emphasis", "0xD81E1E")
    y = style.get("y_expr", "h-text_h-0.16*h")

    chain: list[str] = []

    def _alpha(begin: float, end: float) -> str:
        a = style.get("fade", 0.25)
        return (f"if(lt(t,{begin}),0,if(lt(t,{begin}+{a}),(t-{begin})/{a},"
                f"if(lt(t,{end}-{a}),1,if(lt(t,{end}),({end}-t)/{a},0))))")

    def _dt(tf: str, size: int, col: str, x: str, yy: str, begin: float, end: float,
            box: bool = True, border: int | None = None) -> str:
        bx = (f":box=1:boxcolor=white@{style.get('box_alpha', 0.62)}"
              f":boxborderw={border if border is not None else style.get('box_border', 22)}") \
            if box and style.get("box", True) else ""
        return (f"drawtext=fontfile='{ffx.ffquote(font)}':textfile='{ffx.ffquote(tf)}':"
                f"fontsize={size}:fontcolor={col}:line_spacing={style.get('line_spacing', 8)}{bx}:"
                f"x={x}:y={yy}:alpha='{_alpha(begin, end)}'")

    for idx, c in enumerate(cues):
        tf = ffx.write_text(c["text"], tmp / f"cue_{idx}.txt")
        em = bool(c.get("emphasis"))
        begin, end = float(c["from"]), float(c["to"])
        pos = c.get("pos", "bottom")
        if pos == "top":
            # 参考视频展示段：顶部红色主标题 + 下方两行小字说明
            chain.append(_dt(tf, fs_em if em else fs, color_em if em else color,
                             "(w-text_w)/2", "0.055*h", begin, end, box=False))
            small = c.get("small") or ""
            if small:
                sf = ffx.write_text(small, tmp / f"cue_{idx}_s.txt")
                chain.append(_dt(sf, int(fs * 0.62), color, "(w-text_w)/2",
                                 "0.055*h+" + str(fs_em if em else fs) + "+18",
                                 begin, end, box=False))
        elif pos == "chip":
            # 参考视频安装段：右下角白底小标签
            chain.append(_dt(tf, int(fs * 0.72), color, "w-text_w-0.06*w",
                             "h-text_h-0.05*h", begin, end, box=True, border=16))
        else:
            chain.append(_dt(tf, fs_em if em else fs, color_em if em else color,
                             "(w-text_w)/2", y, begin, end))
    return ",".join(chain) if chain else "null", label


def burn_subtitles(src: Path, out: Path, cues: list[dict], *, font: str, style: dict,
                   tmp: Path, w: int, h: int) -> Path:
    filters, _ = _subtitle_filters(cues, 0, tmp, font, style, height=h)
    if filters == "null":
        return src
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(src),
           "-vf", filters, "-c:v", "libx264", "-preset", "medium", "-crf", "18",
           "-pix_fmt", "yuv420p", "-an", "-y", str(out)]
    ffx.run(cmd, tag="subtitle")
    return out


def overlay_logo(src: Path, out: Path, logo: Path | None, *, w: int, h: int,
                 margin_ratio: float = 0.035, logo_w_ratio: float = 0.19,
                 in_bar: bool = False) -> Path:
    """品牌角标。logo 缺失就跳过，不硬塞占位图——宁可没有也不能有错牌。
    in_bar=True 时叠进顶部品牌栏内（参考视频的位置），否则左上角。"""
    if not logo or not Path(logo).exists():
        return src
    if in_bar:
        bar_h = int(h * 0.075)
        lw = int(bar_h * 0.8)
        mg_x, mg_y = int(w * 0.03), int(bar_h * 0.1)
    else:
        lw = int(w * logo_w_ratio)
        mg_x = mg_y = int(w * margin_ratio)
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
           "-i", str(src), "-i", str(logo),
           "-filter_complex",
           f"[1:v]scale={lw}:-1:flags=lanczos[lg];[0:v][lg]overlay={mg_x}:{mg_y}:format=auto",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-pix_fmt", "yuv420p", "-an", "-y", str(out)]
    ffx.run(cmd, tag="logo")
    return out


def brand_bar(src: Path, out: Path, brand: dict, *, w: int, h: int, font: str,
              logo: Path | None = None, tmp: Path | None = None) -> Path:
    """参考视频同款顶部品牌栏：白底横条 + 品牌名（红）+ 品类小字（灰）。
    有 logo 图就叠 logo，没有就用文字牌，绝不虚构图形商标。"""
    if not brand.get("bar"):
        return src
    name = brand.get("name", "")
    tag = brand.get("tagline", "")
    bar_h = int(h * 0.075)
    parts = [f"drawbox=x=0:y=0:w=iw:h={bar_h}:color=white@0.92:t=fill"]
    has_logo = bool(logo and Path(logo).exists())
    name_x = int(w * 0.03) + int(bar_h * 0.8) + 12 if has_logo else int(w * 0.04)
    if name:
        nf = ffx.write_text(name, (tmp or out.parent) / "bar_name.txt")
        parts.append(f"drawtext=fontfile='{ffx.ffquote(font)}':textfile='{ffx.ffquote(nf)}':"
                     f"fontsize={int(bar_h*0.42)}:fontcolor=0xD81E1E:"
                     f"x={name_x}:y={int(bar_h*0.16)}")
    if tag:
        # 品类小字紧跟品牌名实际宽度之后，避免叠字。
        # drawtext 的 x 表达式里 text_w 指本条文本宽度，拿不到上一条的，
        # 所以用 PIL 实测品牌名像素宽（ttc 取 index 0，与 ffmpeg 默认一致）。
        if name:
            from PIL import ImageFont
            try:
                fw = ImageFont.truetype(font, int(bar_h * 0.42), index=0).getlength(name)
            except Exception:
                fw = int(bar_h * 0.42) * len(name)
            tag_x = str(int(name_x + fw + 24))
        else:
            tag_x = str(name_x)
        tf = ffx.write_text(tag, (tmp or out.parent) / "bar_tag.txt")
        parts.append(f"drawtext=fontfile='{ffx.ffquote(font)}':textfile='{ffx.ffquote(tf)}':"
                     f"fontsize={int(bar_h*0.30)}:fontcolor=0x666666:"
                     f"x={tag_x}:y={int(bar_h*0.24)}")
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(src),
           "-vf", ",".join(parts), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "18", "-pix_fmt", "yuv420p", "-an", "-y", str(out)]
    ffx.run(cmd, tag="brandbar")
    return out


def mix_bgm(src: Path, out: Path, bgm: Path | None, *, fade_in: float = 0.8,
            fade_out: float = 1.2, volume: float = 0.28) -> Path:
    """混入背景音乐并自动对齐成片长度，首尾淡入淡出。

    没给 BGM 就原样返回——主图视频允许无声，但绝不能有爆音或截断。
    """
    if not bgm or not Path(bgm).exists():
        return src
    total = ffx.duration(src)
    fc = (
        f"[1:a]aloop=loop=-1:size=2e9,atrim=0:{total:.3f},"
        f"afade=t=in:st=0:d={fade_in},"
        f"afade=t=out:st={max(0.0, total - fade_out):.3f}:d={fade_out},"
        f"volume={volume}[a]"
    )
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
           "-i", str(src), "-stream_loop", "-1", "-i", str(bgm),
           "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
           "-shortest", "-movflags", "+faststart", "-y", str(out)]
    ffx.run(cmd, tag="bgm")
    return out


def export_ratio(src: Path, out: Path, *, w: int, h: int, fps: int, crf: int = 19) -> Path:
    """按目标画幅导出。pad 补白而不是裁切，避免把产品或字幕切掉。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=white,setsar=1,"
          f"fps={fps},format=yuv420p")
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(src),
           "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
           "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-y", str(out)]
    ffx.run(cmd, tag=f"export:{w}x{h}")
    return out


def endcard(job: dict, out: Path, *, w: int, h: int, fps: int, seconds: float,
            font: str) -> Path:
    """尾版卡：品牌名 + 引导语，纯 lavfi 生成，不需要任何外部素材。

    参考视频用的是"搜索框"尾版，这里做成白底 + 品牌名 + 引导语，
    避免出现平台不允许的站外引流元素。
    """
    brand = job.get("brand", {}).get("name", "")
    line = job.get("endcard", {}).get("text", "")
    style = job.get("subtitle_style", {})
    c1 = style.get("color_emphasis", "0xD81E1E")
    c2 = style.get("color", "0x333333")
    src = (f"color=c=white:s={w}x{h}:r={fps}:d={seconds}")
    chain = src
    if brand:
        bf = ffx.write_text(brand, out.parent / "end_brand.txt")
        chain += (f",drawtext=fontfile='{ffx.ffquote(font)}':textfile='{ffx.ffquote(bf)}'"
                  f":fontsize={int(h * 0.075)}:fontcolor={c1}:x=(w-text_w)/2:y=h*0.40")
    if line:
        lf = ffx.write_text(line, out.parent / "end_line.txt")
        chain += (f",drawtext=fontfile='{ffx.ffquote(font)}':textfile='{ffx.ffquote(lf)}'"
                  f":fontsize={int(h * 0.038)}:fontcolor={c2}:x=(w-text_w)/2:y=h*0.53")
    cmd = [ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", chain, "-r", str(fps), "-c:v", "libx264",
           "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-an",
           "-y", str(out)]
    ffx.run(cmd, tag="endcard")
    return out
