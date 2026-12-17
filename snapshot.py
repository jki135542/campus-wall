"""导出静态快照：把当前数据库渲染成一个自包含 HTML。

用途：
  1. 视觉验证 —— 无需浏览器自动化即可检查排版
  2. 答辩兜底 —— 服务器/网络出问题时，直接打开这个文件演示

输出：dist/snapshot.html（CSS 内联，无外部请求；数据已烘焙进页面）
运行：python snapshot.py [服务地址]
"""
from __future__ import annotations

import html
import json
import re
import sys
import urllib.request
from pathlib import Path

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "dist"
OUT_DIR.mkdir(exist_ok=True)

LEVEL_LABEL = {"verified": "有佐证", "unilateral": "单方陈述", "emotional": "情绪化"}
SCORE_LABEL = {"clarity": "叙述清晰度", "evidence": "佐证强度",
               "impact": "影响程度", "malice": "主观恶意"}
STANCE_LABEL = {"support": "支持", "oppose": "反对", "fact": "补充事实", "neutral": "留言"}
TRIGGER_LABEL = {"initial": "首次分析", "auto_fact": "评论区出现补充事实，自动重分析",
                 "manual": "手动触发重分析"}
RISK_LABEL = {"high": "高风险", "medium": "需要留意", "low": "轻微提示"}


def get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def e(s) -> str:
    return html.escape("" if s is None else str(s))


def lines(text) -> list[str]:
    if not text:
        return []
    return [re.sub(r"^[·•\-*\s]+", "", l).strip()
            for l in str(text).split("\n") if l.strip()]


def icon(name: str) -> str:
    return f'<svg class="icon" aria-hidden="true"><use href="#i-{name}"/></svg>'


def block(no: str, title: str, note: str, body: str) -> str:
    note_html = f'<span class="block__note">{e(note)}</span>' if note else ""
    return (
        f'<section class="block"><div class="block__head">'
        f'<span class="block__no">{no}</span>'
        f'<h3 class="block__title">{e(title)}</h3>{note_html}</div>{body}</section>'
    )


# ------------------------------------------------------------ 纠纷庭渲染

def render_facts(a: dict) -> str:
    f = a.get("facts") or {}
    summary = f'<p class="summary-line">{e(f.get("summary"))}</p>' if f.get("summary") else ""
    rows = [("时间", f.get("time")), ("地点", f.get("place")),
            ("行为", f.get("action")), ("后果", f.get("result"))]
    dd = "".join(f"<dt>{k}</dt><dd>{e(v or '')}</dd>" for k, v in rows)
    return summary + f'<dl class="facts">{dd}</dl>'


def render_cred(a: dict) -> str:
    items = a.get("credibility") or []
    if not items:
        return '<p class="empty-note">未能从投稿中提取出可核查的主张。</p>'
    body = ""
    for c in items:
        lv = c.get("level") if c.get("level") in LEVEL_LABEL else "unilateral"
        note = f'<p class="cred__note">{e(c.get("note"))}</p>' if c.get("note") else ""
        body += (
            f'<div class="cred__item">'
            f'<span class="level level--{lv}"><span class="level__dot"></span>{LEVEL_LABEL[lv]}</span>'
            f'<div><p class="cred__claim">{e(c.get("claim"))}</p>{note}</div></div>'
        )
    legend = "".join(
        f'<span class="level level--{lv}"><span class="level__dot"></span>{lb}</span>'
        for lv, lb in LEVEL_LABEL.items()
    )
    return f'<div class="cred">{body}</div><div class="legend">{legend}</div>'


def render_rules(a: dict) -> str:
    rules = a.get("rules") or []
    if not rules:
        return '<p class="empty-note">规则库中无明确可对照的条款，该情形属同学间协商范畴。</p>'
    out = ""
    for r in rules:
        content = f'<p class="rule__content">{e(r.get("content"))}</p>' if r.get("content") else ""
        reason = f'<p class="rule__reason">关联原因：{e(r.get("reason"))}</p>' if r.get("reason") else ""
        out += (
            f'<div class="rule"><p class="rule__clause">{icon("scale")}{e(r.get("clause"))}</p>'
            f'{content}{reason}</div>'
        )
    return out


