"""理解层：把口语投稿抽成结构化字段。

每种帖子类型有自己的字段表（见 boards.KINDS）。这里做两件事：
  1. 调模型抽字段（准，能处理口语和省略）
  2. 抽不到就用正则兜底（保证断网也能演示，字段不全但不为空）

设计取舍：宁可字段留空，也不要编造。空字段在前端显示为「未提及」，
这比填一个看起来合理但错的地点更有用。
"""
from __future__ import annotations

import logging
import re
from typing import Any

import boards
import config
import llm
import prompts

log = logging.getLogger("campus.extractor")


# ------------------------------------------------------------------ 工具

def _clean(value: Any, limit: int = 40) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    # 模型偶尔会把「未提及」「无」这类占位词当真值填回来
    if s in {"未提及", "无", "没有", "不详", "未知", "null", "None", "-", "—"}:
        return ""
    return s[:limit]


def _first_match(patterns: list[str], text: str, limit: int = 40) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            for g in m.groups():
                if g and g.strip():
                    return g.strip()[:limit]
    return ""


# ------------------------------------------------------------ 离线抽取

TIME_PATTERNS = [
    r"((?:上|这|本|下)?周[一二三四五六日天](?:上午|下午|晚上|中午|早上|凌晨)?(?:\s*\d{1,2}\s*[点时](?:\s*半)?)?)",
    r"((?:今天|明天|后天|昨天|前天|昨晚|今早|明早|大前天)(?:上午|下午|晚上|中午|早上|凌晨)?(?:\s*\d{1,2}\s*[点时](?:\s*半)?)?)",
    r"((?:上午|下午|晚上|中午|早上|凌晨|傍晚|半夜)\s*\d{1,2}\s*[点时](?:\s*半)?)",
    r"(\d{1,2}\s*月\s*\d{1,2}\s*[日号](?:上午|下午|晚上|中午)?)",
    r"(\d{1,2}\s*[:：]\s*\d{2})",
    r"(\d{1,2}\s*[点时]\s*(?:半|\d{1,2}\s*分)?)",
    r"(每天|天天|经常|周末|工作日|平时)",
]

PLACE_PATTERNS = [
    # 「地点在国际会展中心」这类明写地点的句式优先，位置最明确
    r"(?:地点|地址|集合地点|位置)\s*(?:在|是|为|定在|改到)?\s*([^，。；,;]{2,16})",
    r"在([^，。；,;]{2,14}?)(?:丢|捡|拾|落|看到|发现|等|集合|上课|考试|门口|附近)",
    r"((?:图书馆|教学楼|体育馆|操场|食堂|宿舍|寝室|实验楼|行政楼|游泳馆|篮球场|足球场|网球场|"
    r"一食堂|二食堂|三食堂|快递点|校门|东门|西门|南门|北门)[^，。；,;\s]{0,10})",
    r"去([^，。；,;]{2,12}?)(?:的|，|,|。|$)",
]

MONEY_PATTERNS = [
    r"(?:人均|每人|AA|平摊|分摊|报酬|薪资|工资|日薪|时薪|日结|月结|预算|车费|费用)[^\d]{0,4}(\d{2,5})\s*(?:元|块|rmb|RMB)?",
    r"(\d{2,5})\s*(?:元|块)(?:/人|每人|一人)?",
    r"(日结|周结|月结|完工结|面议)",
]

COUNT_PATTERNS = [
    r"(?:还差|缺|再招|还缺|招)\s*([0-9一二两三四五六七八九十]{1,3})\s*(?:个|位|人|名)",
    r"(?:已有|现在|目前)\s*([0-9一二两三四五六七八九十]{1,3})\s*(?:个|位|人|名)",
    r"([0-9一二两三四五六七八九十]{1,3})\s*(?:个人|人|位|名)",
]

CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _to_int(s: str) -> int | None:
    s = s.strip()
    if s.isdigit():
        return int(s)
    return CN_NUM.get(s)


def _extract_time(text: str) -> str:
    return _first_match(TIME_PATTERNS, text, 30)


def _extract_place(text: str) -> str:
    return _first_match(PLACE_PATTERNS, text, 30)


