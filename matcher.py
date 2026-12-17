"""连接层：跨帖匹配。

配对关系（见 boards.KINDS 的 match 字段）：
  lost    ↔ found     寻物 ↔ 招领
  job     ↔ jobseek   招聘 ↔ 求职
  carpool ↔ carpool   同路拼车
  hangout ↔ hangout   同类活动
  proxy   ↔ proxy     同类需求

打分刻意做成**可解释的加法**：每个维度独立算分，最后相加。
这样前端能逐条展示「物品相同 + 地点一致 + 时间接近」，而不是甩一个
没人看得懂的 0.73。规则匹配不需要模型，天然可复现。
"""
from __future__ import annotations

import logging
import re
from typing import Any

import boards

log = logging.getLogger("campus.matcher")

# 匹配分低于这个值就不展示，避免噪声
MIN_SCORE = 1.0


# ------------------------------------------------------------------ 工具

def _norm(s: Any) -> str:
    if s is None:
        return ""
    return re.sub(r"[\s，,。.！!？?、；;：:（）()《》\"'“”‘’]+", "", str(s))


def _tokens(s: str) -> set[str]:
    """中文没有空格分词，用 2-gram 近似。

    「黑色保温杯」→ {黑色,色保,保温,温杯}，和「保温杯」有公共 token 就能匹配上。
    """
    s = _norm(s)
    if len(s) < 2:
        return {s} if s else set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _similar(a: str, b: str) -> float:
    """0~1 的相似度：优先看是否互相包含，退化到 token 重合度。"""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.85
    ta, tb = _tokens(na), _tokens(nb)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


# 时间是否接近：抓到具体的时段/星期就比，只抓到「每天」这种泛指就当不冲突
TIME_SLOTS = [
    ("凌晨", r"凌晨|半夜|深夜|夜里"),
    ("早上", r"早上|早晨|上午"),
    ("中午", r"中午|午间"),
    ("下午", r"下午|傍晚"),
    ("晚上", r"晚上|夜间"),
]
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日", "周天"]
# 「周末」「工作日」不指向具体某天，但对兼职/约玩这类场景已经够用。
# 工作日只认字面词，不把周一到周五都算进来 —— 否则「周五出发」和「周一出发」
# 会因为都落在工作日而误判成时间重合。
DAY_GROUPS = [("周末", r"周末|周六|周日|周天"), ("工作日", r"工作日")]


def _time_keys(s: str) -> set[str]:
    if not s:
        return set()
    keys: set[str] = set()
    for name, pat in TIME_SLOTS:
        if re.search(pat, s):
            keys.add(name)
    for w in WEEKDAYS:
        if w in s:
            keys.add("周" + w[-1])
    for name, pat in DAY_GROUPS:
        if re.search(pat, s):
            keys.add(name)
    for m in re.finditer(r"(\d{1,2})\s*[点时]", s):
        keys.add(f"{int(m.group(1))}点")
    return keys


def _time_score(a: str, b: str) -> tuple[float, str]:
    ka, kb = _time_keys(a), _time_keys(b)
    if not ka or not kb:
        return 0.0, ""
    common = ka & kb
    if common:
        return 1.0, "时间接近（" + "、".join(sorted(common)) + "）"
    return -0.5, "时间不重合"


def _place_score(a: str, b: str, weight: float, label: str) -> tuple[float, str]:
    if not a or not b:
        return 0.0, ""
    sim = _similar(a, b)
    if sim >= 0.6:
        return weight, f"{label}一致（{a}）"
    return 0.0, ""


# ------------------------------------------------------------------ 各板块打分

def _group_hit(a: str, b: str, groups: dict[str, list[str]]) -> str:
    """两边是否命中同一个同义词组。命中则返回组名。"""
    if not a or not b:
        return ""
    for name, words in groups.items():
        if any(w in a for w in words) and any(w in b for w in words):
            return name
    return ""


