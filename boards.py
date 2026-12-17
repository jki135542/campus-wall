"""板块定义。

整个校园墙的数据都挂在一个 posts 表上，用 board 字段区分板块、用 kind 字段区分板块里的帖子类型。

为什么分两层：
  board  —— 导航上的板块（失物招领、兼职、拼车 …）
  kind   —— 板块里的帖子类型（寻物启事 / 失物招领、兼职招聘 / 求兼职 …）

「寻物启事」和「失物招领」对用户来说是同一件事的两面，合成一个板块更符合直觉；
但 AI 侧它们必须分开 —— 字段表不同、匹配方向相反（寻物↔招领）、风险类型也不同。
所以板块只负责展示与筛选，抽取/匹配/风险一律按 kind 走。

每个 kind 声明三件事：
  1. fields —— AI 要从口语投稿里抽出的结构化字段（理解层）
  2. match  —— 能和哪种 kind 的帖子配对（连接层）
  3. risk   —— 需要做哪类风险检查（守护层）

板块定义集中在这里，前端导航、提取提示词、匹配引擎、风险引擎都从这一份读，
避免「后端加了板块前端忘了改」这种错位。
"""
from __future__ import annotations

from typing import Any

# ------------------------------------------------------------------ 类型表

# color 是配色键，前端按它给帖子卡片上色（同一个板块里两种帖子一眼能分开）：
#   寻物启事 = 红（丢东西的人着急），失物招领 = 绿（东西有下落）
#   求兼职   = 红（人在找机会），兼职招聘 = 绿（岗位在招人）
#   拼车 = 蓝，约玩 = 紫，代课代跑 = 琥珀，纠纷庭 = 墨色
KINDS: dict[str, dict[str, Any]] = {
    "lost": {
        "label": "寻物启事",
        "verb": "寻",
        "color": "red",
        "fields": [
            {"key": "item", "label": "物品", "required": True},
            {"key": "category", "label": "类别", "required": False},
            {"key": "place", "label": "丢失地点", "required": False},
            {"key": "time", "label": "丢失时间", "required": False},
            {"key": "feature", "label": "特征", "required": False},
        ],
        "match": "found",
        "risk": [],
        "hint": "写清物品特征和丢失范围，越具体越容易被匹配到。",
        "placeholder": "例：上周四下午在图书馆三楼靠窗座位丢了一个黑色保温杯，杯身有刮痕，贴了一张猫贴纸。",
    },
    "found": {
        "label": "失物招领",
        "verb": "招领",
        "color": "green",
        "fields": [
            {"key": "item", "label": "物品", "required": True},
            {"key": "category", "label": "类别", "required": False},
            {"key": "place", "label": "拾获地点", "required": False},
            {"key": "time", "label": "拾获时间", "required": False},
            {"key": "feature", "label": "特征", "required": False},
            {"key": "keep", "label": "保管方式", "required": False},
        ],
        "match": "lost",
        "risk": ["claim"],
        "hint": "建议隐去一部分特征，让失主自己说出另一半，避免冒领。",
        "placeholder": "例：今天中午在一食堂二楼捡到一副蓝牙耳机，白色，盒子背面有划痕。已交到一楼服务台。",
    },
    "carpool": {
        "label": "拼车",
        "verb": "拼车",
        "color": "blue",
        "fields": [
            {"key": "from", "label": "起点", "required": True},
            {"key": "to", "label": "终点", "required": True},
            {"key": "time", "label": "出发时间", "required": True},
            {"key": "seats", "label": "空位数", "required": False},
            {"key": "cost", "label": "费用分摊", "required": False},
        ],
        "match": "carpool",
        "risk": ["travel"],
        "hint": "写清起终点和出发时间。联系方式需要对方同意后才可见。",
        "placeholder": "例：本周五下午五点从学校东门去高铁站，已有两人，还差两位，AA 车费大概人均二十。",
    },
    "hangout": {
        "label": "约玩组局",
        "verb": "约玩",
        "color": "violet",
        "fields": [
            {"key": "activity", "label": "活动", "required": True},
            {"key": "place", "label": "地点", "required": False},
            {"key": "time", "label": "时间", "required": False},
            {"key": "people", "label": "人数", "required": False},
            {"key": "budget", "label": "预算", "required": False},
        ],
        "match": "hangout",
        "risk": ["travel"],
        "hint": "写清玩什么、什么时候、还差几个人。",
        "placeholder": "例：这周六下午两点打羽毛球，体育馆三楼，目前四个人，再招两个，场地费 AA 人均十块。",
    },
    "proxy": {
        "label": "代课代跑",
        "verb": "代跑",
        "color": "amber",
        "fields": [
            {"key": "type", "label": "类型", "required": True},
            {"key": "subject", "label": "科目或事项", "required": False},
            {"key": "time", "label": "时间", "required": True},
            {"key": "place", "label": "地点", "required": False},
            {"key": "reward", "label": "报酬", "required": False},
        ],
        "match": "proxy",
        "risk": ["integrity"],
        "hint": "代跑腿、代取件风险较低；代课、代考涉及考勤与学术诚信，系统会给出提示。",
        "placeholder": "例：周三上午十点有节《高等数学》不想去，找人代课，点名的时候答到就行，报酬五十。",
    },
    "job": {
        "label": "兼职招聘",
        "verb": "招聘",
        "color": "green",
        "fields": [
            {"key": "role", "label": "岗位", "required": True},
            {"key": "pay", "label": "薪资", "required": False},
            {"key": "place", "label": "地点", "required": False},
            {"key": "time", "label": "时间", "required": False},
            {"key": "require", "label": "要求", "required": False},
        ],
        "match": "jobseek",
        "risk": ["scam"],
        "hint": "写清岗位、薪资结算方式。凡是要求先交押金、培训费、垫付的，系统会标红。",
        "placeholder": "例：招周末展会引导员，周六周日两天，日结 150，包午餐，地点在国际会展中心。",
    },
    "jobseek": {
        "label": "求兼职",
        "verb": "求职",
        "color": "red",
        "fields": [
            {"key": "skill", "label": "技能", "required": True},
            {"key": "time", "label": "可工作时间", "required": False},
            {"key": "expect", "label": "期望薪资", "required": False},
            {"key": "place", "label": "地点", "required": False},
        ],
        "match": "job",
        "risk": [],
        "hint": "写清你会什么、什么时候有空、期望多少。",
        "placeholder": "例：会 PS 和剪映，周末两天有空，想找海报设计或短视频剪辑的活，期望日薪 200 左右。",
    },
}

