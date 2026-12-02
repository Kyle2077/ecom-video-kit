# HANDOFF · 电商主图视频工具链交接文档

日期：2026-12-03 ｜ 状态：固万基定稿已出（细节段手部质感待修）｜ 仓库：见 README 顶部链接

## 0. 三十秒看懂

客户给商品图 → 工具自动出 ~30 秒三段式（展示/细节/安装）网店主图视频。
三层流水线：**预处理洗图 → 云端图生视频（或实拍混入/零成本运镜）→ ffmpeg 代码合成**。
本机只需 CPU；视频生成走云 API（已实测 MiniMax Hailuo-2.3，约 8–12 元/条）。

## 1. 业务背景与用户红线（必读）

- 用户做电商代运营接单，首例客户：固万基 GUWANJI（304 不锈钢平头内六角螺栓）。
  参考视频是客户给的竞品样片（37s、720×960、3:4），结构=品牌开场→转台展示→手持细节→电批安装→搜索尾版。
- **红线 1**：静图推拉=电子相册，用户明确拒收。细节段必须手持翻转微距、安装段必须真实装配动作。
- **红线 2**：工具必须产品无关——任意产品一张图+一句描述就能起单（new_job.py）。
- **红线 3**：AI 生成的手曾出现"橡胶假人手"，用户明确批评。修法=文生图先定死真实手部首帧，
  视频模型只负责动（见 §5 待办 T1）。**任何含手的段落交付前必须抽帧人工检查手部质感。**
- 合规：字幕禁绝对化用语（"永不生锈/规格最全"），用"不易锈"等可验证表述；
  材质宣称须与实物一致；不虚构认证/检测。

## 2. 当前进度

已完成：
- 工具链全链路跑通；MiniMax 通道实测（官方直连，base64 首帧，6/10s 时长档自动吸附）。
- 固万基定稿三画幅（3:4/1:1/9:16，29.9s）：展示转台✓ 细节手持✓(动作对但手假) 安装电批拧入✓ 手拧✓ 尾版✓。
- 安装段物理问题已修：文生图造"螺栓竖直插铝板孔"首帧 → 视频模型执行拧入。
- 客户原图水印清除（顶区整条连通块检测）；品牌顶栏叠字修复。
- 片段级缓存：改字幕/转场/画幅不重复计费；--force-seg 单段重生成。

待办（按优先级）：
- **T1 细节段手部质感**：`python scripts/gen_first_frame.py --kind detail` 生成真实手部首帧
  （上次调用被中断，**未落盘**）→ 人工检查毛孔/指节/指甲 → 把 jobs/guwanji.json 的
  detail_hand.image 指向它 → `python build_video.py --job jobs/guwanji.json --force-seg detail_hand`
  → 抽帧验收。若文生图手部仍假，备选：① 换 H3 路线（route=bailian，需 workspace_id+图床）
  ② 细节段改实拍混入（segment.video）③ 提示词加"真实摄影、皮肤纹理"并降运动幅度。
- **T2** 客户透明底 logo（brand.logo，现在顶栏是文字牌）；BGM（现在无声，淘宝允许）。
- **T3** 用户尚未对定稿签字验收；T1 修完后重新交付三画幅。

## 3. 脚本/文件清单（文件名 → 用途）

| 文件 | 用途 |
|---|---|
| build_video.py | 主入口：--job 跑全流程；--only prep/gen；--force-seg 单段重跑；--provider 换通道 |
| new_job.py | 任意产品起单器：图+产品描述+安装类型 → 三段式 job.json；字幕不填生成【待填】标记 |
| scripts/gen_first_frame.py | 文生图首帧生成器（--kind install/detail 或 --prompt 自定义），修物理/手部问题的关键工具 |
| scripts/qa_frames.py | 抽帧质检器：--video --n --cols --out，所有验收结论必须基于它 |
| ecom_video/prep.py | 洗图：白底净化、四角/顶区水印清除（连通块）、首帧与运镜画布产出 |
| ecom_video/prompts.py | 产品无关动作模板库（6 条）+ NEG 负向约束；{product} 注入 |
| ecom_video/motion.py | 零成本运镜层（zoompan 五种镜头），**仅用于 0 元对方向，不得当定稿** |
| ecom_video/providers/__init__.py | 适配器基类+注册表；密钥读取顺序 cfg→环境变量→secrets.local.json |
| ecom_video/providers/minimax.py | MiniMax 双路线：official（base64 直传）/ bailian（H3，需公网 URL） |
| ecom_video/providers/dashscope.py | 百炼 wan 图生视频 + gen_image 文生图（qwen-image）；密钥别名 bailian_api_key |
| ecom_video/providers/seedance.py | 火山方舟 Seedance 适配器（未实测，字段按文档写） |
| ecom_video/providers/kling.py | 可灵适配器（JWT 手签；未实测，3000 元起购不推荐起步） |
| ecom_video/compose.py | 合成：归一化→xfade→三版式字幕→品牌顶栏→logo→BGM→多画幅导出→尾版 |
| ecom_video/pipeline.py | 编排：缓存校验(_clip_ok)、实拍混入(_live_video)、时间轴自动推导(_timeline) |
| ecom_video/ffx.py | ffmpeg 底座：定位/转义/时长解析（imageio-ffmpeg 无 ffprobe 的兜底） |
| jobs/guwanji.json | 固万基定稿配置（provider=minimax） |
| jobs/_template.json / demo_one_image.json | 模板 / 单图起单实测配置 |
| PROMPTS.md | 全部提示词清单+废弃版教训 |
| secrets.example.json | 密钥模板；真实 secrets.local.json 已 gitignore，**不在仓库里** |

