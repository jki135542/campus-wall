"""校园墙 —— FastAPI 后端。

综合性校园墙，6 个板块共用一套投稿表，AI 分三层介入：

  理解层  extractor  口语投稿 → 结构化字段
  连接层  matcher    跨帖匹配（寻物↔招领、招聘↔求职、拼车↔拼车 …）
  守护层  risk       风险识别（兼职诈骗、学术诚信、出行安全、冒领、隐私）

板块（board）只管展示与筛选，抽取/匹配/风险一律按帖子类型（kind）走：
  失物招领板块 = 寻物启事 + 失物招领；兼职板块 = 兼职招聘 + 求兼职。

纠纷庭额外走完整的案情分析（analyzer），带版本号与反转改判。

接口：
  GET  /api/boards                        板块定义（含每种帖子类型的字段表与配色）
  GET  /api/health                        健康检查
  GET  /api/rules                         规则库
  GET  /api/posts                         列表（board / kind / keyword / status 过滤）
  POST /api/upload                        上传图片 / 附件（返回附件 id，发帖或评论时绑定）
  POST /api/posts                         投稿（自动抽取字段 + 风险 + 匹配）
  GET  /api/posts/{id}                    详情
  DELETE /api/posts/{id}                  删除（需管理员口令）
  POST /api/posts/{id}/comments           评论（纠纷庭触发聚类与重分析）
  POST /api/posts/{id}/vote               纠纷庭投票
  POST /api/posts/{id}/reanalyze          纠纷庭手动重分析
  POST /api/posts/{id}/contact/request    申请查看联系方式（带备注）
  GET  /api/posts/{id}/contact/requests   发布人查看申请列表
  POST /api/posts/{id}/contact/requests/{rid}/decide  发布人同意 / 拒绝
  POST /api/posts/{id}/contact            查看联系方式（仅发布人或已获同意）
  POST /api/posts/{id}/close              发布人标记已完结
  POST /api/posts/{id}/reopen             发布人取消已完结
  GET  /api/posts/{id}/matches            重新计算匹配
  POST /api/posts/{id}/report             举报投稿（进入后台待处理队列）
  GET  /api/admin/reports                 后台：举报列表（需 X-Admin-Token）
  POST /api/admin/reports/{id}/resolve    后台：处理举报（hide / dismiss）
  GET  /api/admin/hidden                  后台：已隐藏的投稿
  POST /api/admin/posts/{id}/restore      后台：恢复被隐藏的投稿
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import analyzer
import boards
import config
import db
import extractor
import httpx
import llm  # noqa: F401  保留导入，便于启动期发现依赖缺失
import matcher
import risk

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("campus.main")

app = FastAPI(title=config.SITE_NAME, docs_url="/api/docs", redoc_url=None)


# ------------------------------------------------------------- startup

@app.on_event("startup")
async def on_startup() -> None:
    db.init_db()
    mode = "离线规则引擎" if not config.llm_configured() else f"模型 {config.LLM_MODEL}"
    log.info("数据库就绪：%s", config.DB_PATH)
    log.info("AI 模式：%s", mode)
    log.info("板块数：%d，帖子类型数：%d，规则库条款数：%d",
             len(boards.BOARDS), len(boards.KINDS), len(analyzer.load_rules()))
    if config.ADMIN_TOKEN_IS_DEFAULT:
        log.warning("管理后台正在使用默认口令 change-me-password，正式部署请在 .env 修改 ADMIN_TOKEN")
    try:
        ensure_admin_account()
    except Exception as exc:  # 管理员账号初始化失败不影响其他功能
        log.warning("管理员账号初始化失败：%s", exc)


# --------------------------------------------------------------- utils

def client_key(request: Request) -> str:
    """匿名标识：IP + UA 哈希，不落任何个人信息。"""
    ip = request.client.host if request.client else "unknown"
    ua = request.headers.get("user-agent", "")
    return hashlib.sha256(f"{ip}|{ua}".encode("utf-8")).hexdigest()[:16]


def actor_key(request: Request, payload_key: str | None = None) -> str:
    """当前操作者的匿名标识。

    优先用前端带来的 author_key（存在浏览器 localStorage，跨页面稳定），
    否则退回到 IP+UA 哈希。发布人身份、联系方式申请都靠它识别。
    """
    key = (payload_key or request.headers.get("x-author-key") or "").strip()
    return (key or client_key(request))[:32]


# 示例数据统一用这个 author_key，它不对应任何真实用户；为了让演示帖也能被操作，
# 权限判断把它视作「任何人可操作」。
DEMO_AUTHOR = "seed"


def is_author(post: dict, actor: str) -> bool:
    return post.get("author_key") == actor or post.get("author_key") == DEMO_AUTHOR


# ------------------------------------------------------------- 用户认证

def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 120_000
    ).hex()
    return digest, salt


def verify_password(password: str, digest: str, salt: str) -> bool:
    candidate, _ = hash_password(password, salt)
    return hmac.compare_digest(candidate, digest)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def session_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("x-session-token")
            or request.cookies.get("cw_session") or "").strip()


def current_user(request: Request) -> dict | None:
    token = session_token(request)
    if not token:
        return None
    row = db.get_session(token_hash(token))
    if not row:
        return None
    if row["status"] != "active":
        raise HTTPException(status_code=403, detail="账号已被停用")
    try:
        expires = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        expires = datetime.now(timezone.utc)
    if expires < datetime.now(timezone.utc):
        db.delete_session(token_hash(token))
        return None
    return {
        "id": row["user_id"],
        "username": row["username"],
        "nickname": row["nickname"],
        "role": row["role"],
        "status": row["status"],
    }


def require_user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


def identity_key(request: Request, payload_key: str | None = None) -> str:
    """社交行为身份：登录用户用稳定 u{id}，匿名仍用浏览器 author_key。

    这样登录后在手机/电脑上都能看到自己的申请状态；旧匿名数据由登录时的
    claim_* 函数认领到用户，不会丢。
    """
    user = current_user(request)
    if user:
        return f"u{user['id']}"
    return actor_key(request, payload_key)


def owns_post(post: dict, request: Request) -> bool:
    """严格作者身份：用于联系方式这类不能放给演示身份的权限。"""
    if post.get("author_key") == actor_key(request):
        return True
    user = current_user(request)
    return bool(user and post.get("user_id") and int(post["user_id"]) == user["id"])


def can_manage_post(post: dict, request: Request) -> bool:
    """管理帖子的权限：旧匿名作者 / 登录作者 / 管理员。seed 演示帖仍可代操作。"""
    if is_author(post, actor_key(request)):
        return True
    if owns_post(post, request):
        return True
    user = current_user(request)
    return bool(user and user["role"] == "admin")


def can_reopen_post(post: dict, request: Request) -> bool:
    """取消已完结仅限管理员和发帖人本人（seed 示例帖 / 普通访客不可取消）。"""
    user = current_user(request)
    if user and user.get("role") == "admin":
        return True
    token = request.headers.get("x-admin-token") or request.query_params.get("token") or ""
    if token and hmac.compare_digest(token, config.ADMIN_TOKEN):
        return True
    if user and post.get("user_id") and int(post["user_id"]) == user["id"]:
        return True
    # 历史匿名帖（未绑定账号、非 seed 示例帖）：只有原设备匿名作者本人可取消
    if (not post.get("user_id") and post.get("author_key")
            and post.get("author_key") != DEMO_AUTHOR):
        return post.get("author_key") == actor_key(request)
    return False


def admin_context(request: Request) -> dict | None:
    """后台身份：会话管理员优先，否则兼容原有的 ADMIN_TOKEN。"""
    user = current_user(request)
    if user and user["role"] == "admin":
        return user
    token = request.headers.get("x-admin-token") or request.query_params.get("token") or ""
    if token and hmac.compare_digest(token, config.ADMIN_TOKEN):
        return {"id": 0, "username": "admin", "nickname": "管理员", "role": "admin"}
    return None


def require_admin_user(request: Request) -> dict:
    admin = admin_context(request)
    if not admin:
        raise HTTPException(status_code=401, detail="需要管理员权限")
    return admin


def create_session_token(user_id: int) -> str:
    token = secrets.token_urlsafe(36)
    expires = datetime.now(timezone.utc) + timedelta(hours=config.SESSION_TTL_HOURS)
    db.create_session(user_id, token_hash(token), expires.isoformat())
    return token


def set_session_cookie(response: JSONResponse, token: str) -> JSONResponse:
    response.set_cookie(
        "cw_session", token,
        max_age=config.SESSION_TTL_HOURS * 3600,
        httponly=True, samesite="lax", secure=False,
    )
    return response


def auth_payload(user: dict, token: str, claimed: int = 0) -> dict:
    return {
        "ok": True,
        "token": token,
        "user": user,
        "claimed_posts": claimed,
        "expires_hours": config.SESSION_TTL_HOURS,
    }


def check_block_words(text: str) -> str | None:
    for w in config.BLOCK_WORDS:
        if w and w in text:
            return w
    return None


def detect_pii(text: str) -> list[str]:
    """检测明显的个人信息，返回命中的类型。

    注意：不能用 \\b 做边界——Python 正则里中文字符也属于 \\w，
    「是13800138000」这种写法 \\b 不会触发，必须用数字前后的负向断言。
    """
    hits: list[str] = []
    if re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", text):
        hits.append("手机号")
    if re.search(r"(?<!\d)[1-9]\d{7,11}(?!\d)", text):
        hits.append("疑似学号/QQ号")
    return hits


def mask_contact(contact: str) -> str:
    """联系方式脱敏展示：wx_abc123 → wx_***123"""
    if not contact:
        return ""
    if len(contact) <= 4:
        return contact[:1] + "***"
    return contact[:2] + "***" + contact[-3:]


def require_admin(request: Request) -> None:
    """校验管理员口令。口令从请求头 X-Admin-Token 或 ?token= 读取。"""
    token = request.headers.get("x-admin-token") or request.query_params.get("token") or ""
    # 定长比较，避免通过响应时间逐位试探口令
    if not token or not hmac.compare_digest(token, config.ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="管理员口令不正确")


def get_visible_post(post_id: int) -> dict:
    post = db.get_post(post_id)
    if not post or post["status"] == "hidden":
        raise HTTPException(status_code=404, detail="投稿不存在")
    return post


# --------------------------------------------------------------- models

class PostIn(BaseModel):
    content: str = Field(..., min_length=4)
    board: str = Field(default="dispute")
    kind: str = Field(default="")
    contact: str = Field(default="", max_length=40)
    author_key: str | None = None
    attachment_ids: list[int] = Field(default_factory=list)


class CommentIn(BaseModel):
    content: str = Field(..., min_length=2)
    stance: str = Field(default="neutral")
    author_key: str | None = None
    attachment_ids: list[int] = Field(default_factory=list)


class VoteIn(BaseModel):
    stance: str = Field(...)
    voter_key: str | None = None


class ReportIn(BaseModel):
    reason: str = Field(default="其他", max_length=20)
    detail: str = Field(default="", max_length=200)
    reporter_key: str | None = None


class AdminActionIn(BaseModel):
    action: str = Field(...)


class ContactRequestIn(BaseModel):
    note: str = Field(default="", max_length=100)
    requester_key: str | None = None


class DecideIn(BaseModel):
    action: str = Field(...)  # approve / reject


class RegisterIn(BaseModel):
    username: str = Field(..., min_length=3, max_length=24)
    nickname: str = Field(..., min_length=1, max_length=32)
    password: str = Field(..., min_length=6, max_length=64)
    author_key: str | None = None


class LoginIn(BaseModel):
    username: str = Field(..., min_length=3, max_length=24)
    password: str = Field(..., min_length=6, max_length=64)
    author_key: str | None = None


class AdminLoginIn(BaseModel):
    token: str = Field(default="")
    username: str = Field(default="")
    password: str = Field(default="")
    author_key: str | None = None


def ensure_admin_account(author: str = "") -> dict:
    """确保固定的管理员账号存在且密码/角色/状态与 .env 配置一致。

    网页管理员登录和普通登录都可用 ADMIN_USERNAME / ADMIN_PASSWORD 登录。
    """
    username = config.ADMIN_USERNAME.strip().lower()
    user = db.get_user_by_username(username)
    digest, salt = hash_password(config.ADMIN_PASSWORD)
    password_hash = f"{salt}${digest}"
    if not user:
        user_id = db.create_user(
            username, "管理员", password_hash,
            author or f"admin_{secrets.token_hex(4)}", role="admin",
        )
    else:
        user_id = user["id"]
        db.set_user_password(user_id, password_hash)
        if user.get("role") != "admin" or user.get("status") != "active":
            db.update_user_profile(user_id, role="admin", status="active")
    return db.get_user(user_id)


class WechatCallbackIn(BaseModel):
    code: str = Field(..., min_length=1)
    author_key: str | None = None


class WxMiniLoginIn(BaseModel):
    code: str = Field(..., min_length=1)
    author_key: str | None = None


class UserUpdateIn(BaseModel):
    action: str = Field(...)  # role / status / nickname
    value: str = Field(..., min_length=1, max_length=32)


class PostStatusIn(BaseModel):
    status: str = Field(...)  # open / hidden / closed


REPORT_REASONS = ["垃圾广告", "人身攻击", "泄露隐私", "虚假信息", "其他"]


# --------------------------------------------------------------- routes

@app.get("/api/boards")
async def get_boards() -> dict:
    return {
        "boards": boards.public_boards(),
        "counts": db.count_by_board(),
        "kinds": {k: {"label": v["label"], "color": v["color"]} for k, v in boards.KINDS.items()},
        "disclaimer": config.SITE_DISCLAIMER,
    }


@app.get("/api/health")
async def health() -> dict:
    return {
        "ok": True,
        "site": config.SITE_NAME,
        "disclaimer": config.SITE_DISCLAIMER,
        "llm": config.llm_configured(),
        "model": config.LLM_MODEL if config.llm_configured() else None,
        "offline_mode": config.OFFLINE_MODE,
        "rules": len(analyzer.load_rules()),
        "boards": len(boards.BOARDS),
        "kinds": len(boards.KINDS),
        "stats": db.count_all(),
        "reanalyze_threshold": config.REANALYZE_FACT_THRESHOLD,
    }


@app.get("/api/rules")
async def get_rules() -> dict:
    return {"rules": analyzer.load_rules()}


# ------------------------------------------------------------------ 用户

@app.get("/api/auth/config")
async def auth_config() -> dict:
    return {
        "local_enabled": True,
        "wechat_enabled": bool(
            config.WECHAT_APPID and config.WECHAT_SECRET and config.WECHAT_REDIRECT_URI
        ),
        "wx_mini_enabled": bool(config.WX_MINI_APPID and config.WX_MINI_SECRET),
        "session_hours": config.SESSION_TTL_HOURS,
    }


@app.post("/api/auth/register")
async def register(payload: RegisterIn, request: Request) -> JSONResponse:
    username = payload.username.strip().lower()
    if not re.fullmatch(r"[a-zA-Z0-9_]{3,24}", username):
        raise HTTPException(status_code=400, detail="用户名只能是 3~24 位字母、数字或下划线")
    nickname = payload.nickname.strip()
    if check_block_words(nickname) or detect_pii(nickname):
        raise HTTPException(status_code=400, detail="昵称含敏感或个人信息，请换一个")
    if db.get_user_by_username(username):
        raise HTTPException(status_code=400, detail="用户名已被注册")

    author = actor_key(request, payload.author_key)
    bound = db.get_user_by_author_key(author)
    if bound:
        raise HTTPException(status_code=409, detail="当前浏览器已绑定账号，请先登录或退出")

    digest, salt = hash_password(payload.password)
    user_id = db.create_user(
        username, nickname, f"{salt}${digest}", author,
        role="user", wx_openid="",
    )
    claimed = db.claim_posts_for_user(user_id, author)
    db.claim_comments_for_user(user_id, author)
    db.claim_contact_requests_for_user(user_id, author)
    db.add_audit(user_id, nickname, "register", "user", user_id, "本地账号注册")
    user = db.get_user(user_id)
    token = create_session_token(user_id)
    data = auth_payload(user, token, claimed)
    return set_session_cookie(JSONResponse(data), token)


@app.post("/api/auth/login")
async def login(payload: LoginIn, request: Request) -> JSONResponse:
    username = payload.username.strip().lower()
    row = db.get_auth_user(username)
    if not row or not row["password_hash"]:
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    try:
        salt, digest = row["password_hash"].split("$", 1)
    except ValueError:
        raise HTTPException(status_code=500, detail="账号密码数据异常")
    if not verify_password(payload.password, digest, salt):
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    if row["status"] != "active":
        raise HTTPException(status_code=403, detail="账号已被停用")

    author = actor_key(request, payload.author_key)
    bound = db.get_user_by_author_key(author)
    if bound and bound["id"] != row["id"]:
        raise HTTPException(status_code=409, detail="当前浏览器已绑定其他账号，请清除浏览器身份后再试")
    if not bound:
        db.update_user_login(row["id"], author)
        claim = db.claim_posts_for_user(row["id"], author)
        db.claim_comments_for_user(row["id"], author)
        db.claim_contact_requests_for_user(row["id"], author)
    else:
        db.update_user_login(row["id"])
        claim = 0
    db.add_audit(row["id"], row["nickname"], "login", "user", row["id"], "本地账号登录")
    user = db.get_user(row["id"])
    token = create_session_token(row["id"])
    return set_session_cookie(JSONResponse(auth_payload(user, token, claim)), token)


@app.post("/api/auth/admin-login")
async def admin_login(payload: AdminLoginIn, request: Request) -> JSONResponse:
    """管理员登录：固定的 ADMIN_USERNAME / ADMIN_PASSWORD，兼容旧 ADMIN_TOKEN。"""
    uname = payload.username.strip().lower()
    name_ok = not uname or uname == config.ADMIN_USERNAME.strip().lower()
    pwd_ok = bool(payload.password) and name_ok and hmac.compare_digest(
        payload.password, config.ADMIN_PASSWORD
    )
    legacy_ok = bool(payload.token) and hmac.compare_digest(payload.token, config.ADMIN_TOKEN)
    if not (pwd_ok or legacy_ok):
        raise HTTPException(status_code=401, detail="管理员账号或密码不正确")
    author = actor_key(request, payload.author_key)
    current_admin = ensure_admin_account(author)
    user_id = current_admin["id"]
    bound = db.get_user_by_author_key(author)
    if not bound:
        db.claim_posts_for_user(user_id, author)
        db.claim_comments_for_user(user_id, author)
        db.claim_contact_requests_for_user(user_id, author)
    db.update_user_login(user_id, author if not bound else "")
    db.add_audit(user_id, current_admin.get("nickname", "管理员"), "admin_login",
                 "user", user_id, "管理员账号登录")
    current = db.get_user(user_id)
    token = create_session_token(user_id)
    return set_session_cookie(JSONResponse(auth_payload(current, token)), token)


WECHAT_STATE_TTL = 600


def _wechat_state_secret() -> bytes:
    return (config.WECHAT_SECRET or config.ADMIN_TOKEN).encode("utf-8")


def make_wechat_state(redirect: str = "/") -> str:
    """生成带时间戳 + HMAC 的 OAuth state，回调时校验防 CSRF。"""
    path = redirect if redirect.startswith("/") and not redirect.startswith("//") else "/"
    ts = str(int(time.time()))
    payload = f"{ts}|{path}"
    sig = hmac.new(_wechat_state_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    raw = f"{payload}|{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def parse_wechat_state(state: str) -> str:
    try:
        pad = "=" * (-len(state) % 4)
        raw = base64.urlsafe_b64decode(state + pad).decode("utf-8")
        ts, path, sig = raw.split("|", 2)
        payload = f"{ts}|{path}"
        expected = hmac.new(_wechat_state_secret(), payload.encode("utf-8"),
                            hashlib.sha256).hexdigest()[:24]
        if not hmac.compare_digest(sig, expected):
            raise ValueError("bad signature")
        if abs(time.time() - int(ts)) > WECHAT_STATE_TTL:
            raise ValueError("expired")
        return path
    except Exception:
        raise HTTPException(status_code=400, detail="微信授权状态已失效，请重新发起登录")


@app.get("/api/auth/wechat/url")
async def wechat_url(redirect: str = "/") -> dict:
    if not config.WECHAT_APPID or not config.WECHAT_SECRET or not config.WECHAT_REDIRECT_URI:
        raise HTTPException(status_code=501, detail="未配置微信登录，请在 .env 填写 WECHAT_APPID / WECHAT_SECRET / WECHAT_REDIRECT_URI")
    params = {
        "appid": config.WECHAT_APPID,
        "redirect_uri": config.WECHAT_REDIRECT_URI,
        "response_type": "code",
        "scope": "snsapi_userinfo",
        "state": make_wechat_state(redirect),
    }
    # 微信要求末尾保留原始 #wechat_redirect 片段，不能交给 urlencode 编码
    return {"url": "https://open.weixin.qq.com/connect/oauth2/authorize?" + urlencode(params) + "#wechat_redirect"}


@app.post("/api/auth/wechat/callback")
async def wechat_callback(payload: WechatCallbackIn, request: Request) -> JSONResponse:
    if not config.WECHAT_APPID or not config.WECHAT_SECRET:
        raise HTTPException(status_code=501, detail="未配置微信登录")
    params = {
        "appid": config.WECHAT_APPID,
        "secret": config.WECHAT_SECRET,
        "code": payload.code,
        "grant_type": "authorization_code",
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            token_res = await client.get(
                "https://api.weixin.qq.com/sns/oauth2/access_token", params=params
            )
            token_data = token_res.json()
            openid = token_data.get("openid")
            access_token = token_data.get("access_token")
            if not openid or not access_token:
                raise HTTPException(status_code=400, detail=token_data.get("errmsg", "微信登录失败"))
            info_res = await client.get(
                "https://api.weixin.qq.com/sns/userinfo",
                params={"access_token": access_token, "openid": openid, "lang": "zh_CN"},
            )
            info = info_res.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"微信接口请求失败：{exc}")

    nickname = str(info.get("nickname") or "微信用户").strip()[:32]
    if check_block_words(nickname) or detect_pii(nickname):
        nickname = "微信用户"
    author = actor_key(request, payload.author_key)
    user = db.get_user_by_wx_openid(openid)
    if user:
        user_id = user["id"]
        bound = db.get_user_by_author_key(author)
        if not bound:
            db.update_user_login(user_id, author)
            claim = db.claim_posts_for_user(user_id, author)
            db.claim_comments_for_user(user_id, author)
            db.claim_contact_requests_for_user(user_id, author)
        else:
            db.update_user_login(user_id)
            claim = 0
    else:
        bound = db.get_user_by_author_key(author)
        if bound:
            raise HTTPException(status_code=409, detail="当前浏览器已绑定其他账号，请先退出登录")
        username = "wx_" + hashlib.sha256(openid.encode()).hexdigest()[:12]
        secret = secrets.token_hex(16)
        digest, salt = hash_password(secret)
        user_id = db.create_user(username, nickname, f"{salt}${digest}", author,
                                 role="user", wx_openid=openid)
        claim = db.claim_posts_for_user(user_id, author)
        db.claim_comments_for_user(user_id, author)
        db.claim_contact_requests_for_user(user_id, author)
    db.add_audit(user_id, nickname, "wechat_login", "user", user_id, "微信账号登录")
    current = db.get_user(user_id)
    token = create_session_token(user_id)
    return set_session_cookie(JSONResponse(auth_payload(current, token, claim)), token)


@app.get("/api/auth/wechat/callback")
async def wechat_callback_get(request: Request, code: str, state: str = "") -> RedirectResponse:
    """微信 OAuth 浏览器回调：校验 state、换会话 cookie 后跳回用户中心。"""
    parse_wechat_state(state)
    result = await wechat_callback(
        WechatCallbackIn(code=code, author_key=request.headers.get("x-author-key") or None),
        request,
    )
    redirect = RedirectResponse(url="/#/me?login=wechat", status_code=302)
    cookie = result.headers.get("set-cookie")
    if cookie:
        redirect.headers.append("set-cookie", cookie)
    return redirect


@app.post("/api/auth/wx-mini-login")
async def wx_mini_login(payload: WxMiniLoginIn, request: Request) -> JSONResponse:
    """小程序 wx.login 登录：code 换 openid，复用或创建 wx_ 用户，返回 JSON token。"""
    if not config.WX_MINI_APPID or not config.WX_MINI_SECRET:
        raise HTTPException(status_code=501, detail="未配置小程序登录，请在 .env 填写 WX_MINI_APPID / WX_MINI_SECRET")
    params = {
        "appid": config.WX_MINI_APPID,
        "secret": config.WX_MINI_SECRET,
        "js_code": payload.code,
        "grant_type": "authorization_code",
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            res = await client.get("https://api.weixin.qq.com/sns/jscode2session", params=params)
            data = res.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"微信接口请求失败：{exc}")
    openid = data.get("openid")
    if not openid:
        raise HTTPException(status_code=400, detail=data.get("errmsg") or "微信登录失败")

    author = actor_key(request, payload.author_key)
    user = db.get_user_by_wx_openid(openid)
    if user:
        user_id = user["id"]
        if user.get("status") != "active":
            raise HTTPException(status_code=403, detail="账号已被停用")
        bound = db.get_user_by_author_key(author)
        if not bound:
            db.update_user_login(user_id, author)
            claim = db.claim_posts_for_user(user_id, author)
            db.claim_comments_for_user(user_id, author)
            db.claim_contact_requests_for_user(user_id, author)
        else:
            db.update_user_login(user_id)
            claim = 0
    else:
        bound = db.get_user_by_author_key(author)
        if bound:
            raise HTTPException(status_code=409, detail="当前设备已绑定其他账号，请先退出登录")
        # 不直接暴露 openid，用户名用哈希前缀（与网页微信登录一致）
        digest = hashlib.sha256(openid.encode()).hexdigest()
        username = "wx_" + digest[:12]
        if db.get_user_by_username(username):
            username = "wx_" + digest[:20]
        user_id = db.create_user(username, "微信用户", "", author, role="user", wx_openid=openid)
        claim = db.claim_posts_for_user(user_id, author)
        db.claim_comments_for_user(user_id, author)
        db.claim_contact_requests_for_user(user_id, author)

    db.add_audit(user_id, "微信用户", "wx_mini_login", "user", user_id, "小程序微信登录")
    current = db.get_user(user_id)
    token = create_session_token(user_id)
    return JSONResponse(auth_payload(current, token, claim))


@app.get("/api/me")
async def me(request: Request) -> dict:
    user = require_user(request)
    posts = db.posts_by_user(user["id"], limit=5)
    counts = db.user_content_counts(user["id"])
    return {"user": user, "recent_posts": posts, "counts": counts}


@app.get("/api/me/posts")
async def my_posts(request: Request, limit: int = 100) -> dict:
    user = require_user(request)
    return {"posts": db.posts_by_user(user["id"], limit=min(200, max(1, limit)))}


@app.post("/api/auth/logout")
async def logout(request: Request) -> dict:
    token = session_token(request)
    if token:
        db.delete_session(token_hash(token))
    db.delete_expired_sessions()
    response = JSONResponse({"ok": True})
    response.delete_cookie("cw_session")
    return response


# ------------------------------------------------------------------ 列表

@app.get("/api/posts")
async def list_posts(request: Request, board: str | None = None, kind: str | None = None,
                     tag: str | None = None, status: str | None = None,
                     keyword: str | None = None, limit: int = 50) -> dict:
    limit = max(1, min(100, limit))
    posts = db.list_posts(limit=limit, board=board, kind=kind, tag=tag,
                          status=status, keyword=keyword)
    ids = [p["id"] for p in posts]
    analyses = db.latest_analyses_bulk(ids)
    viewer = identity_key(request)
    votes = db.get_votes_bulk(ids, viewer)
    comment_counts = db.count_comments_bulk(ids)
    match_counts = db.count_matches_bulk(ids)
    att_map = db.attachments_by_post(ids)

    items = []
    for p in posts:
        a = analyses.get(p["id"])
        items.append({
            "id": p["id"],
            "board": p["board"],
            "board_name": boards.board_name(p["board"]),
            "kind": p["kind"],
            "kind_label": boards.kind_label(p["kind"]) if p["kind"] else boards.board_name(p["board"]),
            "kind_color": boards.kind_color(p["kind"]) if p["kind"] else "ink",
            "title": p["title"],
            "content": p["content"],
            "tag": p["tag"],
            "fields": p["fields"],
            "risk": p["risk"],
            "has_contact": bool(p["contact"]),
            "is_mine": owns_post(p, request),
            "can_manage": can_manage_post(p, request),
            "status": p["status"],
            "created_at": p["created_at"],
            "comment_count": comment_counts.get(p["id"], 0),
            "match_count": match_counts.get(p["id"], 0),
            "attachments": att_map.get(p["id"], []),
            "votes": votes.get(p["id"], {"support": 0, "oppose": 0, "mine": None}),
            "analysis": a if p["board"] == "dispute" else None,
        })
    return {"posts": items, "total": len(items)}


# ------------------------------------------------------------------ 详情

@app.get("/api/posts/{post_id}")
async def get_post(post_id: int, request: Request) -> dict:
    post = get_visible_post(post_id)

    viewer = identity_key(request)
    is_dispute = post["board"] == "dispute"
    mine = can_manage_post(post, request)
    # 联系方式的「发布人」必须严格匹配：示例帖（author_key=seed）虽然允许任何人
    # 代为处理（演示用），但看联系方式仍然要走「申请 → 同意」流程。
    owns_contact = owns_post(post, request)
    has_contact = bool(post["contact"])

    # 联系方式状态机：none / mine / approved / pending / rejected / locked
    my_req = db.get_contact_request(post_id, viewer) if has_contact and not owns_contact else None
    contact_state = "none"
    if has_contact:
        if owns_contact:
            contact_state = "mine"
        elif my_req and my_req["status"] == "approved":
            contact_state = "approved"
        elif my_req and my_req["status"] == "pending":
            contact_state = "pending"
        elif my_req and my_req["status"] == "rejected":
            contact_state = "rejected"
        else:
            contact_state = "locked"

    pending_requests = []
    if has_contact and mine:
        pending_requests = [
            {"id": r["id"], "note": r["note"], "created_at": r["created_at"]}
            for r in db.list_contact_requests(post_id, "pending")
        ]

    post_attachments = db.attachments_by_post([post_id]).get(post_id, [])
    comments = db.get_comments(post_id)
    comment_att = db.attachments_by_comment([c["id"] for c in comments])
    for c in comments:
        c["attachments"] = comment_att.get(c["id"], [])

    return {
        "post": {
            "attachments": post_attachments,
            "id": post["id"],
            "board": post["board"],
            "board_name": boards.board_name(post["board"]),
            "kind": post["kind"],
            "kind_label": boards.kind_label(post["kind"]) if post["kind"] else boards.board_name(post["board"]),
            "kind_color": boards.kind_color(post["kind"]) if post["kind"] else "ink",
            "title": post["title"],
            "content": post["content"],
            "tag": post["tag"],
            "fields": post["fields"],
            "risk": post["risk"],
            "has_contact": has_contact,
            "contact_masked": mask_contact(post["contact"]),
            "contact_state": contact_state,
            "my_request": ({"status": my_req["status"], "note": my_req["note"]} if my_req else None),
            "pending_contact_requests": pending_requests,
            "contact_views": db.count_contact_views(post_id),
            "is_mine": owns_contact,
            "can_manage": mine,
            "can_reopen": can_reopen_post(post, request),
            "status": post["status"],
            "created_at": post["created_at"],
        },
        "board": boards.get_board(post["board"]),
        "kind": boards.kind_def(post["kind"]),
        "analyses": db.get_analyses(post_id) if is_dispute else [],
        "comments": comments,
        "clusters": db.get_clusters(post_id) if is_dispute else [],
        "votes": db.get_votes(post_id, viewer) if is_dispute else None,
        "matches": db.get_matches(post_id, limit=5),
        "disclaimer": config.SITE_DISCLAIMER,
    }


# ------------------------------------------------------------------ 投稿

@app.post("/api/posts")
async def create_post(payload: PostIn, request: Request) -> dict:
    board, kind = boards.normalize_board_kind(payload.board, payload.kind)
    content = payload.content.strip()
    if len(content) > config.MAX_POST_LENGTH:
        raise HTTPException(status_code=400, detail=f"内容超过 {config.MAX_POST_LENGTH} 字")
    hit = check_block_words(content)
    if hit:
        raise HTTPException(status_code=400, detail=f"内容含「{hit}」等敏感信息，请删除后再发布")

    # 纠纷庭禁止留联系方式（防止人肉）；其他板块允许单独填联系方式字段
    contact = payload.contact.strip()
    if board == "dispute" and contact:
        raise HTTPException(status_code=400, detail="纠纷庭不支持留联系方式，避免演变成人肉搜索")
    pii = detect_pii(content)
    if pii:
        raise HTTPException(status_code=400,
                            detail=f"正文检测到{'、'.join(pii)}，请先匿名化处理（联系方式请填在专用栏）")

    # 发帖必须登录（前台仍不展示账号信息）
    viewer_user = require_user(request)
    author = identity_key(request, payload.author_key)
    user_id = viewer_user["id"]

    # 理解层：抽结构化字段（按 kind 走）
    ex = await extractor.extract(kind, content)
    fields = ex["fields"]

    # 守护层：风险识别
    rk = await risk.assess(kind, content, fields)
    if rk["level"] == "high":
        hard = [f for f in rk["flags"]
                if f["type"] == "privacy" and f.get("level") == "high"]
        if hard:
            raise HTTPException(status_code=400,
                                detail=f"检测到{hard[0]['title']}，请删除后再发布")

    tag = await analyzer.guess_tag(content) if board == "dispute" else boards.kind_label(kind)
    post_id = db.create_post(content, tag, author, board=board, kind=kind, title=ex["title"],
                             fields=fields, risk=rk, contact=contact, user_id=user_id)
    if user_id:
        db.add_audit(user_id, viewer_user["nickname"], "post_create", "post", post_id,
                     f"{board}/{kind}")
    if payload.attachment_ids:
        db.bind_attachments(payload.attachment_ids[:config.MAX_ATTACHMENTS], author, post_id=post_id)

    result: dict[str, Any] = {
        "id": post_id,
        "attachments": db.attachments_by_post([post_id]).get(post_id, []),
        "board": board,
        "kind": kind,
        "kind_label": boards.kind_label(kind) if kind else boards.board_name(board),
        "kind_color": boards.kind_color(kind) if kind else "ink",
        "title": ex["title"],
        "fields": fields,
        "risk": rk,
        "extract_source": ex["source"],
    }

    if board == "dispute":
        analysis = await analyzer.analyze_post(content, [], trigger="initial")
        result["version"] = db.save_analysis(post_id, analysis, trigger="initial")
        result["analysis"] = db.latest_analysis(post_id)
    else:
        # 连接层：立刻算一遍匹配（只在「能配对的那种 kind」里找候选）
        target_kind = boards.kind_match(kind)
        candidates = db.list_posts(limit=200, kind=target_kind, status="open") if target_kind else []
        post_row = db.get_post(post_id)
        if post_row and candidates:
            found = matcher.find_matches(post_row, candidates)
            if found:
                db.replace_matches(post_id, found)
                # 反向也写一份，让对方也能看到这条
                for m in found:
                    target = db.get_post(m["target_id"])
                    if target:
                        back = matcher.find_matches(target, [post_row])
                        if back:
                            db.replace_matches(m["target_id"], back)
        result["matches"] = db.get_matches(post_id, limit=5)

    return result



# ------------------------------------------------------------------ 附件

# 允许的类型：常见图片 + 常见文档。不收 svg（可内嵌脚本）与 html/js 等可执行内容。
SAFE_EXT_MIME = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif",
    ".pdf": "application/pdf", ".txt": "text/plain", ".md": "text/markdown",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip",
}


@app.post("/api/upload")
async def upload_file(request: Request, file: UploadFile = File(...)) -> dict:
    """上传一个图片或附件。返回附件 id，投稿 / 评论时用 attachment_ids 绑定。

    校验三件事：扩展名在允许清单里、文件头与扩展名一致（防改后缀）、体积不超限。
    """
    uploader = identity_key(request)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in config.ALLOWED_UPLOAD_EXTS:
        raise HTTPException(status_code=400,
                            detail="不支持的文件类型，只能传图片（png/jpg/webp/gif）或 pdf/office/txt/zip")

    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(256 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(status_code=400, detail=f"文件超过 {config.MAX_UPLOAD_MB} MB 上限")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="文件是空的")

    # 图片校验文件头，防止把别的文件改名成 .png 传上来
    mime = SAFE_EXT_MIME.get(ext, "application/octet-stream")
    if mime.startswith("image/"):
        head = data[:16]
        ok = (
            (mime == "image/png" and head.startswith(b"\x89PNG\r\n\x1a\n"))
            or (mime == "image/jpeg" and head.startswith(b"\xff\xd8\xff"))
            or (mime == "image/gif" and head[:6] in (b"GIF87a", b"GIF89a"))
            or (mime == "image/webp" and head[:4] == b"RIFF" and head[8:12] == b"WEBP")
        )
        if not ok:
            raise HTTPException(status_code=400, detail="图片内容与扩展名不符，请换一张图重试")

    stored = f"{uuid.uuid4().hex}{ext}"
    (config.UPLOAD_DIR / stored).write_bytes(data)

    orig = (file.filename or stored).strip()[:80]
    att_id = db.add_attachment(stored, orig, mime, total, uploader)
    return {
        "id": att_id,
        "url": f"/uploads/{stored}",
        "name": orig,
        "mime": mime,
        "size": total,
        "is_image": mime.startswith("image/"),
    }


# ------------------------------------------------------------------ 评论

@app.post("/api/posts/{post_id}/comments")
async def add_comment(post_id: int, payload: CommentIn, request: Request) -> dict:
    post = get_visible_post(post_id)

    content = payload.content.strip()
    if len(content) > config.MAX_COMMENT_LENGTH:
        raise HTTPException(status_code=400, detail=f"评论超过 {config.MAX_COMMENT_LENGTH} 字")
    hit = check_block_words(content)
    if hit:
        raise HTTPException(status_code=400, detail=f"评论含「{hit}」等敏感信息")
    if detect_pii(content):
        raise HTTPException(status_code=400, detail="评论含个人信息，请匿名化")

    is_dispute = post["board"] == "dispute"
    stance = payload.stance if is_dispute and payload.stance in {
        "support", "oppose", "neutral", "fact", "party"} else "neutral"
    viewer_user = current_user(request)
    author = identity_key(request, payload.author_key)
    user_id = viewer_user["id"] if viewer_user else 0
    comment_id = db.add_comment(post_id, content, stance, author, user_id=user_id)
    if user_id:
        db.add_audit(user_id, viewer_user["nickname"], "comment_create", "post", post_id)
    if payload.attachment_ids:
        db.bind_attachments(payload.attachment_ids[:config.MAX_ATTACHMENTS], author,
                            comment_id=comment_id)

    result: dict[str, Any] = {
        "id": comment_id, "reanalyzed": False, "version": None,
        "attachments": db.attachments_by_comment([comment_id]).get(comment_id, []),
    }

    if is_dispute:
        comments = db.get_comments(post_id)
        clusters = await analyzer.cluster_comments(comments)
        db.replace_clusters(post_id, clusters)
        result["clusters"] = clusters

        # 补充事实达到阈值 → 自动重分析（反转改判）
        fact_count = sum(1 for c in clusters if c.get("side") == "fact")
        if fact_count >= config.REANALYZE_FACT_THRESHOLD:
            analysis = await analyzer.analyze_post(post["content"], comments, trigger="auto_fact")
            result["version"] = db.save_analysis(post_id, analysis, trigger="auto_fact")
            result["reanalyzed"] = True

    return result


# ------------------------------------------------------------------ 投票

@app.post("/api/posts/{post_id}/vote")
async def vote(post_id: int, payload: VoteIn, request: Request) -> dict:
    post = get_visible_post(post_id)
    if post["board"] != "dispute":
        raise HTTPException(status_code=400, detail="只有纠纷庭支持投票")
    if payload.stance not in {"support", "oppose"}:
        raise HTTPException(status_code=400, detail="stance 必须是 support 或 oppose")
    voter = identity_key(request, payload.voter_key)
    return db.cast_vote(post_id, voter, payload.stance)


# -------------------------------------------------------------- 重分析

@app.post("/api/posts/{post_id}/reanalyze")
async def reanalyze(post_id: int, request: Request) -> dict:
    post = get_visible_post(post_id)
    if post["board"] != "dispute":
        raise HTTPException(status_code=400, detail="只有纠纷庭支持案情分析")
    comments = db.get_comments(post_id)
    analysis = await analyzer.analyze_post(post["content"], comments, trigger="manual")
    version = db.save_analysis(post_id, analysis, trigger="manual")
    return {"version": version, "analysis": db.latest_analysis(post_id)}


# ------------------------------------------------------------ 联系方式

@app.post("/api/posts/{post_id}/contact/request")
async def request_contact(post_id: int, payload: ContactRequestIn, request: Request) -> dict:
    """申请查看联系方式，必须写备注；发布人同意后才能看到。"""
    post = get_visible_post(post_id)
    if not post["contact"]:
        raise HTTPException(status_code=404, detail="该投稿没有留联系方式")

    requester = identity_key(request, payload.requester_key)
    if owns_post(post, request):
        raise HTTPException(status_code=400, detail="你是发布人，可以直接查看")
    note = payload.note.strip()
    if detect_pii(note):
        raise HTTPException(status_code=400, detail="备注里含个人信息，请删掉后再提交")
    hit = check_block_words(note)
    if hit:
        raise HTTPException(status_code=400, detail=f"备注含「{hit}」等敏感信息")

    existing = db.get_contact_request(post_id, requester)
    if existing and existing["status"] == "approved":
        return {"ok": True, "id": existing["id"], "status": "approved"}

    rid, created = db.add_contact_request(post_id, requester, note)
    if existing and existing["status"] == "rejected":
        # 被拒后允许补充说明重新申请
        db.resubmit_contact_request(rid, note)
        created = True
    return {"ok": True, "id": rid, "status": "pending", "created": created}


@app.get("/api/posts/{post_id}/contact/requests")
async def list_contact_requests(post_id: int, request: Request) -> dict:
    """发布人查看自己帖子收到的申请。"""
    post = get_visible_post(post_id)
    if not can_manage_post(post, request):
        raise HTTPException(status_code=403, detail="只有发布人可以查看申请列表")
    return {
        "requests": [
            {"id": r["id"], "note": r["note"], "status": r["status"],
             "created_at": r["created_at"], "decided_at": r["decided_at"]}
            for r in db.list_contact_requests(post_id)
        ]
    }


@app.post("/api/posts/{post_id}/contact/requests/{request_id}/decide")
async def decide_contact_request(post_id: int, request_id: int, payload: DecideIn,
                                 request: Request) -> dict:
    post = get_visible_post(post_id)
    if not can_manage_post(post, request):
        raise HTTPException(status_code=403, detail="只有发布人可以处理申请")
    req = db.get_contact_request_by_id(request_id)
    if not req or req["post_id"] != post_id:
        raise HTTPException(status_code=404, detail="申请不存在")
    if payload.action not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="action 只能是 approve 或 reject")
    status = "approved" if payload.action == "approve" else "rejected"
    db.decide_contact_request(request_id, status)
    return {"ok": True, "id": request_id, "status": status}


@app.post("/api/posts/{post_id}/contact")
async def reveal_contact(post_id: int, request: Request) -> dict:
    """查看联系方式。仅发布人本人或已获同意的申请人可见，并记录一次查看。"""
    post = get_visible_post(post_id)
    if not post["contact"]:
        raise HTTPException(status_code=404, detail="该投稿没有留联系方式")
    actor = identity_key(request)
    if not owns_post(post, request) and not db.can_view_contact(post_id, actor):
        raise HTTPException(status_code=403, detail="需要先申请查看，发布人同意后才能看到联系方式")
    views = db.record_contact_view(post_id, actor)
    return {"contact": post["contact"], "views": views}


# ---------------------------------------------------------------- 状态

@app.post("/api/posts/{post_id}/close")
async def close_post(post_id: int, request: Request) -> dict:
    """发布人标记「已完结」：事情办完了，或者不再需要了。已完结的帖子退出匹配池。"""
    post = get_visible_post(post_id)
    if not can_manage_post(post, request):
        raise HTTPException(status_code=403, detail="只有发布人可以标记已完结")
    db.set_post_status(post_id, "closed")
    db.clear_matches_for_post(post_id)
    return {"ok": True, "status": "closed"}


@app.post("/api/posts/{post_id}/reopen")
async def reopen_post(post_id: int, request: Request) -> dict:
    post = get_visible_post(post_id)
    if not can_reopen_post(post, request):
        raise HTTPException(status_code=403, detail="只有管理员或发帖人可以取消已完结")
    db.set_post_status(post_id, "open")
    return {"ok": True, "status": "open"}


# ---------------------------------------------------------------- 举报

@app.post("/api/posts/{post_id}/report")
async def report_post(post_id: int, payload: ReportIn, request: Request) -> dict:
    """举报投稿。同一匿名用户对同一帖子只能举报一次，进入后台待处理队列。"""
    post = get_visible_post(post_id)

    detail = payload.detail.strip()
    if detect_pii(detail):
        raise HTTPException(status_code=400, detail="举报说明含个人信息，请删除后再提交")
    reason = payload.reason if payload.reason in REPORT_REASONS else "其他"
    reporter = identity_key(request, payload.reporter_key)

    report_id, created = db.add_report(post_id, reason, detail, reporter)
    if not created:
        raise HTTPException(status_code=400, detail="你已经举报过这条投稿，后台会统一处理")
    return {"ok": True, "id": report_id}


@app.delete("/api/posts/{post_id}")
async def remove_post(post_id: int, request: Request) -> dict:
    admin = require_admin_user(request)
    if not db.get_post(post_id):
        raise HTTPException(status_code=404, detail="投稿不存在")
    db.delete_post(post_id)
    db.add_audit(admin["id"], admin["nickname"], "admin_delete_post", "post", post_id)
    return {"ok": True}


# ---------------------------------------------------------------- 匹配

@app.get("/api/posts/{post_id}/matches")
async def recompute_matches(post_id: int, limit: int = 5) -> dict:
    post = get_visible_post(post_id)
    target = boards.kind_match(post["kind"])
    if not target:
        return {"matches": [], "note": "该类型的帖子不支持跨帖匹配"}
    candidates = db.list_posts(limit=200, kind=target, status="open")
    found = matcher.find_matches(post, candidates, limit=limit)
    db.replace_matches(post_id, found)
    return {"matches": db.get_matches(post_id, limit=limit)}


# -------------------------------------------------------------- 管理后台

@app.get("/api/admin/reports")
async def admin_reports(request: Request, status: str = "open", limit: int = 100) -> dict:
    require_admin_user(request)
    limit = max(1, min(200, limit))
    return {
        "reports": db.list_reports(status=status, limit=limit),
        "stats": db.report_stats(),
        "reasons": REPORT_REASONS,
    }


@app.post("/api/admin/reports/{report_id}/resolve")
async def admin_resolve_report(report_id: int, payload: AdminActionIn, request: Request) -> dict:
    """处理举报：hide = 隐藏帖子并结案该帖全部待处理举报；dismiss = 驳回本条举报。"""
    admin = require_admin_user(request)
    report = db.get_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="举报记录不存在")

    if payload.action == "hide":
        db.set_post_status(report["post_id"], "hidden")
        db.resolve_reports_for_post(report["post_id"], "resolved")
        db.add_audit(admin["id"], admin["nickname"], "admin_hide_post", "post",
                     report["post_id"], f"处理举报 #{report_id}")
        return {"ok": True, "post_status": "hidden"}
    if payload.action == "dismiss":
        db.set_report_status(report_id, "dismissed")
        db.add_audit(admin["id"], admin["nickname"], "admin_dismiss_report", "report", report_id)
        return {"ok": True, "report_status": "dismissed"}
    raise HTTPException(status_code=400, detail="action 只能是 hide 或 dismiss")


@app.get("/api/admin/hidden")
async def admin_hidden_posts(request: Request) -> dict:
    require_admin_user(request)
    return {"posts": db.list_hidden_posts(limit=100), "stats": db.report_stats()}


@app.post("/api/admin/posts/{post_id}/restore")
async def admin_restore_post(post_id: int, request: Request) -> dict:
    admin = require_admin_user(request)
    post = db.get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="投稿不存在")
    db.set_post_status(post_id, "open")
    db.add_audit(admin["id"], admin["nickname"], "admin_restore_post", "post", post_id)
    return {"ok": True, "status": "open"}


# --------------------------------------------------------- 后台：用户与数据

@app.get("/api/admin/overview")
async def admin_overview(request: Request) -> dict:
    admin = require_admin_user(request)  # noqa: F841  仅做权限校验
    db.delete_expired_sessions()
    return {
        "posts": db.post_status_counts(),
        "reports": db.report_stats(),
        "users": db.user_stats(),
        "daily_posts": db.daily_post_counts(7),
        "system": {
            "site": config.SITE_NAME,
            "ai_mode": "离线规则引擎" if not config.llm_configured() else config.LLM_MODEL,
            "rules": len(analyzer.load_rules()),
            "boards": len(boards.BOARDS),
            "kinds": len(boards.KINDS),
            "wechat_enabled": bool(
            config.WECHAT_APPID and config.WECHAT_SECRET and config.WECHAT_REDIRECT_URI
        ),
        },
    }


@app.get("/api/admin/users")
async def admin_users(request: Request, keyword: str = "", role: str = "",
                      status: str = "", limit: int = 100) -> dict:
    require_admin_user(request)
    return {
        "users": db.list_users(limit=max(1, min(200, limit)), keyword=keyword.strip(),
                               role=role, status=status),
        "stats": db.user_stats(),
    }


@app.post("/api/admin/users/{user_id}")
async def admin_update_user(user_id: int, payload: UserUpdateIn, request: Request) -> dict:
    admin = require_admin_user(request)
    target = db.get_user(user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    value = payload.value.strip()
    detail = ""

    if payload.action == "role":
        if value not in {"user", "admin"}:
            raise HTTPException(status_code=400, detail="role 只能是 user 或 admin")
        if target["role"] == "admin" and value == "user":
            if admin["id"] == user_id:
                raise HTTPException(status_code=400, detail="不能取消自己的管理员权限")
            if db.user_stats()["admins"] <= 1:
                raise HTTPException(status_code=400, detail="至少保留一名管理员")
        db.update_user_profile(user_id, role=value)
        detail = f"role: {target['role']} → {value}"
    elif payload.action == "status":
        if value not in {"active", "disabled"}:
            raise HTTPException(status_code=400, detail="status 只能是 active 或 disabled")
        if admin["id"] == user_id and value != "active":
            raise HTTPException(status_code=400, detail="不能停用自己的账号")
        db.update_user_profile(user_id, status=value)
        detail = f"status: {target['status']} → {value}"
    elif payload.action == "nickname":
        if check_block_words(value) or detect_pii(value):
            raise HTTPException(status_code=400, detail="昵称含敏感或个人信息")
        db.update_user_profile(user_id, nickname=value)
        detail = f"nickname: {target['nickname']} → {value}"
    else:
        raise HTTPException(status_code=400, detail="action 只能是 role / status / nickname")

    db.add_audit(admin["id"], admin["nickname"], "admin_update_user", "user", user_id, detail)
    return {"ok": True, "user": db.get_user(user_id)}


@app.get("/api/admin/posts")
async def admin_posts(request: Request, board: str = "", status: str = "",
                      keyword: str = "", limit: int = 100) -> dict:
    require_admin_user(request)
    limit = max(1, min(200, limit))
    return {
        "posts": db.list_posts_admin(limit=limit, board=board, status=status,
                                     keyword=keyword.strip()),
        "counts": db.post_status_counts(),
    }


@app.post("/api/admin/posts/{post_id}/status")
async def admin_set_post_status(post_id: int, payload: PostStatusIn, request: Request) -> dict:
    admin = require_admin_user(request)
    if payload.status not in {"open", "hidden", "closed"}:
        raise HTTPException(status_code=400, detail="status 只能是 open / hidden / closed")
    post = db.get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="投稿不存在")
    db.set_post_status(post_id, payload.status)
    if payload.status in {"hidden", "closed"}:
        db.clear_matches_for_post(post_id)
    db.add_audit(admin["id"], admin["nickname"], "admin_set_post_status", "post", post_id,
                 f"{post['status']} → {payload.status}")
    return {"ok": True, "status": payload.status}


@app.get("/api/admin/audit")
async def admin_audit(request: Request, action: str = "", limit: int = 100) -> dict:
    require_admin_user(request)
    return {"logs": db.list_audit(limit=max(1, min(200, limit)), action=action.strip())}


# --------------------------------------------------------------- static

app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")
app.mount("/uploads", StaticFiles(directory=str(config.UPLOAD_DIR)), name="uploads")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(str(config.STATIC_DIR / "index.html"))


@app.get("/MP_verify_{token}.txt")
async def wechat_verify_file(token: str) -> FileResponse:
    """微信公众号「网页授权域名」校验文件，放到项目根目录或 static/ 即可。"""
    if not re.fullmatch(r"[A-Za-z0-9]{8,64}", token):
        raise HTTPException(status_code=404, detail="文件不存在")
    name = f"MP_verify_{token}.txt"
    for base in (config.STATIC_DIR, config.BASE_DIR):
        path = base / name
        if path.exists() and path.is_file():
            return FileResponse(str(path), media_type="text/plain")
    raise HTTPException(status_code=404, detail="文件不存在")


@app.get("/manifest.json")
async def manifest() -> FileResponse:
    return FileResponse(str(config.STATIC_DIR / "manifest.json"),
                        media_type="application/manifest+json")


@app.get("/sw.js")
async def service_worker() -> FileResponse:
    return FileResponse(str(config.STATIC_DIR / "sw.js"),
                        media_type="application/javascript")


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:  # noqa: ARG001
    log.exception("未处理异常")
    return JSONResponse(status_code=500, content={"detail": "服务器内部错误"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host=config.HOST, port=config.PORT, reload=False)
