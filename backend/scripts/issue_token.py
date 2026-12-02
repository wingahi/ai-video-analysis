"""签发与 wgh-rag-system 兼容的本地会话凭证（HS256）。

用法示例：

    backend/.venv/bin/python backend/scripts/issue_token.py \
        --sub admin --user-id 16 --roles admin --tenant default --ttl 3600

密钥从配置读取：`AUTH_JWT_SECRET` 必须与对方的 `WGH_AUTH_LOCAL_JWT_SECRET` 相同。
`--user-id` 必须是对方系统中真实存在的用户，否则对方会按会话失效处理。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.jwt_auth import issue_wgh_token  # noqa: E402
from app.config.settings import Settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="签发与 wgh-rag-system 互通的 HS256 凭证")
    parser.add_argument("--sub", default="ai-video-analysis", help="sub（用户名）")
    parser.add_argument("--user-id", type=int, required=True, help="对方系统存在的 userId")
    parser.add_argument("--roles", default="viewer", help="逗号分隔的 role_code，如 admin,editor")
    parser.add_argument("--tenant", required=True, help="tenantId，例如 default")
    parser.add_argument("--pv", type=int, default=1, help="口令版本 claim pv")
    parser.add_argument("--ttl", type=int, default=None, help="有效期（秒），默认取 AUTH_JWT_TTL_SECONDS")
    args = parser.parse_args()

    settings = Settings()
    roles = [item.strip() for item in args.roles.split(",") if item.strip()]
    token = issue_wgh_token(
        settings=settings,
        subject=args.sub,
        user_id=args.user_id,
        roles=roles,
        tenant_id=args.tenant,
        password_version=args.pv,
        ttl_seconds=args.ttl,
    )
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