def _score_lost_found(src: dict, tgt: dict) -> tuple[float, list[str]]:
    sf, tf = src.get("fields", {}), tgt.get("fields", {})
    score, reasons = 0.0, []
    core = False  # 核心维度（物品）是否命中

    item_sim = _similar(sf.get("item", ""), tf.get("item", ""))
    if item_sim >= 0.8:
        score += 3.0
        core = True
        reasons.append(f"物品高度相似（{sf.get('item')} / {tf.get('item')}）")
    elif item_sim >= 0.35:
        score += 1.6
        core = True
        reasons.append(f"物品部分相似（{sf.get('item')} / {tf.get('item')}）")
    else:
        # 字面不相似，但可能是同类物品的不同叫法
        g = _group_hit(sf.get("item", ""), tf.get("item", ""), boards.ITEM_GROUPS)
        if g:
            score += 2.0
            core = True
            reasons.append(f"同属{g}类物品（{sf.get('item')} / {tf.get('item')}）")

    if sf.get("category") and sf.get("category") == tf.get("category") \
            and sf.get("category") != "其他":
        score += 0.6
        reasons.append(f"同属{sf['category']}类")

    d, r = _place_score(sf.get("place", ""), tf.get("place", ""), 1.2, "地点")
    score += d
    if r:
        reasons.append(r)

    d, r = _time_score(sf.get("time", ""), tf.get("time", ""))
    score += d * 0.8
    if r and d > 0:
        reasons.append(r)

    # 特征描述里有共同细节，是强信号
    feat_sim = _similar(sf.get("feature", ""), tf.get("feature", ""))
    if feat_sim >= 0.4:
        score += 1.0
        core = True
        reasons.append("特征描述吻合")

    return (score, reasons) if core else (0.0, [])


def _score_job(src: dict, tgt: dict) -> tuple[float, list[str]]:
    sf, tf = src.get("fields", {}), tgt.get("fields", {})
    score, reasons = 0.0, []
    core = False

    # 招聘看岗位，求职看技能，两边字段名不同但语义对得上
    role = sf.get("role", "") if src.get("kind") == "job" else tf.get("role", "")
    skill = tf.get("skill", "") if src.get("kind") == "job" else sf.get("skill", "")
    sim = _similar(role, skill)
    if sim >= 0.5:
        score += 2.5
        core = True
        reasons.append(f"岗位与技能匹配（{role} / {skill}）")
    elif sim >= 0.2:
        score += 1.2
        core = True
        reasons.append(f"岗位与技能部分相关（{role} / {skill}）")
    else:
        # 字面无关但技能组相同（「招海报设计」vs「会 PS」）
        g = _group_hit(role, skill, boards.SKILL_GROUPS)
        if g:
            score += 2.0
            core = True
            reasons.append(f"同属{g}类工作（{role} / {skill}）")

    # 招聘看时间要求，求职看可工作时间
    ta = sf.get("time", "") if src.get("kind") == "job" else tf.get("time", "")
    tb = tf.get("time", "") if src.get("kind") == "job" else sf.get("time", "")
    d, r = _time_score(ta, tb)
    score += d * 1.0
    if r and d > 0:
        reasons.append(r)

    d, r = _place_score(sf.get("place", ""), tf.get("place", ""), 0.8, "地点")
    score += d
    if r:
        reasons.append(r)

    # 期望薪资与给薪都有数字时，看是否接近
    pa = sf.get("pay", "") if src.get("kind") == "job" else tf.get("pay", "")
    pb = tf.get("expect", "") if src.get("kind") == "job" else sf.get("expect", "")
    na, nb = _money(pa), _money(pb)
    if na and nb:
        if abs(na - nb) <= max(30, na * 0.3):
            score += 1.0
            reasons.append(f"薪资预期接近（{na} / {nb}）")
        elif nb > na * 1.5:
            score -= 0.8
            reasons.append(f"期望高于给薪（{nb} / {na}）")

    return (score, reasons) if core else (0.0, [])


def _score_carpool(src: dict, tgt: dict) -> tuple[float, list[str]]:
    sf, tf = src.get("fields", {}), tgt.get("fields", {})
    score, reasons = 0.0, []

    # 终点是核心：去的地方不一样，拼车就没有意义
    d, r = _place_score(sf.get("to", ""), tf.get("to", ""), 2.0, "终点")
    if not r:
        return 0.0, []
    score += d
    reasons.append(r)

    d, r = _place_score(sf.get("from", ""), tf.get("from", ""), 1.5, "起点")
    score += d
    if r:
        reasons.append(r)

    d, r = _time_score(sf.get("time", ""), tf.get("time", ""))
    score += d * 1.5
    if r:
        reasons.append(r)

    return score, reasons