KIND_KEYS = list(KINDS)


# ---------------------------------------------------------------- 板块表

BOARDS: list[dict[str, Any]] = [
    {
        "key": "dispute",
        "name": "纠纷庭",
        "icon": "scale",
        "desc": "寝室、图书馆、消费、人际纠纷。AI 只做案情梳理，不替你判对错。",
        "ai": "analysis",          # 走完整案情分析卡
        "kinds": [],
        "color": "ink",
        "hint": "请写清时间、地点、发生了什么。不要写姓名、学号、宿舍号。",
        "placeholder": "例：室友每天凌晨一点还在外放打游戏，说过两次都说好，第二天照旧。我已经连续一周没睡好了。",
    },
    {
        "key": "lostfound",
        "name": "失物招领",
        "icon": "search",
        "desc": "丢了东西、捡到东西都在这里。系统自动比对，寻物和招领互相配对。",
        "ai": "extract",
        "kinds": ["lost", "found"],
        "hint": "先选是「寻物启事」还是「失物招领」，再写内容。",
    },
    {
        "key": "carpool",
        "name": "拼车",
        "icon": "car",
        "desc": "找同路的人分摊车费。系统会按起终点和时间自动撮合。",
        "ai": "extract",
        "kinds": ["carpool"],
        "hint": KINDS["carpool"]["hint"],
        "placeholder": KINDS["carpool"]["placeholder"],
    },
    {
        "key": "hangout",
        "name": "约玩组局",
        "icon": "users",
        "desc": "吃饭、爬山、打球、剧本杀。系统按活动和时段帮你找同类。",
        "ai": "extract",
        "kinds": ["hangout"],
        "hint": KINDS["hangout"]["hint"],
        "placeholder": KINDS["hangout"]["placeholder"],
    },
    {
        "key": "proxy",
        "name": "代课代跑",
        "icon": "run",
        "desc": "找代课、代跑腿、代取快递。系统会提示相关校规风险。",
        "ai": "extract",
        "kinds": ["proxy"],
        "hint": KINDS["proxy"]["hint"],
        "placeholder": KINDS["proxy"]["placeholder"],
    },
    {
        "key": "job",
        "name": "兼职",
        "icon": "briefcase",
        "desc": "招人的和找活的都在这里。系统会自动配对，并对招聘帖做诈骗风险识别。",
        "ai": "extract",
        "kinds": ["job", "jobseek"],
        "hint": "先选是「兼职招聘」还是「求兼职」，再写内容。",
    },
]