def render_other(a: dict) -> str:
    ls = lines(a.get("other_side"))
    if not ls:
        return '<p class="empty-note">暂无对方视角的合理推测。</p>'
    items = "".join(f"<li>{e(l)}</li>" for l in ls)
    return (f'<ul class="otherside">{items}</ul>'
            '<p class="caveat">以上为系统基于常见情形的推测，并非对方实际说法，'
            '仅用于提醒存在另一种可能。</p>')


def render_conclusion(a: dict) -> str:
    if a.get("confidence") == "sufficient" and a.get("conclusion"):
        return f'<p class="conclusion">{e(a.get("conclusion"))}</p>'
    needs = lines(a.get("need_more"))
    ul = "".join(f"<li>{e(n)}</li>" for n in needs) if needs else \
        '<li>当前仅有单方陈述，缺少可核查的佐证。</li>'
    return (f'<div class="refusal"><p class="refusal__title">信息不足，暂不作判断</p>'
            f'<ul>{ul}</ul></div>')


def render_scores(a: dict) -> str:
    s = a.get("scores") or {}
    if not any(k in s for k in SCORE_LABEL):
        return ""
    out = ""
    for k, lb in SCORE_LABEL.items():
        v = max(0, min(5, int(s.get(k) or 0)))
        out += (
            f'<div class="score"><span class="score__label">{lb}</span>'
            f'<div class="score__bar"><div class="score__fill" style="width:{v * 20}%"></div></div>'
            f'<span class="score__val">{v} / 5</span></div>'
        )
    return f'<div class="scores">{out}</div>'


def render_analysis(a: dict, versions: list[dict]) -> str:
    ver_bar = ""
    if len(versions) > 1:
        btns = "".join(
            f'<span class="ver-btn{" ver-btn--on" if v["version"] == a["version"] else ""}">'
            f'v{v["version"]}</span>' for v in versions
        )
        ver_bar = (
            f'<div class="versions"><span class="versions__label">分析版本</span>{btns}'
            f'<span class="versions__hint">{e(TRIGGER_LABEL.get(a.get("trigger"), ""))}</span></div>'
        )
    return (
        ver_bar
        + block("01", "事实梳理", "剥离情绪后剩下什么", render_facts(a))
        + block("02", "可信度分级", "哪些有佐证，哪些只是说说", render_cred(a))
        + block("03", "规则对照", "有没有明确条款", render_rules(a))
        + block("04", "对方视角", "被遮住的另一半", render_other(a))
        + block("05", "结论",
                "条件句，非认定" if a.get("confidence") == "sufficient" else "信息不足",
                render_conclusion(a) + render_scores(a))
    )


def render_vote(v: dict) -> str:
    total = v["support"] + v["oppose"]
    pct = round(v["support"] / total * 100) if total else 0
    return (
        '<section class="block"><div class="block__head">'
        '<span class="block__no">06</span><h3 class="block__title">你站哪边</h3>'
        '<span class="block__note">可随时改票</span></div>'
        '<div class="vote">'
        f'<span class="vote__btn vote__btn--support">{icon("thumbs-up")}'
        f'<span>支持投稿人</span><span class="vote__count">{v["support"]}</span></span>'
        f'<span class="vote__btn vote__btn--oppose">{icon("thumbs-down")}'
        f'<span>不支持</span><span class="vote__count">{v["oppose"]}</span></span></div>'
        f'<div class="vote__result"><span>{pct}% 支持</span>'
        f'<div class="vote__track"><div class="vote__fill" style="width:{pct}%"></div></div>'
        f'<span>共 {total} 票</span></div></section>'
    )


def render_clusters(cs: list[dict]) -> str:
    if not cs:
        return ""
    groups = [("fact", "评论区补充的事实"), ("support", "支持方主要理由"),
              ("oppose", "反对方主要理由")]
    out = '<div class="clusters">'
    for side, title in groups:
        items = [c for c in cs if c["side"] == side]
        if not items:
            continue
        out += f'<div class="cluster-group"><p class="cluster-group__title">{title}</p>'
        for c in items:
            out += (f'<div class="cluster-chip cluster-chip--{side}">'
                    f'<span>{e(c["label"])}</span>'
                    f'<span class="cluster-chip__count">{c["count"]} 条</span></div>')
        out += "</div>"
    return out + "</div>"


