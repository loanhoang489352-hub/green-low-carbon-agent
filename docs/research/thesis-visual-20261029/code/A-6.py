        apps = getattr(profile, "appliances", None)
        if not apps or all(
            (a is None) or (not isinstance(a, str)) or (a.strip() == "")
            for a in apps
        ):
            return self._make_blocked_plan(
                profile,
                f"{GUARD_NO_APPLIANCES}: appliances 列表为空,无法推荐具体行动",
            )
        if profile.family_size is None:
            return self._make_blocked_plan(profile, "GUARD_MISSING_INFO: 请补充家庭人数")

        # 2) GUARD_UNKNOWN_CITY: 城市不在政策表
        city = getattr(profile, "city", "") or ""
        if city and lookup_city_pricing(city) is None:
            return self._make_blocked_plan(
                profile,
                f"{GUARD_UNKNOWN_CITY}: 城市 '{city}' 不在政策表,无法估算节省金额",
            )