def _extract_money(text: str) -> str:
    m = _first_match(MONEY_PATTERNS, text, 24)
    if m:
        return m
    # 命中结算方式但没抓到数字
    for word in ("日结", "周结", "月结", "完工结", "面议"):
        if word in text:
            return word
    return ""


def _extract_count(text: str) -> str:
    for pat in COUNT_PATTERNS:
        m = re.search(pat, text)
        if m:
            n = _to_int(m.group(1))
            if n:
                return str(n)
    return ""


def _extract_route(text: str) -> tuple[str, str]:
    """从「从A到B」「A去B」这类句式里抽起终点。"""
    m = re.search(r"从([^，。；,;\s]{2,12}?)(?:到|去|回|至)([^，。；,;\s]{2,12}?)(?:[，,。；;]|$)", text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m = re.search(r"([^，。；,;\s]{2,10}?)(?:到|去|回)([^，。；,;\s]{2,12}?)(?:[，,。；;]|$)", text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", ""


def _extract_item(text: str) -> str:
    """从「丢了一个黑色保温杯」这类句式里抽物品。"""
    m = re.search(
        r"(?:丢了|丢失|掉了|捡到|拾到|捡了|拾获|找到|落下了|不见了)\s*"
        r"(?:一个|一副|一只|一把|一张|一本|个)?\s*([^，。；,;]{2,18}?)(?:[，,。；;]|在|于|$)",
        text,
    )
    if m:
        return m.group(1).strip()[:20]
    # 句式没命中时退回词表，取最长命中词（避免「耳机仓」被「耳机」截短）
    best = ""
    for words in boards.ITEM_CATEGORIES.values():
        for w in words:
            if w in text and len(w) > len(best):
                best = w
    return best


def _extract_feature(text: str) -> str:
    """抽物品外观特征。

    只认明确的外观描述句式，避免把「捡到的同学请联系」这种客套话当特征 ——
    那会让匹配拿一句无关的话去比对，纯属噪声。
    """
    patterns = [
        r"(?:杯身|机身|盒身|表面|外壳|背面|正面|侧面|底部|顶部|盖子|盒盖)\s*(?:上)?(?:有|贴了|印着|刻着|带)\s*([^，。；,;]{2,20})",
        r"(?:上面|上边)\s*(?:有|贴了|印着|刻着)\s*([^，。；,;]{2,20})",
        r"贴了\s*(?:一张|一个|一枚)?\s*([^，。；,;]{2,16})",
        r"(?:是|为)\s*([^，。；,;]{0,6}?(?:色|色系))",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = m.group(1).strip()
            if val and not any(w in val for w in ("联系", "找我", "谢谢", "重谢", "归还", "认领")):
                return val[:24]
    return ""


def _extract_keep(text: str) -> str:
    m = re.search(
        r"(?:已|已经|先)?\s*(交到|放在|存在|寄存|送到|拿到)\s*([^，。；,;]{2,16})", text
    )
    if m:
        return f"{m.group(1)}{m.group(2)}"[:24]
    return ""


def _extract_type(text: str) -> str:
    for word in ("代课", "代跑", "代取", "代签", "代打卡", "代考", "代写", "带饭",
                 "带快递", "取快递", "跑腿", "替课", "替考"):
        if word in text:
            return word
    return ""


def _offline_extract(kind: str, content: str) -> dict:
    """正则兜底抽取。字段可能不全，但不会编造。"""
    f: dict[str, str] = {}
    if kind in ("lost", "found"):
        f["item"] = _extract_item(content)
        f["category"] = boards.guess_item_category(content)
        f["place"] = _extract_place(content)
        f["time"] = _extract_time(content)
        f["feature"] = _extract_feature(content)
        if kind == "found":
            f["keep"] = _extract_keep(content)

    elif kind == "carpool":
        src, dst = _extract_route(content)
        f["from"] = src
        f["to"] = dst
        f["time"] = _extract_time(content)
        f["seats"] = _extract_count(content)
        f["cost"] = _extract_money(content)

    elif kind == "hangout":
        f["activity"] = _first_match(
            [r"(?:打|玩|去|约|爬山|聚餐|吃)\s*([^，。；,;\s]{2,10}?)(?:[，,。；;]|$)"], content, 16
        )
        f["place"] = _extract_place(content)
        f["time"] = _extract_time(content)
        f["people"] = _extract_count(content)
        f["budget"] = _extract_money(content)

    elif kind == "proxy":
        f["type"] = _extract_type(content)
        f["subject"] = _first_match([r"《([^》]{2,20})》", r"(?:有节|一节|节课)\s*([^，。；,;\s]{2,14})"],
                                    content, 20)
        f["time"] = _extract_time(content)
        f["place"] = _extract_place(content)
        f["reward"] = _extract_money(content)

    elif kind == "job":
        f["role"] = _first_match([r"(?:招|招聘|诚招|找)\s*([^，。；,;\s]{2,14}?)(?:[，,。；;]|，|$)"],
                                 content, 18)
        f["pay"] = _extract_money(content)
        f["place"] = _extract_place(content)
        f["time"] = _extract_time(content)
        f["require"] = _first_match([r"(?:要求|需要|限)\s*([^。；;]{2,24})"], content, 30)

    elif kind == "jobseek":
        f["skill"] = _first_match([r"(?:会|擅长|可以|能做)\s*([^，。；,;]{2,18})"], content, 24)
        f["time"] = _extract_time(content)
        f["expect"] = _extract_money(content)
        f["place"] = _extract_place(content)

    return {k: _clean(v) for k, v in f.items()}


# ------------------------------------------------------------------ 主流程

def normalize_fields(kind: str, raw: dict) -> dict:
    """把模型返回的字段收敛到板块声明的字段表，丢弃多余键。"""
    schema = boards.kind_fields(kind)
    out: dict[str, str] = {}
    src = raw.get("fields") if isinstance(raw.get("fields"), dict) else raw
    for spec in schema:
        key = spec["key"]
        out[key] = _clean(src.get(key) if isinstance(src, dict) else "", 60)
    # 类别从物品名判断，而不是从整段正文 —— 正文里出现「图书馆」不代表物品是书。
    if kind in ("lost", "found"):
        basis = out.get("item") or (str(src) if isinstance(src, dict) else "")
        if not out.get("category") or out.get("category") == "其他":
            out["category"] = boards.guess_item_category(basis)
    return out


def make_title(kind: str, content: str, fields: dict) -> str:
    """给帖子起一个短标题。优先用结构化字段，比截断正文更像人写的。"""
    if kind in ("lost", "found") and fields.get("item"):
        verb = "寻" if kind == "lost" else "招领"
        place = fields.get("place")
        return f"{verb}｜{fields['item']}" + (f"（{place}）" if place else "")
    if kind == "carpool" and (fields.get("from") or fields.get("to")):
        return f"拼车｜{fields.get('from') or '?'} → {fields.get('to') or '?'}"
    if kind == "hangout" and fields.get("activity"):
        return f"约玩｜{fields['activity']}"
    if kind == "proxy" and fields.get("type"):
        return f"{fields['type']}｜{fields.get('subject') or fields.get('time') or ''}".rstrip("｜")
    if kind == "job" and fields.get("role"):
        return f"招聘｜{fields['role']}"
    if kind == "jobseek" and fields.get("skill"):
        return f"求职｜{fields['skill']}"
    if kind == "dispute":
        return ""
    # 兜底：截正文
    return re.sub(r"\s+", " ", content).strip()[:18]


async def extract(kind: str, content: str) -> dict:
    """抽取结构化字段。返回 {fields, title, source}。"""
    if kind not in boards.KINDS:
        return {"fields": {}, "title": "", "source": "skip"}

    fields: dict | None = None
    source = "llm"

    if config.llm_configured():
        schema = boards.kind_fields(kind)
        field_desc = "\n".join(
            f'- "{s["key"]}"：{s["label"]}' + ("（必填）" if s.get("required") else "")
            for s in schema
        )
        try:
            raw = await llm.chat_json(
                prompts.EXTRACT_SYSTEM,
                prompts.EXTRACT_USER.format(
                    kind=boards.kind_label(kind),
                    fields=field_desc,
                    content=content,
                ),
            )
            fields = normalize_fields(kind, raw)
        except Exception as exc:  # noqa: BLE001
            log.warning("模型抽取失败，降级正则：%s", exc)
            fields = None

    if fields is None:
        source = "offline"
        fields = normalize_fields(kind, _offline_extract(kind, content))

    return {"fields": fields, "title": make_title(kind, content, fields), "source": source}
