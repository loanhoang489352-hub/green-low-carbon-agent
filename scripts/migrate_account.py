"""Copy one account between isolated data directories; preview is the default.

SQLite's backup API captures committed WAL data. Login sessions, global audit,
execution checkpoints and shared caches are deliberately outside the allowlist.
Destination writers must be stopped before applying. Rollback journals and FULL
synchronous mode make the attached database commit atomic across databases.
Existing owned rows are preserved; private backups support recovery/auditing.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

TABLES = {
    "accounts.db": ("accounts", "account_profiles", "user_llm_keys"),
    "user_profiles.db": ("user_profiles", "profiles", "profile_graph_nodes",
                         "profile_graph_edges", "profile_fact_evidence"),
    "short_term.db": ("conversation_meta", "conversations"),
    "long_term_memory.db": ("user_memories", "user_preferences"),
    "households.db": ("household_profiles", "household_plans", "energy_weeks", "energy_week_history"),
    "dialogue_state.db": ("dialogue_state",),
    "energy_actions.db": ("energy_plans", "energy_completions", "energy_daily_streak"),
    "behavior_tracker.db": ("behavior_events", "user_goals", "user_achievements", "carbon_footprint_log"),
    "feedback.db": ("message_feedback",),
}


class MigrationError(RuntimeError):
    """A safe, non-secret-bearing diagnostic for a refused migration."""


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def readonly(path):
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def contained(root, path):
    if not path.resolve().is_relative_to(root.resolve()):
        raise MigrationError("A data path escapes its selected directory.")
    return path


def backup_database(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = readonly(source)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def schema(conn, table, alias="main"):
    record = conn.execute(
        f"SELECT sql FROM {quote(alias)}.sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if record is None:
        return None
    columns = list(conn.execute(f"PRAGMA {quote(alias)}.table_info({quote(table)})"))
    if not columns:
        raise MigrationError("Unsupported source table schema: " + table)
    return {"sql": record[0], "columns": [dict(row) for row in columns],
            "names": [row["name"] for row in columns],
            "pk": [row["name"] for row in sorted(columns, key=lambda x: x["pk"]) if row["pk"]]}


def identity(conn, username):
    if schema(conn, "accounts") is None or schema(conn, "account_profiles") is None:
        raise MigrationError("Source account tables are missing.")
    row = conn.execute("SELECT * FROM accounts WHERE username=?", (username,)).fetchone()
    if row is None:
        raise MigrationError("The selected account does not exist in the source.")
    row = dict(row)
    if "account_id" not in row:
        raise MigrationError("Account schema needs upgrading before migration.")
    link = conn.execute("SELECT * FROM account_profiles WHERE account_id=?", (row["account_id"],)).fetchone()
    if link is None or not link["user_id"]:
        raise MigrationError("The selected account has no profile identity link.")
    return row, dict(link)


def check_identity(conn, account, link):
    if schema(conn, "accounts"):
        rows = conn.execute("SELECT account_id,username FROM accounts WHERE account_id=? OR username=?",
                            (account["account_id"], account["username"])).fetchall()
        for row in rows:
            if row["account_id"] != account["account_id"] or row["username"] != account["username"]:
                raise MigrationError("Destination username/account identity conflicts with the source.")
    if schema(conn, "account_profiles"):
        for row in conn.execute("SELECT account_id,user_id FROM account_profiles WHERE account_id=? OR user_id=?",
                                (account["account_id"], link["user_id"])):
            if row["account_id"] != account["account_id"] or row["user_id"] != link["user_id"]:
                raise MigrationError("Destination profile ownership conflicts with the source.")


def compatible(source, target, table):
    if target is None:
        return
    if source["pk"] != target["pk"] or not set(source["names"]).issubset(target["names"]):
        raise MigrationError("Destination schema is incompatible: " + table)
    for col in target["columns"]:
        if col["name"] not in source["names"] and col["notnull"] and col["dflt_value"] is None:
            raise MigrationError("Destination has an extra required column: " + table)


def collect(source, username):
    accounts = readonly(contained(source, source / "accounts.db"))
    try:
        account, link = identity(accounts, username)
    finally:
        accounts.close()
    uid, aid = link["user_id"], account["account_id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", uid):
        raise MigrationError("Profile identity is not a safe owner directory name.")
    cids = []
    stm_path = contained(source, source / "short_term.db")
    if stm_path.exists():
        stm = readonly(stm_path)
        try:
            if schema(stm, "conversation_meta"):
                cids = [r[0] for r in stm.execute("SELECT conversation_id FROM conversation_meta WHERE user_id=?", (uid,))]
        finally:
            stm.close()
    plan = []
    for database, tables in TABLES.items():
        path = contained(source, source / database)
        if not path.exists():
            continue
        conn = readonly(path)
        try:
            for table in tables:
                spec = schema(conn, table)
                if spec is None:
                    continue
                if table == "accounts":
                    where, params = "account_id=?", (aid,)
                elif table == "account_profiles":
                    where, params = "account_id=?", (aid,)
                elif table == "conversations":
                    if not cids:
                        rows = []
                        plan.append({"database": database, "table": table, "schema": spec, "rows": rows})
                        continue
                    where, params = "conversation_id IN (" + ",".join("?" for _ in cids) + ")", cids
                elif "user_id" in spec["names"]:
                    where, params = "user_id=?", (uid,)
                else:
                    raise MigrationError("No explicit owner column for allowed table: " + table)
                rows = [dict(row) for row in conn.execute(f"SELECT * FROM {quote(table)} WHERE {where}", params)]
                if table == "user_profiles":
                    for row in rows:
                        try:
                            payload = json.loads(row.get("profile_data") or "{}")
                        except (ValueError, TypeError):
                            raise MigrationError("Selected profile contains invalid JSON.") from None
                        if not isinstance(payload, dict):
                            raise MigrationError("Selected profile must be a JSON object.")
                        if payload.get("user_id", uid) != uid:
                            raise MigrationError("Selected profile JSON belongs to another user.")
                        graph = payload.get("graph")
                        if isinstance(graph, dict) and graph.get("user_id", uid) != uid:
                            raise MigrationError("Selected profile graph belongs to another user.")
                if rows and not spec["pk"]:
                    raise MigrationError("Owned table has no stable primary key: " + table)
                plan.append({"database": database, "table": table, "schema": spec, "rows": rows})
        finally:
            conn.close()
    return account, link, cids, plan


def existing(conn, item, row, alias="main"):
    keys = item["schema"]["pk"]
    if not keys:
        return None
    where = " AND ".join(quote(key) + " IS ?" for key in keys)
    found = conn.execute(f"SELECT * FROM {quote(alias)}.{quote(item['table'])} WHERE {where}",
                         [row[key] for key in keys]).fetchone()
    if found is not None:
        # An integer primary key collision must not discard another user's data.
        for owner in ("user_id", "account_id", "conversation_id"):
            if owner in row and owner in found.keys() and found[owner] != row[owner]:
                raise MigrationError("Destination row ownership conflicts: " + item["table"])
    return found


def preflight(target, account, link, plan):
    if (target / "accounts.db").exists():
        conn = readonly(contained(target, target / "accounts.db"))
        try:
            check_identity(conn, account, link)
        finally:
            conn.close()
    for item in plan:
        path = contained(target, target / item["database"])
        if not path.exists():
            continue
        conn = readonly(path)
        try:
            target_schema = schema(conn, item["table"])
            compatible(item["schema"], target_schema, item["table"])
            if target_schema:
                for row in item["rows"]:
                    existing(conn, item, row)
        finally:
            conn.close()


def encryption_key(data_dir, env_file, create=False):
    from dotenv import dotenv_values
    values = dotenv_values(env_file) if env_file and Path(env_file).is_file() else {}
    secret = (values.get("LLM_KEY_MASTER_SECRET") or "").strip()
    if secret:
        return base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()), False
    path = contained(data_dir, data_dir / ".llm_key_secret")
    if path.exists():
        key = path.read_bytes().strip()
        try:
            Fernet(key)
        except (ValueError, TypeError):
            raise MigrationError("Invalid local encryption key file.") from None
        return key, False
    if not create:
        raise MigrationError("Source encryption key is unavailable.")
    return Fernet.generate_key(), True


def reencrypt(plan, source, target, source_env, target_env):
    keys = next((p for p in plan if p["table"] == "user_llm_keys"), None)
    if not keys or not keys["rows"]:
        return None, False
    source_key, _ = encryption_key(source, source_env)
    target_key, new_key = encryption_key(target, target_env, create=True)
    if new_key and (target / "accounts.db").is_file():
        conn = readonly(target / "accounts.db")
        try:
            if schema(conn, "user_llm_keys") and conn.execute("SELECT count(*) FROM user_llm_keys").fetchone()[0]:
                raise MigrationError("Existing destination personal keys have no encryption master; cannot generate a replacement.")
        finally:
            conn.close()
    if source_key == target_key:
        raise MigrationError("Source and destination encryption keys must be independent.")
    try:
        for row in keys["rows"]:
            plain = Fernet(source_key).decrypt(row["api_key_encrypted"].encode())
            row["api_key_encrypted"] = Fernet(target_key).encrypt(plain).decode()
            if Fernet(target_key).decrypt(row["api_key_encrypted"].encode()) != plain:
                raise MigrationError("Personal key re-encryption validation failed.")
    except (InvalidToken, ValueError, TypeError):
        raise MigrationError("Cannot decrypt the selected personal API key; no destination data was committed.") from None
    return target_key, new_key


def owned_files(source, target, uid):
    files = {}
    owned = contained(source, source / "reports" / "by-user" / uid)
    reports = []
    if owned.is_dir():
        for path in owned.rglob("*"):
            if path.is_file():
                contained(source, path)
                files[path.relative_to(source)] = path.read_bytes()
                reports.append(path)
    dated = contained(source, source / "reports" / "by-date")
    if dated.is_dir():
        for path in dated.rglob("*"):
            if path.is_file():
                contained(source, path)
                candidates = [p for p in reports if path.name in (p.name, uid[:8] + "_" + p.name)]
                if candidates and any(path.read_bytes() == files[p.relative_to(source)] for p in candidates):
                    files[path.relative_to(source)] = path.read_bytes()
    safe_uid = re.sub(r"[^\w\-]", "_", uid)
    snapshot = contained(source, source / "memory_snapshots" / (safe_uid + ".json"))
    if snapshot.is_file():
        try:
            payload = json.loads(snapshot.read_text(encoding="utf-8"))
            owner = payload.get("user_id") if isinstance(payload, dict) else None
            if owner is not None and owner != uid:
                raise MigrationError("Working memory snapshot belongs to another user.")
        except (ValueError, TypeError):
            raise MigrationError("Working memory snapshot is invalid JSON.") from None
        files[snapshot.relative_to(source)] = snapshot.read_bytes()
    copy = {}
    kept = 0
    for relative, content in files.items():
        destination = contained(target, target / relative)
        if destination.exists():
            if relative.parts[0] != "memory_snapshots" and destination.read_bytes() != content:
                raise MigrationError("An owned report already exists with different content.")
            kept += 1
        else:
            copy[relative] = content
    return copy, kept


def create_table(conn, alias, item):
    match = re.match(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:\"[^\"]+\"|\[[^\]]+\]|`[^`]+`|\w+)\s*(\(.*)$",
                     item["schema"]["sql"], re.I | re.S)
    if not match:
        raise MigrationError("Unsupported table DDL: " + item["table"])
    conn.execute(f"CREATE TABLE {quote(alias)}.{quote(item['table'])} " + match.group(1))


def normalize_report_links(plan, source, uid):
    """Relocate generated assistant report links, preserving original source data.

    Only URLs whose path is an existing owned report are changed. User messages,
    other accounts' reports and unrelated external URLs retain their contents.
    """
    report_dir = contained(source, source / "reports" / "by-user" / uid)
    replacements = {}
    if report_dir.is_dir():
        for path in report_dir.rglob("*"):
            if path.is_file():
                contained(source, path)
                relative_url = "/api/reports/" + path.relative_to(source / "reports").as_posix()
                for origin in ("http://localhost:8000", "http://127.0.0.1:8000", "http://10.61.14.236:8000"):
                    replacements[origin + relative_url] = relative_url
    if not replacements:
        return 0
    pattern = re.compile("(?:" + "|".join(re.escape(url) for url in sorted(replacements, key=len, reverse=True)) + r")(?![\w/.-])")
    changed = 0

    def visit(value):
        nonlocal changed
        if isinstance(value, list):
            for child in value:
                visit(child)
        elif isinstance(value, dict):
            if value.get("role") == "assistant" and isinstance(value.get("content"), str):
                value["content"], count = pattern.subn(lambda m: replacements[m.group(0)], value["content"])
                changed += count
            for child in value.values():
                if isinstance(child, (dict, list)):
                    visit(child)

    for item in plan:
        if item["database"] == "short_term.db" and item["table"] == "conversations":
            for row in item["rows"]:
                before = changed
                try:
                    value = json.loads(row["payload"])
                except (ValueError, TypeError):
                    raise MigrationError("Selected conversation contains invalid JSON.") from None
                visit(value)
                if changed != before:
                    row["payload"] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return changed


def migrate_account(source: Path, target: Path, username: str, *, apply=False,
                    backup_root=None, source_env=None, target_env=None) -> dict:
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target or source.is_relative_to(target) or target.is_relative_to(source):
        raise MigrationError("Source and destination must be separate directories.")
    if not source.is_dir() or not target.is_dir():
        raise MigrationError("Both data directories must already exist.")
    account, link, cids, plan = collect(source, username)
    preflight(target, account, link, plan)
    files, kept_files = owned_files(source, target, link["user_id"])
    normalized_links = normalize_report_links(plan, source, link["user_id"])
    key, new_key = reencrypt(plan, source, target, source_env, target_env)
    report = {"mode": "apply" if apply else "preview", "username": username,
              "account_id": account["account_id"], "user_id": link["user_id"],
              "source": str(source), "target": str(target), "conversations": len(cids),
              "tables": {p["database"] + ":" + p["table"]: {"selected": len(p["rows"])} for p in plan},
              "files_to_copy": len(files), "files_preserved": kept_files,
              "personal_key_selected": key is not None,
              "report_links_normalized": normalized_links,
              "excluded": ["other_accounts", "login_sessions", "global_audit", "execution_checkpoints", "shared_caches"]}
    if not apply:
        return report
    backup_root = Path(backup_root or target.parent / ".account-migration-backups").resolve()
    if backup_root.is_relative_to(source) or backup_root.is_relative_to(target):
        raise MigrationError("Backups must be outside both live data directories.")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    backup_dir = backup_root / stamp
    backup_dir.mkdir(parents=True)
    # Freeze source input using SQLite backup, rather than copying .db files.
    for name in TABLES:
        path = contained(source, source / name)
        if path.exists():
            backup_database(path, backup_dir / "source" / name)
    account, link, cids, plan = collect(backup_dir / "source", username)
    preflight(target, account, link, plan)
    key, new_key = reencrypt(plan, source, target, source_env, target_env)
    files, kept_files = owned_files(source, target, link["user_id"])
    normalized_links = normalize_report_links(plan, source, link["user_id"])
    database_names = list(dict.fromkeys(p["database"] for p in plan))
    absent = []
    for name in database_names:
        path = contained(target, target / name)
        if path.exists():
            backup_database(path, backup_dir / "target" / name)
        else:
            absent.append(path)
    for relative in files:
        # Existing target reports/snapshots are preserved, never overwritten.
        contained(target, target / relative)
    report.update({"backup_dir": str(backup_dir), "snapshot_at": datetime.now(timezone.utc).isoformat(),
                   "tables": {p["database"] + ":" + p["table"]: {"selected": len(p["rows"])} for p in plan},
                   "conversations": len(cids), "files_to_copy": len(files), "files_preserved": kept_files})
    report["report_links_normalized"] = normalized_links
    report["status"] = "prepared"
    manifest = backup_dir / "manifest.json"
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    created_files = []
    conn = sqlite3.connect(target / "accounts.db", timeout=20, isolation_level=None)
    conn.row_factory = sqlite3.Row
    aliases = {"accounts.db": "main"}
    journal_modes = {}
    committed = False
    try:
        for number, name in enumerate(database_names):
            if name != "accounts.db":
                alias = "owned_" + str(number)
                conn.execute(f"ATTACH DATABASE ? AS {quote(alias)}", (str(target / name),))
                aliases[name] = alias
        conn.execute("PRAGMA busy_timeout=20000")
        # A disk-backed main database plus rollback journals uses SQLite's
        # super-journal, unlike WAL which is not atomic across ATTACH databases.
        # Fail safely if live connections prevent changing the journal mode.
        for name, alias in aliases.items():
            original = conn.execute(f"PRAGMA {quote(alias)}.journal_mode").fetchone()[0]
            journal_modes[alias] = original
            mode = conn.execute(f"PRAGMA {quote(alias)}.journal_mode=DELETE").fetchone()[0]
            if mode.lower() != "delete":
                raise MigrationError("Destination writers must be stopped before applying.")
            conn.execute(f"PRAGMA {quote(alias)}.synchronous=FULL")
        conn.execute("BEGIN EXCLUSIVE")
        check_identity(conn, account, link)
        for item in plan:
            alias = aliases[item["database"]]
            target_schema = schema(conn, item["table"], alias)
            compatible(item["schema"], target_schema, item["table"])
            if target_schema is None:
                create_table(conn, alias, item)
            added, kept = 0, 0
            item["inserted_keys"] = []
            for row in item["rows"]:
                if existing(conn, item, row, alias) is not None:
                    kept += 1
                    continue
                names = item["schema"]["names"]
                conn.execute(f"INSERT INTO {quote(alias)}.{quote(item['table'])} (" +
                             ",".join(quote(c) for c in names) + ") VALUES (" + ",".join("?" for _ in names) + ")",
                             [row[c] for c in names])
                added += 1
                item["inserted_keys"].append(tuple(row[c] for c in item["schema"]["pk"]))
            report["tables"][item["database"] + ":" + item["table"]].update(inserted=added, preserved=kept)
        # Publish dependencies before account visibility; remove only files we
        # created if the SQL transaction fails. Never copy a source master key.
        if new_key:
            destination = contained(target, target / ".llm_key_secret")
            with destination.open("xb") as stream:
                created_files.append(destination)
                stream.write(key)
                stream.flush()
                os.fsync(stream.fileno())
        for relative, content in files.items():
            destination = contained(target, target / relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                created_files.append(destination)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        # Validate row availability and owner identity inside the transaction.
        check_identity(conn, account, link)
        for item in plan:
            for row in item["rows"]:
                actual = existing(conn, item, row, aliases[item["database"]])
                if actual is None:
                    raise MigrationError("Imported row validation failed: " + item["table"])
                row_key = tuple(row[c] for c in item["schema"]["pk"])
                if row_key in item["inserted_keys"] and any(actual[c] != row[c] for c in item["schema"]["names"]):
                    raise MigrationError("Imported row content validation failed: " + item["table"])
                if item["table"] == "user_llm_keys" and row_key in item["inserted_keys"]:
                    try:
                        Fernet(key).decrypt(actual["api_key_encrypted"].encode())
                    except (InvalidToken, ValueError, TypeError):
                        raise MigrationError("Destination personal key validation failed.") from None
        conn.execute("COMMIT")
        committed = True
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        for path in reversed(created_files):
            if path.exists():
                contained(target, path).unlink()
        raise
    finally:
        # Restore the usual WAL mode before the public application resumes.
        restore_errors = []
        for alias, mode in journal_modes.items():
            try:
                conn.execute(f"PRAGMA {quote(alias)}.journal_mode=" + mode.upper())
            except sqlite3.Error:
                restore_errors.append(alias)
        conn.close()
        if not committed:
            for path in absent:
                if path.exists():
                    check = readonly(path)
                    try:
                        empty = check.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0] == 0
                    finally:
                        check.close()
                    if empty:
                        contained(target, path).unlink()
    report.update(status="complete", files_copied=len(files),
                  personal_key_reencrypted=key is not None and report["tables"].get("accounts.db:user_llm_keys", {}).get("inserted", 0) > 0,
                  independent_encryption=True, journal_restore_errors=restore_errors)
    try:
        manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        # The commit succeeded. Do not label it as failed or run it again solely
        # because writing the final audit receipt encountered a disk error.
        report["manifest_update_failed"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--username", required=True)
    parser.add_argument("--source-env", type=Path)
    parser.add_argument("--target-env", type=Path)
    parser.add_argument("--backup-root", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        result = migrate_account(args.source, args.target, args.username, apply=args.apply,
                                 backup_root=args.backup_root, source_env=args.source_env, target_env=args.target_env)
    except Exception as error:
        # SQLite errors may contain table names, not row values; decrypt failures
        # are wrapped above. Never output account rows, hashes or key material.
        print(json.dumps({"status": "failed", "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
