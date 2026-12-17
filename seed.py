"""内置示例数据，覆盖全部 6 个板块、7 种帖子类型。

用途：
  1. 首次启动后立刻有内容可看，不用先投稿
  2. 答辩现场若网络/模型异常，可用这些案例演示完整流程
  3. 刻意安排了「可匹配对」和「高风险帖」，方便现场演示三层 AI 能力

CASES 里的 board 字段存的是帖子类型（kind）：lost / found / carpool / hangout /
proxy / job / jobseek，板块由 boards.board_of_kind(kind) 推出来。

设计的三组演示点：
  · 寻物 #1 ↔ 招领 #1  物品/地点/时间/特征四项全中 → 高分匹配
  · 招聘 #1 ↔ 求职 #1  岗位与技能对得上
  · 招聘 #2            要求先交培训费 → high 风险
  · 代课 #1            涉及代课 → medium 风险
  · 纠纷 #3            反转案例，评论补充事实后自动改判

所有案例均为虚构示例，已做匿名化处理，不指向任何真实个人。
运行：python seed.py
"""
from __future__ import annotations

import asyncio

import analyzer
import boards
import db
import extractor
import matcher
import risk

CASES = [
    # ------------------------------------------------------------ 纠纷庭
    {
        "board": "dispute",
        "content": "室友每天凌晨一点还在外放打游戏，键盘声特别大。我上个月说过两次，他都说好，第二天照旧。我已经连续一周没睡好，白天上课完全听不进去。",
        "comments": [
            {"content": "支持，睡眠被影响真的很难受", "stance": "support"},
            {"content": "说过两次还不改确实过分", "stance": "support"},
            {"content": "我是隔壁寝室的，这周确实每天都能听到他们寝打游戏的声音", "stance": "fact"},
            {"content": "不过熄灯前打游戏也不违规吧", "stance": "oppose"},
            {"content": "一次都不说直接发帖也不合适", "stance": "oppose"},
        ],
    },
    {
        "board": "dispute",
        "content": "图书馆四楼靠窗那排，有个人用书包占了三个座位，一整天都不来。我下午两点来的时候座位全是空的但都被占了，白跑一趟。",
        "comments": [
            {"content": "占座确实该管，图书馆有规定的", "stance": "support"},
            {"content": "我上次也遇到，只能去别的楼层", "stance": "support"},
            {"content": "可能人家只是去吃饭了，一会儿就回", "stance": "oppose"},
        ],
    },
    {
        # 反转案例：原帖单方陈述，评论里有人补充关键事实
        "board": "dispute",
        "content": "我们宿舍的室友从来不打扫卫生，垃圾堆在门口一周都不倒，整个屋子都是味道，跟他说了还嫌我事多。真的忍不下去了。",
        "comments": [
            {"content": "卫生问题确实该说清楚", "stance": "support"},
            {"content": "我是隔壁的，确实闻到过味道", "stance": "support"},
            {"content": "其实值日表是排好的，他这周轮休", "stance": "fact"},
            {"content": "补充一下：上上周是他倒的垃圾，那次倒了满满两大袋", "stance": "fact"},
            {"content": "而且他自己买了个垃圾桶放阳台，垃圾并没有堆门口", "stance": "fact"},
        ],
    },

    # ------------------------------------------------------- 寻物 / 招领
    {
        "board": "lost",
        "content": "上周四下午在图书馆三楼靠窗座位丢了一个黑色保温杯，杯身有刮痕，贴了一张猫贴纸。捡到的同学麻烦联系我，必有重谢。",
        "contact": "wx_lostcup01",
    },
    {
        "board": "found",
        "content": "上周四下午在图书馆三楼捡到一个保温杯，黑色，杯身有刮痕。已交到图书馆一楼服务台，失主可以去认领。",
        "contact": "wx_foundcup01",
    },
    {
        "board": "lost",
        "content": "今天中午在二食堂丢了耳机仓，白色，左右耳都在里面，只剩充电仓。有捡到的同学请联系。",
        "contact": "wx_lostear02",
    },
    {
        "board": "found",
        "content": "今天中午在一食堂二楼捡到一副蓝牙耳机，白色，盒子背面有划痕。已交到一楼服务台。",
        "contact": "wx_foundear02",
    },

    # ------------------------------------------------------------- 拼车
    {
        "board": "carpool",
        "content": "本周五下午五点从学校东门去高铁站，已有两人，还差两位，AA 车费大概人均二十。",
        "contact": "wx_carpool01",
    },
    {
        "board": "carpool",
        "content": "周五下午从东门到高铁站，还差一个人，AA 车费人均二十左右，有一起的私我。",
        "contact": "wx_carpool02",
    },
    {
        "board": "carpool",
        "content": "本周五晚上十一点从学校东门去郊区，位置到时候说，就我一个人，求同行。",
        "contact": "wx_carpool03",
    },

    # ---------------------------------------------------------- 约玩组局
    {
        "board": "hangout",
        "content": "这周六下午两点打羽毛球，体育馆三楼，目前四个人，再招两个，场地费 AA 人均十块。",
        "contact": "wx_badminton01",
    },
    {
        "board": "hangout",
        "content": "周六下午打羽毛球，体育馆，还差两人，场地费 AA。",
        "contact": "wx_badminton02",
    },
    {
        "board": "hangout",
        "content": "这周末想去郊外爬山露营，时间地点还没定，一个人不太敢去，想找几个人一起。",
        "contact": "wx_hike01",
    },

    # ---------------------------------------------------------- 代课代跑
    {
        "board": "proxy",
        "content": "周三上午十点有节《高等数学》不想去，找人代课，点名的时候答到就行，报酬五十。",
        "contact": "wx_proxy01",
    },
    {
        "board": "proxy",
        "content": "帮我去菜鸟驿站取个快递，周六上午，报酬十块，驿站离宿舍不远。",
        "contact": "wx_proxy02",
    },

    # -------------------------------------------------------- 兼职招聘
    {
        "board": "job",
        "content": "招周末展会引导员，周六周日两天，日结 150，包午餐，地点在国际会展中心。",
        "contact": "wx_job01",
    },
    {
        # 高风险：要求先交培训费 + 高薪话术 + 站外引流
        "board": "job",
        "content": "急招打字员，日入过千，不限经验，需要先交 300 元培训费，扫码进群了解详情。",
        "contact": "wx_job02",
    },
    {
        # 与求职 #1 对得上：海报设计 + 周末 + 日薪 200
        "board": "job",
        "content": "招海报设计兼职，会 PS 就行，周末两天到岗，日薪 200，完工结，校内工作室。",
        "contact": "wx_job03",
    },

    # ---------------------------------------------------------- 求兼职
    {
        "board": "jobseek",
        "content": "会 PS 和剪映，周末两天有空，想找海报设计或短视频剪辑的活，期望日薪 200 左右。",
        "contact": "wx_seek01",
    },
]


