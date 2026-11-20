"""Authenticated, account-only Profile Wiki API with fixed page identifiers."""
from server.errors import APIError
from user_profile.wiki_edits import WikiEditError, WikiEditService, editable_fields, scan_user


def _owner(handler):
    current = getattr(handler, "current_user", None) or {}
    if not current.get("user_id"):
        raise APIError("UNAUTHORIZED", "请先登录后使用画像Wiki")
    return str(current["user_id"])


def _store():
    from user_profile.wiki_store import get_wiki_store
    store = get_wiki_store()
    if store is None:
        raise APIError("DEPENDENCY_DOWN", "画像Wiki尚未启用")
    return store


def _body(data):
    if not isinstance(data, dict):
        raise APIError("BAD_REQUEST", "请求内容应为对象")
    return data


def _translate(action):
    try:
        return action()
    except WikiEditError as error:
        raise APIError(error.code, str(error), **error.details) from None
    except (ValueError, TypeError) as error:
        # Store validates fixed IDs/hashes; never expose arbitrary exception paths.
        name = type(error).__name__
        if name == "WikiConflictError":
            raise APIError("CONFLICT", "补充说明已被修改，请重新加载后保存") from None
        raise APIError("VALIDATION", "画像Wiki输入参数无效") from None


def register_wiki_routes(registry):
    def status(handler):
        uid = _owner(handler)
        from user_profile.wiki_store import get_wiki_store
        store = get_wiki_store()
        if store is None:
            handler.send_json({"ok": True, "enabled": False, "editable_fields": editable_fields()})
            return
        info = store.status(uid)
        # File system locations belong to local operations documentation only.
        info = {key: value for key, value in info.items()
                if key not in ("root", "vault", "vault_path", "profiles_db", "index_db_path", "path")}
        from user_profile.wiki_store import profile_revision
        profile = handler.agent.profile_manager.get_profile(uid, refresh=True)
        synthesis = {}
        try:
            from user_profile.wiki_synthesis import synthesis_status
            synthesis = synthesis_status(store, uid)
        except ImportError:
            pass
        handler.send_json({"ok": True, **info, "enabled": True,
                           "profile_revision": profile_revision(profile),
                           "editable_fields": editable_fields(profile), "synthesis": synthesis})

    def pages(handler):
        uid, store = _owner(handler), _store()
        handler.send_json({"ok": True, "pages": store.list_pages(uid)})

    def page(handler, data):
        uid, store, data = _owner(handler), _store(), _body(data)
        page_id = data.get("page_id")
        if not isinstance(page_id, str) or len(page_id) > 80:
            raise APIError("VALIDATION", "页面标识无效")
        item = _translate(lambda: store.read_page(uid, page_id))
        if item is None:
            raise APIError("NOT_FOUND", "Wiki页面不存在")
        handler.send_json({"ok": True, "page": item})

    def search(handler, data):
        uid, store, data = _owner(handler), _store(), _body(data)
        query = data.get("query")
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
            raise APIError("VALIDATION", "检索内容应为1至500字")
        profile = handler.agent.profile_manager.get_profile(uid, refresh=True)
        store.sync_user(uid, profile=profile)
        from user_profile.wiki_retrieval import search_wiki_pages
        handler.send_json({"ok": True, "results": search_wiki_pages(store, uid, query.strip(), profile=profile)})

    def sync(handler, data):
        uid, store = _owner(handler), _store()
        _body(data)
        profile = handler.agent.profile_manager.get_profile(uid, refresh=True)
        synced = store.sync_user(uid, profile=profile)
        scanned = scan_user(store, uid)
        try:
            from user_profile.wiki_synthesis import enqueue_wiki_synthesis
            enqueue_wiki_synthesis(store, uid, profile=profile)
        except ImportError:
            pass
        handler.send_json({"ok": synced.get("ok", True), "sync": synced,
                           "scan": scanned, "status": store.status(uid)})

    def proposals(handler):
        uid, store = _owner(handler), _store()
        handler.send_json({"ok": True, "proposals": WikiEditService(store).list(uid)})

    def create_proposal(handler, data):
        uid, store, data = _owner(handler), _store(), _body(data)
        # Deliberately ignore any supplied user_id; authorization is token-only.
        proposal, created = _translate(lambda: WikiEditService(store).create(
            uid, data.get("base_revision"), data.get("changes")))
        handler.send_json({"ok": True, "proposal": proposal, "created": created})

    def apply_proposal(handler, data):
        uid, store, data = _owner(handler), _store(), _body(data)
        result = _translate(lambda: WikiEditService(store).apply(
            uid, data.get("id"), profile_manager=handler.agent.profile_manager))
        proposal = WikiEditService(store).get(uid, data.get("id"))
        handler.send_json({"ok": True, **result, "proposal": proposal})

    def reject_proposal(handler, data):
        uid, store, data = _owner(handler), _store(), _body(data)
        result = _translate(lambda: WikiEditService(store).reject(uid, data.get("id")))
        handler.send_json({"ok": True, **result})

    def note(handler, data):
        uid, store, data = _owner(handler), _store(), _body(data)
        content, base_hash = data.get("content"), data.get("base_hash")
        if not isinstance(content, str) or len(content) > 10000:
            raise APIError("VALIDATION", "补充说明最多10000字")
        if not isinstance(base_hash, str) or len(base_hash) != 64:
            raise APIError("VALIDATION", "请提供补充说明的当前内容哈希")
        result = _translate(lambda: store.save_note(uid, content, base_hash))
        handler.send_json({"ok": True, "page": result})

    def graph(handler):
        uid = _owner(handler)
        profile = handler.agent.profile_manager.get_profile(uid, refresh=True)
        graph = profile.get("graph") or {"nodes": [], "edges": []}
        handler.send_json({"ok": True, "graph": graph})

    base = "/api/profile/wiki"
    for method, suffix, fn, label in (
        ("GET", "/graph", graph, "画像图谱（实体/关系）"),
        ("GET", "/status", status, "画像Wiki状态"),
        ("GET", "/pages", pages, "本人画像Wiki页面"),
        ("POST", "/page", page, "读取本人Wiki页面"),
        ("POST", "/search", search, "检索本人Wiki"),
        ("POST", "/sync", sync, "同步本人Wiki"),
        ("GET", "/proposals", proposals, "本人画像更正建议"),
        ("POST", "/proposals", create_proposal, "提交本人画像更正"),
        ("POST", "/proposals/apply", apply_proposal, "确认本人画像更正"),
        ("POST", "/proposals/reject", reject_proposal, "拒绝本人画像更正"),
        ("POST", "/note", note, "编辑本人Wiki补充说明"),
    ):
        registry.add_route(method, base + suffix, fn, auth_required=True, description=label)
