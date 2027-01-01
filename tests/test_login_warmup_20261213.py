"""Cold first login must not wait for the model or fork account identity."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import sqlite3
import pytest

from auth import account_manager
from server.errors import APIError
from server.routers.auth import register_auth_routes
from user_profile.user_profile import UserProfileManager


@pytest.fixture
def manager(tmp_path, monkeypatch):
    db = tmp_path / "accounts.db"
    monkeypatch.setattr(account_manager, "DB_PATH", str(db))
    monkeypatch.setattr(account_manager.AccountManager, "_initialized", False)
    monkeypatch.setattr("paths.USER_PROFILES_DB", tmp_path / "profiles.db")
    mgr = account_manager.AccountManager()
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO accounts(account_id,username,password_hash,created_at,is_active) "
                     "VALUES('account','synthetic','unused','now',1)")
    return mgr


def login_with(manager):
    routes = {}
    register_auth_routes(SimpleNamespace(add_route=lambda method, url, fn, **kw: routes.update({url: fn})))
    # No agent property exists on the handler.
    handler = SimpleNamespace(account_manager=manager, send_json=Mock())
    routes["/api/auth/login"](handler, dict(username="synthetic", password="unused"))
    return handler.send_json.call_args.args[0]


def test_login_while_agent_unavailable(manager):
    manager.login = Mock(return_value=dict(success=True, session_id="test", account_id="account"))
    login = login_with(manager)
    assert login["user_id"] == login_with(manager)["user_id"]
    saved = UserProfileManager().get_profile(login["user_id"])
    assert saved["account_id"] == "account" and saved["eco_profile"]["behavior_stage"] == "意向"


def test_simultaneous_first_login(manager):
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(manager.ensure_login_profile, ["account"] * 12))
    assert len(set(ids)) == 1
    with sqlite3.connect(UserProfileManager().db_path) as db:
        assert db.execute("SELECT count(*) FROM user_profiles").fetchone()[0] == 1


def test_profile_failure_revokes_session(manager, monkeypatch):
    manager.login = Mock(return_value=dict(success=True, session_id="test", account_id="account"))
    manager.logout = Mock()
    UserProfileManager().create_profile("collision", {"account_id": "other"})
    monkeypatch.setattr(account_manager.uuid, "uuid4", lambda: "collision")
    with pytest.raises(APIError):
        login_with(manager)
    manager.logout.assert_called_once_with("test")
    assert manager.get_user_id_by_account("account") is None


def test_main_alias_precedes_imports():
    source = (Path(__file__).resolve().parents[1] / "src/main.py").read_text(encoding="utf8")
    assert source.index('sys.modules["main"] = sys.modules[__name__]') < source.index('from server.app import')



def test_cached_embedding_only_for_complete_default_snapshot(tmp_path, monkeypatch):
    import sys
    from rag.embedder import _cached_minilm
    name = "paraphrase-multilingual-MiniLM-L12-v2"
    snapshot = Mock(return_value=str(tmp_path))
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=snapshot))
    monkeypatch.delenv("GREEN_AGENT_REFRESH_EMBEDDER", raising=False)
    loader = Mock()
    assert _cached_minilm("different-model", loader) is None
    snapshot.assert_not_called()
    assert _cached_minilm(name, loader) is None
    loader.assert_not_called()
    for file in ("modules.json", "config.json", "tokenizer.json", "model.safetensors", "1_Pooling/config.json"):
        (tmp_path/file).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path/file).touch()
    assert _cached_minilm(name, loader) is loader.return_value
    assert snapshot.call_args.kwargs["local_files_only"] is True
    loader.assert_called_once_with(str(tmp_path), local_files_only=True)
    loader.side_effect = TypeError("legacy loader")
    assert _cached_minilm(name, loader) is None
    monkeypatch.setenv("GREEN_AGENT_REFRESH_EMBEDDER", "1")
    snapshot.reset_mock()
    assert _cached_minilm(name, loader) is None
    snapshot.assert_not_called()


def test_cached_model_failure_uses_regular_loader(monkeypatch):
    import sys
    from rag import embedder
    model = SimpleNamespace(get_embedding_dimension=lambda: 384)
    loader = Mock(return_value=model)
    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=loader))
    monkeypatch.setattr(embedder, "_cached_minilm", lambda *a: None)
    instance = embedder.SentenceTransformerEmbedder()
    assert instance.dimension == 384 and not instance._use_fallback
    loader.assert_called_once_with(instance.model_name)


@pytest.mark.parametrize("note", ["# 节水\n一个行动", "## 出行\n第一条\n第二条", "### 碳排放\n含单位 kg CO₂"])
def test_one_section_matches_splitter(note):
    from rag.rag_engine import RAGEngine
    splitter = pytest.importorskip("langchain_text_splitters")
    headers = [("#", "h1"), ("##", "h2"), ("###", "h3")]
    doc, = splitter.MarkdownHeaderTextSplitter(headers, strip_headers=False).split_text(note)
    metadata = {"source": "short.md", "category": "guide"}
    engine = RAGEngine()
    assert engine._chunk_document(note, metadata) == [{
        "content": doc.page_content, "metadata": {**metadata, **doc.metadata},
        "id": engine._stable_chunk_id(metadata["source"], 0),
    }]
