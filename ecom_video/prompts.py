"""通用动作驱动 prompt 模板库（产品无关）。

核心教训：prompt 写"镜头推进/环绕"，模型只给静图加运镜 = 电子相册。
参考视频的三段本质是三种【物理动作】：
    展示 = 转台旋转      细节 = 手持翻转微距      安装 = 工具/手装配
模板只描述动作与镜头，产品主体用 {product} 占位，运行时注入任意产品描述。
因此任何品类的商品图都能套用同一套三段结构。

安装段按品类选模板：
    install_tool      有拧紧/旋入动作的（紧固件、旋钮、接头、瓶盖类）
    install_hand      手工装配/扣合/插入类（卡扣、支架、配件类）
    install_place     摆放/挂装/贴合类（家居、贴片、挂饰类）
复杂安装（多步骤、需真实环境）建议 segment.video 直接混入实拍，AI 只兜底。
"""
from __future__ import annotations

NEG = (
    "禁止画面静止，禁止只有镜头推拉平移而物体不动；"
    "产品必须发生真实的物理运动或被人手/工具操作；"
    "保持产品外观、颜色、结构不变形，不出现文字水印logo，背景干净。"
)

ACTION_PROMPTS: dict[str, str] = {
    # ---- 展示段：转台旋转 ----
    "display_rotate": (
        "白色影棚台面上，{product}置于白色转台中央，"
        "转台带动产品匀速水平旋转约180度，表面高光随旋转流动，"
        "各面细节依次朝向镜头；固定机位微距平视，柔和均匀布光，纯白背景。" + NEG
    ),
    "display_rotate_group": (
        "白色圆台上摆放的一组{product}，"
        "圆台缓慢匀速旋转一整圈，摆放关系保持不变，"
        "各件的外观与细节在旋转中依次可见；固定机位俯侧45度，"
        "柔和平光，纯白背景，商业产品转台视频质感。" + NEG
    ),
    # ---- 细节段：手持翻转微距 ----
    "detail_hand_macro": (
        "一只干净的手从画面下方进入，拇指与食指捏起一件{product}，"
        "先竖直展示整体外观，再缓慢翻转90度让镜头微距看清表面工艺与纹理，"
        "接着转动手腕展示侧面与连接部位，最后把最有辨识度的细节朝向镜头停住；"
        "手指动作连贯自然，微距浅景深，纯白背景，柔光。" + NEG
    ),
    # ---- 安装段：三种装配动作 ----
    "install_tool": (
        "{product}已就位在一个浅色安装基面的预置孔位中，"
        "一把合适的工具（电动螺丝刀或扳手）从画面上方进入并咬合产品驱动部位，"
        "启动后产品旋转下沉/旋紧直至与基面贴合到位，工具随即提起离开画面；"
        "固定机位侧平视微距，能清楚看到旋转与到位过程，纯白背景柔光。" + NEG
    ),
    "install_hand": (
        "一只手拿着{product}靠近浅色安装基面的对应位置，"
        "对准后平稳推入/扣合/旋紧到位，手指轻按或轻拨确认安装牢固不松动，"
        "手退出画面留下安装完成的状态；"
        "固定机位侧平视，动作连贯，纯白背景柔光。" + NEG
    ),
    "install_place": (
        "一只手拿着{product}进入画面，将其平稳放置/挂装/贴合到浅色基面的目标位置，"
        "调整至端正后松手，产品稳固留在安装位上，手退出画面；"
        "固定机位平视，动作连贯，背景干净柔光。" + NEG
    ),
}

# 三段默认骨架：展示(转台) -> 细节(手持微距) -> 安装(装配)
DEFAULT_ACT_PLAN = [
    ("display", "display_rotate", 5),
    ("detail", "detail_hand_macro", 7),
    ("install", "install_hand", 6),
]


def render(key: str, product: str) -> str:
    if key not in ACTION_PROMPTS:
        raise KeyError(f"未知动作模板 {key}，可选: {sorted(ACTION_PROMPTS)}")
    return ACTION_PROMPTS[key].replace("{product}", product)


def for_seg(seg: dict, product: str = "") -> str:
    """segment 优先用自己的 prompt；否则按 prompt_key 渲染通用模板。"""
    if seg.get("prompt"):
        return seg["prompt"]
    key = seg.get("prompt_key", "")
    return render(key, product or seg.get("product", "产品"))
