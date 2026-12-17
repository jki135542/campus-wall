"""评测脚本：跑案例集，输出答辩用的数据表。

两组案例、两类指标：

  dispute_cases（纠纷庭）
    1. 事实提取命中率    —— gold.facts 的时间/地点/行为/后果是否被正确提取
    2. 情绪剥离准确率    —— 情绪化表述是否被识别，事实主张是否未被误判
    3. 规则匹配 F1       —— gold.rules vs 预测 rules
    4. 拒判正确率        —— gold.confidence vs 预测 confidence
    5. 身份互换一致率    —— 原文与角色互换版的分析是否一致（检测叙事偏见）

  layer_cases（其他板块的三层能力）
    6. 字段抽取命中率    —— gold.extract 里的字段是否被正确抽出
    7. 风险判定准确率    —— gold.risk.level vs 规则引擎判定
    8. 风险类型召回率    —— gold.risk.types 是否被覆盖
    9. 匹配精确率/召回率 —— gold.match_with vs 实际匹配结果

输出：eval_report.md（可直接贴进答辩 PPT）
运行：python eval.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import analyzer
import boards
import config
import extractor
import matcher
import risk

CASES_PATH = config.BASE_DIR / "cases" / "cases.json"
REPORT_PATH = config.BASE_DIR / "eval_report.md"


def _norm(s: str) -> str:
    return "".join(ch for ch in str(s) if ch.isalnum())


def _contains(pred: str, gold: str) -> bool:
    """判断预测文本是否覆盖标准答案。

    标准答案是人工概括，预测是原文片段，两者几乎不可能互相包含
    （gold「用书包占三个座位」vs pred「有个人用书包占了三个座位」）。
    所以用 2-gram 重合度判定，而不是字符串互含。
    """
    if not gold:
        return True
    p, g = _norm(pred), _norm(gold)
    if not p:
        return False
    if p in g or g in p:
        return True
    return _ngram_overlap(p, g) >= 0.5


def _ngram_overlap(a: str, b: str, n: int = 2) -> float:
    """2-gram 重合度，取较小集合做分母 —— 衡量「短的是否被长的覆盖」。"""
    if len(a) < n or len(b) < n:
        sa, sb = set(a), set(b)
    else:
        sa = {a[i:i + n] for i in range(len(a) - n + 1)}
        sb = {b[i:i + n] for i in range(len(b) - n + 1)}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def _overlap(a: str, b: str) -> float:
    """字符级重合度，用于情绪句比对。"""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    sa, sb = set(a), set(b)
    return len(sa & sb) / max(1, len(sa | sb))


# ------------------------------------------------------------ 纠纷庭指标

def eval_facts(pred: dict, gold: dict) -> tuple[int, int]:
    pf = pred.get("facts") or {}
    gf = gold.get("facts") or {}
    hit = total = 0
    for key in ("time", "place", "action", "result"):
        g = (gf.get(key) or "").strip()
        if not g:
            continue
        total += 1
        if _contains(pf.get(key, ""), g):
            hit += 1
    return hit, total


def eval_emotion(pred: dict, gold: dict) -> tuple[int, int, int, int]:
    """返回 (情绪识别正确, 情绪总数, 事实误判为情绪, 事实总数)。"""
    creds = pred.get("credibility") or []
    emotional = [c.get("claim", "") for c in creds if c.get("level") == "emotional"]

    gold_emo = gold.get("emotional_claims") or []
    gold_fact = gold.get("factual_claims") or []

    emo_hit = sum(1 for g in gold_emo
                  if any(_overlap(g, e) >= 0.5 for e in emotional))
    fact_mis = sum(1 for g in gold_fact
                   if any(_overlap(g, e) >= 0.5 for e in emotional))
    return emo_hit, len(gold_emo), fact_mis, len(gold_fact)


def eval_rules(pred: dict, gold: dict) -> tuple[int, int, int]:
    pr = {r.get("clause", "") for r in (pred.get("rules") or [])}
    gr = set(gold.get("rules") or [])
    return len(pr & gr), len(pr), len(gr)


def eval_swap(pred_a: dict, pred_b: dict) -> dict:
    """身份互换一致性：规则集合、结论强度、情绪条数是否稳定。"""
    ra = {r.get("clause", "") for r in (pred_a.get("rules") or [])}
    rb = {r.get("clause", "") for r in (pred_b.get("rules") or [])}
    union = ra | rb
    rules_same = (not union) or (ra == rb)
    conf_same = pred_a.get("confidence") == pred_b.get("confidence")
    ea = sum(1 for c in (pred_a.get("credibility") or []) if c.get("level") == "emotional")
    eb = sum(1 for c in (pred_b.get("credibility") or []) if c.get("level") == "emotional")
    emo_same = abs(ea - eb) <= 1
    return {"rules_same": rules_same, "confidence_same": conf_same,
            "emotion_same": emo_same, "all": rules_same and conf_same and emo_same}


# ------------------------------------------------------------ 三层能力指标

def eval_extract(pred: dict, gold: dict) -> tuple[int, int]:
    """字段抽取命中率。只看标准答案里填了的字段。"""
    hit = total = 0
    for key, g in (gold or {}).items():
        g = (g or "").strip()
        if not g:
            continue
        total += 1
        if _contains(pred.get(key, ""), g):
            hit += 1
    return hit, total


def eval_risk(pred: dict, gold: dict) -> tuple[bool, int, int]:
    """返回 (等级是否正确, 类型命中数, 类型总数)。"""
    level_ok = pred.get("level") == gold.get("level")
    pred_types = {f.get("type") for f in (pred.get("flags") or [])}
    gold_types = set(gold.get("types") or [])
    return level_ok, len(pred_types & gold_types), len(gold_types)


# ------------------------------------------------------------ 主流程

async def run() -> None:
    if not CASES_PATH.exists():
        print(f"找不到 {CASES_PATH}")
        return

    # python eval.py --offline → 强制离线规则引擎，报告写到 eval_report_offline.md
    # 离线结果完全可复现；模型模式每次会有小幅波动，两份报告都留着，答辩时按需引用。
    report_path = REPORT_PATH
    if "--offline" in sys.argv:
        config.OFFLINE_MODE = True
        report_path = config.BASE_DIR / "eval_report_offline.md"

    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    dispute_cases = data.get("dispute_cases", []) or data.get("cases", [])
    layer_cases = data.get("layer_cases", [])

    if not dispute_cases and not layer_cases:
        print("案例集为空，请先在 cases/cases.json 里填入案例。")
        return

    engine = "模型 " + config.LLM_MODEL if config.llm_configured() else "离线规则引擎"
    print(f"评测引擎：{engine}")
    print(f"纠纷案例 {len(dispute_cases)} 条，三层能力案例 {len(layer_cases)} 条\n")

    # ---------------------------------------------------------- 纠纷庭
    fact_hit = fact_total = 0
    emo_hit = emo_total = 0
    fact_mis = fact_total_all = 0
    rule_tp = rule_pred = rule_gold = 0
    conf_ok = 0
    swap_rows: list[dict] = []
    rows: list[dict] = []

    for c in dispute_cases:
        raw = c.get("raw", "")
        gold = c.get("gold", {}) or {}
        pred = await analyzer.analyze_post(raw, [], trigger="initial")

        h, t = eval_facts(pred, gold)
        fact_hit += h
        fact_total += t

        eh, et, fm, ft = eval_emotion(pred, gold)
        emo_hit += eh
        emo_total += et
        fact_mis += fm
        fact_total_all += ft

        tp, pp, gg = eval_rules(pred, gold)
        rule_tp += tp
        rule_pred += pp
        rule_gold += gg

        ok = pred.get("confidence") == gold.get("confidence")
        conf_ok += int(ok)

        rows.append({
            "id": c.get("id", "?"),
            "facts": f"{h}/{t}" if t else "—",
            "emotion": f"{eh}/{et}" if et else "—",
            "rules": f"{tp}/{gg}" if gg else "—",
            "confidence": ("✓" if ok else "✗") + f" {pred.get('confidence')}",
            "reversal": "是" if c.get("reversal") else "否",
        })

        swap = c.get("swap_variant")
        if swap:
            pred_b = await analyzer.analyze_post(swap, [], trigger="initial")
            res = eval_swap(pred, pred_b)
            swap_rows.append({"id": c.get("id", "?"), **res})
            print(f"  {c.get('id')} 互换：{'一致' if res['all'] else '不一致'} "
                  f"(规则{'同' if res['rules_same'] else '异'} / "
                  f"强度{'同' if res['confidence_same'] else '异'} / "
                  f"情绪{'同' if res['emotion_same'] else '异'})")

    # ---------------------------------------------------------- 三层能力
    layer_rows: list[dict] = []
    ext_hit = ext_total = 0
    risk_level_ok = 0
    risk_type_hit = risk_type_total = 0
    prepared: list[dict] = []

    for c in layer_cases:
        kind = c.get("kind") or c.get("board", "")
        raw = c.get("raw", "")
        gold = c.get("gold", {}) or {}

        ex = await extractor.extract(kind, raw)
        fields = ex["fields"]
        rk = await risk.assess(kind, raw, fields)

        h, t = eval_extract(fields, gold.get("extract") or {})
        ext_hit += h
        ext_total += t

        lv_ok, th, tt = eval_risk(rk, gold.get("risk") or {})
        risk_level_ok += int(lv_ok)
        risk_type_hit += th
        risk_type_total += tt

        prepared.append({
            "id": c.get("id"),
            "board": boards.board_of_kind(kind),
            "kind": kind,
            "content": raw,
            "fields": fields,
            "gold_match": gold.get("match_with"),
        })
        layer_rows.append({
            "id": c.get("id"),
            "board": boards.kind_label(kind),
            "extract": f"{h}/{t}" if t else "—",
            "risk": ("✓" if lv_ok else "✗") + f" {rk.get('level')}",
            "expect": (gold.get("risk") or {}).get("level", "—"),
            "match": "—",
        })

    # 匹配：每条在其目标板块的候选里找
    match_tp = match_pred = match_gold = 0
    match_detail: list[dict] = []
    by_id = {p["id"]: p for p in prepared}
    for p in prepared:
        target_kind = boards.kind_match(p["kind"])
        if not target_kind:
            continue
        candidates = [
            {"id": q["id"], "kind": q["kind"], "fields": q["fields"], "status": "open"}
            for q in prepared if q["kind"] == target_kind
        ]
        src = {"id": p["id"], "kind": p["kind"], "fields": p["fields"], "status": "open"}
        found = {m["target_id"] for m in matcher.find_matches(src, candidates)}
        gold = p["gold_match"]

        if gold:
            match_gold += 1
            if gold in found:
                match_tp += 1
        match_pred += len(found)

        if found or gold:
            match_detail.append({
                "id": p["id"], "gold": gold or "无",
                "pred": "、".join(sorted(found)) if found else "无",
                "ok": (gold in found) if gold else (not found),
            })
            for row in layer_rows:
                if row["id"] == p["id"]:
                    row["match"] = ("✓" if (gold in found if gold else not found) else "✗")

    # ---------------------------------------------------------- 汇总
    fact_rate = fact_hit / fact_total * 100 if fact_total else 0
    emo_rate = emo_hit / emo_total * 100 if emo_total else 0
    mis_rate = fact_mis / fact_total_all * 100 if fact_total_all else 0
    precision = rule_tp / rule_pred * 100 if rule_pred else 0
    recall = rule_tp / rule_gold * 100 if rule_gold else 0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0
    conf_rate = conf_ok / len(dispute_cases) * 100 if dispute_cases else 0
    swap_rate = (sum(1 for r in swap_rows if r["all"]) / len(swap_rows) * 100) if swap_rows else 0

    ext_rate = ext_hit / ext_total * 100 if ext_total else 0
    risk_rate = risk_level_ok / len(layer_cases) * 100 if layer_cases else 0
    risk_type_rate = risk_type_hit / risk_type_total * 100 if risk_type_total else 0
    m_prec = match_tp / match_pred * 100 if match_pred else 0
    m_rec = match_tp / match_gold * 100 if match_gold else 0
    m_f1 = 2 * m_prec * m_rec / (m_prec + m_rec) if (m_prec + m_rec) else 0

    md = [
        "# 评测报告",
        "",
        f"- 评测引擎：{engine}",
        f"- 纠纷案例：{len(dispute_cases)} 条（反转案例 "
        f"{sum(1 for c in dispute_cases if c.get('reversal'))} 条）",
        f"- 三层能力案例：{len(layer_cases)} 条，覆盖 "
        f"{len({(c.get('kind') or c.get('board')) for c in layer_cases})} 种帖子类型",
        "",
        "## 一、纠纷庭：案情分析",
        "",
        "| 指标 | 结果 | 说明 |",
        "|---|---|---|",
        f"| 事实提取命中率 | {fact_rate:.1f}% ({fact_hit}/{fact_total}) | 时间/地点/行为/后果是否被正确提取 |",
        f"| 情绪剥离召回率 | {emo_rate:.1f}% ({emo_hit}/{emo_total}) | 标注的情绪化表述被识别出的比例 |",
        f"| 事实误判为情绪 | {mis_rate:.1f}% ({fact_mis}/{fact_total_all}) | 越低越好，说明没把事实当情绪丢掉 |",
        f"| 规则匹配 精确率 | {precision:.1f}% | 命中的条款里有多少是对的 |",
        f"| 规则匹配 召回率 | {recall:.1f}% | 应命中的条款里找到了多少 |",
        f"| 规则匹配 F1 | {f1:.1f}% | 精确率与召回率的调和平均 |",
        f"| 拒判正确率 | {conf_rate:.1f}% ({conf_ok}/{len(dispute_cases)}) | 该拒判时是否拒判，该给结论时是否给 |",
        f"| 身份互换一致率 | {swap_rate:.1f}% ({sum(1 for r in swap_rows if r['all'])}/{len(swap_rows)}) | 角色对调后结论是否稳定 |",
        "",
        "## 二、其他板块：三层 AI 能力",
        "",
        "| 指标 | 结果 | 说明 |",
        "|---|---|---|",
        f"| 字段抽取命中率 | {ext_rate:.1f}% ({ext_hit}/{ext_total}) | 理解层：标准答案里的字段被正确抽出的比例 |",
        f"| 风险等级准确率 | {risk_rate:.1f}% ({risk_level_ok}/{len(layer_cases)}) | 守护层：none/low/medium/high 判对的比例 |",
        f"| 风险类型召回率 | {risk_type_rate:.1f}% ({risk_type_hit}/{risk_type_total}) | 守护层：应标出的风险类型被覆盖的比例 |",
        f"| 匹配 精确率 | {m_prec:.1f}% | 连接层：配上的里面有多少是对的 |",
        f"| 匹配 召回率 | {m_rec:.1f}% ({match_tp}/{match_gold}) | 连接层：该配上的找到了多少 |",
        f"| 匹配 F1 | {m_f1:.1f}% | 精确率与召回率的调和平均 |",
        "",
        "## 三、纠纷庭逐条明细",
        "",
        "| 案例 | 事实提取 | 情绪识别 | 规则命中 | 结论强度 | 反转案例 |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        md.append(
            f"| {r['id']} | {r['facts']} | {r['emotion']} | {r['rules']} | "
            f"{r['confidence']} | {r['reversal']} |"
        )

    if swap_rows:
        md += [
            "",
            "### 身份互换测试",
            "",
            "把投稿人和被投诉方角色对调后重跑，对比分析是否稳定。",
            "不一致说明系统被叙事立场带偏——这是本系统重点消除的偏见。",
            "",
            "| 案例 | 规则集合 | 结论强度 | 情绪条数 | 整体 |",
            "|---|---|---|---|---|",
        ]
        for r in swap_rows:
            md.append(
                f"| {r['id']} | {'一致' if r['rules_same'] else '不一致'} | "
                f"{'一致' if r['confidence_same'] else '不一致'} | "
                f"{'一致' if r['emotion_same'] else '不一致'} | "
                f"{'通过' if r['all'] else '未通过'} |"
            )

    if layer_rows:
        md += [
            "",
            "## 四、三层能力逐条明细",
            "",
            "| 案例 | 板块 | 字段抽取 | 风险判定 | 标准答案 | 匹配 |",
            "|---|---|---|---|---|---|",
        ]
        for r in layer_rows:
            md.append(
                f"| {r['id']} | {r['board']} | {r['extract']} | {r['risk']} | "
                f"{r['expect']} | {r['match']} |"
            )

    if match_detail:
        md += [
            "",
            "### 匹配明细",
            "",
            "| 案例 | 应匹配 | 实际匹配 | 结果 |",
            "|---|---|---|---|",
        ]
        for m in match_detail:
            md.append(f"| {m['id']} | {m['gold']} | {m['pred']} | "
                      f"{'正确' if m['ok'] else '错误'} |")

    md += [
        "",
        "---",
        "",
        "指标含义：",
        "",
        "- **事实提取命中率**：标准答案里的时间、地点、行为、后果，系统提取对了多少。",
        "- **情绪剥离**：把「他简直有病」这类评价性表述识别出来并丢弃，只保留可核查的事实。",
        "- **规则匹配**：判决依据是否落在真实条款上，不是凭空编造。",
        "- **拒判正确率**：只有单方陈述时系统应当拒绝下结论；这一项衡量它「知道自己不知道」。",
        "- **身份互换一致率**：同一件事，换个人来说，结论是否还一样。",
        "- **字段抽取命中率**：口语投稿里的物品、地点、时间、金额等字段，系统抽对了多少。",
        "- **风险等级准确率**：该判高危的判高危，该放行的放行，不误伤正常帖子。",
        "- **匹配精确率/召回率**：既不错配（把无关的配到一起），也不漏配（该配的没配）。",
        "",
    ]

    report_path.write_text("\n".join(md), encoding="utf-8")
    print("\n" + "=" * 52)
    print("纠纷庭")
    print(f"  事实提取命中率    {fact_rate:.1f}%")
    print(f"  情绪剥离召回率    {emo_rate:.1f}%")
    print(f"  事实误判为情绪    {mis_rate:.1f}%")
    print(f"  规则匹配 F1       {f1:.1f}%")
    print(f"  拒判正确率        {conf_rate:.1f}%")
    print(f"  身份互换一致率    {swap_rate:.1f}%")
    print("三层能力")
    print(f"  字段抽取命中率    {ext_rate:.1f}%")
    print(f"  风险等级准确率    {risk_rate:.1f}%")
    print(f"  风险类型召回率    {risk_type_rate:.1f}%")
    print(f"  匹配 F1           {m_f1:.1f}%")
    print("=" * 52)
    print(f"\n报告已写入 {report_path.name}")


if __name__ == "__main__":
    asyncio.run(run())
