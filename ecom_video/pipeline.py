"""编排层：读 job.json，按 预处理 -> 生成 -> 合成 三步跑完整条视频。

两个省积分的硬设计：
1. 片段级缓存：out/clips/ 里已存在的片段默认直接复用，改字幕、改转场、改导出规格
   都不会重新调用付费 API。要重生成必须显式 --force 或 --force-seg 指定段落。
2. 失败隔离：单段生成失败时用运镜层兜底顶上，整条片照样出，不会因为一段翻车报废全部。

时间轴自动推导：字幕的绝对起止时间由"实测片段时长 + 转场时长"算出，
不在 job.json 里手写秒数——手写极易和实际成片对不齐。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import compose, ffx, motion, prep, prompts
from .providers import make


def load_job(path: str | Path) -> tuple[dict, Path]:
    p = Path(path).resolve()
    # utf-8-sig：兼容用记事本/PowerShell 存的带 BOM 配置，否则 json 首个字符就炸
    job = json.loads(p.read_text(encoding="utf-8-sig"))
    return job, p.parent


def _timeline(durs: list[float], fade: float) -> list[tuple[float, float]]:
    """输出流里每段的起止秒。与 compose.xfade_chain 的 offset 算法严格对应。"""
    spans, acc = [], 0.0
    for i, d in enumerate(durs):
        start = acc - i * fade
        spans.append((max(0.0, start), max(0.0, start) + d))
        acc += d
    return spans


def step_prep(job: dict, root: Path) -> dict[str, Path]:
    print("\n=== 1/3 素材预处理 ===")
    return prep.run_prep(job, root)


def _clip_ok(p: Path) -> bool:
    """缓存有效性判定：文件存在且能读出 >0.5s 的时长。

    不能只看存在——上一次跑到一半失败会留下 0 字节的空 mp4，
    若当有效缓存复用，付费 API 的调用会被白白跳过、成片还会缺段。
    """
    if not p.exists() or p.stat().st_size < 1024:
        return False
    try:
        return ffx.duration(p) > 0.5
    except Exception:
        return False


def _live_video(seg: dict, root: Path) -> Path | None:
    """segment.video 指向实拍素材时返回其路径。细节/安装段用真实拍摄最可信，
    AI 生成只作为没有实拍时的替代。"""
    v = seg.get("video") or ""
    if not v:
        return None
    p = Path(v)
    if not p.is_absolute():
        p = (root / v).resolve()
    if not p.exists():
        raise FileNotFoundError(f"segment {seg.get('id')} 的实拍视频不存在: {v}")
    return p


def step_generate(job: dict, root: Path, frames: dict[str, Path], *, force: bool,
                  force_segs: set[str], only_gen: bool) -> list[dict]:
    print("\n=== 2/3 片段生成 ===")
    cv = job["canvas"]
    fps = int(cv["fps"])
    clips_dir = root / "out" / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    provider_name = job.get("provider", "motion")
    prov_cfg = (job.get("providers") or {}).get(provider_name, {})
    provider = None if provider_name == "motion" else make(provider_name, prov_cfg)

    done: list[dict] = []
    prev_tail: Path | None = None
    for i, seg in enumerate(job["segments"]):
        out = clips_dir / f"seg{i:02d}_{seg['id']}.mp4"
        secs = int(seg.get("seconds", 5))
        engine = "motion"

        if _clip_ok(out) and not (force or seg["id"] in force_segs):
            print(f"  [seg{i:02d}] {seg['id']} 复用已生成片段（不重复计费）")
            engine = seg.get("_engine", "cache")
        else:
            frame = frames[seg["image"]]
            live = _live_video(seg, root)
            if live is not None:
                # 实拍通道：细节/安装段混入真实拍摄素材，归一化+裁到段时长，零 API 成本
                compose._norm(live, out, w=cv["width"], h=cv["height"], fps=fps,
                              dur=float(secs))
                engine = "live"
                print(f"  [seg{i:02d}] {seg['id']} 使用实拍素材 {live.name}")
            elif provider is not None:
                try:
                    prompt = prompts.for_seg(seg, job.get("product", ""))
                    provider.generate(frame, prompt, out,
                                      seconds=secs, width=cv["width"], height=cv["height"],
                                      last_image=prev_tail if seg.get("chain") else None)
                    engine = provider_name
                except Exception as exc:
                    print(f"  ! [{provider_name}] 失败，改用运镜兜底：{exc}", file=sys.stderr)
                    provider = None  # 一家挂了不反复撞，后面段落全走兜底
                    motion.build_clip(root / "out" / "canvas" / f"{Path(seg['image']).stem}.png",
                                      out, w=cv["width"], h=cv["height"], fps=fps,
                                      seconds=secs, move=seg.get("move", "push_in"),
                                      tag=f"fallback{i:02d}")
            else:
                motion.build_clip(root / "out" / "canvas" / f"{Path(seg['image']).stem}.png",
                                  out, w=cv["width"], h=cv["height"], fps=fps,
                                  seconds=secs, move=seg.get("move", "push_in"),
                                  tag=f"seg{i:02d}")

        # 抽末帧，供开启 chain 的下一段当首帧，做段间无缝衔接
        tail = root / "out" / "tails" / f"seg{i:02d}.png"
        try:
            d = ffx.duration(out)
            ffx.run([ffx.ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
                     "-sseof", "-0.1", "-i", str(out), "-frames:v", "1", "-update", "1",
                     "-y", str(tail)], tag=f"tail{i:02d}")
            prev_tail = tail if tail.exists() else None
        except Exception:
            prev_tail = None

        seg["_engine"] = engine
        seg["_clip"] = str(out)
        seg["_dur"] = d
        done.append(seg)
        print(f"  [seg{i:02d}] {seg['id']}  engine={engine}  {d:.2f}s")
    return done


def step_compose(job: dict, root: Path, segs: list[dict]) -> list[Path]:
    print("\n=== 3/3 合成导出 ===")
    cv = job["canvas"]
    w, h, fps = int(cv["width"]), int(cv["height"]), int(cv["fps"])
    fade = float(job.get("transition", {}).get("seconds", 0.5))
    work = root / "out" / "work"
    work.mkdir(parents=True, exist_ok=True)

    font = _find_font(job)
    print(f"  中文字体: {font}")

    print("  · 归一化片段")
    norms = [compose._norm(Path(s["_clip"]), work / f"n{i:02d}.mp4",
                           w=w, h=h, fps=fps, dur=s["_dur"]) for i, s in enumerate(segs)]

    if job.get("endcard", {}).get("enabled", True):
        ec = compose.endcard(job, work / "endcard.mp4", w=w, h=h, fps=fps,
                             seconds=float(job["endcard"].get("seconds", 3.0)), font=font)
        norms.append(ec)
        segs.append({"id": "endcard", "_clip": str(ec), "_dur": ffx.duration(ec),
                     "subtitle": ""})

    print("  · 拼接转场")
    joined = compose.xfade_chain(norms, work / "joined.mp4", fade=fade, fps=fps)

    durs = [ffx.duration(p) for p in norms]
    spans = _timeline(durs, fade)
    cues: list[dict] = []
    for s, (st, en) in zip(segs, spans):
        text = s.get("subtitle") or ""
        if not text or s.get("subtitle_off"):
            continue
        ins = float(job.get("subtitle_style", {}).get("inset", 0.45))
        cues.append({"text": text, "from": st + ins, "to": max(st + ins + 0.4, en - ins),
                     "emphasis": bool(s.get("emphasis")),
                     "pos": s.get("subtitle_pos", "bottom"),
                     "small": s.get("subtitle_small", "")})
    print(f"  · 烧录字幕 {len(cues)} 条")
    titled = compose.burn_subtitles(joined, work / "titled.mp4", cues, font=font,
                                    style=job.get("subtitle_style", {}), tmp=work, w=w, h=h)

    brand = job.get("brand", {})
    logo = brand.get("logo")
    logo_p = (root / logo) if logo and not Path(logo).is_absolute() else (Path(logo) if logo else None)
    print(f"  · 品牌顶栏: {'开' if brand.get('bar') else '关'}  logo: {'有' if logo_p and logo_p.exists() else '无（文字牌）'}")
    barred = compose.brand_bar(titled, work / "barred.mp4", brand, w=w, h=h, font=font,
                               tmp=work)
    branded = compose.overlay_logo(barred, work / "branded.mp4", logo_p, w=w, h=h,
                                   in_bar=bool(brand.get("bar")))

    bgm = job.get("bgm")
    bgm_p = (root / bgm) if bgm and not Path(bgm).is_absolute() else (Path(bgm) if bgm else None)
    print(f"  · 背景音乐: {'有' if bgm_p and bgm_p.exists() else '无（导出无声版）'}")
    mixed = compose.mix_bgm(branded, work / "mixed.mp4", bgm_p,
                            **job.get("bgm_duck", {}))

    outs: list[Path] = []
    for spec in job.get("exports", [{"name": "main", "width": w, "height": h}]):
        ew, eh = int(spec["width"]), int(spec["height"])
        tag = spec.get("name") or f"{ew}x{eh}"
        dst = root / "out" / "final" / f"{job.get('project', 'video')}_{tag}.mp4"
        outs.append(compose.export_ratio(mixed, dst, w=ew, h=eh, fps=fps))
        print(f"  · 导出 {tag}: {dst}")
    return outs


def _find_font(job: dict) -> str:
    """找中文字体。优先 job 指定，其次系统常见中文字体，最后报错而不是闷头出方框。"""
    cand = [job.get("font")] if job.get("font") else []
    cand += [
        r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\simsun.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    ]
    for c in cand:
        if c and Path(c).exists():
            return str(c)
    raise RuntimeError("找不到中文字体，请在 job.json 的 font 字段填一个 .ttf/.ttc 绝对路径")


def estimate_cost(job: dict) -> str:
    """按 job 里的单价提示估算这条片子的生成成本，报价时直接用。"""
    if job.get("provider", "motion") == "motion":
        return "运镜兜底模式：0 元（未调用任何付费 API）"
    per_sec = float((job.get("providers") or {}).get(job["provider"], {}).get("cost_per_sec", 0))
    total = sum(int(s.get("seconds", 5)) for s in job["segments"])
    return f"约 {total} 秒 AI 片段 × {per_sec} 元/秒 ≈ {total * per_sec:.1f} 元/条"


def run(job_path: str | Path, *, only: str | None = None, force: bool = False,
        force_segs: set[str] | None = None) -> list[Path]:
    job, root = load_job(job_path)
    root = root.parent if str(root.name) == "jobs" else root
    force_segs = force_segs or set()
    print(f"项目: {job.get('project')}  画幅: {job['canvas']['width']}x{job['canvas']['height']}"
          f"@{job['canvas']['fps']}fps  生成通道: {job.get('provider')}")
    print(f"成本预估: {estimate_cost(job)}")

    frames = step_prep(job, root)
    if only == "prep":
        return []
    segs = step_generate(job, root, frames, force=force, force_segs=force_segs,
                         only_gen=only == "gen")
    if only == "gen":
        return []
    return step_compose(job, root, segs)
