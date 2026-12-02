"""阿里百炼（DashScope）通义万相 图生视频适配器。

调用形态：异步提交 + 轮询。
    POST /api/v1/services/aigc/video-generation/video-synthesis   Header: X-DashScope-Async: enable
    GET  /api/v1/tasks/{task_id}
首帧图支持公网 URL、OSS 临时 URL 或 base64 data URI，本适配器默认走 base64，免自建存储。
wan2.7-i2v 支持首帧与首尾帧，因此可把上一段末帧当作下一段首帧，三段过渡更顺。

注意：model 名与 parameters 字段会随百炼版本调整，跑不通先对照官方
《图生视频-通用 API》文档核对 model / parameters 两处即可，其余逻辑不用改。
"""
from __future__ import annotations

import time
from pathlib import Path

from . import Provider, register


@register("dashscope")
class DashScope(Provider):
    name = "dashscope"
    ENDPOINT = "https://dashscope.aliyuncs.com/api/v1/services/aigc/video-generation/video-synthesis"
    TASK = "https://dashscope.aliyuncs.com/api/v1/tasks/{task_id}"
    IMG_ENDPOINT = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"

    def _local_secret(self) -> str:
        # 密钥文件里百炼键名为 bailian_api_key，与本 provider 名不同，做个别名映射
        import json
        from pathlib import Path
        for base in (Path.cwd(), Path(__file__).resolve().parents[2]):
            p = base / "secrets.local.json"
            if p.exists():
                try:
                    d = json.loads(p.read_text(encoding="utf-8-sig"))
                    return d.get("dashscope_api_key") or d.get("bailian_api_key") or ""
                except Exception:
                    return ""
        return ""

    def gen_image(self, prompt: str, out: Path, *, size: str = "1080*1440") -> Path:
        """文生图：给安装段造一张符合物理常识的首帧（如螺栓竖直插在铝板孔中）。
        用 qwen-image 系列同步接口，一次调用一张图，成本约几毛钱。"""
        self.check_key()
        payload = {
            "model": self.cfg.get("image_model", "qwen-image-2.0"),
            "input": {"messages": [{"role": "user",
                                    "content": [{"text": prompt}]}]},
            "parameters": {"size": size, "n": 1, "watermark": False},
        }
        res = self.http_json(self.IMG_ENDPOINT, method="POST",
                             headers={"Authorization": f"Bearer {self.api_key}"},
                             payload=payload, timeout=180)
        try:
            url = res["output"]["choices"][0]["message"]["content"][0]["image"]
        except Exception:
            raise RuntimeError(f"[dashscope] 文生图返回异常: {res}")
        return self.download(url, out)

    def generate(self, image: Path, prompt: str, out: Path, *, seconds: int,
                 width: int, height: int, last_image: Path | None = None) -> Path:
        self.check_key()
        model = self.cfg.get("model", "wan2.7-i2v")
        params = {
            "resolution": self.cfg.get("resolution", "720P"),
            "duration": int(seconds),
        }
        if self.cfg.get("prompt_extend") is not None:
            params["prompt_extend"] = bool(self.cfg["prompt_extend"])

        payload = {
            "model": model,
            "input": {
                "prompt": prompt,
                "img_url": self.to_data_uri(Path(image)),
            },
            "parameters": params,
        }
        if last_image is not None and self.cfg.get("use_last_frame", True):
            payload["input"]["last_image_url"] = self.to_data_uri(Path(last_image))

        headers = {"Authorization": f"Bearer {self.api_key}", "X-DashScope-Async": "enable"}
        res = self.http_json(self.ENDPOINT, method="POST", headers=headers, payload=payload)
        task_id = (res.get("output") or {}).get("task_id")
        if not task_id:
            raise RuntimeError(f"[dashscope] 提交失败: {res}")

        return self._poll(task_id, out, headers)

    def _poll(self, task_id: str, out: Path, headers: dict) -> Path:
        interval = int(self.cfg.get("poll_interval", 8))
        deadline = time.time() + int(self.cfg.get("poll_timeout", 900))
        while time.time() < deadline:
            time.sleep(interval)
            res = self.http_json(self.TASK.format(task_id=task_id), headers=headers)
            status = (res.get("output") or {}).get("task_status")
            print(f"    [dashscope] {task_id[:8]} {status}")
            if status == "SUCCEEDED":
                vid = (res.get("output") or {}).get("video_url")
                if not vid:  # 部分版本把地址放在 results 列表里
                    results = (res.get("output") or {}).get("results") or []
                    vid = results[0].get("video_url") if results else None
                if not vid:
                    raise RuntimeError(f"[dashscope] 成功但没拿到地址: {res}")
                return self.download(vid, out)   # URL 24h 过期，立刻转存
            if status in ("FAILED", "CANCELED", "UNKNOWN"):
                raise RuntimeError(f"[dashscope] 任务 {status}: {res}")
        raise TimeoutError(f"[dashscope] 轮询超时 task_id={task_id}")