def render_comments(comments: list[dict]) -> str:
    if not comments:
        return '<p class="empty-note">还没有评论。</p>'
    out = '<div class="comment-list">'
    for c in comments:
        st = c["stance"] if c["stance"] in STANCE_LABEL else "neutral"
        out += (
            f'<article class="comment"><div class="comment__head">'
            f'<span class="stance-mark stance-mark--{st}">{STANCE_LABEL[st]}</span>'
            f'<span>{e(c["created_at"][:16].replace("T", " "))}</span></div>'
            f'<p class="comment__body">{e(c["content"])}</p></article>'
        )
    return out + "</div>"


# ------------------------------------------------------------ 其他板块渲染

def render_fields_card(post: dict, kind_map: dict) -> str:
    schema = (kind_map.get(post.get("kind")) or {}).get("fields") or []
    if not schema:
        return ""
    fields = post.get("fields") or {}
    rows = ""
    for spec in schema:
        val = fields.get(spec["key"])
        if val:
            rows += f'<dt>{e(spec["label"])}</dt><dd>{e(val)}</dd>'
        else:
            rows += f'<dt>{e(spec["label"])}</dt><dd class="is-empty">未提及</dd>'
    return block("01", "关键信息", "从正文自动提取", f'<dl class="fields-grid">{rows}</dl>')


def render_risk_card(risk: dict) -> str:
    if not risk or risk.get("level") in (None, "none") or not (risk.get("flags") or []):
        return ""
    flags = ""
    for f in risk["flags"]:
        hits = ""
        if f.get("hits"):
            hits = ('<ul class="risk__hits">'
                    + "".join(f'<li>原文：「{e(h)}」</li>' for h in f["hits"])
                    + "</ul>")
        flags += (
            f'<div class="risk__flag">'
            f'<p class="risk__flag-title">{e(f.get("title"))}</p>'
            f'<p class="risk__flag-detail">{e(f.get("detail"))}</p>'
            f'<p class="risk__flag-advice">{icon("shield")} {e(f.get("advice"))}</p>'
            f'{hits}</div>'
        )
    body = (f'<div class="risk risk--{e(risk["level"])}">'
            f'<p class="risk__head">{icon("alert")}{e(RISK_LABEL.get(risk["level"], "提示"))}</p>'
            f'{flags}</div>')
    return block("02", "风险提示", RISK_LABEL.get(risk["level"], ""), body)


def render_match_card(matches: list[dict], kind_map: dict) -> str:
    if not matches:
        return ""
    items = ""
    for m in matches:
        reasons = "".join(f"<li>{e(r)}</li>" for r in (m.get("reasons") or []))
        excerpt = str(m.get("t_content") or "")[:70]
        tk = m.get("t_kind") or ""
        tdef = kind_map.get(tk) or {}
        items += (
            f'<article class="match"><div class="match__head">'
            f'<span class="tag tag--{e(tdef.get("color", "ink"))}">{e(tdef.get("label", tk))}</span>'
            f'<span class="match__score">{m["score"]} 分</span></div>'
            f'<p class="match__title">{e(m.get("t_title") or excerpt[:20])}</p>'
            f'<p class="match__excerpt">{e(excerpt)}…</p>'
            f'<ul class="match__reasons">{reasons}</ul></article>'
        )
    body = (f'<div class="match-list">{items}</div>'
            '<p class="caveat">匹配由系统按关键信息自动比对得出，仅作提示。请自行核实后再联系。</p>')
    return block("03", "可能配对", f"{len(matches)} 条", body)


# ------------------------------------------------------------ 列表渲染

