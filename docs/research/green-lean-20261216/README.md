# 复核方法

使用项目 .venv 的 Python 3.14.3。候选只在 .dev-run/green-lean-20261216 下创建，拒绝覆盖已有目录。需要保留的受管版本 20261213-104055-8aed00 及对应清单。以下是重建流程，重新运行时用空的实验目录或另一个干净的项目副本。build.py 不调用受管 prepare，不读取个人报告内容做研究，不拷贝 src/data。校验清单时对原件做哈希。

```powershell
$python = '.\.venv\Scripts\python.exe'
$lab = 'docs/research/green-lean-20261216'
$work = '.dev-run/green-lean-20261216'
& $python -I -B -X utf8 "$lab/build.py" reference
& $python -I -B -X utf8 "$lab/build.py" lean1
& $python -I -B -X utf8 "$lab/offline.py" "$work/reference" measure
& $python -I -B -X utf8 "$lab/offline.py" "$work/lean1-test" measure
$env:DATA_DIR = (Resolve-Path $work).Path + '/route-metrics'
$env:LLM_MOCK = 'true'
$env:HF_HUB_OFFLINE = '1'
& $python -I -B -X utf8 "$lab/compare.py" lean1
& $python -I -B -X utf8 "$lab/offline.py" "$work/lean1-test" tests/test_energy_preference_20261216.py --junitxml=../part0.xml
& $python -I -B -X utf8 "$lab/offline.py" "$work/lean1-test" tests/test_energy_context_20261216.py tests/test_llm_reasoner.py tests/test_context_builder.py tests/test_energy_fast_response.py tests/test_profile_evidence_logic_20261023.py tests/test_energy_personalization.py tests/test_energy_planner.py --junitxml=../part1.xml
& $python -I -B -X utf8 "$lab/offline.py" "$work/lean1-test" tests/test_energy_handler_loop12.py tests/test_household_constraints_loop30.py --junitxml=../part2.xml
& $python -I -B -X utf8 "$lab/offline.py" "$work/lean1-test" tests/test_energy_llm_budget.py tests/test_context_pack_logic_20261023.py tests/test_understanding.py tests/test_chat_context_trace.py tests/test_profile_context_facts_20261022.py tests/test_energy_weekly.py tests/test_energy_no_hallucination.py --junitxml=../part3.xml
& $python -I -B -X utf8 "$lab/offline.py" "$work/lean1-test" tests/test_tool_runtime_logic_20261023.py tests/test_p6s17_react_agent.py tests/test_react_visible_steps_20261211.py tests/test_reflector.py tests/test_agent_experience_20261130.py tests/test_logic_integration_20261023.py tests/test_run_context_20261101.py tests/test_tool_observation_20261216.py tests/test_lean_release_20261216.py tests/test_public_server_control.py tests/test_public_app_restart.py tests/test_public_state_budget_integration_loop79.py --junitxml=../tools-pinned.xml
```

[汇总](check.json)中 manifest_sha256 包含构建时间，重建应对比 files 映射。源文件中出现代码或换行差异均会改变哈希。[分组记录](suites.json)给出测试模块和收据。初次基线先按受管清单复制排除 src/data 后的 605 项，后续在 build.py 中固化了同样的操作。

- measure.py 使用临时数据库、隔离知识目录、合成账号与替身模型。18 条解释调用覆盖 1、3、5 人，洗衣机与空调，或增加电热水器与冰箱，分别按省钱、舒适、少折腾。由实际节能处理器组装所有消息，固定返回合法的满载洗衣行动，比较返回的完整有序行动字典哈希。模型未作真实选择。统计 content 字符和 UTF-8 字节，未含角色封装，无旧对话或真实知识库命中。
- 切换偏好试验禁用真实解释模型、语义重排，检查当轮、下一会话、长期画像和完整名单。probe.py 依次为省钱、舒适、少折腾各四句。control 为三个不应改动的输入。增强聊天多轮测试另见 test_energy_preference_20261216.py。
- compare.py 读取新版本真实路线投影，对照旧版实际的序列化与 4000、500 字符截取表达式。两条合成路线，重复 4 或 650 个合成点。只测工具观察部分。parsed_routes 为 null 代表 JSON 无法完整解析，不能解读成真实模型完全没有看到路线。
- 各进程独立，临时库路径检查包含 SQLite file URI，阻止 Python 对外连接与 DNS 查询。阻止计数仅覆盖装有审计钩子的进程。子进程导入检查使用自己的临时位置。工具和节能回归是一组选择性测试，未运行真实供应商测试。
