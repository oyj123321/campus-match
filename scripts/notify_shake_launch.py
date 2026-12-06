#!/usr/bin/env python3
"""告诉填完恋爱问卷的同学：摇人上线了。

用法（项目根目录）：
  python scripts/notify_shake_launch.py              # 只列出将要收到信的人
  python scripts/notify_shake_launch.py --send       # 真正发信
  python scripts/notify_shake_launch.py --send --limit 50

已经发过的人不会再发。只包括邮箱已验证、填完恋爱问卷、目前没有停用的同学。
隐私速配没有整份问卷，不在这封信里。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description="通知填完问卷的同学：摇人上线")
    parser.add_argument("--send", action="store_true", help="真正发信。不加这个参数只列出名单")
    parser.add_argument("--limit", type=int, default=500, help="这一次最多发多少封")
    args = parser.parse_args()

    from app import app, get_mail_config
    from email_service import send_shake_launch_notices

    with app.app_context():
        result = send_shake_launch_notices(get_mail_config(), limit=args.limit, dry_run=not args.send)
        print(f"dry_run={result['dry_run']} candidates={result['candidates']} sent={result['sent']} failed={result['failed']}")
        for email in result["emails"]:
            print(email)


if __name__ == "__main__":
    main()