def _score_hangout(src: dict, tgt: dict) -> tuple[float, list[str]]:
    sf, tf = src.get("fields", {}), tgt.get("fields", {})
    score, reasons = 0.0, []

    # 活动是核心：打羽毛球的和爬山的凑不到一起
    sim = _similar(sf.get("activity", ""), tf.get("activity", ""))
    if sim >= 0.7:
        score += 2.5
        reasons.append(f"同一类活动（{sf.get('activity')}）")
    elif sim >= 0.3:
        score += 1.2
        reasons.append(f"活动相近（{sf.get('activity')} / {tf.get('activity')}）")
    else:
        return 0.0, []

    if sf.get("activity") and tf.get("activity"):
        ca = boards.guess_activity_category(sf["activity"])
        cb = boards.guess_activity_category(tf["activity"])
        if ca == cb and ca != "其他":
            score += 0.5
            reasons.append(f"同属{ca}")

    d, r = _time_score(sf.get("time", ""), tf.get("time", ""))
    score += d * 1.2
    if r and d > 0:
        reasons.append(r)

    d, r = _place_score(sf.get("place", ""), tf.get("place", ""), 0.8, "地点")
    score += d
    if r:
        reasons.append(r)

    return score, reasons


PROXY_TYPE_WORDS = (
    ("代课", ("代课", "替课", "代替上课", "代签", "代点名", "替考", "代考")),
    ("代跑", ("代跑", "代取", "取快递", "拿快递", "代拿", "代买", "代排队")),
)


def _proxy_type(raw: Any) -> str:
    """把「代课/代课代跑/代跑代取」这类不统一的写法归到同一类。

    模型抽取出来的 type 字段不稳定：同一条投稿可能抽成「代课」，也可能抽成
    「代课代跑」。直接做字符串相等比较会让类型门槛形同虚设。
    """
    text = _norm(raw)
    for canonical, words in PROXY_TYPE_WORDS:
        if any(w in text for w in words):
            return canonical
    return text


def _score_proxy(src: dict, tgt: dict) -> tuple[float, list[str]]:
    sf, tf = src.get("fields", {}), tgt.get("fields", {})
    score, reasons = 0.0, []

    # 类型是核心：代课和代取快递是两回事
    ta, tb = _proxy_type(sf.get("type", "")), _proxy_type(tf.get("type", ""))
    if ta and tb:
        if ta != tb:
            return 0.0, []
        score += 2.0
        reasons.append(f"同一类需求（{ta}）")
    else:
        return 0.0, []

    sim = _similar(sf.get("subject", ""), tf.get("subject", ""))
    # 科目/事项也是核心维度：同样是代跑，「取快递」和「代买饭」不该配到一起
    if sim < 0.6:
        return 0.0, []
    score += 2.0
    reasons.append(f"科目/事项相同（{sf.get('subject')}）")

    d, r = _time_score(sf.get("time", ""), tf.get("time", ""))
    score += d * 1.5
    if r and d > 0:
        reasons.append(r)

    d, r = _place_score(sf.get("place", ""), tf.get("place", ""), 0.8, "地点")
    score += d
    if r:
        reasons.append(r)

    return score, reasons


SCORERS = {
    "lost": _score_lost_found,
    "found": _score_lost_found,
    "job": _score_job,
    "jobseek": _score_job,
    "carpool": _score_carpool,
    "hangout": _score_hangout,
    "proxy": _score_proxy,
}


def _money(s: str) -> int | None:
    if not s:
        return None
    m = re.search(r"(\d{2,5})", str(s))
    return int(m.group(1)) if m else None


# ------------------------------------------------------------------ 主流程

def score_pair(src: dict, tgt: dict) -> tuple[float, list[str]]:
    """给一对帖子打分。返回 (分数, 理由列表)。"""
    fn = SCORERS.get(src.get("kind", ""))
    if not fn:
        return 0.0, []
    try:
        return fn(src, tgt)
    except Exception as exc:  # noqa: BLE001
        log.warning("匹配打分异常：%s", exc)
        return 0.0, []


def find_matches(post: dict, candidates: list[dict], limit: int = 5) -> list[dict]:
    """在候选帖里找匹配。返回 [{target_id, score, reasons}]，按分降序。"""
    kind = post.get("kind", "")
    target_kind = boards.kind_match(kind)
    if not target_kind:
        return []

    out: list[dict] = []
    for c in candidates:
        if c["id"] == post["id"] or c.get("kind") != target_kind:
            continue
        if c.get("status") not in (None, "open"):
            continue
        score, reasons = score_pair(post, c)
        if score >= MIN_SCORE and reasons:
            out.append({"target_id": c["id"], "score": round(score, 2), "reasons": reasons})

    out.sort(key=lambda x: x["score"], reverse=True)
    return out[:limit]
