"""把参考校园墙里的 20 条真实记录导入站点（已匿名化，可直接答辩演示）。

与 seed.py 的区别：
  seed.py 是手写示例，强调「覆盖全部板块 + 三组演示对」；
  本脚本是从参考校园墙导出记录中挑出的 20 条，按知识库 C-01~C-18 的场景
  改写，去掉姓名、微信号、宿舍号等个人信息，保留原始日期、争议焦点和评论口径。

导入规则：
  - 纠纷庭：生成初始分析卡 + 评论聚类；评论含 2 条以上补充事实时自动生成 v2 分析卡。
  - 其余板块：走字段抽取 + 风险识别 + 跨帖匹配。
  - 已存在的正文会跳过，重复运行不会产生重复投稿。

运行：python seed_wall_cases.py
"""
from __future__ import annotations

import asyncio

import analyzer
import boards
import db
import extractor
import matcher
import risk

# author_key 用独立值，方便和 seed.py 的示例数据区分；同时保留 seed 的「演示帖可管理」特性。
AUTHOR = "seed"

CASES: list[dict] = [
    # ------------------------------------------------------------ 纠纷庭 8 条
    {
        "date": "2026-11-23T12:10:00+08:00",
        "board": "dispute",
        "tag": "消费",
        "content": "今天在二食堂买了一份炒饭，吃到一半发现一根头发。去找档口只肯补五块钱，付款记录和照片我都留着了。这种情况该怎么处理？",
        "comments": [
            {"content": "我上次也吃出头发了，最后找后勤才给退", "stance": "support"},
            {"content": "先拍照留证，协商不成可以找后勤或者 12315", "stance": "fact"},
            {"content": "也可能只是偶发，先好好跟档口说", "stance": "oppose"},
        ],
    },
    {
        "date": "2026-04-10T20:57:00+08:00",
        "board": "dispute",
        "tag": "公共资源",
        "content": "公共洗衣机有人洗内衣内裤，洗完也不清理，下一轮我洗床单的时候上面全是毛絮。能不能贴个使用规范，或者定期消毒？",
        "comments": [
            {"content": "公共洗衣机真的该自觉一点", "stance": "support"},
            {"content": "我看到有人洗完直接走了，宿管应该管一下", "stance": "fact"},
            {"content": "可能是忘了，不一定故意的", "stance": "oppose"},
        ],
    },
    {
        "date": "2026-01-01T12:30:00+08:00",
        "board": "dispute",
        "tag": "宿舍",
        "content": "放在宿舍楼下取餐点的外卖被拿走了，订单截图还在，取餐时间也记得。不是第一次了，想问能不能调监控，还是直接找宿管？",
        "comments": [
            {"content": "偷外卖真的离谱，支持调监控", "stance": "support"},
            {"content": "我看到取餐点有人拿错，但没敢确认", "stance": "fact"},
            {"content": "也可能是送错楼层了，先问清楚", "stance": "oppose"},
        ],
    },
    {
        "date": "2026-01-16T17:35:00+08:00",
        "board": "dispute",
        "tag": "宿舍",
        "content": "逆天双标室友，自己外放打游戏骂人到凌晨两点，别人早起开个台灯就说吵。我已经录过两段音频，实在不知道怎么开口。",
        "comments": [
            {"content": "自己外放就不吵，别人开灯就吵，确实双标", "stance": "support"},
            {"content": "其实他这周在赶小组作业，昨晚我看见他戴耳机了", "stance": "fact"},
            {"content": "并不是每天两点，上周他十一点就睡了", "stance": "fact"},
            {"content": "寝室作息还是要互相体谅", "stance": "oppose"},
        ],
    },
    {
        "date": "2026-06-01T11:36:00+08:00",
        "board": "dispute",
        "tag": "宿舍",
        "content": "有室友自己定的闹钟响了不起，非要等别人起床要用厕所了才起，几乎次次都这样。我们的时间也是时间。",
        "comments": [
            {"content": "这个真的会影响别人休息", "stance": "support"},
            {"content": "我看到过几次，闹钟响了很久才关", "stance": "fact"},
            {"content": "可以商量着来，不至于生气", "stance": "oppose"},
        ],
    },
    {
        "date": "2026-09-16T10:20:00+08:00",
        "board": "dispute",
        "tag": "消费",
        "content": "右边饮水机充值之后余额还是 0.00，页面显示设备网络连接异常，支付截图还在。想问问这笔钱到底扣没扣，该找谁处理？",
        "comments": [
            {"content": "我也遇到过，联系运营之后才补到账", "stance": "support"},
            {"content": "截图里有订单号，可以直接找后勤核实", "stance": "fact"},
            {"content": "可能只是同步延迟，再等等看", "stance": "oppose"},
        ],
    },
    {
        "date": "2026-11-26T20:00:00+08:00",
        "board": "dispute",
        "tag": "消费",
        "content": "约拍提前八天取消，对方说定金不退。聊天记录写的是提前八天取消可退，不足八天不退，我正好提前八天。这种情况能要回来吗？",
        "comments": [
            {"content": "说好提前八天可退就该退", "stance": "support"},
            {"content": "聊天记录里确实写了这条规则", "stance": "fact"},
            {"content": "对方可能也有时间成本，先协商一下", "stance": "oppose"},
        ],
    },
    {
        "date": "2026-08-28T11:05:00+08:00",
        "board": "dispute",
        "tag": "其他",
        "content": "学校新生信息采集里父母电话是必填，但有些同学家庭情况特殊，不太方便填。有没有别的反馈渠道？",
        "comments": [
            {"content": "家庭情况特殊确实应该考虑", "stance": "support"},
            {"content": "有事联系家长也正常，可能只是默认设置", "stance": "oppose"},
            {"content": "可以直接跟辅导员说明情况", "stance": "fact"},
        ],
    },

    # ---------------------------------------------------------- 失物招领 4 条
    {
        "date": "2026-09-28T11:42:00+08:00",
        "board": "lostfound",
        "kind": "lost",
        "content": "昨晚自习把黑色充电宝落在图书馆三楼靠窗位置了，侧面有一道白色划痕，捡到的同学麻烦联系我。",
        "contact": "wall_lost_power01",
        "comments": [{"content": "我也在三楼自习，可以帮你留意一下", "stance": "neutral"}],
    },
    {
        "date": "2026-09-28T14:05:00+08:00",
        "board": "lostfound",
        "kind": "found",
        "content": "今天下午在图书馆三楼靠窗座位捡到一个黑色充电宝，侧面有白色划痕，已交到一楼服务台。",
        "contact": "wall_found_power01",
    },
    {
        "date": "2026-07-02T22:31:00+08:00",
        "board": "lostfound",
        "kind": "lost",
        "content": "今天在洗衣机附近丢了一张饭卡，透明卡套，上面贴了蓝色小星星贴纸，捡到请交到服务台。",
        "contact": "wall_lost_card02",
    },
    {
        "date": "2026-07-02T23:10:00+08:00",
        "board": "lostfound",
        "kind": "found",
        "content": "晚上在洗衣机旁边捡到一张饭卡，透明卡套，上面有蓝色星星贴纸，已经交到公寓服务台。",
        "contact": "wall_found_card02",
    },

    # -------------------------------------------------------------- 拼车 2 条
    {
        "date": "2026-11-16T16:32:00+08:00",
        "board": "carpool",
        "kind": "carpool",
        "content": "这周四下午 16:40 从学校去东阳北站，还差两个位置，车费 AA，有需要的同学私我。",
        "contact": "wall_carpool_01",
        "comments": [{"content": "我也想去，几点集合？", "stance": "neutral"}],
    },
    {
        "date": "2026-01-11T12:02:00+08:00",
        "board": "carpool",
        "kind": "carpool",
        "content": "周四下午四点半左右从学校东门去东阳北站，还能坐两人，行李少一点最好。",
        "contact": "wall_carpool_02",
    },

    # ---------------------------------------------------------- 约玩组局 2 条
    {
        "date": "2026-04-25T23:27:00+08:00",
        "board": "hangout",
        "kind": "hangout",
        "content": "这周日下午想找人打篮球，体育馆二楼，目前三个人，再差两个，场地费 AA。",
        "contact": "wall_ball_01",
        "comments": [{"content": "算我一个，水平一般但很积极", "stance": "neutral"}],
    },
    {
        "date": "2026-04-26T09:15:00+08:00",
        "board": "hangout",
        "kind": "hangout",
        "content": "周日下午体育馆篮球局，还缺两人，水平不重要，主要是出汗。",
        "contact": "wall_ball_02",
    },

    # ---------------------------------------------------------- 代课代跑 2 条
    {
        "date": "2026-11-13T16:01:00+08:00",
        "board": "proxy",
        "kind": "proxy",
        "content": "明天上午去菜鸟驿站取个快递，东西不大，报酬十块，有顺路的同学吗？",
        "contact": "wall_proxy_01",
    },
    {
        "date": "2026-11-26T12:12:00+08:00",
        "board": "proxy",
        "kind": "proxy",
        "content": "周三下午《大学英语》找人代课，点名时答到，报酬五十，课后结。",
        "contact": "wall_proxy_02",
    },

    # -------------------------------------------------------------- 兼职 2 条
    {
        "date": "2026-11-26T20:00:00+08:00",
        "board": "job",
        "kind": "job",
        "content": "横店清吧招聘兼职营销，工资日结包住宿，要求女生性格活泼开朗会喝酒，工资高待遇好，时间自由。",
        "contact": "wall_job_01",
        "comments": [{"content": "工资怎么结？需要交押金吗？", "stance": "neutral"}],
    },
    {
        "date": "2026-11-23T22:13:00+08:00",
        "board": "job",
        "kind": "jobseek",
        "content": "会 PS 和剪映，周末两天有空，想找海报设计或短视频剪辑的兼职，日薪 200 左右。",
        "contact": "wall_seek01",
    },
]