def render_entry(p: dict, kind_map: dict) -> str:
    kdef = kind_map.get(p.get("kind")) or {}
    schema = kdef.get("fields") or []
    fields = p.get("fields") or {}
    dispute = p["board"] == "dispute"
    a = p.get("analysis") or {}
    v = p.get("votes") or {"support": 0, "oppose": 0}
    total = v["support"] + v["oppose"]
    pct = round(v["support"] / total * 100) if total else 0
    ver = a.get("version", 1)
    summary = (a.get("facts") or {}).get("summary")
    conf = a.get("confidence", "insufficient")
    risk = p.get("risk") or {}

    chips = "".join(
        f'<span class="field-chip"><span class="field-chip__label">{e(s["label"])}</span>'
        f'<span class="field-chip__value">{e(fields[s["key"]])}</span></span>'
        for s in schema if fields.get(s["key"])
    )

    badges = ""
    if p.get("status") == "closed":
        badges += '<span class="badge badge--closed">已完结</span>'
    if dispute:
        badges += f'<span class="ver-badge{" ver-badge--multi" if ver > 1 else ""}">v{ver}</span>'
    if p.get("match_count", 0) > 0:
        badges += (f'<span class="badge badge--match">{icon("link")}'
                   f'{p["match_count"]} 条配对</span>')
    if risk.get("level") in ("high", "medium"):
        badges += (f'<span class="badge badge--risk-{e(risk["level"])}">{icon("alert")}'
                   f'{e(RISK_LABEL.get(risk["level"], ""))}</span>')

    if dispute:
        foot = (
            f'<span class="meta-item">{icon("message")}{p["comment_count"]} 条评论</span>'
            f'<span class="meta-item">'
            + (icon("info") + "可给出条件结论" if conf == "sufficient"
               else icon("shield") + "信息不足，暂不判断")
            + '</span>'
            f'<span class="votebar" style="margin-left:auto">'
            f'<span>{v["support"]} 支</span>'
            f'<span class="votebar__track"><span class="votebar__fill" style="width:{pct}%"></span></span>'
            f'<span>{v["oppose"]} 反</span></span>'
        )
    else:
        foot = f'<span class="meta-item">{icon("message")}{p["comment_count"]} 条评论</span>'
        if p.get("has_contact"):
            foot += (f'<span class="meta-item" style="margin-left:auto">'
                     f'{icon("eye")}留了联系方式</span>')

    return (
        f'<article class="entry{" entry--closed" if p.get("status") == "closed" else ""}">'
        f'<div class="entry__head">'
        f'<span class="tag tag--{e(p.get("kind_color") or "ink")}">{e(p.get("kind_label") or p["board_name"])}</span>'
        f'{badges}'
        f'<span class="entry__time">{e(p["created_at"][:16].replace("T", " "))}</span></div>'
        + (f'<h3 class="entry__title">{e(p["title"])}</h3>' if p.get("title") else "")
        + f'<p class="entry__content">{e(p["content"])}</p>'
        + (f'<div class="entry__fields">{chips}</div>' if chips else "")
        + (f'<p class="entry__summary">{e(summary)}</p>' if dispute and summary else "")
        + f'<div class="entry__foot">{foot}</div></article>'
    )


def render_detail(post_id: int, kind_map: dict) -> str:
    d = get(f"/api/posts/{post_id}")
    post = d["post"]
    dispute = post["board"] == "dispute"
    versions = d.get("analyses") or []
    cur = versions[0] if versions else None
    latest = versions[0]["version"] if versions else 1

    head = (
        f'<div class="dossier__head"><div class="dossier__kicker">'
        f'<span class="tag tag--{e(post.get("kind_color") or "ink")}">{e(post.get("kind_label") or post["board_name"])}</span>'
        + ('<span class="badge badge--closed">已完结</span>'
           if post.get("status") == "closed" else "")
        + f'<span class="mono" style="font-size:12px;color:var(--ink-3)">'
        f'{e(post["created_at"][:16].replace("T", " "))}</span>'
        + (f'<span class="ver-badge{" ver-badge--multi" if latest > 1 else ""}">'
           f'{"已更新至 v" + str(latest) if latest > 1 else "v1"}</span>' if dispute else "")
        + '</div>'
        + (f'<h2 class="entry__title">{e(post["title"])}</h2>' if post.get("title") else "")
        + f'<p class="dossier__content">{e(post["content"])}</p></div>'
    )

    body = ""
    if dispute:
        body = render_analysis(cur, versions) if cur else \
            '<p class="empty-note">该投稿暂无分析结果。</p>'
        if d.get("votes"):
            body += render_vote(d["votes"])
    else:
        body = (render_fields_card(post, kind_map)
                + render_risk_card(post.get("risk") or {})
                + render_match_card(d.get("matches") or [], kind_map))

    no = 7 if dispute else 5
    comments_block = (
        f'<section class="block"><div class="block__head">'
        f'<span class="block__no">0{no}</span><h3 class="block__title">评论区</h3>'
        f'<span class="block__note">{len(d["comments"])} 条</span></div>'
        + (render_clusters(d.get("clusters") or []) if dispute else "")
        + render_comments(d["comments"])
        + "</section>"
    )
    return f'<div class="dossier">{head}{body}{comments_block}</div>'