BOARD_KEYS = [b["key"] for b in BOARDS]
BOARD_MAP = {b["key"]: b for b in BOARDS}

# 旧版板块 key → 现在的板块 key（老库迁移用）
LEGACY_BOARD_MAP = {
    "lost": "lostfound",
    "found": "lostfound",
    "job": "job",
    "jobseek": "job",
    "carpool": "carpool",
    "hangout": "hangout",
    "proxy": "proxy",
    "dispute": "dispute",
}


def get_board(key: str) -> dict[str, Any] | None:
    return BOARD_MAP.get(key)


def board_name(key: str) -> str:
    b = BOARD_MAP.get(key)
    return b["name"] if b else key


def board_kinds(key: str) -> list[str]:
    b = BOARD_MAP.get(key)
    return list(b["kinds"]) if b else []


def board_of_kind(kind: str) -> str:
    """kind 属于哪个板块。"""
    for b in BOARDS:
        if kind in b["kinds"]:
            return b["key"]
    return ""


def is_dispute(key: str) -> bool:
    return key == "dispute"


def kind_def(kind: str) -> dict[str, Any] | None:
    return KINDS.get(kind)


def kind_label(kind: str) -> str:
    k = KINDS.get(kind)
    return k["label"] if k else kind


def kind_color(kind: str) -> str:
    k = KINDS.get(kind)
    return k["color"] if k else "ink"


def kind_fields(kind: str) -> list[dict[str, Any]]:
    k = KINDS.get(kind)
    return list(k["fields"]) if k else []


def kind_match(kind: str) -> str | None:
    k = KINDS.get(kind)
    return k.get("match") if k else None


def kind_risk(kind: str) -> list[str]:
    k = KINDS.get(kind)
    return list(k.get("risk", [])) if k else []


def normalize_board_kind(board: str, kind: str) -> tuple[str, str]:
    """把前端传来的 (board, kind) 收敛成合法组合。

    - 板块只有一种帖子类型时，kind 可以省略；
    - 板块有两种类型时，kind 必须是其中之一，否则回落到第一种。
    """
    b = BOARD_MAP.get(board)
    if not b:
        return "dispute", ""
    kinds = b["kinds"]
    if not kinds:
        return board, ""
    return board, (kind if kind in kinds else kinds[0])


def public_boards() -> list[dict[str, Any]]:
    """给前端的板块清单（不含提示词等内部字段）。"""
    out = []
    for b in BOARDS:
        kinds = [
            {
                "key": k,
                "label": KINDS[k]["label"],
                "color": KINDS[k]["color"],
                "fields": KINDS[k]["fields"],
                "match": KINDS[k]["match"],
                "hint": KINDS[k]["hint"],
                "placeholder": KINDS[k]["placeholder"],
            }
            for k in b["kinds"]
        ]
        out.append({
            "key": b["key"],
            "name": b["name"],
            "icon": b["icon"],
            "desc": b["desc"],
            "ai": b["ai"],
            "kinds": kinds,
            "color": b.get("color", "ink"),
            "hint": b.get("hint", ""),
            "placeholder": b.get("placeholder", ""),
        })
    return out


# ---------------------------------------------------------------- 类别词表

# 失物/招领的物品类别（离线兜底与匹配共用）
#
# 刻意只用双字及以上的词：单字词在长文本里误伤严重 —— 正文里出现「图书馆」
# 就会被「书」命中判成书本文具，出现「书包」又会被「包」判成箱包。
ITEM_CATEGORIES = {
    "电子": ["耳机", "耳机仓", "手机", "充电宝", "充电器", "数据线", "笔记本电脑", "平板",
             "鼠标", "键盘", "U盘", "硬盘", "相机", "手表", "手环", "音箱", "蓝牙"],
    "证件": ["校园卡", "学生证", "身份证", "饭卡", "水卡", "银行卡", "驾驶证", "护照"],
    "书本文具": ["教材", "课本", "笔记本", "作业本", "试卷", "复习资料", "笔袋", "计算器",
                 "文具", "练习册"],
    "衣物": ["外套", "卫衣", "裤子", "鞋子", "帽子", "围巾", "手套", "雨伞", "太阳伞"],
    "箱包": ["书包", "背包", "钱包", "手提包", "行李箱", "帆布袋", "袋子"],
    "钥匙": ["钥匙", "钥匙扣", "门禁卡"],
    "杯具": ["水杯", "保温杯", "杯子", "饭盒", "餐具"],
    "其他": [],
}

