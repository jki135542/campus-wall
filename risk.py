"""守护层：风险识别。

为什么规则为主、模型为辅：
  诈骗话术翻来覆去就那几种，规则能覆盖而且**可解释**——每条警示都能指回原文的哪句话。
  模型容易过度联想，把正常兼职判成诈骗。所以这里规则先跑，模型只在规则没结论时补充。

四类风险：
  scam       兼职诈骗（先交钱、刷单垫付、高薪低门槛）
  integrity  学术诚信（代课、代考、代写）
  travel     出行安全（深夜、偏僻地点、单独同行）
  claim      冒领风险（失物招领特征说得太细）
"""
from __future__ import annotations

import logging
import re
from typing import Any

import boards
import config
import llm
import prompts

log = logging.getLogger("campus.risk")

LEVEL_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}


# ------------------------------------------------------------------ 词表

# 诈骗：要求先交钱。这一类直接判 high —— 校园兼职里「先交钱」几乎等于诈骗。
SCAM_MONEY_UPFRONT = [
    "押金", "保证金", "培训费", "服装费", "报名费", "入职费", "体检费",
    "材料费", "办卡费", "先交", "先付", "先转", "预付", "垫付", "垫钱",
    "手续费", "中介费", "管理费",
]
# 诈骗：刷单类
SCAM_BRUSH = ["刷单", "刷销量", "刷好评", "刷任务", "冲量", "垫资", "返佣", "返利"]
# 诈骗：话术诱导
SCAM_LURE = [
    "日入过千", "日赚", "轻松月入", "躺赚", "动动手指", "在家轻松",
    "不限经验日结", "零门槛高薪", "包过", "保底收入", "月入过万",
    "急招大量", "名额有限先到先得",
]
# 诈骗：站外引流（引导离开平台，脱离监管）
SCAM_OFFSITE = ["加微信详聊", "扫码进群", "私聊领取", "下载APP", "点击链接",
                "联系客服QQ", "加QQ群", "进群了解"]
# 可疑但不到 high
SCAM_SUSPICIOUS = ["日结", "当天结", "现金结算", "不签合同", "不签协议",
                   "个人账户", "微信转账", "支付宝转", "面议薪资"]

# 学术诚信
INTEGRITY_SEVERE = ["代考", "替考", "代写论文", "代写作业", "代写报告", "论文代写",
                    "代替考试", "替身考试"]
INTEGRITY_MODERATE = ["代课", "替课", "代签", "代打卡", "代替点名", "帮忙答到",
                      "替点名", "代点到", "代出勤"]

# 出行安全
TRAVEL_LATE = ["深夜", "半夜", "凌晨", "晚上十一点", "晚上十二点", "23点", "24点",
               "通宵", "夜里"]
TRAVEL_REMOTE = ["偏僻", "郊区", "偏远", "城外", "野外", "山上", "废弃", "无人"]
TRAVEL_SOLO = ["就我一个", "只有我一个人", "单独", "一个人去", "独自"]
TRAVEL_UNKNOWN = ["上车地点待定", "地点私聊", "位置到时候说", "另行通知"]

# 冒领
CLAIM_TOO_DETAILED = ["编号", "序列号", "身份证号", "卡号", "密码", "手机号是",
                      "里面有", "内含", "余额", "存了"]

# 隐私
# 「X同学」里的 X 必须是像名字的词。中文里「捡到的同学」「路过的同学」这类
# 修饰语 + 身份词的组合极常见，直接用 [一-龥]{2,4} 会把正常帖子全判成含真实姓名。
NAME_STOPWORDS = [
    "捡到", "捡的", "路过", "看到", "看见", "认识", "那位", "这个", "那个", "有个",
    "一位", "某位", "其他", "别的", "同班", "隔壁", "对面", "帮忙", "失主", "招领",
    "寻物", "热心", "好心的", "好心", "哪位", "任何", "所有", "各位", "同学",
    "我们", "你们", "他们", "她们", "自己", "大家", "别人", "有人", "没人",
]
PRIVACY_PATTERNS = [
    (r"(?<!\d)1[3-9]\d{9}(?!\d)", "手机号"),
    (r"(?<!\d)[1-9]\d{7,11}(?!\d)", "疑似学号/QQ号"),
    (r"(?:[A-Z]?\d{1,2})\s*栋?\s*\d{3,4}\s*(?:室|寝|号房)", "宿舍号"),
]

NAME_PATTERN = re.compile(r"([一-龥]{2,4})\s*(?:同学|老师|辅导员|宿管|阿姨)")


def _looks_like_name(prefix: str) -> bool:
    """判断「X同学」里的 X 是不是人名。"""
    if prefix in NAME_STOPWORDS:
        return False
    # 名字里带助词/动词的一律排除：的、了、过、着、到、在、把、被
    if any(ch in prefix for ch in "的了吗呢吧啊过到在把被给让叫"):
        return False
    return 2 <= len(prefix) <= 3


# ------------------------------------------------------------------ 规则

def _flag(type_: str, title: str, detail: str, advice: str, level: str) -> dict:
    return {"type": type_, "title": title, "detail": detail, "advice": advice,
            "level": level, "hits": []}