def main() -> None:
    health = get("/api/health")
    boards = get("/api/boards")
    kind_map: dict[str, dict] = {}
    for b in boards["boards"]:
        for k in b.get("kinds") or []:
            kind_map[k["key"]] = k
    posts = get("/api/posts?limit=50")["posts"]
    css = (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8")

    # 挑三个有代表性的详情：反转改判 / 匹配 / 高风险
    targets: list[tuple[str, int]] = []
    reversal = next((p for p in posts
                     if p["board"] == "dispute"
                     and (p.get("analysis") or {}).get("trigger") == "auto_fact"), None)
    if not reversal:
        reversal = next((p for p in posts
                         if p["board"] == "dispute"
                         and (p.get("analysis") or {}).get("version", 1) > 1), None)
    if reversal:
        targets.append(("纠纷庭 · 反转改判", reversal["id"]))
    matched = next((p for p in posts if p.get("match_count", 0) > 0), None)
    if matched:
        targets.append(("跨帖匹配", matched["id"]))
    risky = next((p for p in posts
                  if (p.get("risk") or {}).get("level") == "high"), None)
    if risky:
        targets.append(("风险识别", risky["id"]))

    details = ""
    for label, pid in targets:
        details += (
            f'<hr style="border:none;border-top:1px solid var(--paper-line);margin:var(--s8) 0">'
            f'<div class="page"><div class="section-head"><h2>{e(label)}</h2>'
            f'<span class="section-head__note">#{pid}</span></div>'
            f'{render_detail(pid, kind_map)}</div>'
        )

    list_html = (
        '<div class="page"><header class="masthead">'
        '<div class="masthead__top"><h1 class="masthead__title">校园墙</h1>'
        f'<span class="masthead__meta">{len(posts)} 条 · 静态快照</span></div>'
        '</header>'
        '<div class="section-head"><h2>全部投稿</h2>'
        f'<span class="section-head__note">{len(posts)} 条</span></div>'
        '<div class="feed">'
        + "".join(render_entry(p, kind_map) for p in posts)
        + "</div></div>"
    )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>校园墙（静态快照）</title>
<style>{css}</style></head>
<body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
<symbol id="i-thumbs-up" viewBox="0 0 24 24"><path d="M7 22V11M7 11l4.2-8.1a1.8 1.8 0 0 1 3.3 1V11h5.2a2 2 0 0 1 2 2.4l-1.4 7A2 2 0 0 1 18.4 22H7M7 11H4a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h3"/></symbol>
<symbol id="i-thumbs-down" viewBox="0 0 24 24"><path d="M17 2v11M17 13l-4.2 8.1a1.8 1.8 0 0 1-3.3-1V13H4.3a2 2 0 0 1-2-2.4l1.4-7A2 2 0 0 1 5.6 2H17M17 13h3a1 1 0 0 0 1-1V3a1 1 0 0 0-1-1h-3"/></symbol>
<symbol id="i-message" viewBox="0 0 24 24"><path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 9 9 0 0 1-4.2-1L3 20.5l1.7-4.4A8.4 8.4 0 0 1 12 3.1a8.4 8.4 0 0 1 9 8.4Z"/></symbol>
<symbol id="i-scale" viewBox="0 0 24 24"><path d="M12 3v18M7 21h10M5 7h14M5 7 2 14a3 3 0 0 0 6 0L5 7ZM19 7l-3 7a3 3 0 0 0 6 0l-3-7Z"/></symbol>
<symbol id="i-info" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/></symbol>
<symbol id="i-shield" viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/></symbol>
<symbol id="i-alert" viewBox="0 0 24 24"><path d="M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/></symbol>
<symbol id="i-link" viewBox="0 0 24 24"><path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/></symbol>
<symbol id="i-eye" viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></symbol>
</defs></svg>
{list_html}
{details}
</body></html>"""

    out = OUT_DIR / "snapshot.html"
    out.write_text(page, encoding="utf-8")
    print(f"已导出 {out}")
    print(f"  投稿 {len(posts)} 条，板块 {health['boards']} 个，规则库 {health['rules']} 条")
    for label, pid in targets:
        print(f"  详情：{label} #{pid}")


if __name__ == "__main__":
    main()
