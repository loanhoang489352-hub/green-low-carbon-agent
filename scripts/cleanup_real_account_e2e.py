"""Deactivate one isolated E2E account using credentials read from stdin only."""
import json
import os
import sys
from pathlib import Path

os.environ['DATA_DIR'] = str((Path(__file__).resolve().parent.parent / 'data-prod').resolve())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))


def main():
    value = json.load(sys.stdin)
    account_id = value.get('account_id')
    user_id = value.get('user_id')
    password = value.get('password')
    if not all(isinstance(item, str) and item for item in (account_id, password)):
        raise SystemExit(2)
    from auth.account_manager import AccountManager
    from llm.user_keys import delete_key
    manager = AccountManager()
    linked_id = manager.get_user_id_by_account(account_id)
    if user_id and user_id != linked_id:
        raise SystemExit(4)
    if not manager.delete_account(account_id, password):
        raise SystemExit(3)
    if linked_id:
        delete_key(linked_id)
    print('test_account_deactivated_and_key_deleted')


if __name__ == '__main__':
    main()
