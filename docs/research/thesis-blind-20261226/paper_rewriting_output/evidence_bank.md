# 主张与否证入口

|编号|能说什么|主证据|不能推断|
|---|---|---|---|
|E1|同一人异题未选的外推风险|external.json descriptive，external_check.json confirmed|同题时间反转|
|E2|个人历史改善留出概率|external.json main，external_check.json refit|识别了心理效用|
|E3|同样的总展示量下，配额口径会改变比较|opportunities.json、floor.json、allocation_audit.json、refit.json|线上点击率与分配公平已提高|
|E4|单条判定同信息等效|scope_rows.csv，scope.json|复杂架构独占提升|
|E5|多理由编辑下的误恢复|targeted2.csv、targeted3.csv、edits_cases.csv、replay.py|自然语言语义已确定、参考程序已上线|
|E6|固定池与原管道区别|case_inputs.csv、six_pool.csv、grid_pool.csv、grid_metrics.csv|哪个动作更受家庭喜欢|
|E7|换位的两条路径|action_basis.csv、grid_delete.csv、path_check.csv、sensitivity.py|实际页面或采用发生变化|
|E8|识别风险|phrases_both.csv、chain_events.csv、chain_outcomes.csv、chain_protocol.json|真实人群中的误写率|
|E9|条件潜力|[算例](../factors.md)、引文68、69、verify.py|净账单、设备控制或实际减排|
|E10|每人最多两项条件下，名额、资格及排序可分账|capacity.py、capacity.json、附录A.5|用上限充当预测，或把额外名额命中解释为固定总量净收益|
|E11|家庭只有资格与清单时能给出的界|list_bounds.py、list_bounds.json、chain_outcomes.csv、path_check.csv|将住户未知评价赋为真实选择，或推断界内各值等可能|
|E12|两版同路径的合成输出是否改变|cross_release.json、pinned.json|未测路径或实际线上服务效果|
|E13|给定清单应当分给谁和是否值得改用细分规则|matching.py、matching_check.py、图5-4、表A-3、两份汇总文件|真实偏好效应、分配的因果处理效应、重复划分产生新样本或细分方法稳定优于次数法|
|E14|每人最终一项，按三项做法分组、另知供电意愿与确认首项的差额|home_ceiling.py、home_check.py及两份同名结果，表5-17、附录A.7|从原问卷读回一个答案等于真实问答，或供电意愿决定每项行动|
|E15|配平提及行动的总数，判断一问与追加名额何时给出不同结论|mentions.py、mentions_check.py及两份同名结果，式（3-27）、图5-7|事后上限等于新用户预测结果，或相同提及数等于相同阅读成本|

E1—E9 为重写的初始证据。E10、E11 是看到结果后按原样本和合成输入追加的解释性检验。E12 是记录实际覆盖的跨版本核查。E13 是事后探索，按人分层重抽时同一人的十个答案共享一个重数。另作30组划分，不将这些划分解释为重复招募。E14使用独立家庭意愿，E15是看到换项数后增加的等量对照。中国和德国各自比较，不连接两个德国样本。目录中没有原始问卷，重新估计的原始出处及脚本指纹见 [复核说明](../annex_readme.md)。
