"""火山方舟（Volcengine Ark）Seedance 图生视频适配器。默认 provider，量级最省、无起购门槛。

调用形态：异步任务 + 轮询。
    POST /api/v3/contents/generations/tasks      -> 返回 task id
    GET  /api/v3/contents/generations/tasks/{id}
内容用 content 数组表达：{"type":"text","text":...} 与 {"type":"image_url", ...}，
图生视频即"图 + 文本指令"组合，比例与时长写在 parameters 里。

model 名（如 doubao-seedance-2-0-mini 一类）随方舟上架版本变化，跑不通先核对
方舟控制台里"视频生成"模型列表的 model id，改 self.cfg['model'] 即可。
"""
from __future__ import annotations

import time
from pathlib import Path

from . import Provider, register


@register("seedance")
class Seedance(Provider):
    name = "seedance"
    BASE = "https://ark.cn-beijing.volces.com/api/v3"

    def generate(self, image: Path, prompt: str, out: Path, *, seconds: int,
                 width: int, height: int, last_image: Path | None = None) -> Path:
        self.check_key()
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": self.to_data_uri(Path(image))}},
        ]
        if last_image is not None and self.cfg.get("use_last_frame", False):
            content.append({"type": "image_url", "role": "last_frame",
                            "image_url": {"url": self.to_data_uri(Path(last_image))}})

        payload = {
            "model": self.cfg.get("model", "doubao-seedance-2-0-mini"),
            "content": content,
            "parameters": {
                "duration": int(seconds),
                "resolution": self.cfg.get("resolution", "720p"),
                "ratio": self.cfg.get("ratio") or self._ratio(width, height),
                "fps": self.cfg.get("fps", 24),
                "watermark": False,
            },
        }
        res = self.http_json(f"{self.BASE}/contents/generations/tasks", method="POST",
                             headers={"Authorization": f"Bearer {self.api_key}"},
                             payload=payload)
        task_id = res.get("id")
        if not task_id:
            raise RuntimeError(f"[seedance] 提交失败: {res}")
        return self._poll(task_id, out)

    @staticmethod
    def _ratio(w: int, h: int) -> str:
        from math import gcd
        g = gcd(w, h) or 1
        return f"{w // g}:{h // g}"

    def _poll(self, task_id: str, out: Path) -> Path:
        interval = int(self.cfg.get("poll_interval", 8))
        deadline = time.time() + int(self.cfg.get("poll_timeout", 900))
        url = f"{self.BASE}/contents/generations/tasks/{task_id}"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        while time.time() < deadline:
            time.sleep(interval)
            res = self.http_json(url, headers=headers)
            status = res.get("status")
            print(f"    [seedance] {str(task_id)[:8]} {status}")
            if status == "success":
                vid = ((res.get("content") or {}).get("video_url")
                       or (res.get("content") or {}).get("url"))
                if not vid:
                    raise RuntimeError(f"[seedance] 成功但没拿到地址: {res}")
                return self.download(vid, out)
            if status in ("failed", "cancelled"):
                raise RuntimeError(f"[seedance] 任务 {status}: {res}")
        raise TimeoutError(f"[seedance] 轮询超时 task_id={task_id}")
