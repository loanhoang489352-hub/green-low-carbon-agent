"""
政策路由: latest / summary / check-updates (P5-E: 异常由 _dispatch 兜底)
"""
from urllib.parse import parse_qs, urlparse


def register_policy_routes(registry) -> None:
    """注册政策相关路由"""

    def policy_check_updates(handler, data):
        result = handler.policy_updater.check_updates()
        handler.send_json(result)

    def policy_freshness(handler):
        handler.send_json(handler.policy_updater.get_freshness())

    def policy_latest(handler):
        try:
            limit = int(parse_qs(urlparse(handler.path).query).get("limit", ["10"])[0])
        except (ValueError, TypeError):
            limit = 10
        handler.send_json(handler.policy_updater.get_latest_policies(limit=max(1, min(limit, 50))))

    def policy_summary(handler):
        handler.send_json({"summary": handler.policy_updater.generate_policy_summary()})

    registry.add_route("GET", "/api/policy/latest", policy_latest, auth_required=False, description="最新政策与绿色动态")
    registry.add_route("GET", "/api/policy/summary", policy_summary, auth_required=False, description="近期政策摘要")

    registry.add_route(
        "GET", "/api/policy/freshness", policy_freshness,
        auth_required=False, description="政策/新闻同步状态与来源新鲜度",
    )

    registry.add_route(
        "POST",
        "/api/policy/check-updates",
        policy_check_updates,
        auth_required=True,
        description="检查政策更新(写操作,触发爬取)",
    )