def _hits(text: str, words: list[str]) -> list[str]:
    return [w for w in words if w in text]


def _quote(text: str, word: str) -> str:
    """把命中词所在的短句截出来，作为可核查的依据。"""
    idx = text.find(word)
    if idx == -1:
        return word
    start = max(0, idx - 12)
    end = min(len(text), idx + len(word) + 12)
    return ("…" if start > 0 else "") + text[start:end].strip() + ("…" if end < len(text) else "")


def _rule_scam(text: str) -> list[dict]:
    out: list[dict] = []
    upfront = _hits(text, SCAM_MONEY_UPFRONT)
    if upfront:
        f = _flag("scam", "要求先交钱", f"提到「{upfront[0]}」",
                  "正规兼职不收取任何前期费用。凡是要求先交钱的，直接放弃。", "high")
        f["hits"] = [_quote(text, w) for w in upfront[:3]]
        out.append(f)
    brush = _hits(text, SCAM_BRUSH)
    if brush:
        f = _flag("scam", "刷单类任务", f"提到「{brush[0]}」",
                  "刷单本身违法且几乎都是诈骗，不要参与。", "high")
        f["hits"] = [_quote(text, w) for w in brush[:3]]
        out.append(f)
    lure = _hits(text, SCAM_LURE)
    if lure:
        f = _flag("scam", "高薪低门槛话术", f"出现「{lure[0]}」",
                  "报酬明显高于同类工作且门槛极低，多为诱导。", "medium")
        f["hits"] = [_quote(text, w) for w in lure[:3]]
        out.append(f)
    offsite = _hits(text, SCAM_OFFSITE)
    if offsite:
        f = _flag("scam", "引导站外联系", f"提到「{offsite[0]}」",
                  "脱离平台后无法留存证据，尽量在站内沟通。", "medium")
        f["hits"] = [_quote(text, w) for w in offsite[:3]]
        out.append(f)
    if not out:
        sus = _hits(text, SCAM_SUSPICIOUS)
        if sus:
            f = _flag("scam", "结算方式需确认", f"提到「{sus[0]}」",
                      "确认结算周期、是否签协议、是否对公账户。", "low")
            f["hits"] = [_quote(text, w) for w in sus[:2]]
            out.append(f)
    return out


def _rule_integrity(text: str) -> list[dict]:
    out: list[dict] = []
    severe = _hits(text, INTEGRITY_SEVERE)
    if severe:
        f = _flag("integrity", "涉及代考代写", f"提到「{severe[0]}」",
                  "代考代写违反考试纪律，可能导致处分。", "high")
        f["hits"] = [_quote(text, w) for w in severe[:3]]
        out.append(f)
    moderate = _hits(text, INTEGRITY_MODERATE)
    if moderate:
        f = _flag("integrity", "涉及代课代签", f"提到「{moderate[0]}」",
                  "代替出勤属于考勤造假，多数学校按违纪处理。", "medium")
        f["hits"] = [_quote(text, w) for w in moderate[:3]]
        out.append(f)
    return out


def _rule_travel(text: str) -> list[dict]:
    out: list[dict] = []
    late = _hits(text, TRAVEL_LATE)
    remote = _hits(text, TRAVEL_REMOTE)
    solo = _hits(text, TRAVEL_SOLO)
    unknown = _hits(text, TRAVEL_UNKNOWN)

    if late and (remote or solo or unknown):
        parts = late[:1] + (remote[:1] or solo[:1] or unknown[:1])
        f = _flag("travel", "深夜且地点不明", "同时出现" + "、".join(f"「{p}」" for p in parts),
                  "深夜出行务必确认对方身份、上车地点，并让室友知道行程。", "high")
        f["hits"] = [_quote(text, w) for w in parts]
        out.append(f)
    elif late:
        f = _flag("travel", "深夜出行", f"提到「{late[0]}」",
                  "提前确认返程方式和时间，结伴而行。", "medium")
        f["hits"] = [_quote(text, w) for w in late[:2]]
        out.append(f)
    elif remote or unknown:
        key = (remote or unknown)[0]
        f = _flag("travel", "地点不明确", f"提到「{key}」",
                  "出发前确认具体地点和交通方式。", "low")
        f["hits"] = [_quote(text, key)]
        out.append(f)
    return out


def _rule_claim(text: str) -> list[dict]:
    hits = _hits(text, CLAIM_TOO_DETAILED)
    if not hits:
        return []
    f = _flag("claim", "特征描述过细", f"提到「{hits[0]}」",
              "招领帖建议隐去部分特征，让失主自己说出另一半，避免冒领。", "low")
    f["hits"] = [_quote(text, w) for w in hits[:2]]
    return [f]


