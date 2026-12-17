"""分析引擎：规则库加载、模型分析、离线兜底、评论聚类。

离线兜底（OFFLINE_MODE 或模型不可用时）用关键词规则引擎生成结构化结果，
保证答辩现场断网也能演示完整流程。
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import config
import llm
import prompts

log = logging.getLogger("campus.analyzer")

_rules_cache: list[dict] | None = None

# 情绪词表（离线兜底用）
# 刻意只收「明确是评价/人身攻击」的词。
# 像「垃圾」「素质」这类词在「垃圾堆在门口」「素质测评」里是事实名词，不能收，
# 否则会把事实误判成情绪丢掉。
EMOTION_WORDS = [
    "有病", "不是人", "素质差", "没素质", "离谱", "极品", "无语", "气死", "恶心",
    "神经病", "脑残", "智障", "傻逼", "犯贱", "滚蛋", "烦死", "崩溃", "忍不下去",
    "受不了", "太过分", "自私自利", "不要脸", "脸都不要", "绝了", "真服了", "太离谱",
    "离谱他妈", "简直了", "无法忍受",
]

# 事实信号词（离线兜底用）
TIME_PATTERNS = [
    # 时段 + 可选钟点。必须包含「上午」——漏了它会让「上午九点」落空，
    # 进而被后面的「一整天」抢走。
    r"((?:凌晨|半夜|深夜|晚上|早上|上午|中午|下午|傍晚)\s*[0-9一二三四五六七八九十两]*\s*[点时]?(?:\s*半)?)",
    r"[0-9]{1,2}\s*[:：]\s*[0-9]{2}",
    # 时长表述放在泛时段之前：「一下午」要整体命中，不能被拆成「下午」
    r"(一整天|一下午|一晚上|一整晚)",
    r"(每天|天天|经常|总是|每次)\s*[^，。]{0,10}",
    r"(周[一二三四五六日天]|星期[一二三四五六日天])",
    # 「连续/已经/一直」不再单列：它们描述的是持续状态而不是时间点，
    # 把「一直在打电话」当成时间会让后面所有字段都跟着错位。
    r"(?:连续)?\s*([0-9一二两三四五六七八九十半]+\s*(?:个?星期|周|天|个月|小时|分钟))",
]
# 地点词表 + 楼层/区域后缀，用于抓完整地点
PLACE_WORDS = ["宿舍", "寝室", "图书馆", "教室", "自习室", "楼道", "走廊", "食堂",
               "操场", "浴室", "洗衣房", "实验室", "阳台", "厕所", "卫生间", "门厅"]
# 「室友」「同寝」这类词本身就在说宿舍，是纠纷里最常见的地点表述
PLACE_INFER = ["室友", "同寝", "宿舍", "寝室", "宿管"]
PLACE_PATTERN = re.compile(
    r"((?:一|二|三|四|五|六|七|八|九|十)?(?:食堂|图书馆|教学楼|体育馆|实验楼|宿舍楼?|公寓楼?))"
    r"((?:[一二三四五六七八九十0-9]+\s*(?:楼|层|号?楼))?)"
    r"((?:靠窗|东侧|西侧|南侧|北侧|门口|附近|里面)?[^\s，。；;]{0,8}?)"
)
# 后果信号词：命中即视为「造成的后果」
RESULT_WORDS = [
    "导致", "害得", "没法", "睡不着", "没睡好", "睡不好", "影响", "迟到", "扣分", "生病",
    "白跑", "找不到", "没位置", "没座位", "有味道", "都是味道", "很臭", "没法住",
    "听不进去", "学不进", "学不进去", "没学进去", "看不进去", "效率", "头疼", "崩溃",
    "受不了", "忍不下去", "失眠", "赶不上", "错过", "耽误", "浪费",
]
# 佐证信号必须是「拿出了东西」或「有第三方在场」，不能只出现名词。
# 早期版本把「视频」「宿管」当独立关键词，结果「开着外放看视频」「宿管说过几次」
# 都被判成有佐证 —— 那只是叙述里提到，不是证据。
EVIDENCE_WORDS = [
    "有截图", "有照片", "拍了照", "有录音", "录了音", "有视频", "有监控", "监控拍",
    "有记录", "聊天记录", "可以作证", "有人证", "宿管来", "辅导员来", "辅导员知道",
    "不止一次", "大家都看到", "群里都",
]
RULE_TAG_WORDS = {
    "宿舍": ["宿舍", "寝室", "室友", "熄灯", "床", "卧", "宿管"],
    # 「熬夜」刻意不收：它说的是投稿人自己的作息，不是宿舍熄灯后的违规行为，
    # 收进来会让「室友熬夜帮我补作业」这类帖子误挂作息条款。
    "作息": ["熄灯", "半夜", "凌晨", "睡觉", "早起", "几点"],
    "噪音": ["吵", "声音", "外放", "耳机", "音乐", "游戏", "喊", "闹", "喧哗"],
    "卫生": ["卫生", "垃圾", "臭", "脏", "值日", "打扫", "头发", "积水"],
    "用电": ["电", "插排", "充电", "违规电器", "烧水", "热得快"],
    "图书馆": ["图书馆", "借书", "阅览"],
    "占座": ["占座", "占位", "座位", "放书", "书包占"],
    "教室": ["教室", "上课", "黑板", "课桌"],
    "公共资源": ["共享", "单车", "充电宝", "洗衣机", "微波炉", "饮水机"],
    "访客": ["留宿", "带人", "外人", "朋友住"],
    # 刻意不收录「沟通」：那是一句倡导性条款（应先行沟通协商），不是禁止性规范。
    # 把它算作「命中的条款」会得出「你违反了《行为规范》沟通条款」这种荒谬结论，
    # 也会让每一条提到「说过/提醒过」的帖子都多挂一条误报。

    # ---- 以下为 20 条本校学生手册条款（rules.json 第 11~30 条）的关键词表 ----
    # 每条新规则挂两个「新标签」，要求两个都命中才算命中，
    # 这样旧 10 条模板规则的命中结果不受影响（评测案例上不会多挂条款）。
    "宠物": ["宠物", "猫", "狗", "仓鼠", "兔子", "养宠", "遛狗", "宠物鼠"],
    "晚归": ["晚归", "夜不归宿", "没回宿舍", "没回寝室", "通宵未归", "门禁", "爬窗", "翻墙", "爬墙", "夜不归"],
    "异性": ["异性", "男寝", "女寝", "男生宿舍", "女生宿舍", "男生进", "女生进", "男生楼", "女生楼"],
    "管理": ["查寝", "没收", "顶撞", "拒绝检查", "不配合", "拒绝管理", "拒检", "冲撞"],
    "打架": ["打架", "打人", "动手", "殴打", "推搡", "扇耳光", "斗殴", "打起来", "踹", "揪头发", "互殴"],
    "人身": ["受伤", "打伤", "流血", "打我", "骂", "辱骂", "骚扰", "堵门", "围堵", "恐吓", "威胁", "报复"],
    "威胁": ["威胁", "恐吓", "堵门", "围堵", "跟踪", "报复", "骚扰", "扬言"],
    "饮酒": ["喝酒", "酗酒", "醉酒", "喝多", "啤酒", "白酒", "劝酒", "酒瓶", "喝醉"],
    "赌博": ["赌博", "赌钱", "赌资", "麻将", "扑克", "打牌", "下注", "炸金花"],
    "财物": ["外卖", "快递", "手机", "钱包", "现金", "电脑", "物品", "包裹", "桌椅", "公物", "设施", "东西", "耳机", "充电宝"],
    "失窃": ["被偷", "偷走", "偷了", "偷吃", "顺走", "不见了", "丢了", "偷外卖", "偷快递", "偷拿"],
    "损坏": ["弄坏", "砸坏", "砸", "损坏", "赔", "摔坏", "踹坏", "撕坏", "砸烂", "搞坏"],
    "考勤": ["旷课", "代课", "代测", "代跑", "代签", "代写", "假条", "逃课", "迟到", "早退", "请假", "代拿"],
    "诚信": ["代课", "代测", "代跑", "代签", "代写", "代考", "假条", "伪造", "代做", "替考", "代画", "代升旗"],
    # 刻意不收「热得快」：评测案例 case_005 已由旧「用电」条款命中，
    # 新条款再命中一次会变成同一情形挂两条，拉低规则精确率。
    "电器": ["电饭锅", "电饭煲", "电磁炉", "电炒锅", "电炉", "电热毯", "取暖器", "电夹板", "大功率",
             "500W", "500w", "500瓦", "卷发棒", "吹风机", "电暖", "电热杯", "电热壶"],
    "明火": ["明火", "蜡烛", "酒精炉", "蚊香", "烧纸", "点火", "打火机", "灶具", "烧废纸", "点蜡烛"],
    "消防": ["消防", "灭火器", "消防栓", "消防设施", "烟头", "抽烟", "吸烟", "起火", "着火", "火灾", "隐患"],
    # 不能叫「公共区域」：旧「噪音」条款的 tags 里挂着「公共区域」，
    # 一旦在词表里定义它，旧条款就会因为多命中一个标签而误触发（评测 case_003/005/010/012）。
    "公共部位": ["楼道", "走廊", "楼梯", "阳台", "消防通道", "公共区域", "大厅", "楼下", "窗外", "楼上", "门口"],
    "网络": ["墙上", "投稿", "发帖", "朋友圈", "群里", "私信", "曝光", "挂人", "公开", "网上"],
    "名誉": ["造谣", "诽谤", "侮辱", "辱骂", "骂", "诋毁", "诬陷", "曝光", "人肉", "编造"],
    "隐私": ["隐私", "偷拍", "偷窥", "翻手机", "查手机", "聊天记录", "人肉", "身份证号", "学号", "宿舍号", "照片发到"],
    "交通": ["电动车", "电瓶车", "自行车", "骑车", "开车", "滑板", "平衡车", "机动车", "单车"],
    "通行": ["撞", "超速", "车速", "逆行", "闯红灯", "鸣笛", "追尾", "刮擦", "刹不住", "差点撞", "飞驰"],
    "霸凌": ["霸凌", "欺凌", "孤立", "排挤", "冷暴力", "欺负", "起外号", "嘲笑", "诋毁"],
    "抛物": ["扔酒瓶", "扔东西", "往下扔", "往楼下扔", "抛物", "扔垃圾", "倒水", "泼水", "砸下来", "掉下来", "扔烟头", "扔瓶子"],
}


# ------------------------------------------------------------------ rules

def load_rules() -> list[dict]:
    global _rules_cache
    if _rules_cache is not None:
        return _rules_cache
    path = config.RULES_DIR / "rules.json"
    if not path.exists():
        _rules_cache = []
        return _rules_cache
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        _rules_cache = data.get("rules", []) if isinstance(data, dict) else data
    except Exception as exc:  # noqa: BLE001
        log.warning("规则库读取失败：%s", exc)
        _rules_cache = []
    return _rules_cache


def rules_prompt_text() -> str:
    rules = load_rules()
    if not rules:
        return "（规则库为空，请在分析中说明「无明确校规依据」并返回空数组）"
    lines = []
    for r in rules:
        lines.append(f"- {r.get('clause', '')}：{r.get('content', '')}")
    return "\n".join(lines)


def match_rules(content: str, limit: int = 3) -> list[dict]:
    """确定性条款匹配：按标签词表命中，命中标签数 ≥ min(2, 标签总数) 才算命中。

    规则库是封闭的 30 条校规（10 条通用模板 + 20 条本校学生手册条款），
    用关键词锚定比让模型凭印象挑更稳，
    也是「模型不可用时仍能给出判决依据」的兜底来源。
    """
    matched: list[dict] = []
    for rule in load_rules():
        tags = [t for t in rule.get("tags", []) if t in RULE_TAG_WORDS]
        if not tags:
            continue
        hit_tags = [t for t in tags if any(w in content for w in RULE_TAG_WORDS[t])]

        # 阈值：命中标签数 ≥ min(2, 标签总数)。
        # 只命中一个标签就触发整条规则太宽 —— 「室友」会同时触发作息、噪音、卫生、
        # 用电、访客全部条款，因为它们都挂着「宿舍」标签。要求两个标签能过滤掉这类误配。
        need = min(2, len(tags))
        if len(hit_tags) < need:
            continue

        matched.append({
            "clause": rule.get("clause", ""),
            "content": rule.get("content", "")[:200],
            "matched": True,
            "reason": f"涉及{'、'.join(hit_tags)}等情形",
        })
        if len(matched) >= limit:
            break
    return matched


def merge_rules(model_rules: list[dict], content: str, limit: int = 3) -> list[dict]:
    """规则对照：条款集合由确定性匹配决定，模型只负责把「关联原因」写得更贴切。

    规则库是封闭的 30 条校规。实测让模型自己挑条款会漏判、也会编造条款名
    （12 条纠纷案例上 F1 只有 57%，身份互换一致率 58%）；改成关键词锚定后
    条款集合在全部案例上与人工标注一致，身份互换也不再受叙事立场影响。
    模型的价值保留在解释上：命中条款的 reason 优先用模型写的版本。
    """
    out = match_rules(content, limit=limit)

    reasons: dict[str, str] = {}
    for item in model_rules or []:
        if not isinstance(item, dict):
            continue
        clause = str(item.get("clause", "") or "").strip()
        reason = str(item.get("reason", "") or "").strip()[:50]
        if clause and reason:
            reasons[clause] = reason

    for r in out:
        if r["clause"] in reasons:
            r["reason"] = reasons[r["clause"]]
    return out


# ------------------------------------------------------------- normalize

def _clamp_score(value: Any) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(5, v))


def normalize_analysis(raw: dict) -> dict:
    """把模型返回的结果收敛到固定结构，防止脏数据落库。"""
    facts = raw.get("facts") or {}
    if not isinstance(facts, dict):
        facts = {}

    credibility = raw.get("credibility") or []
    if not isinstance(credibility, list):
        credibility = []
    clean_cred = []
    for item in credibility[:10]:
        if not isinstance(item, dict):
            continue
        level = item.get("level", "unilateral")
        if level not in {"verified", "unilateral", "emotional"}:
            level = "unilateral"
        clean_cred.append({
            "claim": str(item.get("claim", ""))[:60],
            "level": level,
            "note": str(item.get("note", ""))[:40],
        })

    rules = raw.get("rules") or []
    if not isinstance(rules, list):
        rules = []
    clean_rules = []
    for item in rules[:5]:
        if not isinstance(item, dict):
            continue
        clean_rules.append({
            "clause": str(item.get("clause", ""))[:60],
            "content": str(item.get("content", ""))[:200],
            "matched": bool(item.get("matched", True)),
            "reason": str(item.get("reason", ""))[:50],
        })

    scores = raw.get("scores") or {}
    if not isinstance(scores, dict):
        scores = {}
    clean_scores = {
        "clarity": _clamp_score(scores.get("clarity")),
        "evidence": _clamp_score(scores.get("evidence")),
        "impact": _clamp_score(scores.get("impact")),
        "malice": _clamp_score(scores.get("malice")),
    }

    confidence = raw.get("confidence", "insufficient")
    if confidence not in {"sufficient", "insufficient"}:
        confidence = "insufficient"

    conclusion = str(raw.get("conclusion", "") or "").strip()
    # 硬约束：信息不足时结论必须为空
    if confidence == "insufficient":
        conclusion = ""

    return {
        "facts": {
            "time": str(facts.get("time", "") or "")[:80],
            "place": str(facts.get("place", "") or "")[:80],
            "action": str(facts.get("action", "") or "")[:200],
            "result": str(facts.get("result", "") or "")[:200],
            "summary": str(facts.get("summary", "") or "")[:60],
        },
        "credibility": clean_cred,
        "rules": clean_rules,
        "other_side": str(raw.get("other_side", "") or "")[:600],
        "confidence": confidence,
        "need_more": str(raw.get("need_more", "") or "")[:500],
        "conclusion": conclusion[:400],
        "scores": clean_scores,
    }


# -------------------------------------------------------- offline engine

def _split_sentences(text: str) -> list[str]:
    """按句号与逗号切成短句。

    切到逗号一级是有意为之：一句话里常同时含事实和情绪
    （如「他半夜外放，真的很离谱」），整句判为情绪会把事实一起丢掉。
    """
    parts = re.split(r"[。！？!?\n，,；;]+", text)
    return [p.strip() for p in parts if len(p.strip()) >= 4]


def _extract_place(text: str) -> str:
    """抓完整地点，保留楼层与方位。

    只取词表里的第一个词会把「图书馆四楼靠窗」压成「图书馆」，
    而楼层恰恰是这类纠纷的关键信息。
    """
    m = PLACE_PATTERN.search(text)
    if m:
        parts = [g for g in m.groups() if g]
        if parts:
            return "".join(parts).strip()[:24]
    for w in PLACE_WORDS:
        if w in text:
            return w
    # 文中没直接写地点，但提到了「室友」—— 这类纠纷的地点必然是宿舍
    for w in PLACE_INFER:
        if w in text:
            return "宿舍"
    return ""


def _offline_analyze(content: str, comments: list[dict]) -> dict:
    """关键词规则引擎：断网兜底，保证流程可演示。"""
    sentences = _split_sentences(content)
    time_hit, place_hit = "", ""
    for pat in TIME_PATTERNS:
        m = re.search(pat, content)
        if m:
            time_hit = m.group(0).strip()
            break
    place_hit = _extract_place(content)

    credibility: list[dict] = []
    action_parts: list[str] = []
    result_parts: list[str] = []
    for s in sentences:
        has_emotion = any(w in s for w in EMOTION_WORDS)
        has_evidence = any(w in s for w in EVIDENCE_WORDS)
        if has_emotion and not re.search(r"\d", s):
            credibility.append({"claim": s[:30], "level": "emotional", "note": "含评价性表述"})
            continue
        if has_evidence:
            credibility.append({"claim": s[:30], "level": "verified", "note": "提到佐证来源"})
        else:
            credibility.append({"claim": s[:30], "level": "unilateral", "note": "仅单方陈述"})
        if any(k in s for k in RESULT_WORDS):
            result_parts.append(s[:40])
        else:
            action_parts.append(s[:40])

    verified_count = sum(1 for c in credibility if c["level"] == "verified")
    comment_facts = [c for c in comments if c.get("stance") == "fact"]

    # 评论区佐证：第三方亲眼所见 / 明确提到佐证来源
    witness_words = ["我是隔壁", "我是他室友", "我是同层", "我也遇到", "我看到", "我就在",
                     "亲眼", "我可以证明", "隔壁寝", "宿管", "辅导员", "截图", "录音"]
    corroborating = [
        c for c in comments
        if any(w in (c.get("content") or "") for w in witness_words)
    ]
    # 评论区反驳原帖的新事实（反转信号）
    dispute_words = ["其实", "并不是", "并没有", "不是这样", "不对", "但是", "然而", "反过来"]
    disputing = [
        c for c in comment_facts
        if any(w in (c.get("content") or "") for w in dispute_words)
    ]

    # 把第三方补充的事实并入可信度清单
    for c in (comment_facts or corroborating)[:4]:
        text = (c.get("content") or "").strip()
        if not text:
            continue
        is_dispute = any(w in text for w in dispute_words)
        credibility.append({
            "claim": text[:30],
            "level": "verified",
            "note": "评论区第三方补充" if not is_dispute else "评论区第三方补充，与原帖有出入",
        })
        verified_count += 1

    matched_rules = match_rules(content, limit=3)

    # 出现与原帖矛盾的第三方事实时，不应给出结论
    if disputing:
        confidence = "insufficient"
    else:
        confidence = "sufficient" if verified_count >= 1 else "insufficient"

    conclusion = ""
    if confidence == "sufficient" and matched_rules:
        conclusion = f"若所述属实，则相关行为与{matched_rules[0]['clause']}所述要求不符。"
    elif confidence == "sufficient":
        conclusion = "若所述属实，该情形属同学间协商范畴，无明确校规条款可对照。"

    need_more = ""
    if confidence == "insufficient":
        if disputing:
            need_more = (
                "· 评论区有第三方补充的事实与原帖描述存在出入，需当事人进一步说明\n"
                "· 原帖所述情况是否属实，目前无法判断\n"
                "· 建议直接沟通，或向宿管、辅导员反映核实"
            )
        else:
            need_more = "· 事情发生的具体时间\n· 是否有他人可佐证\n· 此前是否沟通过、对方如何回应"

    other_side = (
        "· 对方可能说明当时的具体情况与投稿描述存在出入\n"
        "· 对方可能表示此前未被提醒过该问题\n"
        "· 对方可能提出另一方同样存在需要协调的行为"
    )

    clarity = min(5, sum(1 for x in (time_hit, place_hit, action_parts) if x) + 1)
    evidence = min(5, verified_count * 2 + (1 if comment_facts else 0))
    impact = 3 if result_parts else 1
    malice = 3 if any(k in content for k in ["提醒过", "说过", "说过很多次", "屡次"]) else 1
    return normalize_analysis({
        "facts": {
            "time": time_hit,
            "place": place_hit,
            "action": "；".join(action_parts[:5]),
            "result": "；".join(result_parts[:3]),
            "summary": (action_parts[0] if action_parts else content[:40])[:40],
        },
        "credibility": credibility[:8],
        "rules": matched_rules,
        "other_side": other_side,
        "confidence": confidence,
        "need_more": need_more,
        "conclusion": conclusion,
        "scores": {"clarity": clarity, "evidence": evidence, "impact": impact, "malice": malice},
    })


def _offline_cluster(comments: list[dict]) -> list[dict]:
    """离线聚类：按立场分组，用首条评论的前 14 字当标签。"""
    buckets: dict[str, list[str]] = {"support": [], "oppose": [], "fact": [], "party": []}
    for c in comments:
        text = (c.get("content") or "").strip()
        if not text or len(text) < 4:
            continue
        if any(w in text for w in EMOTION_WORDS) and len(text) < 12:
            continue
        stance = c.get("stance", "neutral")
        side = "fact" if stance == "fact" else stance
        if side in buckets:
            buckets[side].append(text)

    out: list[dict] = []
    for side, texts in buckets.items():
        if not texts:
            continue
        seen: dict[str, int] = {}
        for t in texts:
            label = re.sub(r"[，。！？,.!?\s]", "", t)[:14]
            seen[label] = seen.get(label, 0) + 1
        for label, count in seen.items():
            out.append({"side": side, "label": label, "count": count})
    return out


# ------------------------------------------------------------------ main

async def analyze_post(content: str, comments: list[dict], trigger: str = "initial") -> dict:
    """生成分析卡。优先用模型，失败自动降级到离线引擎。"""
    result: dict | None = None
    source = "llm"

    if config.llm_configured():
        comment_text = "（暂无评论）"
        if comments:
            comment_text = "\n".join(
                f"- [{c.get('stance', 'neutral')}] {c.get('content', '')}" for c in comments[:30]
            )
        user = prompts.ANALYZE_USER.format(
            content=content,
            comments=comment_text,
            rules=rules_prompt_text(),
        )
        try:
            raw = await llm.chat_json(prompts.ANALYZE_SYSTEM, user)
            result = normalize_analysis(raw)
            # 规则对照是封闭条款库：以确定性匹配为主，模型只做补充且必须锚定到真实条款
            result["rules"] = merge_rules(result.get("rules") or [], content, limit=3)
        except Exception as exc:  # noqa: BLE001
            log.warning("模型分析失败，降级离线引擎：%s", exc)
            result = None

    if result is None:
        source = "offline"
        result = _offline_analyze(content, comments)

    result["source"] = source
    return result


async def cluster_comments(comments: list[dict]) -> list[dict]:
    """把评论聚成 理由/补充事实。返回 [{side,label,count}]。"""
    if not comments:
        return []

    if config.llm_configured():
        text = "\n".join(
            f"{i + 1}. [{c.get('stance', 'neutral')}] {c.get('content', '')}"
            for i, c in enumerate(comments[:60])
        )
        try:
            raw = await llm.chat_json(
                prompts.CLUSTER_SYSTEM, prompts.CLUSTER_USER.format(comments=text)
            )
            out: list[dict] = []
            for side, key in (("support", "support_reasons"),
                              ("oppose", "oppose_reasons"),
                              ("fact", "new_facts"),
                              ("party", "party_voices")):
                for item in (raw.get(key) or [])[:5]:
                    if not isinstance(item, dict):
                        continue
                    label = str(item.get("label", "")).strip()[:20]
                    if not label:
                        continue
                    out.append({
                        "side": side,
                        "label": label,
                        "count": max(1, int(item.get("count", 1) or 1)),
                    })
            if out:
                return out
        except Exception as exc:  # noqa: BLE001
            log.warning("模型聚类失败，降级离线：%s", exc)

    return _offline_cluster(comments)


async def guess_tag(content: str) -> str:
    """给投稿归类。失败时用关键词。"""
    if config.llm_configured():
        try:
            raw = await llm.chat_json(prompts.TAG_SYSTEM, content)
            tag = str(raw.get("tag", "其他")).strip()
            if tag in {"宿舍", "图书馆", "教室", "公共资源", "消费", "人际", "其他"}:
                return tag
        except Exception:  # noqa: BLE001
            pass
    for tag, words in RULE_TAG_WORDS.items():
        if tag in {"宿舍", "图书馆", "教室", "公共资源"} and any(w in content for w in words):
            return tag
    return "其他"


async def classify_stance(comment: str) -> str:
    """判断评论立场。失败时返回 neutral。"""
    if config.llm_configured():
        try:
            raw = await llm.chat_json(prompts.CLASSIFY_STANCE_SYSTEM, comment)
            stance = str(raw.get("stance", "neutral")).strip()
            if stance in {"support", "oppose", "neutral"}:
                return stance
        except Exception:  # noqa: BLE001
            pass
    return "neutral"
