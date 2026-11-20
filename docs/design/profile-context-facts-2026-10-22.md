# 画像事实提取与约数语义：实施细化

日期：2026-10-22。用户已授权修复，承接主实施方案与10月21日只读审计。

范围：domain_mining、conversation_facts、domains、energy/personalization；为避免Wiki和旧家庭图谱把约数显示为已确认，追加wiki_store及graph_store中状态/修订兼容。追加文件改动前已复制到baseline，并保存baseline-extra-facts.json SHA256。只在工作区实施，不读取或改写真实用户数据，集成发布由主任务负责。

方法：明确自述中的多字段同轮提交；数量近似词不再一律丢弃，而保存数值及_evidence.status=estimated、estimated=true、source与period。可能/也许/二选一/范围不明、提问、假设、第三方及未经确认建议继续拒绝；明确否定燃气是false事实而非正向设备所有权。来源文本不写研究日志。

追加兼容范围：wiki_synthesis仅在引用的不确定资料全部为estimated时允许“约/大概/估算”等表述；含unconfirmed/inferred时保持原严格不确定性守卫，不扩大任何事实真值。该文件已先行baseline备份及哈希。

接口：apply_explicit_profile_updates保留旧字段，增加status与持久化updated_at修订回执；失败不返回虚假saved。remember_confirmed新增可选source_text/evidence_by_field；未给出新的来源且同值已有约数元数据时保留，不把约数升级成精确事实。主集成负责本轮profile_commit聚合。

读取：domains显示estimated/period等元数据，confirmed快照排除估算，另列estimates；家庭摘要保留旧字段并增加已知fields数组，零与false可见；Wiki投影、修订指纹和模型摘要校验保留估算状态，不宣称约数为精确确认值。

验证：仅隔离DATA_DIR和临时SQLite测试多字段、约数、月/年周期、否定/第三方/假设/提问保护、重放不升级、事务回执、图谱/Wiki、0/false摘要。回退为恢复本轮代码，不删已保存数据。测试与限制写入专项operations记录。