def _rule_privacy(text: str) -> list[dict]:
    out: list[dict] = []
    for pat, name in PRIVACY_PATTERNS:
        m = re.search(pat, text)
        if m:
            f = _flag("privacy", f"含{name}", "正文中出现了可识别个人的信息",
                      "删除后再发布，避免被人定位到具体个人。", "high")
            f["hits"] = [m.group(0)[:6] + "***"]
            out.append(f)
            return out
    # 姓名单独查：只有真像名字的才算
    for m in NAME_PATTERN.finditer(text):
        if _looks_like_name(m.group(1)):
            f = _flag("privacy", "含疑似真实姓名", f"「{m.group(1)}」看起来像真实姓名",
                      "改用「某同学」或直接去掉称呼。", "medium")
            f["hits"] = [m.group(0)]
            out.append(f)
            return out
    return out


RULES = {
    "scam": _rule_scam,
    "integrity": _rule_integrity,
    "travel": _rule_travel,
    "claim": _rule_claim,
}


# ------------------------------------------------------------------ 主流程

def rule_assess(kind: str, content: str) -> dict:
    """规则引擎评估。返回 {level, flags}。"""
    flags: list[dict] = []
    for rtype in boards.kind_risk(kind):
        fn = RULES.get(rtype)
        if fn:
            flags.extend(fn(content))
    # 隐私检查对所有板块都做
    flags.extend(_rule_privacy(content))

    level = "none"
    for f in flags:
        if LEVEL_ORDER.get(f.get("level", "low"), 1) > LEVEL_ORDER[level]:
            level = f["level"]
    return {"level": level, "flags": flags, "source": "rule"}


def normalize_risk(raw: dict, content: str = "", kind: str = "") -> dict:
    """收敛模型返回的风险结果。

    两道硬约束：
    1. 每条 flag 必须带 evidence，且 evidence 要能在原文里找到。实测模型很爱给
       「看起来像风险」的低风险提示（普通寻物、普通拼车都被标 low），这道校验能拦掉一部分。
    2. flag 的类型必须在该帖子类型允许的风险清单里（隐私检查对所有类型都做）。
       寻物启事把特征写清楚是必要的，不存在冒领问题；这条约束拦掉的是跨类型误判。
    """
    level = str(raw.get("level", "none")).lower()
    if level not in LEVEL_ORDER:
        level = "none"
    haystack = _loose(content)
    allowed = set(boards.kind_risk(kind)) | {"privacy"} if kind else None
    flags: list[dict] = []
    for item in (raw.get("flags") or [])[:4]:
        if not isinstance(item, dict):
            continue
        type_ = str(item.get("type", "")).lower()
        if type_ not in {"scam", "integrity", "travel", "claim", "privacy"}:
            continue
        if allowed is not None and type_ not in allowed:
            log.info("丢弃不属于该帖子类型的模型风险：%s / %s", kind, type_)
            continue
        evidence = str(item.get("evidence", "") or "").strip()
        if content and (not evidence or _loose(evidence) not in haystack):
            log.info("丢弃无原文依据的模型风险：%s / %s", type_, evidence[:20])
            continue
        flags.append({
            "type": type_,
            "title": str(item.get("title", ""))[:16],
            "detail": str(item.get("detail", ""))[:60],
            "advice": str(item.get("advice", ""))[:50],
            "level": level,
            "hits": [evidence[:40]] if evidence else [],
        })
    if not flags:
        level = "none"
    return {"level": level, "flags": flags}


def _loose(text: str) -> str:
    """去掉空白与常见标点，便于做「原文是否包含」判断。"""
    return re.sub(r"[\s，。！？、；：,.!?;:「」『』（）()《》\"'“”‘’…—\-]+", "", text or "")


async def assess(kind: str, content: str, fields: dict | None = None) -> dict:
    """风险评估。规则先行，规则判出 high 就直接用；否则让模型补充。"""
    result = rule_assess(kind, content)

    if result["level"] == "high" or not config.llm_configured():
        return result

    # 规则没判出高危，且配置了模型 —— 让模型看一遍有没有漏掉的
    try:
        raw = await llm.chat_json(
            prompts.RISK_SYSTEM,
            prompts.RISK_USER.format(
                kind=boards.kind_label(kind),
                content=content,
                fields=str(fields or {}),
            ),
        )
        model = normalize_risk(raw, content, kind)
    except Exception as exc:  # noqa: BLE001
        log.warning("模型风险评估失败，仅用规则：%s", exc)
        return result

    if not model["flags"]:
        return result

    # 模型只在「补漏中危及以上」时有价值。实测模型给 low 的提示绝大多数是噪声
    # （普通招领、普通拼车、正常兼职都被标 low），而 low 级别由规则引擎给出是
    # 可复现、可解释的。所以模型整体判 low 时直接不采纳。
    if model["level"] == "low":
        return result

    # 合并：规则 flags 在前（可解释性更好），模型补充的加在后
    seen = {f["type"] for f in result["flags"]}
    merged = list(result["flags"])
    for f in model["flags"]:
        if f["type"] not in seen:
            merged.append(f)
            seen.add(f["type"])
    level = result["level"]
    for f in merged:
        lv = f.get("level", "low")
        if LEVEL_ORDER.get(lv, 1) > LEVEL_ORDER[level]:
            level = lv
    return {"level": level, "flags": merged[:5], "source": "rule+llm"}