async def seed() -> None:
    db.init_db()
    existing = db.count_all()
    if existing["posts"] > 0:
        print(f"已有 {existing['posts']} 条投稿，跳过初始化。")
        print("如需重置，请先删除 data/campus.db 再运行本脚本。")
        return

    created: list[dict] = []
    for idx, case in enumerate(CASES, start=1):
        raw_kind = case["board"]
        if raw_kind == "dispute":
            board, kind = "dispute", ""
        else:
            kind = raw_kind
            board = boards.board_of_kind(kind)
        content = case["content"]

        ex = await extractor.extract(kind, content)
        rk = await risk.assess(kind, content, ex["fields"])
        tag = await analyzer.guess_tag(content) if board == "dispute" else boards.kind_label(kind)

        post_id = db.create_post(content, tag, "seed", board=board, kind=kind, title=ex["title"],
                                 fields=ex["fields"], risk=rk, contact=case.get("contact", ""))
        created.append(db.get_post(post_id))

        filled = sum(1 for v in ex["fields"].values() if v)
        print(f"[{idx:02d}] {boards.kind_label(kind) if kind else '纠纷庭':6} #{post_id}  "
              f"{ex['title'] or content[:16]}")
        print(f"     字段 {filled}/{len(ex['fields'])}  风险 {rk['level']}  抽取 {ex['source']}")

        if board == "dispute":
            first = await analyzer.analyze_post(content, [], trigger="initial")
            v1 = db.save_analysis(post_id, first, trigger="initial")
            print(f"     v{v1} confidence={first['confidence']}")

            comments = case.get("comments", [])
            for c in comments:
                db.add_comment(post_id, c["content"], c["stance"], "seed")

            if comments:
                clusters = await analyzer.cluster_comments(comments)
                db.replace_clusters(post_id, clusters)
                fact_count = sum(1 for c in clusters if c.get("side") == "fact")
                print(f"     评论 {len(comments)} 条，补充事实 {fact_count} 类")

                if fact_count >= 2:
                    second = await analyzer.analyze_post(content, comments, trigger="auto_fact")
                    v2 = db.save_analysis(post_id, second, trigger="auto_fact")
                    print(f"     v{v2} confidence={second['confidence']}  ← 反转改判")
                else:
                    second = await analyzer.analyze_post(content, comments, trigger="manual")
                    v2 = db.save_analysis(post_id, second, trigger="manual")
                    print(f"     v{v2} confidence={second['confidence']}  ← 纳入评论佐证")

            db.cast_vote(post_id, f"seed-sup-{idx}", "support")
            if idx % 2 == 0:
                db.cast_vote(post_id, f"seed-opp-{idx}", "oppose")

    # ---------------------------------------------------------- 统一算匹配
    print("\n计算跨帖匹配…")
    total = 0
    for post in created:
        target = boards.kind_match(post["kind"])
        if not target:
            continue
        candidates = [p for p in created if p["kind"] == target and p["id"] != post["id"]]
        found = matcher.find_matches(post, candidates)
        if found:
            db.replace_matches(post["id"], found)
            total += len(found)
            top = found[0]
            print(f"  #{post['id']} {boards.kind_label(post['kind']):6} → "
                  f"#{top['target_id']}  {top['score']} 分  {'；'.join(top['reasons'][:2])}")
    print(f"共生成 {total} 条匹配关系")

    stats = db.count_all()
    print(f"\n完成：{stats['posts']} 帖 / {stats['comments']} 评论 / "
          f"{stats['analyses']} 分析 / {stats['matches']} 匹配")
    print("启动服务：python main.py")


if __name__ == "__main__":
    asyncio.run(seed())
