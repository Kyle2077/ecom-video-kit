"""生成层：云端图生视频适配器。统一接口 + 注册表，换厂商只改 job.json 里的 provider 字段。

统一契约：
    Provider.generate(image, prompt, out, seconds, ...) -> Path(本地 mp4)
所有适配器都是"提交异步任务 -> 轮询 -> 下载转存本地"，因为成片 URL 只有效 24 小时，
必须立刻落盘，不能只存链接。

选型口径（2026-12 核价的量级，实际以各家控制台为准）：
    seedance    火山方舟 Seedance 2.0 mini   720P 约 0.5 元/秒   后付费无起购门槛  <- 默认
    dashscope   阿里百炼 wan2.7-i2v          720P 约 0.6 元/秒   支持首帧/首尾帧
    kling       可灵 4.0                     积分制，3000 元起购 <- 出片量大后再切
"""
from __future__ import annotations

from pathlib import Path

REGISTRY: dict[str, type] = {}


def register(name: str):
    def deco(cls):
        REGISTRY[name] = cls
        return cls
    return deco


class Provider:
    name = "base"

    def __init__(self, cfg: dict):
        self.cfg = cfg or {}
        self.api_key = self.cfg.get("api_key") or ""
        if not self.api_key:
            import os
            self.api_key = os.environ.get(self.cfg.get("key_env", "ECOM_API_KEY"), "")
        if not self.api_key:
            self.api_key = self._local_secret()

    def _local_secret(self) -> str:
        """从项目根 secrets.local.json 取密钥（不进交付包、不打印）。
        键名约定：<provider>_api_key，如 minimax_api_key。"""
        import json
        from pathlib import Path
        for base in (Path.cwd(), Path(__file__).resolve().parents[2]):
            p = base / "secrets.local.json"
            if p.exists():
                try:
                    data = json.loads(p.read_text(encoding="utf-8-sig"))
                    return data.get(f"{self.name}_api_key", "") or ""
                except Exception:
                    return ""
        return ""

    def generate(self, image: Path, prompt: str, out: Path, *, seconds: int,
                 width: int, height: int, last_image: Path | None = None) -> Path:
        raise NotImplementedError

    # ---- 公共小工具 ----
    def check_key(self) -> None:
        if not self.api_key:
            raise RuntimeError(
                f"[{self.name}] 缺少密钥。设置环境变量 {self.cfg.get('key_env','ECOM_API_KEY')} "
                f"或在 job.json 的 providers.{self.name}.api_key 里填入。"
            )

    @staticmethod
    def to_data_uri(image: Path) -> str:
        """本地图 -> base64 data URI，省掉自建 OSS 这一步。"""
        import base64
        import mimetypes
        mime = mimetypes.guess_type(str(image))[0] or "image/png"
        b64 = base64.b64encode(Path(image).read_bytes()).decode()
        return f"data:{mime};base64,{b64}"

    @staticmethod
    def http_json(url: str, *, method: str = "GET", headers: dict | None = None,
                  payload: dict | None = None, timeout: int = 120) -> dict:
        import json
        import urllib.request
        req = urllib.request.Request(url, method=method)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            req.add_header("Content-Type", "application/json")
        import urllib.error
        try:
            with urllib.request.urlopen(req, data=data, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code} {url}\n{e.read().decode()[:800]}") from e

    @staticmethod
    def download(url: str, out: Path) -> Path:
        import urllib.request
        out.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=300) as r, open(out, "wb") as f:
            f.write(r.read())
        return out


from .dashscope import DashScope  # noqa: E402,F401  注册副作用
from .seedance import Seedance    # noqa: E402,F401
from .kling import Kling          # noqa: E402,F401
from .minimax import MiniMax      # noqa: E402,F401


def make(provider: str, cfg: dict) -> Provider:
    if provider not in REGISTRY:
        raise KeyError(f"未知 provider: {provider}，可选 {sorted(REGISTRY)}")
    return REGISTRY[provider](cfg)