# 约玩活动类别
ACTIVITY_CATEGORIES = {
    "运动": ["羽毛球", "篮球", "足球", "乒乓球", "网球", "跑步", "健身", "游泳", "骑行", "徒步"],
    "桌游": ["剧本杀", "狼人杀", "桌游", "三国杀", "UNO", "麻将", "扑克"],
    "户外": ["爬山", "露营", "徒步", "烧烤", "钓鱼", "摄影", "扫街"],
    "吃喝": ["吃饭", "聚餐", "火锅", "奶茶", "咖啡", "夜宵", "探店"],
    "学习": ["自习", "图书馆", "英语", "考研", "刷题", "竞赛"],
    "娱乐": ["电影", "游戏", "KTV", "唱歌", "演出", "音乐节", "展"],
    "其他": [],
}


def guess_item_category(text: str) -> str:
    for cat, words in ITEM_CATEGORIES.items():
        if any(w in text for w in words):
            return cat
    return "其他"


def guess_activity_category(text: str) -> str:
    for cat, words in ACTIVITY_CATEGORIES.items():
        if any(w in text for w in words):
            return cat
    return "其他"


# ---------------------------------------------------------------- 同义词组

# 规则匹配只能看字面，但「招海报设计」和「会 PS」在语义上是一回事。
# 同义词组把这类关联显式写出来，让规则引擎也能处理。
# 匹配时：两边命中同一组即视为核心维度吻合。
SKILL_GROUPS = {
    "设计": ["PS", "Photoshop", "海报", "设计", "平面", "美工", "修图", "排版",
             "Illustrator", "AI", "Canva", "抠图"],
    "剪辑": ["剪映", "PR", "Premiere", "剪辑", "视频", "短视频", "AE", "后期",
             "达芬奇", "调色"],
    "编程": ["Python", "Java", "C++", "前端", "后端", "小程序", "编程", "代码",
             "JavaScript", "Go", "爬虫"],
    "翻译": ["英语", "翻译", "口译", "笔译", "四六级", "雅思", "托福", "日语", "韩语"],
    "家教": ["家教", "辅导", "补课", "数学", "物理", "化学", "生物", "语文", "带班"],
    "销售推广": ["销售", "推广", "发传单", "地推", "促销", "导购", "引流", "扫码",
                 "引导员", "礼仪", "接待"],
    "客服文员": ["客服", "接线", "打字", "文员", "录入", "整理", "资料", "档案"],
    "体力跑腿": ["搬运", "快递", "分拣", "打包", "装卸", "跑腿", "取件", "送餐",
                 "外卖", "派单"],
    "摄影": ["摄影", "拍照", "跟拍", "摄影师", "单反", "修片", "出片"],
    "主持表演": ["主持", "模特", "演出", "表演", "配音", "朗诵", "礼仪"],
    "写作": ["写作", "文案", "撰稿", "编辑", "公众号", "推文", "软文"],
}


def skill_group(text: str) -> str:
    """判断文本属于哪个技能组。同组视为语义相关。"""
    if not text:
        return ""
    for group, words in SKILL_GROUPS.items():
        if any(w in text for w in words):
            return group
    return ""


# 物品同义词组：解决「耳机仓」和「蓝牙耳机」这类字面不同但语义相近的情况
ITEM_GROUPS = {
    "耳机": ["耳机", "耳机仓", "蓝牙耳机", "AirPods", "airpods", "耳塞"],
    "手机": ["手机", "iPhone", "iphone", "安卓机"],
    "电脑": ["笔记本电脑", "电脑", "MacBook", "macbook", "笔记本"],
    "水杯": ["保温杯", "水杯", "杯子", "马克杯", "茶杯"],
    "证件卡": ["校园卡", "学生证", "饭卡", "水卡", "身份证", "银行卡"],
    "钥匙": ["钥匙", "钥匙扣", "门禁卡"],
    "雨具": ["雨伞", "太阳伞", "折叠伞"],
    "充电": ["充电宝", "充电器", "数据线", "充电线"],
}
