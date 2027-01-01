# 家庭人数短答画像修复与定点回填

日期：2026-12-09。对应[设计](../design/profile-mining-contextual-family-correction-2026-12-09.md)。

## 实际发现

生产 Run 与同会话短期历史交叉核对：助手询问当前家庭人数后，用户明确回答 5。旧 Run 的画像技能提取候选 1、写入图 0，正式画像提交候选 0；主画像和家庭快照仍为 6。原因是技能在正式聊天中仅产生候选，正式写入的解析器没有接收上一条助手问题，短答因此丢失语境。此前称“已有字段修订不走挖掘”的解释有误。

另发现受管 release 的 `travel.intake` 导入 `slots.QUESTION_CUES` 时失败，原因是前一次限定发布漏同步 `slots.py`。本次将该文件纳入限定发布。

## 改动与验证

- 统一事实解析器仅在同会话上一条为单一、明确的家庭人数问题时接受简短人数回答；拒绝旅行同行、第三方、假设、疑问、否定、历史描述、长报告和无上下文短答。技能与正式写入路径共用该上下文。
- 正式聊天提交家庭人数后同步家庭节能派生快照；同步失败则停止生成以新人数为依据的方案。独立技能写主画像，不依赖家庭库。
- `python -m py_compile` 对发布代码与两条脚本通过。隔离 `DATA_DIR` 运行 `pytest tests/test_profile_contextual_family_20261209.py tests/test_profile_mining.py tests/test_experience_chat_entry_20261028.py tests/test_travel_intake.py -q -k 'not test_old_itinerary_atoms_flow_through_real_enhanced_entry'`：111 通过、1 排除。排除的旧断言要求直接产出行程，当前产品会先澄清日期；候选 release 的出行与节能模块导入检查通过。`git diff --check` 对目标改动无空白错误。

## 受管发布与历史修复

受管候选由当前 release 构建，851 文件中只替换 5 个目标，846 个非目标 SHA 不变。发布前公网旧实例曾停止；受管 `start` 恢复后隧道经历短暂连接失败并自行恢复，随后 preflight 通过。`publish_contextual_family_profile_20261209.py apply` 成功：19 个生产 DB 备份及 quick_check，通过受管切换；新 Run `72f22299f3a74826bacfc2622f3366dc`，回滚次数 0。发布后公网 `/api/ready` 为 200。

历史定点脚本对唯一目标再次核对同会话问答、后续无新的数字家庭人数、更旧的 6 人证据、当前主画像与家庭快照均为 6，并冻结 revision。首次执行在 Windows GBK 终端初始化时编码失败，尚未写入；UTF-8 环境重试成功。两库独立备份在私有 `.dev-run/profile-mining-20261209/backfill-backups/20261209T010436Z`，回执在同目录的 `backfill-receipt.json`。只读复核：正式画像人数 5、证据值 5、家庭快照 5、家庭类型 `5+`、对应画像图节点存在。旧报告不会自动重写；新家庭方案随下一次请求生成。

## 回退与限制

代码可由本次受管回执执行 `python scripts/publish_contextual_family_profile_20261209.py rollback`，须满足当前 Run 所有权和无活跃流前置条件。画像更正属于已核实的用户事实，源码回退不应自动改回 6；若需纠正数据，应按独立两库备份和当前 revision 定点处理，不能整库覆盖后续写入。尚未用真实账号发送新消息，也未证明自由文本画像挖掘的整体召回率；旧行程测试断言需按当前澄清流程另行维护。
