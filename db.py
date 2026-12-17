"""SQLite 存储层。

表结构：
  posts         投稿（board 区分板块，fields 存结构化字段，risk 存风险评估）
  analyses      案情分析卡（仅纠纷庭，带版本号，支持「反转改判」）
  comments      评论（纠纷庭带立场与聚类归属，其他板块为普通留言）
  vote_totals   纠纷庭票数汇总
  votes         纠纷庭投票（匿名标识，可改票）
  clusters      纠纷庭评论聚类
  matches       跨帖匹配结果（寻物↔招领 等）
  contact_views 联系方式查看记录（谁看过谁的联系方式）

刻意用标准库 sqlite3，不引入 ORM —— 课程作业规模，SQL 直接写更清楚。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import config

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    board       TEXT    NOT NULL DEFAULT 'dispute',
    kind        TEXT    NOT NULL DEFAULT '',
    title       TEXT    NOT NULL DEFAULT '',
    content     TEXT    NOT NULL,
    tag         TEXT    NOT NULL DEFAULT '其他',
    author_key  TEXT    NOT NULL,
    fields      TEXT    NOT NULL DEFAULT '{}',
    risk        TEXT    NOT NULL DEFAULT '{}',
    contact     TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL DEFAULT 'open',
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS analyses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id      INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    version      INTEGER NOT NULL,
    facts        TEXT    NOT NULL DEFAULT '{}',
    credibility  TEXT    NOT NULL DEFAULT '[]',
    rules        TEXT    NOT NULL DEFAULT '[]',
    other_side   TEXT    NOT NULL DEFAULT '',
    confidence   TEXT    NOT NULL DEFAULT 'insufficient',
    need_more    TEXT    NOT NULL DEFAULT '',
    conclusion   TEXT    NOT NULL DEFAULT '',
    scores       TEXT    NOT NULL DEFAULT '{}',
    source       TEXT    NOT NULL DEFAULT 'llm',
    trigger      TEXT    NOT NULL DEFAULT 'initial',
    created_at   TEXT    NOT NULL,
    UNIQUE(post_id, version)
);

CREATE TABLE IF NOT EXISTS comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    content     TEXT    NOT NULL,
    stance      TEXT    NOT NULL DEFAULT 'neutral',
    author_key  TEXT    NOT NULL,
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS vote_totals (
    post_id     INTEGER PRIMARY KEY REFERENCES posts(id) ON DELETE CASCADE,
    support     INTEGER NOT NULL DEFAULT 0,
    oppose      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS votes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    voter_key   TEXT    NOT NULL,
    stance      TEXT    NOT NULL,
    created_at  TEXT    NOT NULL,
    UNIQUE(post_id, voter_key)
);

CREATE TABLE IF NOT EXISTS clusters (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    side        TEXT    NOT NULL,
    label       TEXT    NOT NULL,
    count       INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS matches (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    target_id   INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    score       REAL    NOT NULL DEFAULT 0,
    reasons     TEXT    NOT NULL DEFAULT '[]',
    created_at  TEXT    NOT NULL,
    UNIQUE(post_id, target_id)
);

CREATE TABLE IF NOT EXISTS contact_views (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    viewer_key  TEXT    NOT NULL,
    created_at  TEXT    NOT NULL,
    UNIQUE(post_id, viewer_key)
);

CREATE TABLE IF NOT EXISTS reports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id      INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    reason       TEXT    NOT NULL DEFAULT '其他',
    detail       TEXT    NOT NULL DEFAULT '',
    reporter_key TEXT    NOT NULL,
    status       TEXT    NOT NULL DEFAULT 'open',
    created_at   TEXT    NOT NULL,
    UNIQUE(post_id, reporter_key)
);

CREATE TABLE IF NOT EXISTS contact_requests (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id       INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    requester_key TEXT    NOT NULL,
    note          TEXT    NOT NULL DEFAULT '',
    status        TEXT    NOT NULL DEFAULT 'pending',
    created_at    TEXT    NOT NULL,
    decided_at    TEXT    NOT NULL DEFAULT '',
    UNIQUE(post_id, requester_key)
);

CREATE TABLE IF NOT EXISTS attachments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id      INTEGER NOT NULL DEFAULT 0,
    comment_id   INTEGER NOT NULL DEFAULT 0,
    uploader_key TEXT    NOT NULL DEFAULT '',
    stored_name  TEXT    NOT NULL,
    orig_name    TEXT    NOT NULL DEFAULT '',
    mime         TEXT    NOT NULL DEFAULT '',
    size         INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT    NOT NULL
);

-- 用户系统：users / sessions / audit_logs（第 12~14 张表）
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    nickname      TEXT    NOT NULL,
    password_hash TEXT    NOT NULL DEFAULT '',
    role          TEXT    NOT NULL DEFAULT 'user',
    status        TEXT    NOT NULL DEFAULT 'active',
    author_key    TEXT    NOT NULL DEFAULT '',
    wx_openid     TEXT    NOT NULL DEFAULT '',
    created_at    TEXT    NOT NULL,
    last_login_at TEXT    NOT NULL DEFAULT ''
);

-- 空串允许重复，只有真实绑定值才唯一
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_author_key ON users(author_key) WHERE author_key <> '';
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_wx_openid ON users(wx_openid) WHERE wx_openid <> '';

CREATE TABLE IF NOT EXISTS user_sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  TEXT    NOT NULL UNIQUE,
    expires_at  TEXT    NOT NULL,
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id      INTEGER NOT NULL DEFAULT 0,
    actor_name    TEXT    NOT NULL DEFAULT '',
    action        TEXT    NOT NULL,
    target_type   TEXT    NOT NULL DEFAULT '',
    target_id     INTEGER NOT NULL DEFAULT 0,
    detail        TEXT    NOT NULL DEFAULT '',
    created_at    TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_posts_created ON posts(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_board ON posts(board, id DESC);
CREATE INDEX IF NOT EXISTS idx_posts_kind ON posts(kind, id DESC);
CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id);
CREATE INDEX IF NOT EXISTS idx_analyses_post ON analyses(post_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_clusters_post ON clusters(post_id);
CREATE INDEX IF NOT EXISTS idx_matches_post ON matches(post_id, score DESC);
CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(status, id DESC);
CREATE INDEX IF NOT EXISTS idx_creq_post ON contact_requests(post_id, status);
CREATE INDEX IF NOT EXISTS idx_att_post ON attachments(post_id);
CREATE INDEX IF NOT EXISTS idx_att_comment ON attachments(comment_id);
"""

