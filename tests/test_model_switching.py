import pytest

from llm import user_keys


@pytest.fixture
def key_store(tmp_path, monkeypatch):
    monkeypatch.setattr(user_keys, "ACCOUNTS_DB", tmp_path / "accounts.db")
    monkeypatch.setattr(user_keys, "DATA_DIR", tmp_path)
    monkeypatch.setenv("LLM_KEY_MASTER_SECRET", "synthetic-model-test-secret")
    user_keys.reset_fernet()
    yield user_keys
    user_keys.reset_fernet()


def test_switch_saved_providers_preserves_keys_and_isolates_users(key_store):
    key_store.save_key("alice", "synthetic-deepseek", "deepseek", "deepseek-chat")
    key_store.save_key("alice", "synthetic-openai", "openai", "gpt-4o-mini")
    key_store.save_key("bob", "synthetic-bob", "deepseek", "deepseek-chat")
    key_store.switch_model("alice", "deepseek", "deepseek-reasoner")
    assert key_store.get_key("alice") == ("synthetic-deepseek", "deepseek", "deepseek-reasoner")
    assert key_store.get_key("bob") == ("synthetic-bob", "deepseek", "deepseek-chat")
    key_store.switch_model("alice", "openai")
    assert key_store.get_key("alice") == ("synthetic-openai", "openai", "gpt-4o-mini")


def test_metadata_never_returns_credentials_and_unknown_provider_requires_key(key_store):
    key_store.save_key("alice", "synthetic-private-key", "deepseek")
    metadata = key_store.get_model_settings("alice")
    assert metadata["model"] == "deepseek-chat"
    assert "synthetic-private-key" not in str(metadata)
    assert "encrypted" not in str(metadata)
    with pytest.raises(ValueError, match="API Key"):
        key_store.switch_model("bob", "deepseek", "deepseek-chat")
    assert not key_store.has_key("bob")


def test_delete_removes_active_and_saved_provider_credentials(key_store):
    key_store.save_key("alice", "synthetic-key-a", "deepseek")
    key_store.save_key("alice", "synthetic-key-b", "openai")
    key_store.delete_key("alice")
    assert key_store.get_model_settings("alice")["profiles"] == []
    assert key_store.get_key("alice") is None
