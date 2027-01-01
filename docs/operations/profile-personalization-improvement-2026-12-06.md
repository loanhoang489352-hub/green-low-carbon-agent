# 画像个性化增强实施记录

日期：2026-12-06。设计见 ../design/profile-personalization-improvement-2026-12-06.md。

本地修改：theory_profile.stage_guidance 根据唯一目标的已确认、当前有效阶段生成固定建议；冲突、待确认、非当前和多目标不应用。普通模型 Prompt 和 ReAct 输入接入该策略，ReAct 另补目标级确认画像数据。dynamic_updater 增加 persist 控制，增强聊天只看不存时不调用兴趣和行动学习的写入。没有自动将推断提升为正式阶段。

验证：现有 test_theory_profile_b2_20261117.py、test_p4d_stage_prompts.py、test_energy_personalization.py、test_travel_advice_20261206.py 共 86 通过，4 个 utcnow 弃用警告；新增 test_profile_personalization_20261206.py 两项通过，验证普通模型真实 Prompt 的阶段匹配/冲突/待确认与预览写入调用边界。未验证真实模型效果、ReAct 端到端对照、全系统只看不存及独立留出集。

部署状态：未部署。当前受管 run 84b4667e034647ad96edc31805812810 正常，现有通用发布器的数据库备份数量固定为 17，而已有记录指出当前 18 库；尚未制作、复核、测试本次四文件专用候选及完整回退，不能用旧发布器直接上线。生产数据和服务未改，回退当前本地改动需仅撤销本次四处增量，避免覆盖已有工作区改动。

下一步：补动态更新质量与真实端到端测试、ReAct 输入及只看不存全链路验证；设计动态事实更正与个性化消费范围；从活动 release 构建限定候选，核验全部数据库备份、预检、发布与公网检查。当前仅完成局部实现，不称整体增强完成。

## 续办、验证与上线（2026-12-06）

新增测试覆盖真实 chat_react 入口中的目标阶段输入与跨账号隔离，以及画像阶段更正后策略改变。工作区执行 test_profile_personalization_20261206.py、test_theory_profile_b2_20261117.py、test_profile_context_core_20261022.py、test_profile_atomic_writes.py、test_chat_context_trace.py、test_energy_personalization.py、test_travel_advice_20261206.py：147 passed，11 项 utcnow 弃用警告。另执行四组 86 项通过；尝试设置候选 PYTHONPATH，但 tests/conftest.py 把工作区 src 插在首位，故不能称候选独立测试；工作区四个目标文件由发布器以 SHA 冻结并与候选一致。没有真实模型或自然人采纳评估，也没有完整预览模式所有数据库无写入的证明。

发布：scripts/publish_profile_personalization.py 复用既有受管发布机制，候选从活动 release 生成；848 文件，844 非目标 SHA 不变；预检通过；18 个生产 SQLite 库逐库备份并 quick_check，限定四个源文件发布。旧 run 84b4667e034647ad96edc31805812810，新 run 174f4dabae104c6396ab9832a4ba6f8b；受管发布回退次数 0。发布后 status running、local_ready true、服务及隧道重启 0，公网 /api/ready HTTP 200。回执和备份位于 .dev-run/profile-personalization-20261206/。仅在该发布仍为当前且无在途任务时可用 `python scripts/publish_profile_personalization.py rollback`，避免覆盖后续发布。

交付限于目标级已确认阶段的聊天策略、ReAct 目标自述接入、预览模式动态兴趣和行动学习不写入；未完成全领域个性化排序、动态事实提取泛化测评、用户行为改变或减排效果验证。实际账户和真实模型线上交互未验证。
