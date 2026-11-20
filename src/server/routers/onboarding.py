"""
引导路由: start / answer / status / questions (P5-E: APIError 化)
"""

import uuid


def register_onboarding_routes(registry) -> None:
    """注册引导相关路由"""

    from server.errors import APIError
    from server.identity import resolve_user_id

    def onboarding_questions(handler):
        from urllib.parse import urlparse, parse_qs
        query = parse_qs(urlparse(getattr(handler, "path", "")).query)
        version = 2 if query.get("version") == ["2"] else 1
        questions = handler.agent.profile_manager.get_onboarding_questions(version=version)
        handler.send_json({"questions": questions, "version": version})

    def onboarding_submit(handler, data):
        user_id = resolve_user_id(handler, data)
        if not user_id or user_id == "anonymous":
            raise APIError("UNAUTHORIZED", "需登录后保存引导信息")
        if data.get("version", 2) != 2:
            raise APIError("BAD_REQUEST", "此接口使用问卷版本2")
        from agent.skills.profile_intake_skill import ProfileIntakeSkill
        from agent.skills.skill import SkillContext
        result = ProfileIntakeSkill().execute(SkillContext(user_id=user_id, metadata={
            "profile_manager": handler.agent.profile_manager,
            "working_memory": getattr(handler.agent, "working_memory", None),
            "long_term_memory": getattr(handler.agent, "long_term_memory", None),
            "answers": data.get("answers", {}), "skipped_fields": data.get("skipped_fields", [])}))
        if not result.success:
            raise APIError("BAD_REQUEST", result.error or "问卷未能保存")
        handler.send_json({"user_id": user_id, **result.data})

    def onboarding_status(handler, data):
        user_id = resolve_user_id(handler, data)
        if user_id == "anonymous":
            raise APIError("UNAUTHORIZED", "需登录后查看引导状态")
        status = handler.agent.get_onboarding_status(user_id)
        handler.send_json(status)

    def onboarding_skip(handler, data):
        user_id = resolve_user_id(handler, data)
        if user_id == "anonymous":
            raise APIError("UNAUTHORIZED", "需登录后跳过引导")
        handler.send_json(handler.agent.skip_onboarding(user_id))

    def onboarding_start(handler, data):
        user_id = resolve_user_id(handler, data)
        if user_id == "anonymous":
            raise APIError("UNAUTHORIZED", "需登录后开始引导")
        result = handler.agent.start_onboarding(user_id)
        handler.send_json(result)

    def onboarding_answer(handler, data):
        user_id = resolve_user_id(handler, data)
        step = data.get("step")
        answer = data.get("answer")

        if user_id == "anonymous":
            user_id = data.get("user_id") or str(uuid.uuid4())[:12]

        if step is None:
            raise APIError("BAD_REQUEST", "step required")

        result = handler.agent.process_onboarding_answer(user_id, step, answer)
        handler.send_json({"user_id": user_id, **result})

    def user_register(handler, data):
        user_info = data.get("user_info", {})
        # 已登录用户:把引导信息写入账号关联的 user_id,避免新建游离的独立画像 id。
        # /api/user/register 保持 auth_required=False(登录前匿名引导仍可用),
        # 但若请求带了 Bearer token,则手动识别登录身份,写入账号画像。
        account_identity = None
        try:
            from auth.account_manager import AccountManager

            mgr = AccountManager()
            account_identity = mgr.verify_token(handler.headers, data)
        except Exception:
            account_identity = None
        if account_identity and account_identity.get("user_id"):
            user_id = handler.agent.apply_onboarding_to_profile(
                account_identity["user_id"], user_info
            )
            handler.send_json({"user_id": user_id, "status": "registered"})
            return
        user_id = handler.agent.register_user(user_info)
        handler.send_json({"user_id": user_id, "status": "registered"})

    def user_update(handler, data):
        # P0: 需鉴权 + owner 校验(只能改自己的画像)
        current = getattr(handler, "current_user", None) or {}
        user_id = data.get("user_id")
        profile_data = data.get("profile", {})
        if not isinstance(profile_data, dict):
            raise APIError("BAD_REQUEST", "profile应为对象")
        if not user_id:
            raise APIError("BAD_REQUEST", "user_id required")
        if current.get("user_id"):
            # 已登录:强制改自己的画像
            if user_id != current["user_id"]:
                raise APIError("FORBIDDEN", "无权修改该用户画像")
        else:
            # 未登录(理论上不会到这,路由已鉴权):仅允许匿名/temp_ 用户
            if not (user_id == "anonymous" or user_id.startswith("temp_")):
                raise APIError("UNAUTHORIZED", "需登录后才能更新画像")
        from user_profile.wiki_store import profile_revision
        from copy import deepcopy
        base_revision = data.get("base_revision") or data.get("expected_revision")
        snapshot_keys = {"user_id", "graph", "statistics", "registration_time", "created_at", "updated_at", "last_interaction"}
        if snapshot_keys.intersection(profile_data) and not base_revision:
            raise APIError("CONFLICT", "整本画像编辑需要base_revision，请重新加载当前画像后提交")
        if base_revision is not None and (not isinstance(base_revision, str)
                                          or len(base_revision) != 64
                                          or any(char not in "0123456789abcdef" for char in base_revision)):
            raise APIError("BAD_REQUEST", "base_revision无效")
        allowed = {"basic_info", "eco_profile", "behavior_profile", "preferences", "communication_style",
                   "onboarding_completed", "onboarding_dismissed", "onboarding_step"}
        updates = deepcopy({key: value for key, value in profile_data.items() if key in allowed})
        if not updates:
            raise APIError("BAD_REQUEST", "没有可更新的画像字段")
        manager = handler.agent.profile_manager
        def mutate(current_profile):
            current_revision = profile_revision(current_profile)
            if base_revision is not None and current_revision != base_revision:
                raise APIError("CONFLICT", "画像已发生变化，请重新加载后提交", current_revision=current_revision)
            manager._merge_patch(current_profile, updates)
        if not manager.mutate_profile(user_id, mutate):
            raise APIError("INTERNAL", "画像未能保存")
        handler.send_json({"status": "updated", "profile_revision": profile_revision(manager.get_profile(user_id, refresh=True))})

    # P5-D 鉴权策略:
    #   - questions 公开;账号的 status / skip / start / answer 使用登录身份
    #   - user.register 保持公开(等同 auth/register,登录前可用)
    #   - user.update 需鉴权(P0 修复:防公开越权改写任意用户画像)
    registry.add_route(
        "GET",
        "/api/onboarding/questions",
        onboarding_questions,
        auth_required=False,
        description="获取引导问题(公开,只读)",
    )
    registry.add_route(
        "POST",
        "/api/onboarding/status",
        onboarding_status,
        auth_required=True,
        description="当前账号的引导状态(需鉴权)",
    )
    registry.add_route(
        "POST", "/api/onboarding/submit", onboarding_submit, auth_required=True,
        description="保存渐进式分域问卷v2(需鉴权,所有字段可跳过)",
    )
    registry.add_route(
        "POST",
        "/api/onboarding/skip",
        onboarding_skip,
        auth_required=True,
        description="保存当前账号的跳过选择(需鉴权)",
    )
    registry.add_route(
        "POST",
        "/api/onboarding/start",
        onboarding_start,
        auth_required=True,
        description="开始引导(P5-D:需鉴权,写入用户画像)",
    )
    registry.add_route(
        "POST",
        "/api/onboarding/answer",
        onboarding_answer,
        auth_required=True,
        description="回答引导问题(P5-D:需鉴权,写入用户画像)",
    )
    registry.add_route(
        "POST",
        "/api/user/register",
        user_register,
        auth_required=False,
        description="注册用户(等同 auth/register,公开)",
    )
    registry.add_route(
        "POST",
        "/api/user/update",
        user_update,
        auth_required=True,
        description="更新用户画像(需鉴权,P0 修复防越权写)",
    )
