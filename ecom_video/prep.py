"""第一层：素材预处理。

AI 图生视频对首帧极敏感：白底不纯会被模型当成灰色环境、客户水印会被"复刻"进成片、
带 alpha 通道的 PNG 会被直接拒收。所以生成前必须先过这一层。

产出两类文件：
    out/clean/xx.png    给 AI 当首帧的干净图（无 alpha、纯白底、主体完整不裁切）
    out/canvas/xx.png   给 ffmpeg 运镜用的画布图（铺满目标比例，运镜不穿帮）
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageOps

# 白底净化阈值：三通道同时 >= 该值的像素压成纯白，消除客户图常见的灰底/渐变底。
# 五金件的金属高光本身就接近纯白，压白无损；落在阈值以下的灰底/投影会被清掉。
WHITE_CUTOFF = 242


def load_rgb(path: str | Path) -> Image.Image:
    """统一成 RGB，透明像素按白底合成（防止模型生成出灰底）。"""
    im = Image.open(path)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    return im.convert("RGB")


def _channel_mask(ch: Image.Image, cutoff: int) -> Image.Image:
    return ch.point(lambda v: 255 if v >= cutoff else 0)


def flatten_white(im: Image.Image, cutoff: int = WHITE_CUTOFF) -> Image.Image:
    """把近白背景压成纯白，只清三通道同时发亮的区域，不动单通道亮部。"""
    r, g, b = im.split()
    mask = ImageChops.multiply(ImageChops.multiply(
        _channel_mask(r, cutoff), _channel_mask(g, cutoff)), _channel_mask(b, cutoff))
    white = Image.new("RGB", im.size, (255, 255, 255))
    return Image.composite(white, im, mask)


def remove_corner_marks(im: Image.Image, margin: float = 0.24,
                        dark_thresh: int = 240) -> Image.Image:
    """去掉客户图四角的水印/品牌字（深色连通块），填白。

    白底净化只处理近白背景，深色水印字会活下来并在成片里和品牌栏叠字。
    这里在四角矩形区域内找非白连通块：水印字是小连通块簇，产品主体若伸进
    角区会是一个大连通块——用面积上限区分，只清小簇，不伤产品。
    """
    from PIL import ImageDraw
    w, h = im.size
    gray = im.convert("L")
    px = gray.load()
    mw, mh = int(w * margin), int(h * margin)
    # 顶部水印常横跨左中右（logo 在左、品牌字在中），窄条会漏掉中间的字；
    # 顶区整条扫（高 36%，成品顶栏会盖住这片区域），产品伸入部分靠最大块保护。
    top_h = int(h * 0.36)
    corners = [(0, 0, w, top_h),
               (0, h - mh, mw, h), (w - mw, h - mh, w, h)]
    draw = ImageDraw.Draw(im)
    for (x0, y0, x1, y1) in corners:
        # 简易连通块：flood fill 非白像素
        seen = set()
        comps: list[list[tuple[int, int]]] = []
        for y in range(y0, y1):
            for x in range(x0, x1):
                if (x, y) in seen or px[x, y] >= dark_thresh:
                    continue
                stack, comp = [(x, y)], []
                seen.add((x, y))
                while stack:
                    cx, cy = stack.pop()
                    comp.append((cx, cy))
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        nx, ny = cx + dx, cy + dy
                        if x0 <= nx < x1 and y0 <= ny < y1 and (nx, ny) not in seen \
                                and px[nx, ny] < dark_thresh:
                            seen.add((nx, ny))
                            stack.append((nx, ny))
                comps.append(comp)
        # 顶区规则：除最大连通块（可能是伸进来的产品主体）外，其余非白块
        # 一律视为水印/品牌字清除——深色 logo 笔画块很大，小簇规则会漏。
        # 底角仍用保守小簇规则，避免误伤产品边缘。
        is_top = y0 == 0
        if is_top:
            if not comps:
                continue
            biggest = max(len(c) for c in comps)
            # 产品主体伸进顶区时必然是数千像素的大块；水印 logo/字块通常几百到一千多。
            # 最大块 < 角区面积 8% 判定为"产品没伸进来"，整区非白块全清。
            if biggest < (x1 - x0) * (y1 - y0) * 0.08:
                targets = comps
            else:
                targets = [c for c in comps if len(c) < biggest * 0.5]
        else:
            limit = (x1 - x0) * (y1 - y0) * 0.02
            targets = [c for c in comps if len(c) < limit]
            if len(targets) < 3:
                continue
        if targets:
            if is_top:
                # 逐块填白：水印与产品伸入部分同处一区时，包围盒会误伤产品
                for c in targets:
                    xs = [p[0] for p in c]
                    ys = [p[1] for p in c]
                    draw.rectangle([min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3],
                                   fill=(255, 255, 255))
            else:
                xs = [p[0] for c in targets for p in c]
                ys = [p[1] for c in targets for p in c]
                draw.rectangle([min(xs) - 4, min(ys) - 4, max(xs) + 4, max(ys) + 4],
                               fill=(255, 255, 255))
    return im


def pad_contain(im: Image.Image, w: int, h: int) -> Image.Image:
    """完整保留产品（不裁切），白边补齐居中。首帧用：AI 必须看到完整主体。"""
    canvas = Image.new("RGB", (w, h), (255, 255, 255))
    scale = min(w / im.width, h / im.height)
    nw, nh = max(1, round(im.width * scale)), max(1, round(im.height * scale))
    canvas.paste(im.resize((nw, nh), Image.LANCZOS), ((w - nw) // 2, (h - nh) // 2))
    return canvas


def cover_canvas(im: Image.Image, w: int, h: int) -> Image.Image:
    """等比放大到铺满目标画布再居中裁切。运镜用：铺满才不会在推拉时露出白边。
    注意会裁掉长边溢出部分，所以传给它的源图应当主体居中、四周留有白边。"""
    return ImageOps.fit(im.convert("RGB"), (w, h), method=Image.LANCZOS,
                        centering=(0.5, 0.5), bleed=0.0)


def run_prep(job: dict, root: Path) -> dict[str, Path]:
    """按 job.canvas 规格处理 segments 引用的所有源图。

    返回 {源图相对路径: 首帧 PNG 绝对路径}，供生成层直接喂给适配器。
    """
    cv = job["canvas"]
    cw, ch = int(cv["width"]), int(cv["height"])
    frame_w, frame_h = cv.get("first_frame_size") or _auto_frame(cw, ch)

    clean_dir = root / "out" / "clean"
    canvas_dir = root / "out" / "canvas"
    clean_dir.mkdir(parents=True, exist_ok=True)
    canvas_dir.mkdir(parents=True, exist_ok=True)

    seen: dict[str, Path] = {}
    for seg in job["segments"]:
        src = seg["image"]
        if src in seen:
            continue
        sp = Path(src)
        if not sp.is_absolute():
            sp = (root / src).resolve()
        if not sp.exists():
            raise FileNotFoundError(f"找不到素材图: {src}")

        im = flatten_white(load_rgb(sp))
        if not seg.get("keep_marks"):
            im = remove_corner_marks(im)
        stem = sp.stem
        pad_contain(im, frame_w, frame_h).save(clean_dir / f"{stem}.png")
        cover_canvas(im, cw, ch).save(canvas_dir / f"{stem}.png")
        seen[src] = clean_dir / f"{stem}.png"
        print(f"  [prep] {sp.name} -> 首帧 {frame_w}x{frame_h} / 画布 {cw}x{ch}")
    return seen


def _auto_frame(cw: int, ch: int) -> tuple[int, int]:
    """首帧尺寸：保持目标比例，长边压到 1600（清晰度够用且上传体积小）。"""
    if ch >= cw:
        return (1200, 1600) if round(1600 * cw / ch) % 8 == 0 else (1200, 1600)
    return (1600, 1200)