async def import_cases() -> None:
    db.init_db()
    existing = {p["content"] for p in db.list_posts(limit=100)}
    created: list[dict] = []

    for idx, case in enumerate(CASES, start=1):
        if case["content"] in existing:
            print(f"[{idx:02d}] 已存在，跳过：{case['content'][:24]}")
            continue

        raw = case["board"]
        if raw == "dispute":
            board, kind = "dispute", ""
            tag = case.get("tag") or await analyzer.guess_tag(case["content"])
        else:
            kind = case["kind"]
            board = boards.board_of_kind(kind)
            tag = boards.kind_label(kind)

        ex = await extractor.extract(kind, case["content"])
        rk = await risk.assess(kind, case["content"], ex["fields"])
        post_id = db.create_post(
            case["content"], tag, AUTHOR,
            board=board, kind=kind, title=ex["title"],
            fields=ex["fields"], risk=rk, contact=case.get("contact", ""),
        )
        # 还原校园墙原始日期，便于答辩展示时间线。
        with db.transaction() as conn:
            conn.execute("UPDATE posts SET created_at=? WHERE id=?", (case["date"], post_id))
        created.append(db.get_post(post_id))

        filled = sum(1 for v in ex["fields"].values() if v)
        print(f"[{idx:02d}] {boards.kind_label(kind) if kind else '纠纷庭':6} #{post_id}  "
              f"{ex['title'] or case['content'][:16]}  字段 {filled}  风险 {rk['level']}")

        if board == "dispute":
            first = await analyzer.analyze_post(case["content"], [], trigger="initial")
            v1 = db.save_analysis(post_id, first, trigger="initial")
            comments = case.get("comments", [])
            for c in comments:
                cid = db.add_comment(post_id, c["content"], c["stance"], AUTHOR)
                with db.transaction() as conn:
                    conn.execute("UPDATE comments SET created_at=? WHERE id=?", (case["date"], cid))
            clusters = await analyzer.cluster_comments(comments)
            db.replace_clusters(post_id, clusters)
            fact_count = sum(1 for c in clusters if c.get("side") == "fact")
            trigger = "auto_fact" if fact_count >= 2 else "manual"
            second = await analyzer.analyze_post(case["content"], comments, trigger=trigger)
            v2 = db.save_analysis(post_id, second, trigger=trigger)
            print(f"     分析 v{v1} {first['confidence']} → v{v2} {second['confidence']}  "
                  f"({trigger}，评论 {len(comments)} 条)")
        else:
            # 非纠纷帖的评论只展示，不做聚类/立场分析。
            for c in case.get("comments", []):
                cid = db.add_comment(post_id, c["content"], c.get("stance", "neutral"), AUTHOR)
                with db.transaction() as conn:
                    conn.execute("UPDATE comments SET created_at=? WHERE id=?", (case["date"], cid))

    # 全量重算匹配，让新帖和原有种子帖之间也能互相对应。
    all_posts = db.list_posts(limit=100)
    print("\n重算跨帖匹配…")
    total = 0
    for post in all_posts:
        target = boards.kind_match(post["kind"])
        if not target:
            continue
        candidates = [p for p in all_posts if p["kind"] == target and p["id"] != post["id"]]
        found = matcher.find_matches(post, candidates)
        db.replace_matches(post["id"], found)
        total += len(found)
    stats = db.count_all()
    print(f"\n完成：新增 {len(created)} 条，当前 {stats['posts']} 帖 / {stats['comments']} 评论 / "
          f"{stats['analyses']} 分析 / {stats['matches']} 匹配")


if __name__ == "__main__":
    asyncio.run(import_cases())
