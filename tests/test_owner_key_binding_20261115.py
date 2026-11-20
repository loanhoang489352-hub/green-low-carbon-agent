import importlib.util
from pathlib import Path
import sqlite3
import pytest
from cryptography.fernet import Fernet

source=Path(__file__).resolve().parents[1]/'.dev-run/api-key-recovery-20261115/owner_binding.py'
spec=importlib.util.spec_from_file_location('owner_binding_test',source);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

@pytest.fixture
def database(tmp_path):
    db=tmp_path/'accounts.db'
    with sqlite3.connect(db) as c:
        c.executescript('CREATE TABLE accounts(account_id TEXT,username TEXT,is_admin INTEGER);CREATE TABLE account_profiles(account_id TEXT,user_id TEXT);CREATE TABLE user_llm_keys(user_id TEXT PRIMARY KEY,api_key_encrypted TEXT,provider TEXT,model TEXT,updated_at TEXT);CREATE TABLE user_llm_profiles(user_id TEXT,provider TEXT,api_key_encrypted TEXT,model TEXT,updated_at TEXT,PRIMARY KEY(user_id,provider));')
        c.execute('INSERT INTO accounts VALUES(?,?,?)',('account-a','owner',1));c.execute('INSERT INTO account_profiles VALUES(?,?)',('account-a','user-a'))
        c.execute('INSERT INTO user_llm_keys VALUES(?,?,?,?,?)',('other','synthetic-opaque','openai','existing','before'))
    return db,Fernet(Fernet.generate_key())

def test_dry_run_leaves_all_tables_unchanged(database):
    db,f=database
    assert m.bind(db,f,'synthetic-private','owner','deepseek','deepseek-chat')['committed'] is False
    with sqlite3.connect(db) as c:assert c.execute('SELECT COUNT(*) FROM user_llm_keys').fetchone()[0]==1

def test_explicit_binding_is_encrypted_and_other_account_unchanged(database):
    db,f=database;assert m.bind(db,f,'synthetic-private','owner','deepseek','deepseek-chat',commit=True)['committed']
    with sqlite3.connect(db) as c:
        rows=c.execute('SELECT user_id,api_key_encrypted FROM user_llm_keys ORDER BY user_id').fetchall();assert rows[0]==('other','synthetic-opaque');assert rows[1][1]!='synthetic-private';assert f.decrypt(rows[1][1].encode())==b'synthetic-private'
    with pytest.raises(RuntimeError,match='REFUSE_OVERWRITE'):m.bind(db,f,'new','owner','deepseek','deepseek-chat',commit=True)

def test_nonadmin_cannot_receive_server_credential(database):
    db,f=database
    with sqlite3.connect(db) as c:c.execute('UPDATE accounts SET is_admin=0')
    with pytest.raises(RuntimeError,match='ADMIN'):m.bind(db,f,'synthetic','owner','deepseek','deepseek-chat',commit=True)

def test_second_insert_failure_rolls_back_first(database):
    db,f=database
    with sqlite3.connect(db) as c:c.execute("CREATE TRIGGER reject_profiles BEFORE INSERT ON user_llm_profiles BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    with pytest.raises(sqlite3.Error):m.bind(db,f,'synthetic','owner','deepseek','deepseek-chat',commit=True)
    with sqlite3.connect(db) as c:assert c.execute("SELECT COUNT(*) FROM user_llm_keys WHERE user_id='user-a'").fetchone()[0]==0
