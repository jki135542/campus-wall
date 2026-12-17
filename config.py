"""配置加载：读取 .env（若存在），提供默认值。

刻意不依赖 python-dotenv，保持零额外依赖。
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"


def _load_env_file(path: Path) -> None:
    """极简 .env 解析：KEY=VALUE，支持 # 注释与引号包裹。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        # 已存在的真实环境变量优先级更高
        os.environ.setdefault(key, value)


_load_env_file(ENV_PATH)


def _get(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def _get_bool(key: str, default: bool = False) -> bool:
    return _get(key, str(default)).lower() in {"1", "true", "yes", "on"}


def _get_int(key: str, default: int) -> int:
    try:
        return int(_get(key, str(default)))
    except ValueError:
        return default


# 模型
LLM_BASE_URL = _get("LLM_BASE_URL")
LLM_API_KEY = _get("LLM_API_KEY")
LLM_MODEL = _get("LLM_MODEL")
LLM_FALLBACK_BASE_URL = _get("LLM_FALLBACK_BASE_URL")
LLM_FALLBACK_API_KEY = _get("LLM_FALLBACK_API_KEY")
LLM_FALLBACK_MODEL = _get("LLM_FALLBACK_MODEL")
LLM_TIMEOUT = _get_int("LLM_TIMEOUT", 60)
LLM_RETRIES = _get_int("LLM_RETRIES", 2)
LLM_MAX_TOKENS = _get_int("LLM_MAX_TOKENS", 4000)

OFFLINE_MODE = _get_bool("OFFLINE_MODE", False)

# 站点
SITE_NAME = _get("SITE_NAME", "校园墙")
SITE_DISCLAIMER = _get("SITE_DISCLAIMER", "本分析仅基于现有单方信息，不构成事实认定")
HOST = _get("HOST", "0.0.0.0")
PORT = _get_int("PORT", 8000)

# 内容安全
BLOCK_WORDS = [w.strip() for w in _get("BLOCK_WORDS").split(",") if w.strip()]
MAX_POST_LENGTH = _get_int("MAX_POST_LENGTH", 1200)
MAX_COMMENT_LENGTH = _get_int("MAX_COMMENT_LENGTH", 300)
REANALYZE_FACT_THRESHOLD = _get_int("REANALYZE_FACT_THRESHOLD", 2)

# 附件上传
MAX_UPLOAD_MB = _get_int("MAX_UPLOAD_MB", 5)
MAX_ATTACHMENTS = _get_int("MAX_ATTACHMENTS", 4)
ALLOWED_UPLOAD_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif",
    ".pdf", ".txt", ".md", ".doc", ".docx",
    ".xls", ".xlsx", ".ppt", ".pptx", ".zip",
}

# 管理员口令：举报处理、隐藏/恢复/删除投稿都要校验它。
# 默认值只为课程演示开箱即用，正式部署务必在 .env 里改掉。
ADMIN_TOKEN = _get("ADMIN_TOKEN", "change-me-password")
ADMIN_TOKEN_IS_DEFAULT = ADMIN_TOKEN == "change-me-password"

# 管理员固定账号（网页管理员登录 / 普通登录均可用）
ADMIN_USERNAME = _get("ADMIN_USERNAME", "admin") or "admin"
ADMIN_PASSWORD = _get("ADMIN_PASSWORD", "change-me-password")

# 用户系统
SESSION_TTL_HOURS = _get_int("SESSION_TTL_HOURS", 24 * 7)
WECHAT_APPID = _get("WECHAT_APPID")
WECHAT_SECRET = _get("WECHAT_SECRET")
WECHAT_REDIRECT_URI = _get("WECHAT_REDIRECT_URI")
# 小程序登录（wx.login → jscode2session）
WX_MINI_APPID = _get("WX_MINI_APPID")
WX_MINI_SECRET = _get("WX_MINI_SECRET")

# 路径
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "campus.db"
RULES_DIR = BASE_DIR / "rules"
UPLOAD_DIR = BASE_DIR / "uploads"
STATIC_DIR = BASE_DIR / "static"

DATA_DIR.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)


def llm_configured() -> bool:
    """是否具备真实模型调用条件。"""
    if OFFLINE_MODE:
        return False
    return bool(LLM_BASE_URL and LLM_API_KEY and LLM_MODEL)


def fallback_configured() -> bool:
    return bool(LLM_FALLBACK_BASE_URL and LLM_FALLBACK_API_KEY and LLM_FALLBACK_MODEL)
