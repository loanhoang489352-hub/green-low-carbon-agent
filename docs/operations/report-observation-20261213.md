# 2026-12-13 报告与会话分段显示验收

对应 [设计](../design/report-observation-20261213.md)。仅使用合成行程、测试身份与隔离数据，未访问生产账号或变更运行中服务。共享脚本缓存键为 `20261213.1`，低碳出行适配包更新到 1.5.1。页面同步调用共享碳排标签，识别 CO₂、CO₂e、直接运行与缺失口径。保留已知分段、差额、区间与边界，数值明细核验失败时不提供可复核加总。报告最多展示前四条个性化建议，表单和交付条件未改。

## 本地验证

以下命令在工作区根执行。门禁自行创建隔离目录，核验安装包、系统技能校验器、实际执行报告与候选摘要，只变更 config/skill_market_local_reviewed.json 的 low-carbon-travel 项。审核摘要前缀 c2b697beb8d307a6，3 个独立渲染场景与 3 个既有成功场景均通过。回退需配套恢复旧发布资源和原审核摘要，记录位于 data-dev/skill_rsi/low-carbon-travel-c2b697beb8d307a6.json。

```powershell
.\.venv\Scripts\python.exe scripts/skill_rsi.py evaluate --name low-carbon-travel --discovery-id partial-rail --discovery-id equal-range --discovery-id graph-pair --holdout-test tests/test_report_observation_20261213.py::test_partial_transfer_preserves_uncovered_distance --holdout-test tests/test_report_observation_20261213.py::test_narrow_interval_and_boundary_only_zero --holdout-test tests/test_report_observation_20261213.py::test_untrusted_fourth_action_stays_inert_and_bounded --regression-test tests/test_trip_renderer_holdout.py::test_style_inert_markup --regression-test tests/test_trip_renderer_holdout.py::test_no_room_price_claim --regression-test tests/test_trip_renderer_holdout.py::test_separate_transfer_gap --promote
$env:ENV_FILE='.public-run/isolated-no-env'
$env:DATA_DIR=(Join-Path (Get-Location) ('.dev-run/report-test-'+[guid]::NewGuid()))
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_skill_rsi_20261206.py tests/test_skill_market_quality_20261206.py tests/test_trip_renderer_holdout.py tests/test_report_observation_20261213.py tests/test_travel_report_assets_20261115.py --basetemp=.dev-run/obs-report-$([guid]::NewGuid()) --tb=short --disable-warnings
node tests/travel_report_contract_20261115.cjs
node tests/travel_carbon_detail_ui_20261115.cjs
$env:NODE_PATH='C:\Users\25034\AppData\Roaming\npm\node_modules'
foreach ($w in 1440,1280,390,360) {
    $env:TRAVEL_REPORT_WIDTHS="$w"
    node tests/travel_report_ui_20261115.cjs
}
```

定向 Python 测试 38 项通过，报告合同 22 项、聊天明细 8 项通过。首次 Edge 多视口联跑在完成 1440 宽后浏览器退出，随后各宽度独立启动，各 18 项检查均通过。覆盖移动端与桌面、历史回放、报告目录、地图入口、下载与预览失败、键盘焦点恢复、未确认不交付。均为浏览器合成测试，无外部地图请求。审核证明本次版本通过所列场景，不验证上游因子来源的地区适用性。受管冻结、公网资源、身份及会话验证由主任务统一记录在 [发布记录](observation-planning-20261213.md)。