# 旧库升级：给已存在的 posts 表补列。SQLite 没有 ADD COLUMN IF NOT EXISTS，
# 只能查 pragma 再决定加不加。
POST_COLUMNS = {
    "board":   "TEXT NOT NULL DEFAULT 'dispute'",
    "kind":    "TEXT NOT NULL DEFAULT ''",
    "title":   "TEXT NOT NULL DEFAULT ''",
    "fields":  "TEXT NOT NULL DEFAULT '{}'",
    "risk":    "TEXT NOT NULL DEFAULT '{}'",
    "contact": "TEXT NOT NULL DEFAULT ''",
    "user_id": "INTEGER NOT NULL DEFAULT 0",
}
COMMENT_COLUMNS = {
    "user_id": "INTEGER NOT NULL DEFAULT 0",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(str(config.DB_PATH), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        _local.conn = conn
    return conn


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db() -> None:
    conn = get_conn()
    conn.executescript(SCHEMA)
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(posts)").fetchall()}
    for col, ddl in POST_COLUMNS.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE posts ADD COLUMN {col} {ddl}")
    existing_comments = {r["name"] for r in conn.execute("PRAGMA table_info(comments)").fetchall()}
    for col, ddl in COMMENT_COLUMNS.items():
        if col not in existing_comments:
            conn.execute(f"ALTER TABLE comments ADD COLUMN {col} {ddl}")
    _migrate_legacy_boards(conn)
    conn.commit()


def _migrate_legacy_boards(conn: sqlite3.Connection) -> None:
    """老库升级：寻物/招领合并成「失物招领」板块，招聘/求职合并成「兼职」板块。

    老数据只有 board（lost/found/job/jobseek），kind 是新加的列：
    先把旧的 board 值抄进 kind，再把 board 归并到新板块 key。
    """
    conn.execute(
        "UPDATE posts SET kind = board WHERE kind = '' "
        "AND board IN ('lost','found','job','jobseek','carpool','hangout','proxy')"
    )
    conn.execute("UPDATE posts SET board = 'lostfound' WHERE board IN ('lost','found')")
    conn.execute("UPDATE posts SET board = 'job' WHERE board IN ('job','jobseek')")


def _loads(text: str | None, fallback: Any) -> Any:
    if not text:
        return fallback
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return fallback


def _hydrate_post(row: sqlite3.Row | dict) -> dict:
    d = dict(row)
    d["fields"] = _loads(d.get("fields"), {})
    d["risk"] = _loads(d.get("risk"), {})
    return d


# ---------------------------------------------------------------- posts

def create_post(content: str, tag: str, author_key: str, board: str = "dispute",
                title: str = "", fields: dict | None = None, risk: dict | None = None,
                contact: str = "", kind: str = "", user_id: int = 0) -> int:
    with transaction() as conn:
        cur = conn.execute(
            """INSERT INTO posts
               (board, kind, title, content, tag, author_key, user_id, fields, risk, contact, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (board, kind, title, content, tag, author_key, int(user_id or 0),
             json.dumps(fields or {}, ensure_ascii=False),
             json.dumps(risk or {}, ensure_ascii=False),
             contact, "open", now_iso()),
        )
        post_id = cur.lastrowid
        conn.execute(
            "INSERT OR IGNORE INTO vote_totals (post_id, support, oppose) VALUES (?,0,0)",
            (post_id,),
        )
    return post_id


def update_post_fields(post_id: int, fields: dict | None = None,
                       risk: dict | None = None, title: str | None = None) -> None:
    sets: list[str] = []
    params: list[Any] = []
    if fields is not None:
        sets.append("fields=?")
        params.append(json.dumps(fields, ensure_ascii=False))
    if risk is not None:
        sets.append("risk=?")
        params.append(json.dumps(risk, ensure_ascii=False))
    if title is not None:
        sets.append("title=?")
        params.append(title)
    if not sets:
        return
    params.append(post_id)
    with transaction() as conn:
        conn.execute(f"UPDATE posts SET {', '.join(sets)} WHERE id=?", params)


def get_post(post_id: int) -> dict | None:
    row = get_conn().execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
    return _hydrate_post(row) if row else None


def list_posts(limit: int = 50, board: str | None = None, tag: str | None = None,
               status: str | None = None, keyword: str | None = None,
               kind: str | None = None) -> list[dict]:
    sql = "SELECT * FROM posts WHERE status != 'hidden'"
    params: list[Any] = []
    if board and board != "all":
        sql += " AND board=?"
        params.append(board)
    if kind and kind != "all":
        sql += " AND kind=?"
        params.append(kind)
    if tag:
        sql += " AND tag=?"
        params.append(tag)
    if status:
        sql += " AND status=?"
        params.append(status)
    if keyword:
        sql += " AND (content LIKE ? OR title LIKE ?)"
        params.extend([f"%{keyword}%", f"%{keyword}%"])
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    return [_hydrate_post(r) for r in get_conn().execute(sql, params).fetchall()]


def list_hidden_posts(limit: int = 100) -> list[dict]:
    """被管理员隐藏的投稿。公开列表永远过滤 hidden，这里只给后台用。"""
    rows = get_conn().execute(
        "SELECT * FROM posts WHERE status = 'hidden' ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [_hydrate_post(r) for r in rows]


def count_by_board() -> dict[str, int]:
    rows = get_conn().execute(
        "SELECT board, COUNT(*) c FROM posts WHERE status != 'hidden' GROUP BY board"
    ).fetchall()
    return {r["board"]: int(r["c"]) for r in rows}


def delete_post(post_id: int) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM posts WHERE id=?", (post_id,))


def set_post_status(post_id: int, status: str) -> None:
    with transaction() as conn:
        conn.execute("UPDATE posts SET status=? WHERE id=?", (status, post_id))


# ------------------------------------------------------------- analyses

def next_version(post_id: int) -> int:
    row = get_conn().execute(
        "SELECT COALESCE(MAX(version), 0) AS v FROM analyses WHERE post_id=?", (post_id,)
    ).fetchone()
    return int(row["v"]) + 1


def save_analysis(post_id: int, payload: dict, trigger: str = "initial") -> int:
    version = next_version(post_id)
    with transaction() as conn:
        conn.execute(
            """INSERT INTO analyses
               (post_id, version, facts, credibility, rules, other_side, confidence,
                need_more, conclusion, scores, source, trigger, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                post_id,
                version,
                json.dumps(payload.get("facts", {}), ensure_ascii=False),
                json.dumps(payload.get("credibility", []), ensure_ascii=False),
                json.dumps(payload.get("rules", []), ensure_ascii=False),
                payload.get("other_side", ""),
                payload.get("confidence", "insufficient"),
                payload.get("need_more", ""),
                payload.get("conclusion", ""),
                json.dumps(payload.get("scores", {}), ensure_ascii=False),
                payload.get("source", "llm"),
                trigger,
                now_iso(),
            ),
        )
    return version


def _hydrate_analysis(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["facts"] = _loads(d.get("facts"), {})
    d["credibility"] = _loads(d.get("credibility"), [])
    d["rules"] = _loads(d.get("rules"), [])
    d["scores"] = _loads(d.get("scores"), {})
    return d


def get_analyses(post_id: int) -> list[dict]:
    rows = get_conn().execute(
        "SELECT * FROM analyses WHERE post_id=? ORDER BY version DESC", (post_id,)
    ).fetchall()
    return [_hydrate_analysis(r) for r in rows]


def latest_analysis(post_id: int) -> dict | None:
    row = get_conn().execute(
        "SELECT * FROM analyses WHERE post_id=? ORDER BY version DESC LIMIT 1", (post_id,)
    ).fetchone()
    return _hydrate_analysis(row) if row else None


def latest_analyses_bulk(post_ids: list[int]) -> dict[int, dict]:
    if not post_ids:
        return {}
    marks = ",".join("?" * len(post_ids))
    rows = get_conn().execute(
        f"""SELECT a.* FROM analyses a
            INNER JOIN (SELECT post_id, MAX(version) mv FROM analyses
                        WHERE post_id IN ({marks}) GROUP BY post_id) t
              ON a.post_id = t.post_id AND a.version = t.mv""",
        post_ids,
    ).fetchall()
    return {r["post_id"]: _hydrate_analysis(r) for r in rows}


# -------------------------------------------------------------- comments

def add_comment(post_id: int, content: str, stance: str, author_key: str,
                user_id: int = 0) -> int:
    with transaction() as conn:
        cur = conn.execute(
            """INSERT INTO comments (post_id, content, stance, author_key, user_id, created_at)
               VALUES (?,?,?,?,?,?)""",
            (post_id, content, stance, author_key, int(user_id or 0), now_iso()),
        )
        return cur.lastrowid


def get_comments(post_id: int) -> list[dict]:
    rows = get_conn().execute(
        "SELECT id, post_id, content, stance, created_at FROM comments WHERE post_id=? ORDER BY id ASC",
        (post_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def count_comments(post_id: int) -> int:
    row = get_conn().execute(
        "SELECT COUNT(*) c FROM comments WHERE post_id=?", (post_id,)
    ).fetchone()
    return int(row["c"])


def count_comments_bulk(post_ids: list[int]) -> dict[int, int]:
    if not post_ids:
        return {}
    marks = ",".join("?" * len(post_ids))
    rows = get_conn().execute(
        f"SELECT post_id, COUNT(*) c FROM comments WHERE post_id IN ({marks}) GROUP BY post_id",
        post_ids,
    ).fetchall()
    return {r["post_id"]: int(r["c"]) for r in rows}


# ----------------------------------------------------------------- votes

def cast_vote(post_id: int, voter_key: str, stance: str) -> dict:
    """投票，可改票。返回最新票数。"""
    with transaction() as conn:
        old = conn.execute(
            "SELECT stance FROM votes WHERE post_id=? AND voter_key=?", (post_id, voter_key)
        ).fetchone()
        if old and old["stance"] == stance:
            pass  # 重复投同一票，不变
        else:
            conn.execute(
                """INSERT INTO votes (post_id, voter_key, stance, created_at) VALUES (?,?,?,?)
                   ON CONFLICT(post_id, voter_key) DO UPDATE SET stance=excluded.stance""",
                (post_id, voter_key, stance, now_iso()),
            )
        sup = conn.execute(
            "SELECT COUNT(*) c FROM votes WHERE post_id=? AND stance='support'", (post_id,)
        ).fetchone()["c"]
        opp = conn.execute(
            "SELECT COUNT(*) c FROM votes WHERE post_id=? AND stance='oppose'", (post_id,)
        ).fetchone()["c"]
        conn.execute(
            "INSERT INTO vote_totals (post_id, support, oppose) VALUES (?,?,?) "
            "ON CONFLICT(post_id) DO UPDATE SET support=excluded.support, oppose=excluded.oppose",
            (post_id, sup, opp),
        )
        mine = conn.execute(
            "SELECT stance FROM votes WHERE post_id=? AND voter_key=?", (post_id, voter_key)
        ).fetchone()
    return {"support": int(sup), "oppose": int(opp), "mine": mine["stance"] if mine else None}


def get_votes(post_id: int, voter_key: str | None = None) -> dict:
    row = get_conn().execute(
        "SELECT support, oppose FROM vote_totals WHERE post_id=?", (post_id,)
    ).fetchone()
    result = {"support": int(row["support"]) if row else 0, "oppose": int(row["oppose"]) if row else 0,
              "mine": None}
    if voter_key:
        mine = get_conn().execute(
            "SELECT stance FROM votes WHERE post_id=? AND voter_key=?", (post_id, voter_key)
        ).fetchone()
        result["mine"] = mine["stance"] if mine else None
    return result


def get_votes_bulk(post_ids: list[int], voter_key: str | None = None) -> dict[int, dict]:
    if not post_ids:
        return {}
    marks = ",".join("?" * len(post_ids))
    rows = get_conn().execute(
        f"SELECT post_id, support, oppose FROM vote_totals WHERE post_id IN ({marks})", post_ids
    ).fetchall()
    result = {r["post_id"]: {"support": int(r["support"]), "oppose": int(r["oppose"]),
                             "mine": None} for r in rows}
    if voter_key:
        mine_rows = get_conn().execute(
            f"SELECT post_id, stance FROM votes WHERE post_id IN ({marks}) AND voter_key=?",
            [*post_ids, voter_key],
        ).fetchall()
        for r in mine_rows:
            if r["post_id"] in result:
                result[r["post_id"]]["mine"] = r["stance"]
    return result


# -------------------------------------------------------------- clusters

def replace_clusters(post_id: int, clusters: list[dict]) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM clusters WHERE post_id=?", (post_id,))
        for c in clusters:
            conn.execute(
                "INSERT INTO clusters (post_id, side, label, count, created_at) VALUES (?,?,?,?,?)",
                (post_id, c.get("side", "support"), c.get("label", ""),
                 int(c.get("count", 1)), now_iso()),
            )


def get_clusters(post_id: int) -> list[dict]:
    rows = get_conn().execute(
        "SELECT side, label, count FROM clusters WHERE post_id=? ORDER BY count DESC, id ASC",
        (post_id,),
    ).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------- matches

def replace_matches(post_id: int, items: list[dict]) -> None:
    """覆盖式写入某帖的匹配结果。items: [{target_id, score, reasons}]"""
    with transaction() as conn:
        conn.execute("DELETE FROM matches WHERE post_id=?", (post_id,))
        for m in items:
            conn.execute(
                """INSERT INTO matches (post_id, target_id, score, reasons, created_at)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(post_id, target_id) DO UPDATE SET
                     score=excluded.score, reasons=excluded.reasons""",
                (post_id, int(m["target_id"]), float(m.get("score", 0)),
                 json.dumps(m.get("reasons", []), ensure_ascii=False), now_iso()),
            )


def clear_matches_for_post(post_id: int) -> None:
    """清掉与某帖相关的全部匹配（它自己的 + 别人指向它的）。用于帖子已完结。"""
    with transaction() as conn:
        conn.execute("DELETE FROM matches WHERE post_id=? OR target_id=?", (post_id, post_id))


def get_matches(post_id: int, limit: int = 5) -> list[dict]:
    """取某帖的匹配结果，附带目标帖的摘要信息。已完结 / 已隐藏的目标帖不再展示。"""
    rows = get_conn().execute(
        """SELECT m.target_id, m.score, m.reasons,
                  p.board AS t_board, p.kind AS t_kind, p.title AS t_title, p.content AS t_content,
                  p.fields AS t_fields, p.status AS t_status, p.created_at AS t_created_at
           FROM matches m
           INNER JOIN posts p ON p.id = m.target_id
           WHERE m.post_id=? AND p.status = 'open'
           ORDER BY m.score DESC LIMIT ?""",
        (post_id, limit),
    ).fetchall()
    out: list[dict] = []
    for r in rows:
        d = dict(r)
        d["reasons"] = _loads(d.get("reasons"), [])
        d["t_fields"] = _loads(d.get("t_fields"), {})
        out.append(d)
    return out


def count_matches_bulk(post_ids: list[int]) -> dict[int, int]:
    if not post_ids:
        return {}
    marks = ",".join("?" * len(post_ids))
    rows = get_conn().execute(
        f"""SELECT m.post_id, COUNT(*) c FROM matches m
            INNER JOIN posts p ON p.id = m.target_id
            WHERE m.post_id IN ({marks}) AND p.status = 'open'
            GROUP BY m.post_id""",
        post_ids,
    ).fetchall()
    return {r["post_id"]: int(r["c"]) for r in rows}


# ---------------------------------------------------------- contact views

def record_contact_view(post_id: int, viewer_key: str) -> int:
    """记录一次联系方式查看，返回该帖累计查看人数。"""
    with transaction() as conn:
        conn.execute(
            """INSERT INTO contact_views (post_id, viewer_key, created_at) VALUES (?,?,?)
               ON CONFLICT(post_id, viewer_key) DO NOTHING""",
            (post_id, viewer_key, now_iso()),
        )
        c = conn.execute(
            "SELECT COUNT(*) c FROM contact_views WHERE post_id=?", (post_id,)
        ).fetchone()["c"]
    return int(c)


def count_contact_views(post_id: int) -> int:
    row = get_conn().execute(
        "SELECT COUNT(*) c FROM contact_views WHERE post_id=?", (post_id,)
    ).fetchone()
    return int(row["c"])


def has_viewed_contact(post_id: int, viewer_key: str) -> bool:
    row = get_conn().execute(
        "SELECT 1 FROM contact_views WHERE post_id=? AND viewer_key=?", (post_id, viewer_key)
    ).fetchone()
    return row is not None


# -------------------------------------------------------- contact requests

def add_contact_request(post_id: int, requester_key: str, note: str) -> tuple[int, bool]:
    """申请查看联系方式。同一用户对同一帖子只保留一条申请，可改备注。

    返回 (request_id, 是否新建)。已存在时返回旧记录 id，不覆盖它的状态。
    """
    with transaction() as conn:
        old = conn.execute(
            "SELECT id, status FROM contact_requests WHERE post_id=? AND requester_key=?",
            (post_id, requester_key),
        ).fetchone()
        if old:
            if old["status"] == "pending" and note:
                conn.execute(
                    "UPDATE contact_requests SET note=? WHERE id=?", (note, old["id"])
                )
            return int(old["id"]), False
        cur = conn.execute(
            """INSERT INTO contact_requests (post_id, requester_key, note, status, created_at)
               VALUES (?,?,?,'pending',?)""",
            (post_id, requester_key, note, now_iso()),
        )
        return int(cur.lastrowid), True


def get_contact_request(post_id: int, requester_key: str) -> dict | None:
    row = get_conn().execute(
        "SELECT * FROM contact_requests WHERE post_id=? AND requester_key=?",
        (post_id, requester_key),
    ).fetchone()
    return dict(row) if row else None


def list_contact_requests(post_id: int, status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM contact_requests WHERE post_id=?"
    params: list[Any] = [post_id]
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY id ASC"
    return [dict(r) for r in get_conn().execute(sql, params).fetchall()]


def get_contact_request_by_id(request_id: int) -> dict | None:
    row = get_conn().execute("SELECT * FROM contact_requests WHERE id=?", (request_id,)).fetchone()
    return dict(row) if row else None


def decide_contact_request(request_id: int, status: str) -> None:
    """发布人同意或拒绝申请。"""
    with transaction() as conn:
        conn.execute(
            "UPDATE contact_requests SET status=?, decided_at=? WHERE id=?",
            (status, now_iso(), request_id),
        )


def resubmit_contact_request(request_id: int, note: str) -> None:
    """被拒后补充说明重新申请：回到 pending，清空上次处理时间。"""
    with transaction() as conn:
        conn.execute(
            "UPDATE contact_requests SET note=?, status='pending', decided_at='' WHERE id=?",
            (note, request_id),
        )


def count_pending_contact_requests(post_id: int) -> int:
    row = get_conn().execute(
        "SELECT COUNT(*) c FROM contact_requests WHERE post_id=? AND status='pending'", (post_id,)
    ).fetchone()
    return int(row["c"])


def can_view_contact(post_id: int, viewer_key: str) -> bool:
    """查看联系方式的权限：发布人本人，或者申请已获同意。"""
    post = get_post(post_id)
    if not post:
        return False
    if post.get("author_key") == viewer_key:
        return True
    req = get_contact_request(post_id, viewer_key)
    return bool(req and req["status"] == "approved")


# --------------------------------------------------------------- reports

def add_report(post_id: int, reason: str, detail: str, reporter_key: str) -> tuple[int, bool]:
    """新增举报。同一匿名用户对同一帖子只能举报一次。

    返回 (report_id, 是否新建)。重复举报不报错，由接口层给出友好提示。
    """
    with transaction() as conn:
        old = conn.execute(
            "SELECT id FROM reports WHERE post_id=? AND reporter_key=?", (post_id, reporter_key)
        ).fetchone()
        if old:
            return int(old["id"]), False
        cur = conn.execute(
            """INSERT INTO reports (post_id, reason, detail, reporter_key, status, created_at)
               VALUES (?,?,?,?,'open',?)""",
            (post_id, reason, detail, reporter_key, now_iso()),
        )
        return int(cur.lastrowid), True


def get_report(report_id: int) -> dict | None:
    row = get_conn().execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
    return dict(row) if row else None


def list_reports(status: str | None = "open", limit: int = 100) -> list[dict]:
    """后台举报列表，附带被举报帖子的摘要与累计被举报次数。"""
    sql = """SELECT r.*, p.board AS p_board, p.title AS p_title, p.content AS p_content,
                    p.status AS p_status, p.created_at AS p_created_at,
                    (SELECT COUNT(*) FROM reports r2 WHERE r2.post_id = r.post_id) AS post_report_count
             FROM reports r
             INNER JOIN posts p ON p.id = r.post_id"""
    params: list[Any] = []
    if status and status != "all":
        sql += " WHERE r.status=?"
        params.append(status)
    sql += " ORDER BY r.id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in get_conn().execute(sql, params).fetchall()]


def set_report_status(report_id: int, status: str) -> None:
    with transaction() as conn:
        conn.execute("UPDATE reports SET status=? WHERE id=?", (status, report_id))


def resolve_reports_for_post(post_id: int, status: str = "resolved") -> None:
    """隐藏帖子后，把这条帖子上所有待处理的举报一并结案。"""
    with transaction() as conn:
        conn.execute(
            "UPDATE reports SET status=? WHERE post_id=? AND status='open'", (status, post_id)
        )


def report_stats() -> dict:
    conn = get_conn()
    return {
        "open": conn.execute("SELECT COUNT(*) c FROM reports WHERE status='open'").fetchone()["c"],
        "resolved": conn.execute(
            "SELECT COUNT(*) c FROM reports WHERE status='resolved'"
        ).fetchone()["c"],
        "dismissed": conn.execute(
            "SELECT COUNT(*) c FROM reports WHERE status='dismissed'"
        ).fetchone()["c"],
        "hidden_posts": conn.execute(
            "SELECT COUNT(*) c FROM posts WHERE status='hidden'"
        ).fetchone()["c"],
    }


def count_all() -> dict:
    conn = get_conn()
    return {
        "posts": conn.execute("SELECT COUNT(*) c FROM posts").fetchone()["c"],
        "comments": conn.execute("SELECT COUNT(*) c FROM comments").fetchone()["c"],
        "analyses": conn.execute("SELECT COUNT(*) c FROM analyses").fetchone()["c"],
        "matches": conn.execute("SELECT COUNT(*) c FROM matches").fetchone()["c"],
        "risky": conn.execute(
            "SELECT COUNT(*) c FROM posts WHERE risk LIKE '%\"level\": \"high\"%'"
        ).fetchone()["c"],
    }


# ------------------------------------------------------------ attachments

IMAGE_MIMES = ("image/png", "image/jpeg", "image/webp", "image/gif")


def _hydrate_attachment(row: sqlite3.Row | dict) -> dict:
    d = dict(row)
    return {
        "id": d["id"],
        "url": f"/uploads/{d['stored_name']}",
        "name": d.get("orig_name") or d["stored_name"],
        "mime": d.get("mime") or "",
        "size": int(d.get("size") or 0),
        "is_image": (d.get("mime") or "") in IMAGE_MIMES,
    }


def add_attachment(stored_name: str, orig_name: str, mime: str, size: int,
                   uploader_key: str) -> int:
    """先落一条未绑定的附件记录（post_id=0 / comment_id=0），发帖或评论时再绑定。"""
    with transaction() as conn:
        cur = conn.execute(
            """INSERT INTO attachments
               (post_id, comment_id, uploader_key, stored_name, orig_name, mime, size, created_at)
               VALUES (0, 0, ?, ?, ?, ?, ?, ?)""",
            (uploader_key, stored_name, orig_name, mime, int(size), now_iso()),
        )
        return int(cur.lastrowid)


def bind_attachments(ids: list[int], uploader_key: str,
                     post_id: int | None = None, comment_id: int | None = None) -> int:
    """把上传好的附件绑到帖子或评论上。

    只允许绑定「自己上传的、还没绑定的」附件，避免拿别人的上传 id 往自己帖子里塞。
    """
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    with transaction() as conn:
        rows = conn.execute(
            f"""SELECT id FROM attachments
                WHERE id IN ({marks}) AND uploader_key=? AND post_id=0 AND comment_id=0""",
            [*ids, uploader_key],
        ).fetchall()
        ok_ids = [r["id"] for r in rows]
        if not ok_ids:
            return 0
        marks2 = ",".join("?" * len(ok_ids))
        if post_id:
            conn.execute(
                f"UPDATE attachments SET post_id=? WHERE id IN ({marks2})",
                [post_id, *ok_ids],
            )
        elif comment_id:
            conn.execute(
                f"UPDATE attachments SET comment_id=? WHERE id IN ({marks2})",
                [comment_id, *ok_ids],
            )
        return len(ok_ids)


def _attachments_where(column: str, ids: list[int]) -> dict[int, list[dict]]:
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = get_conn().execute(
        f"SELECT * FROM attachments WHERE {column} IN ({marks}) ORDER BY id ASC", ids
    ).fetchall()
    out: dict[int, list[dict]] = {}
    for r in rows:
        out.setdefault(int(r[column]), []).append(_hydrate_attachment(r))
    return out


def attachments_by_post(post_ids: list[int]) -> dict[int, list[dict]]:
    return _attachments_where("post_id", post_ids)


def attachments_by_comment(comment_ids: list[int]) -> dict[int, list[dict]]:
    return _attachments_where("comment_id", comment_ids)


def delete_attachments_for_post(post_id: int) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM attachments WHERE post_id=?", (post_id,))


# ------------------------------------------------------------ users / auth

def _hydrate_user(row: sqlite3.Row | dict) -> dict:
    d = dict(row)
    d.pop("password_hash", None)
    return d


def get_user(user_id: int) -> dict | None:
    row = get_conn().execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return _hydrate_user(row) if row else None


def get_user_by_username(username: str) -> dict | None:
    row = get_conn().execute(
        "SELECT * FROM users WHERE username=?", (username.strip().lower(),)
    ).fetchone()
    return _hydrate_user(row) if row else None


def get_auth_user(username: str) -> dict | None:
    """登录用：保留 password_hash，调用方校验后不要直接返回给前端。"""
    row = get_conn().execute(
        "SELECT * FROM users WHERE username=?", (username.strip().lower(),)
    ).fetchone()
    return dict(row) if row else None


def get_user_by_author_key(author_key: str) -> dict | None:
    if not author_key:
        return None
    row = get_conn().execute(
        "SELECT * FROM users WHERE author_key=?", (author_key,)
    ).fetchone()
    return _hydrate_user(row) if row else None


def get_user_by_wx_openid(openid: str) -> dict | None:
    if not openid:
        return None
    row = get_conn().execute(
        "SELECT * FROM users WHERE wx_openid=?", (openid,)
    ).fetchone()
    return _hydrate_user(row) if row else None


def create_user(username: str, nickname: str, password_hash: str, author_key: str,
                role: str = "user", wx_openid: str = "") -> int:
    with transaction() as conn:
        cur = conn.execute(
            """INSERT INTO users
               (username, nickname, password_hash, role, status, author_key, wx_openid, created_at, last_login_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (username.strip().lower(), nickname.strip()[:32], password_hash, role,
             "active", author_key, wx_openid, now_iso(), now_iso()),
        )
        return int(cur.lastrowid)


def update_user_login(user_id: int, author_key: str = "") -> None:
    with transaction() as conn:
        if author_key:
            conn.execute(
                "UPDATE users SET last_login_at=?, author_key=? WHERE id=?",
                (now_iso(), author_key, user_id),
            )
        else:
            conn.execute(
                "UPDATE users SET last_login_at=? WHERE id=?", (now_iso(), user_id)
            )


def set_user_password(user_id: int, password_hash: str) -> None:
    with transaction() as conn:
        conn.execute(
            "UPDATE users SET password_hash=? WHERE id=?", (password_hash, user_id)
        )


def update_user_profile(user_id: int, nickname: str = "", role: str = "",
                        status: str = "") -> None:
    sets: list[str] = []
    params: list[Any] = []
    if nickname:
        sets.append("nickname=?")
        params.append(nickname.strip()[:32])
    if role:
        sets.append("role=?")
        params.append(role)
    if status:
        sets.append("status=?")
        params.append(status)
    if not sets:
        return
    params.append(user_id)
    with transaction() as conn:
        conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?", params)


def claim_posts_for_user(user_id: int, author_key: str) -> int:
    """把某匿名键发布的内容认领到用户，兼容旧数据。"""
    if not user_id or not author_key:
        return 0
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE posts SET user_id=? WHERE author_key=? AND user_id=0",
            (user_id, author_key),
        )
        return int(cur.rowcount)


def claim_comments_for_user(user_id: int, author_key: str) -> int:
    if not user_id or not author_key:
        return 0
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE comments SET user_id=? WHERE author_key=? AND user_id=0",
            (user_id, author_key),
        )
        return int(cur.rowcount)


def claim_contact_requests_for_user(user_id: int, author_key: str) -> int:
    """登录后把旧匿名身份的联系方式申请迁到稳定用户身份 u{id}。"""
    if not user_id or not author_key:
        return 0
    target = f"u{user_id}"
    if target == author_key:
        return 0
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE OR IGNORE contact_requests SET requester_key=? WHERE requester_key=?",
            (target, author_key),
        )
        return int(cur.rowcount)


def create_session(user_id: int, token_hash: str, expires_at: str) -> int:
    with transaction() as conn:
        cur = conn.execute(
            "INSERT INTO user_sessions (user_id, token_hash, expires_at, created_at) VALUES (?,?,?,?)",
            (user_id, token_hash, expires_at, now_iso()),
        )
        return int(cur.lastrowid)


def get_session(token_hash: str) -> dict | None:
    row = get_conn().execute(
        """SELECT s.*, u.username, u.nickname, u.role, u.status
           FROM user_sessions s JOIN users u ON u.id=s.user_id
           WHERE s.token_hash=?""",
        (token_hash,),
    ).fetchone()
    return dict(row) if row else None


def delete_session(token_hash: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM user_sessions WHERE token_hash=?", (token_hash,))


def delete_expired_sessions() -> int:
    # 会话过期时间在 main.py 里用 UTC 写入，这里必须用同一时区比较，
    # 否则本地时区 +08 的字符串会把刚创建的会话误判为过期。
    cutoff = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with transaction() as conn:
        cur = conn.execute(
            "DELETE FROM user_sessions WHERE expires_at<?", (cutoff,)
        )
        return int(cur.rowcount)


def list_users(limit: int = 100, keyword: str = "", role: str = "",
               status: str = "") -> list[dict]:
    sql = """SELECT u.id, u.username, u.nickname, u.role, u.status, u.created_at,
                    u.last_login_at,
                    (SELECT COUNT(*) FROM posts p WHERE p.user_id=u.id) AS post_count,
                    (SELECT COUNT(*) FROM comments c WHERE c.user_id=u.id) AS comment_count
             FROM users u WHERE 1=1"""
    params: list[Any] = []
    if keyword:
        sql += " AND (u.username LIKE ? OR u.nickname LIKE ?)"
        params.extend([f"%{keyword}%", f"%{keyword}%"])
    if role:
        sql += " AND u.role=?"
        params.append(role)
    if status:
        sql += " AND u.status=?"
        params.append(status)
    sql += " ORDER BY u.id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in get_conn().execute(sql, params).fetchall()]


def user_stats() -> dict:
    conn = get_conn()
    return {
        "total": int(conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]),
        "active": int(conn.execute(
            "SELECT COUNT(*) c FROM users WHERE status='active'").fetchone()["c"]),
        "admins": int(conn.execute(
            "SELECT COUNT(*) c FROM users WHERE role='admin'").fetchone()["c"]),
        "new_7d": int(conn.execute(
            "SELECT COUNT(*) c FROM users WHERE created_at>=datetime('now','-7 days')"
        ).fetchone()["c"]),
    }


def add_audit(actor_id: int, actor_name: str, action: str, target_type: str = "",
              target_id: int = 0, detail: str = "") -> int:
    with transaction() as conn:
        cur = conn.execute(
            """INSERT INTO audit_logs
               (actor_id, actor_name, action, target_type, target_id, detail, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (actor_id, actor_name[:32], action, target_type, int(target_id), detail[:300], now_iso()),
        )
        return int(cur.lastrowid)


def list_audit(limit: int = 100, action: str = "") -> list[dict]:
    sql = "SELECT * FROM audit_logs WHERE 1=1"
    params: list[Any] = []
    if action:
        sql += " AND action LIKE ?"
        params.append(f"%{action}%")
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in get_conn().execute(sql, params).fetchall()]


def list_posts_admin(limit: int = 100, board: str = "", status: str = "",
                     keyword: str = "") -> list[dict]:
    sql = """SELECT p.*, u.nickname AS user_nickname
             FROM posts p LEFT JOIN users u ON u.id=p.user_id
             WHERE 1=1"""
    params: list[Any] = []
    if board and board != "all":
        sql += " AND p.board=?"
        params.append(board)
    if status and status != "all":
        sql += " AND p.status=?"
        params.append(status)
    if keyword:
        sql += " AND (p.content LIKE ? OR p.title LIKE ?)"
        params.extend([f"%{keyword}%", f"%{keyword}%"])
    sql += " ORDER BY p.id DESC LIMIT ?"
    params.append(limit)
    return [_hydrate_post(r) | {"user_nickname": r["user_nickname"] or ""}
            for r in get_conn().execute(sql, params).fetchall()]


def posts_by_user(user_id: int, limit: int = 100) -> list[dict]:
    rows = get_conn().execute(
        "SELECT * FROM posts WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)
    ).fetchall()
    return [_hydrate_post(r) for r in rows]


def post_status_counts() -> dict[str, int]:
    rows = get_conn().execute(
        "SELECT status, COUNT(*) c FROM posts GROUP BY status"
    ).fetchall()
    return {r["status"]: int(r["c"]) for r in rows}


def daily_post_counts(days: int = 7) -> list[dict]:
    rows = get_conn().execute(
        """SELECT date(created_at) AS day, COUNT(*) c FROM posts
           WHERE created_at>=datetime('now', ?) GROUP BY day ORDER BY day ASC""",
        (f"-{days} days",),
    ).fetchall()
    return [{"day": r["day"], "count": int(r["c"])} for r in rows]


def user_content_counts(user_id: int) -> dict[str, int]:
    conn = get_conn()
    return {
        "posts": int(conn.execute(
            "SELECT COUNT(*) c FROM posts WHERE user_id=?", (user_id,)
        ).fetchone()["c"]),
        "comments": int(conn.execute(
            "SELECT COUNT(*) c FROM comments WHERE user_id=?", (user_id,)
        ).fetchone()["c"]),
    }
