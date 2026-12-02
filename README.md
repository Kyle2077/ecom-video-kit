# 电商主图视频工具链 · 操作手册

输入商品图 -> AI/运镜生成片段 -> 代码自动合成约 30 秒三段式（展示/细节/安装）主图视频。
本机只需 CPU 即可跑合成环节；AI 生成走云端 API（已实测 MiniMax Hailuo-2.3，约 8–12 元/条）。

> **接手必读 [HANDOFF.md](HANDOFF.md)**：当前进度、待办（细节段手部质感修复）、脚本清单、踩坑记录。
> 全部提示词见 [PROMPTS.md](PROMPTS.md)。密钥照 `secrets.example.json` 自填为 `secrets.local.json`（不入库）。
> 仓库地址：https://github.com/Kyle2077/ecom-video-kit （以实际创建结果为准）
> 客户素材与成片不入库（.gitignore）：素材自备白底商品图即可跑通全流程。

## 1. 安装（一次性）

```powershell
pip install -r requirements.txt
```

`imageio-ffmpeg` 自带静态 ffmpeg，无需另装。已有系统 ffmpeg 也可以，会自动优先使用。

## 2. 起一个新客户单子（任意产品，一张图就够）

```powershell
python new_job.py --images 客户图.jpg --product "银色304不锈钢平头螺栓" `
  --brand 固万基 --tagline 紧固件 --install tool --name 客户名 `
  --sub-display "不锈钢304 平头螺栓" --sub-detail "精密螺纹 双驱动头"
python build_video.py --job jobs/客户名.json
```

- `--product` 是产品描述，会注入动作模板，**任何品类都适用**（五金/家居/3C/配件…）。
- `--install` 选安装动作：`tool` 工具拧入 / `hand` 手工装配 / `place` 摆放挂装。
- 多张图按 展示/细节/安装 分配，多余的自动加展示段。
- **细节/安装段有实拍素材最可信**：`--detail-video xx.mp4 --install-video yy.mp4`
  直接混入实拍（零 API 成本）；没有实拍才走 AI 动作模板。
- 字幕不填会生成"【待填】"标记，交付前必须换成真实卖点（6~10 字，禁绝对化用语）。

产出在 `out/final/`：3:4（淘宝/1688 主图）、1:1、9:16 三个画幅。

### 三段到底拍什么（参考视频逐秒核对的结论）

| 段 | 参考视频真实拍法 | 本工具对应 |
|---|---|---|
| 展示 0-16s | 转台带动产品**旋转**，顶部红主标题+小字 | `display_rotate*` 动作模板 / 运镜兜底 |
| 细节 16-24s | **手持单件翻转微距**，螺纹/头部依次朝向镜头 | `detail_hand_macro` / 实拍混入 |
| 安装 24-30s | **电批拧入铝板+手拧螺母**，动作完整连续 | `install_*` / 实拍混入（推荐） |

静图推拉（motion 层）只用于 0 元对方向；**定稿必须走 AI 动作模板或实拍**，
否则就是电子相册，客户看不出细节和安装方法。

## 3. 常用命令

| 场景 | 命令 |
|---|---|
| 全流程 | `python build_video.py --job jobs/x.json` |
| 只做预处理（不花钱，先看图） | `... --only prep` |
| 只重跑某一段 | `... --force-seg detail_thread` |
| 临时换生成通道 | `... --provider dashscope` |
| 全部重新生成（会重复计费，慎用） | `... --force` |

**省积分机制**：`out/clips/` 里的片段默认复用，改字幕/转场/画幅不花一分钱；
只有 `--force` 或 `--force-seg` 才重新调 API。

## 4. 接入 AI 生成（出定稿前必做）

`motion` 通道（默认）= ffmpeg 运镜，0 元，用来对方向。定稿切云端模型：

| 通道 | 开通 | 环境变量 | 量级（2026-12） |
|---|---|---|---|
| minimax（动作跟随强，推荐） | MiniMax 开放平台 | `MINIMAX_API_KEY=xxx` | Hailuo-2.3 768P 约 0.28 元/秒档；H3 768P 0.5 元/秒起 |
| seedance | 火山方舟控制台开"视频生成" | `ECOM_ARK_KEY=xxx` | 720P 约 0.5 元/秒 |
| dashscope | 阿里云百炼开通 wan 系列 | `DASHSCOPE_API_KEY=xxx` | 720P 约 0.6 元/秒 |
| kling | 可灵开放平台（3000 元起购） | `ECOM_KLING_AK` + `ECOM_KLING_SK` | 积分制 |

minimax 两条路线：`route: official`（默认，首帧走 base64 免图床，时长吸附 6/10 秒档）；
`route: bailian`（已有百炼 key 时用托管 H3，需配 `workspace_id`，且首帧只收公网 URL——
配 `image_url` 或自定义 `upload_cmd`，工具不内置第三方图床）。
Hailuo 系列对"手持翻转/工具拧入"这类运动指令跟随度好，且支持 `[Push in]` 等运镜指令语法；
动作模板要精确生效时保持 `prompt_optimizer: false`。

切换：把 job.json 里 `"provider": "motion"` 改成对应名字。
模型名/字段以各家当日文档为准，变了只改 `providers/*.py` 顶部的 model/parameters，流程逻辑不动。

**model id 失效是最常见故障**：控制台核对当前上架的 model id，改 `jobs/*.json` 里
`providers.<name>.model` 即可，无需改代码。

## 5. 故障速查

| 现象 | 原因 | 处理 |
|---|---|---|
| 字幕是方框 | 没找到中文字体 | job.json 的 `font` 填一个 ttf/ttc 绝对路径 |
| 某段黑屏/缺段后整片失败 | 上次失败的残件 | 删 `out/clips/` 对应文件重跑（已自动校验，一般无需手动） |
| API 提交报 model 不存在 | 模型名下架/改名 | 见上节，改 job 里 model 字段 |
| 生成成功但没拿到地址 | 返回结构变更 | 打开对应 `providers/*.py`，按报错里打印的原始返回改取 URL 的字段 |
| 中文乱码（配置） | 记事本存了 BOM | 已兼容，无需处理 |

## 6. 成本与产能参考

- 一条 30 秒片 ≈ 4~6 段 × 5~6 秒。seedance 720P 约 15 元/条，含一次返工约 30 元。
- 合成环节纯 CPU：本方案在 GTX 1050 2GB 笔记本实测全流程可跑（约几分钟/条）。
- 云端模型本地不可跑（量化版显存门槛也 >2GB），不要尝试本机部署开源视频模型。

## 7. 目录结构

```
new_job.py              任意产品起单器（图+产品描述 -> 三段式配置）
build_video.py          命令行入口
jobs/                   每个客户一个 json（_template.json 是模板）
assets/                 客户素材图
ecom_video/
  prep.py               洗图：白底净化/首帧/运镜画布
  prompts.py            产品无关的动作模板库（展示转台/细节手持/安装装配）
  motion.py             零成本运镜层（仅对方向用，五种镜头语言）
  providers/            seedance / dashscope / kling 适配器
  compose.py            归一化/转场/三版式字幕/品牌顶栏/角标/BGM/多画幅导出
  pipeline.py           编排 + 实拍混入 + 片段缓存 + 时间轴自动推导
out/
  clean/ canvas/        预处理产物
  clips/                片段（付费生成缓存，勿手删）
  final/                交付成片
```
