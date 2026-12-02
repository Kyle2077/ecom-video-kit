"""可灵（Kling）图生视频适配器。积分制、起购门槛高，默认不启用，出片量大后再切。

可灵用 JWT 鉴权：用 AccessKey(AK)/SecretKey(SK) 现场签一个 HS256 token，
有效期短，所以每次调用前重新签，不落盘缓存。

调用形态：异步任务 + 轮询
    POST /v1/videos/image2video
    GET  /v1/videos/image2video/{task_id}
model_name 取 kling-v2 / kling-v3 等，以开放平台当前上架为准。
"""
from __future__ import annotations

import base64
import hmac
import hashlib
import json
import time
import urllib.request
from pathlib import Path

from . import Provider, register


def _jwt(ak: str, sk: str, ttl: int = 1800) -> str:
    """手签 HS256 JWT，避免为鉴权额外引入第三方包。"""
    now = int(time.time())
    header = base64.urlsafe_b64encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    body = base64.urlsafe_b64encode(
        json.dumps({"iss": ak, "exp": now + ttl, "nbf": now - 5}).encode()).rstrip(b"=").decode()
    signing = f"{header}.{body}".encode()
    sig = base64.urlsafe_b64encode(
        hmac.new(sk.encode(), signing, hashlib.sha256).digest()).rstrip(b"=").decode()
    return f"{header}.{body}.{sig}"


@register("kling")
class Kling(Provider):
    name = "kling"
    BASE = "https://api-beijing.klingai.com"

    def _headers(self) -> dict:
        ak = self.cfg.get("access_key") or self.api_key
        sk = self.cfg.get("secret_key") or ""
        if not ak or not sk:
            raise RuntimeError(
                "[kling] 需要 access_key + secret_key（在 job.json 的 providers.kling 里填，"
                "或设环境变量 ECOM_KLING_AK / ECOM_KLING_SK）。")
        return {"Authorization": f"Bearer {_jwt(ak, sk)}", "Content-Type": "application/json"}

    def generate(self, image: Path, prompt: str, out: Path, *, seconds: int,
                 width: int, height: int, last_image: Path | None = None) -> Path:
        import os
        ak = self.cfg.get("access_key") or os.environ.get("ECOM_KLING_AK", "")
        sk = self.cfg.get("secret_key") or os.environ.get("ECOM_KLING_SK", "")
        payload = {
            "model_name": self.cfg.get("model", "kling-v2"),
            "image": self.to_data_uri(Path(image)),
            "prompt": prompt,
            "duration": str(int(seconds)),
            "aspect_ratio": self.cfg.get("aspect_ratio", "9:16"),
            "mode": self.cfg.get("mode", "std"),
            "cfg_scale": self.cfg.get("cfg_scale", 0.5),
        }
        if last_image is not None and self.cfg.get("use_last_frame", False):
            payload["image_tail"] = self.to_data_uri(Path(last_image))

        res = self.http_json(f"{self.BASE}/v1/videos/image2video", method="POST",
                             headers=self._headers(), payload=payload)
        task_id = ((res.get("data") or {}).get("task_id"))
        if not task_id:
            raise RuntimeError(f"[kling] 提交失败: {res}")
        return self._poll(task_id, out)

    def _poll(self, task_id: str, out: Path) -> Path:
        interval = int(self.cfg.get("poll_interval", 10))
        deadline = time.time() + int(self.cfg.get("poll_timeout", 1200))
        url = f"{self.BASE}/v1/videos/image2video/{task_id}"
        while time.time() < deadline:
            time.sleep(interval)
            res = self.http_json(url, headers=self._headers())
            data = res.get("data") or {}
            status = data.get("task_status")
            print(f"    [kling] {str(task_id)[:8]} {status}")
            if status == "succeed":
                vids = data.get("task_result") or []
                vid = vids[0].get("url") if vids else None
                if not vid:
                    raise RuntimeError(f"[kling] 成功但没拿到地址: {res}")
                return self.download(vid, out)
            if status == "failed":
                raise RuntimeError(f"[kling] 任务失败: {res}")
        raise TimeoutError(f"[kling] 轮询超时 task_id={task_id}")
