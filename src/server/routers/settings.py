"""
设置路由: API Key / 模型设置
P5-D 迁移
"""

import os


def register_settings_routes(registry) -> None:
    """注册设置相关路由"""

    from server.errors import APIError

    def require_user(handler, data=None):
        from server.identity import resolve_user_id
        uid = resolve_user_id(handler, data or {})
        if not uid or uid == "anonymous" or uid.startswith("temp_"):
            raise APIError("UNAUTHORIZED", "请先登录")
        return uid

    def invalidate_model_cache(user_id):
        from llm.client import reset_user_llm_client
        reset_user_llm_client(user_id)
        from agent.cache import get_query_cache
        get_query_cache().invalidate(user_id)

    def model_settings(handler):
        from llm.user_keys import get_model_settings
        handler.send_json(get_model_settings(require_user(handler)))

    def select_model(handler, data):
        from llm.user_keys import PROVIDER_DEFAULT_MODELS, get_model_settings, switch_model
        provider, model = data.get("provider"), data.get("model")
        if provider not in PROVIDER_DEFAULT_MODELS:
            raise APIError("BAD_REQUEST", "不支持的模型提供商")
        if model is not None and (not isinstance(model, str) or len(model) > 160
                                 or any(c in model for c in "\n\r=")):
            raise APIError("BAD_REQUEST", "模型名称不合法")
        user_id = require_user(handler, data)
        try:
            switch_model(user_id, provider, model.strip() or None if model is not None else None)
        except ValueError as exc:
            raise APIError("BAD_REQUEST", str(exc)) from exc
        invalidate_model_cache(user_id)
        handler.send_json({"status": "saved", **get_model_settings(user_id)})

    def save_api_key(handler, data):
        api_key = data.get("api_key")
        provider = data.get("provider", "openai")
        model = data.get("model")

        if not api_key:
            raise APIError("BAD_REQUEST", "api_key required")
        # 防 .env 注入:provider 必须在白名单内,key/provider/model 不允许换行或 '='
        if provider not in ("openai", "minimax", "zhipu", "baidu", "ali", "deepseek"):
            raise APIError("BAD_REQUEST", f"不支持的 provider: {provider}")
        for _name, _val in (("api_key", api_key), ("provider", provider), ("model", model or "")):
            if any(_c in str(_val) for _c in ("\n", "\r", "=")):
                raise APIError("BAD_REQUEST", f"{_name} 含非法字符(换行/等号)")

        # P17: 按 user_id 存(加密落库),不再写全局 .env、不再改全局 os.environ
        from server.identity import resolve_user_id

        user_id = resolve_user_id(handler, data)
        if not user_id or user_id == "anonymous" or user_id.startswith("temp_"):
            raise APIError("UNAUTHORIZED", "匿名用户无法保存 API key,请先登录")

        from llm.user_keys import save_key

        save_key(user_id, api_key, provider, model)

        # 清掉该用户的缓存客户端,下次调用用新 key
        try:
            invalidate_model_cache(user_id)
        except Exception:
            pass

        handler.send_json(
            {
                "status": "saved",
                "message": "已保存到你的账号(仅本人使用,加密存储)",
                "provider": provider,
                "model": model or "默认",
            }
        )

    registry.add_route(
        "POST",
        "/api/settings/api-key",
        save_api_key,
        auth_required=True,
        description="保存 API Key(写操作,需鉴权)",
    )
    registry.add_route("GET", "/api/settings/model", model_settings, auth_required=True,
                       description="本账号已配置的模型与提供商（不返回密钥）")
    registry.add_route("POST", "/api/settings/model", select_model, auth_required=True,
                       description="切换本账号已保存的模型")