## 4. 环境与运行

- Windows 11 / Python 3.14 / GTX 1050 2GB（**本地开源视频模型不可行，量化门槛 4GB+，别试**）。
- `pip install -r requirements.txt`（imageio-ffmpeg 自带静态 ffmpeg，Pillow）。
- 密钥：复制 secrets.example.json 为 secrets.local.json 填 minimax_api_key（必需）、
  bailian_api_key（文生图首帧必需）。适配器自动读取，不打印、不入库。
- 起单：`python new_job.py --images 图.jpg --product "描述" --install tool --name xx --sub-display "卖点" --sub-detail "卖点"`
- 出片：`python build_video.py --job jobs/xx.json`（默认 motion 对方向；定稿改 provider=minimax）
- 验收：`python scripts/qa_frames.py --video out/final/xx_3x4.mp4 --n 8 --cols 4 --out qa.jpg` 后人工看图。

## 5. 踩坑记录（改代码前必读）

1. zoompan 无 `nb_frames` 常量 → 帧数由 Python 算好插入表达式（motion.py {N} 占位）。
2. drawtext 变量是 `text_w/text_h`，不是 text_width；x 表达式里 text_w 指**本条**文本宽度，
   跨条定位要用 PIL ImageFont.getlength 实测（compose.brand_bar）。
3. PowerShell `Set-Content -Encoding utf8` 写 BOM → 所有 json 读取用 utf-8-sig。
4. imageio-ffmpeg 不带 ffprobe → ffx.duration 解析 ffmpeg stderr 兜底。
5. 失败残留 0 字节 mp4 会被当缓存 → _clip_ok 校验大小+时长。
6. **水印清除后旧缓存片段仍带水印** → 必须 --force-seg 重生成受影响段（本次踩过）。
7. 客户水印是深色大笔画块且横跨顶区中部 → 顶区整条扫、除最大连通块外全清
   （最大块<角区 8% 判产品未伸入则全清）；窄条扫描和"小簇规则"都漏过，别改回去。
8. MiniMax Hailuo-2.3 时长只有 6/10 档（1080P 仅 6）→ 适配器自动吸附；要任意秒用 H3。
9. 散件摆拍图当安装首帧 → 电批压躺螺栓；必须文生图造正确首帧（scripts/gen_first_frame.py）。
10. 视频模型凭空发明手 → 橡胶假人；必须首帧定死手部（T1）。
11. 百炼 MiniMax-H3 路线首帧只收公网 URL（不收 base64）→ 需 image_url 或 upload_cmd；
    工具不内置第三方图床（客户素材外发由用户选定）。
12. 平台规格：淘宝主图视频 3:4/1:1/16:9、≤60s（部分类目 9s 需解锁）、封面不得纯白底商品图；
    1688 ≥5s、>480p、≤300M。出处见 README Sources。

## 6. 成本与报价

- MiniMax Hailuo-2.3 768P ≈0.28 元/秒档；一条 29s ≈8 元，含单段返工 ≈10–12 元（实测）。
- 文生图首帧 ≈0.2–0.5 元/张。建议报价 150–300 元/条。
- 缓存机制是利润核心：改字幕/画幅/转场零成本；只有 --force/--force-seg 才花钱。

## 7. 外部依赖与链接

- 技能：ecommerce-visual-copywriting（策划 SOP/合规/五维自审），上游
  https://github.com/feichanggege/ecommerce-visual-copywriting-skill
- MiniMax 官方文档：platform.minimax.io/docs/api-reference/video-generation-i2v（及 query / file-management-retrieve）
- 百炼 MiniMax-H3：help.aliyun.com/zh/model-studio/minimax-video-generation-api-reference
- 百炼 wan 图生视频：help.aliyun.com/zh/model-studio/wan2-7-i2v
- 火山方舟价格：docs.volcengine.com/docs/ark/model-pricing
- 本项目仓库：见 README 顶部（本次交接新建）。
- 依赖开源库：imageio-ffmpeg https://github.com/imageio/imageio-ffmpeg ；
  Pillow https://github.com/python-pillow/Pillow ；ffmpeg 本体 https://github.com/FFmpeg/FFmpeg
- 本次用到的 skill 仅一个：ecommerce-visual-copywriting（视觉策划 SOP/合规/五维自审），
  上游 https://github.com/feichanggege/ecommerce-visual-copywriting-skill ；
  其余能力为内置工具（Read/Grep/Bash/WebSearch/WebFetch）与上述云 API，无额外 skill。

## 8. 不在仓库里的东西（本机路径，接手人如需向原会话索取）

- 客户原图 3 张（带水印）：本机 ecom-video-kit/assets/（gitignore，公开仓库不含客户素材）
- 定稿成片与片段缓存：本机 ecom-video-kit/out/（gitignore）
- 真实密钥：本机 ecom-video-kit/secrets.local.json（gitignore）
- 参考视频：用户微信文件目录（会话附件），结构分析结论已写入 §1 与 PROMPTS.md
