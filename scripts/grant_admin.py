# -*- coding: utf-8 -*-
"""P17: 授予/取消账号的管理员角色(管理后台鉴权引导入口)。

用法:
    python scripts/grant_admin.py <username>           # 授予管理员
    python scripts/grant_admin.py <username> --revoke  # 取消管理员
    python scripts/grant_admin.py --list               # 列出当前所有管理员

数据目录由环境变量 DATA_DIR 决定(生产 = data-prod),与运行中的服务一致。
"""
import os
import sys
from pathlib import Path

# 保证能 import src 下的模块(account_manager 依赖 paths.py)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))
sys.path.insert(0, str(PROJECT_ROOT))

# Windows 控制台 UTF-8(避免 GBK 乱码)
if sys.platform == "win32":
    import io

    try:
        if hasattr(sys.stdout, "buffer") and not isinstance(sys.stdout, io.TextIOWrapper):
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "buffer") and not isinstance(sys.stderr, io.TextIOWrapper):
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    except Exception:
        pass


def main() -> int:
    from auth.account_manager import AccountManager

    args = sys.argv[1:]
    mgr = AccountManager()  # __init__ 会触发 _init_database(含 is_admin 迁移)

    if "--list" in args:
        admins = mgr.list_admins()
        if not admins:
            print("当前没有管理员账号。")
        else:
            print("当前管理员账号:")
            for a in admins:
                print(f"  - {a['username']}  (account_id={a['account_id']})")
        return 0

    username = args[0].strip() if args else ""
    if not username:
        print("用法: python scripts/grant_admin.py <username> [--revoke]", file=sys.stderr)
        return 2

    revoke = "--revoke" in args
    ok = mgr.set_admin_by_username(username, is_admin=not revoke)
    if not ok:
        print(f"未找到账号: {username}(或操作失败)", file=sys.stderr)
        return 1

    action = "取消管理员" if revoke else "设为管理员"
    print(f"已把 {username} {action}。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
