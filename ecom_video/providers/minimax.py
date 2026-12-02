"""MiniMax（海螺）图生视频适配器。两条接入路线，一个 provider 名搞定：

路线A 官方开放平台（默认）：
    POST /v1/video_generation          {model, prompt, first_frame_image, duration, resolution}
    GET  /v1/query/video_generation?task_id=...   -> status + file_id
    GET  /v1/files/retrieve?file_id=...           -> file.download_url
    首帧支持 base64 data URI，免自建存储。
    模型：MiniMax-Hailuo-2.3 / -Fast / -02；时长 6 或 10 秒（1080P 仅 6 秒）。
    运镜可用 [Push in]/[Pan left] 等指令语法；prompt_optimizer 默认 true，
    动作模板要精确控制时设 false。

路线B 阿里云百炼托管 MiniMax-H3（cfg.route="bailian"）：
    与 dashscope 同构的异步接口，但 endpoint 带业务空间 ID、media 用 first_frame 数组、
    且只收公网 URL（不收 base64），所以必须配 image_host 上传钩子或自备图床 URL。
    模型名 "MiniMax/MiniMax-H3"，时长 4-15 秒整数，分辨率 768P/2K。
    适合已有百炼 key、不想再开一个 MiniMax 账号的情况。

价格量级（2026-12 核对，以控制台当日为准）：
    官方 Hailuo-2.3 768P 约 0.28 元/秒档、H3 768P 0.5 元/秒起（百炼/京东云刊例一致）。
"""
from __future__ import annotations

import time
from pathlib import Path

from . import Provider, register


@register("minimax")
class MiniMax(Provider):
    name = "minimax"
    BASE = "https://api.minimaxi.com/v1"      # 国内站；海外账号改 api.minimax.io
    BAILIAN = "https://{ws}.cn-beijing.maas.aliyuncs.com/api/v1"

    def generate(self, image: Path, prompt: str, out: Path, *, seconds: int,
                 width: int, height: int, last_image: Path | None = None) -> Path:
        self.check_key()
        if self.cfg.get("route") == "bailian":
            return self._bailian(image, prompt, out, seconds, last_image)
        return self._official(image, prompt, out, seconds, last_image)

    # ---------- 路线A：官方开放平台 ----------
    def _official(self, image: Path, prompt: str, out: Path, seconds: int,
                  last_image: Path | None) -> Path:
        model = self.cfg.get("model", "MiniMax-Hailuo-2.3")
        res = self.cfg.get("resolution", "768P")
        # 官方时长档位只有 6/10（1080P 仅 6），把请求秒数吸附到合法档
        dur = 10 if (seconds >= 8 and res != "1080P") else 6
        payload = {
            "model": model,
            "prompt": prompt,
            "first_frame_image": self.to_data_uri(Path(image)),
            "duration": dur,
            "resolution": res,
            "prompt_optimizer": bool(self.cfg.get("prompt_optimizer", False)),
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        res_j = self.http_json(f"{self.BASE}/video_generation", method="POST",
                               headers=headers, payload=payload)
        task_id = res_j.get("task_id")
        if not task_id:
            raise RuntimeError(f"[minimax] 提交失败: {res_j}")

        interval = int(self.cfg.get("poll_interval", 10))
        deadline = time.time() + int(self.cfg.get("poll_timeout", 900))
        while time.time() < deadline:
            time.sleep(interval)
            q = self.http_json(f"{self.BASE}/query/video_generation?task_id={task_id}",
                               headers=headers)
            status = q.get("status")
            print(f"    [minimax] {str(task_id)[:10]} {status}")
            if status == "Success":
                fid = q.get("file_id")
                f = self.http_json(f"{self.BASE}/files/retrieve?file_id={fid}",
                                   headers=headers)
                url = ((f.get("file") or {}).get("download_url"))
                if not url:
                    raise RuntimeError(f"[minimax] 取文件失败: {f}")
                return self.download(url, out)
            if status == "Fail":
                raise RuntimeError(f"[minimax] 任务失败: {q}")
        raise TimeoutError(f"[minimax] 轮询超时 task_id={task_id}")

    # ---------- 路线B：百炼托管 H3 ----------
    def _bailian(self, image: Path, prompt: str, out: Path, seconds: int,
                 last_image: Path | None) -> Path:
        ws = self.cfg.get("workspace_id") or ""
        if not ws:
            raise RuntimeError("[minimax/bailian] 需要 workspace_id（百炼业务空间ID）")
        base = self.BAILIAN.format(ws=ws)
        url_img = self.cfg.get("image_url") or self._host_image(Path(image))
        media = [{"type": "first_frame", "url": url_img}]
        if last_image is not None and self.cfg.get("use_last_frame", False):
            media.append({"type": "last_frame", "url": self._host_image(Path(last_image))})
        payload = {
            "model": self.cfg.get("model", "MiniMax/MiniMax-H3"),
            "input": {"prompt": prompt, "media": media},
            "parameters": {
                "resolution": self.cfg.get("resolution", "768P"),
                "duration": max(4, min(15, int(seconds))),
                "watermark": False,
            },
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "X-DashScope-Async": "enable"}
        res = self.http_json(f"{base}/services/aigc/video-generation/video-synthesis",
                             method="POST", headers=headers, payload=payload)
        task_id = (res.get("output") or {}).get("task_id")
        if not task_id:
            raise RuntimeError(f"[minimax/bailian] 提交失败: {res}")
        interval = int(self.cfg.get("poll_interval", 15))
        deadline = time.time() + int(self.cfg.get("poll_timeout", 900))
        while time.time() < deadline:
            time.sleep(interval)
            q = self.http_json(f"{base}/tasks/{task_id}", headers=headers)
            status = (q.get("output") or {}).get("task_status")
            print(f"    [minimax/bailian] {str(task_id)[:8]} {status}")
            if status == "SUCCEEDED":
                vid = (q.get("output") or {}).get("video_url")
                if not vid:
                    raise RuntimeError(f"[minimax/bailian] 成功但没地址: {q}")
                return self.download(vid, out)
            if status in ("FAILED", "CANCELED", "UNKNOWN"):
                raise RuntimeError(f"[minimax/bailian] 任务 {status}: {q}")
        raise TimeoutError(f"[minimax/bailian] 轮询超时 task_id={task_id}")

    def _host_image(self, p: Path) -> str:
        """百炼路线只收公网 URL。优先 job 里直接给的 image_url；
        否则要求配置 upload_cmd（一条能把本地图传成公网 URL 的命令， stdout 打印 URL），
        不内置任何第三方图床——客户素材外发必须由用户自己选定通道。"""
        cmd = self.cfg.get("upload_cmd") or ""
        if not cmd:
            raise RuntimeError(
                "[minimax/bailian] 首帧需要公网 URL：在 providers.minimax 里配 image_url "
                "或 upload_cmd（自定义上传命令），或改用 route 官方直连（支持 base64）。")
        import subprocess
        r = subprocess.run(cmd.replace("{file}", str(p)), shell=True,
                           capture_output=True, text=True)
        url = (r.stdout or "").strip().splitlines()[-1] if r.stdout else ""
        if r.returncode != 0 or not url.startswith("http"):
            raise RuntimeError(f"[minimax/bailian] 上传命令失败: {r.stderr[:300]}")
        return url
