"""应用路径、环境开关和部署相关默认值。"""

from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent

# DATABASE_PATH 允许托管环境把 SQLite 文件放到持久化磁盘；本地默认使用 instance/。
DATABASE = Path(os.environ.get("DATABASE_PATH", BASE_DIR / "instance" / "mahjong.db"))
SEED_DEMO_DATA = os.environ.get("SEED_DEMO_DATA", "false").lower() in {"1", "true", "yes", "on"}
# 实验路由（如 /style-match）默认关闭，仅本地显式开启时注册。
ENABLE_EXPERIMENTS = os.environ.get("ENABLE_EXPERIMENTS", "false").lower() in {"1", "true", "yes", "on"}

# 这两个常量对应一次性数据迁移。更换默认管理员密码时必须同时更换迁移名称，
# 否则已执行过旧迁移的数据库不会再次更新。
ADMIN_PASSWORD_HASH = "pbkdf2:sha256:600000$OE6JuNaR26tucuw6$c7c3987d9ac3d9e86f2fab2c689c8b49dab963e674f571e8d32d78bf5aaf8c80"
ADMIN_PASSWORD_MIGRATION = "set-admin-password-2026-08-24"

DEFAULT_MEETUP_VENUE = "UPC · 8 Gillingham Street, QLD 4102"

# 活动详情与加入路径共用的运营信息。
MEETUP_MAP_URL = "https://maps.google.com/?q=8+Gillingham+Street+QLD+4102"
MEETUP_DEFAULT_TITLE = "周六例行对局 · 新手友好"

# 留言板单次请求的体积上限：比图片硬上限略大，留出 multipart 头部开销。
BOARD_MAX_REQUEST_BYTES = 26 * 1024 * 1024

# 留言图库容量上限（MB）。达到上限后会拒绝新留言，避免把 Render 的 1GB 磁盘写满；
# 需要更大空间时改这个环境变量即可，例如 BOARD_STORAGE_BUDGET_MB=600。
BOARD_STORAGE_BUDGET_MB = int(os.environ.get("BOARD_STORAGE_BUDGET_MB", "300"))

# 网站版本；改版时同步更新即可（首页赛季条不再显示版本号，页脚统一展示）。
SITE_VERSION = "v1.10.0"
