# 第4章写作与主源核验记录

记录日期：2026-10-29。对应正文为chapter4.md，按开题原目录撰写，13428汉字（正则统计汉字，含标题），8个公式，1张图，3组合成场景。场景不含真实用户资料，不作为实测结果。正文没有新增4.4或其他编号小节。

## 实际读取范围

已读取PROJECT_MEMORY、开题提取全文的目录与全部73条题录、初稿evidence-bank与chapter4，以及实际源码dynamic_updater.py、learning_store.py、user_profile.py中的阶段配置、context_pack.py、working.py、consolidation.py和long_term.py对应内容。没有执行应用行为修改或重新部署；未把旧工作区实现写作线上全量状态。写作采用science-research-writing的输入/输出及主张强度约束。

当前有界分数公式为s=min(0.3*m*w,1)，增量0.5*s，持久化clamp到0—1，观察次数累加；贝叶斯Beta—Bernoulli仅为开题设计及后续对照模型，正文明确未实施。当前整合可以短期直接进入长期，也可短期进入工作；半衰期重复调用累计风险仅为源码静态分析，未报告故障率。字符预算不是token预算。阶段规则不是验证量表。工具等待超时不是强杀线程。

## 主源记录与题录差异

以下均使用作者提交的arXiv页面、正式会议论文集或出版方页面；已核对标题、作者、年份/版本及与本章引用相符的摘要/局部正文。没有据此声称全部全文精读、重复实验或完成撤稿数据库审计。

- p18 Mem0：[arXiv原始记录](https://arxiv.org/abs/2504.19413)。Prateek Chhikara、Dev Khant、Saket Aryan、Taranjeet Singh、Deshraj Yadav；2025-04-28提交。开题题名、前三作者与年份对应。本文仅用于说明动态抽取/整合/检索的研究背景，不移植其性能值。
- p19 MemMachine：[arXiv原始记录](https://arxiv.org/abs/2604.04853)。Shu Wang、Edwin Yu、Oscar Love、Tom Zhang、Tom Wong、Steve Scargall、Charles Fan；2026-04-06提交。开题作者首字母及年份对应。其保存完整情节、减少有损抽取的方向支持区分原始记录与派生摘要，不能据此证明本项目同样有效。
- p20 PERMA：[arXiv原始记录](https://arxiv.org/abs/2603.23231)。Shuochen Liu、Junyi Zhu、Long Shu等；v1为2026-03-24，v2为2026-05-17。开题前三作者与2026年份对应。该文关注随事件演化的个性化记忆，正文未引用其具体比较成绩。
- **p21 Memory OS of AI Agent：原开题页码有误。** [ACL正式页面](https://aclanthology.org/2025.emnlp-main.1318/)及[论文集PDF首页](https://aclanthology.org/2025.emnlp-main.1318.pdf)均为**25961—25970**，不是25972—25981。作者为Jiazheng Kang、Mingming Ji、Zhe Zhao、Ting Bai，DOI为10.18653/v1/2025.emnlp-main.1318。正式页面摘要与PDF摘要的某个性能百分比也不完全一致，本章未使用任何该数值，避免无必要引入冲突。
- p22 Nofshin：[AAMAS 2024正式论文集PDF](https://aamas.csc.liv.ac.uk/Proceedings/aamas2024/pdfs/p2761.pdf)。Eura Nofshin，2761—2763，Doctoral Consortium。开题作者、年份与页码对应。属于研究计划/博士论坛文章，不能当作已完成绿色行为随机实验。
- p23 丁晓东：[期刊官方PDF](https://globallawreview.ajcass.com/UploadFile/Issue/3kefpqcm.pdf)。题名《用户画像、个性化推荐与个人信息保护》相符。正文只用来支撑画像收集与使用边界的背景，不将其转为现行法律合规认定。
- p54 Learning When to Nudge：[SSRN作者稿记录](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5909422)。Esmaeil Keyvanshokooh、Kyra Gan、Yongyi Guo、Xueqing Liu、Susan Murphy；Date Written为2025-12-12，Posted为2025-12-13；DOI为10.2139/ssrn.5909422。它是工作论文，不能写成正式期刊定稿。本文仅引用提示时机是独立决策问题。
- p60 PersonaAgent with GraphRAG：[arXiv原始记录](https://arxiv.org/abs/2511.17467)。Siqi Liang、Yudi Zhang、Yue Guo；v1为2025-11-21，v2为2025-12-02。开题作者、题名及年份对应；本章未使用其数值成绩。
- p62 Deep Adaptive Interest Network：[arXiv原始记录](https://arxiv.org/abs/2409.02425)。Shuaishuai Huang、Haowei Yang、You Yao、Xueting Lin、Yuming Tu；v1为2024-09-04，v2为2024-12-24。开题前三作者、题名、2024年份对应。它描述深度兴趣网络，本项目的有界分数不应被描述为该网络的复现或深度训练。
- p63 Pre-Storage Reasoning：[arXiv原始记录](https://arxiv.org/abs/2509.10852)与[ACL正式页面](https://aclanthology.org/2025.findings-emnlp.1204/)。Sangyeop Kim、Yohan Lee、Sanghwa Kim、Hyunjong Kim、Sungzoon Cho；已有Findings of EMNLP 2025正式版本，22096—22113，DOI为10.18653/v1/2025.findings-emnlp.1204。开题保留预印本身份也能定位该文，若统一采用正式版本可更新类型与出处而不改变其73篇中的身份。
- p64 GAAMA：[arXiv原始记录](https://arxiv.org/abs/2603.27910)。Swarna Kamal Paul、Shubhendu Sharma、Nitin Sareen；v1为2026-03-29，v2为2026-05-13。开题前三作者及年份对应。正文仅作关联记忆研究背景，不称本系统已实现其PPR或图修复算法。
- p65 Context and Time Sensitive Long-term Memory：[arXiv原始记录](https://arxiv.org/abs/2406.00057)。Nick Alonso、Tomás Figliolia、Anthony Ndirango、Beren Millidge；v1为2024-05-29，v2为2024-06-04。开题前三作者、题名、年份对应。本文引用时间/事件问题及歧义需要上下文的任务特征，不移植其实验结论。
- p68 Taxonomy-Guided Zero-Shot Recommendations：[COLING正式页面](https://aclanthology.org/2025.coling-main.102/)。Yueqing Liang、Liangwei Yang、Chen Wang、Xiongxiao Xu、Philip S. Yu、Kai Shu；2025，1520—1530。题名、前三作者与开题相符。用于说明内容结构化与推荐的关联，不支撑本项目绿色行为改善。
- p69 PerCoNet：[arXiv原始记录](https://arxiv.org/abs/2304.07923)。Rui Liu、Bin Yin、Ziyi Cao、Qianchen Xia、Yong Chen、Dell Zhang；2023-04-17。开题前三作者、题名与年份对应。它研究新闻推荐中的显式persona与对比学习，本项目没有因此被写成已经训练同类模型。

## 交付自检

已检查原定第4章标题与4.1—4.3、六个三级标题完全一致。全章研究内容按建模动机、状态表示、数据流、更新模型与策略应用组织，没有改写为逐日开发日志。贝叶斯部分以“设计模型”“后续对照”标注；未给出虚构用户数、显著性、阶段转移率或减排量。未更改proposal-references.json，统一题录由主任务合并。

## 新增合成组件探针

主任务追加授权后执行`D:/green-agent/.venv/Scripts/python.exe docs/research/thesis-rewrite-20261029/probe_stage_preferences.py`，退出码0。脚本与完整原始JSON分别保存在同目录probe_stage_preferences.py、probe-stage-preferences.json。源码哈希、Python版本、隔离路径和父子进程标识均写入JSON。DATA_DIR、TEMP、TMP、TMPDIR统一指向`.dev-run/thesis-rewrite-20261029/probe`下，使用新建合成账户和独立数据库。没有启动应用服务、修改业务源码或更改既有测试；没有发起LLM生成或外部网络请求。

- 五阶段实际策略依次为：意识唤醒/very_low/minimal/gentle_encouragement；动机强化/low/simple/positive；行动计划/medium/moderate/actionable；坚持支持/medium/challenging/supportive；深度拓展/low/advanced/expert。
- 在固定其他上下文内容时，`build_system_prompt`实际返回长度为422、408、413、421、404字符，五个SHA-256各不相同。该函数是保留的兼容模板路径，不能据此证明所有生产模型路径都消费了这些字段。
- 实际`HybridResponseGenerator._get_suggestions`仅得到三种唯一列表。无意向、意向、维持均为相同三条：给我更多低碳生活建议；推荐一些环保行动；有什么节能产品推荐？准备阶段增加第4条“我准备好了,告诉我具体怎么做”，行动阶段增加第4条“分享你的减碳成果”。原因是先追加三条generic，再按强度slice；本轮观察保留该行为，未修改实现。不能将配置五种阶段写成五组可见建议均不同。
- 对同一合成账户连续输入三次“节能节电省电”，`energy_saving`检测分数均为0.6，持久化score依次为0.3、0.6、0.8999999999999999（展示时可约为0.9），observations依次1、2、3。词表命中“节能”“省电”，不应把“节电”再算成第三个命中。
- 新Python进程读取同一隔离数据库后，score仍为0.8999999999999999、observations为3。另一合成账户开始无记录，一次相同输入后为0.3/1；第一账户保持0.9/3。该证据支持本次顺利写入后的跨进程读取与所覆盖账户隔离，不是崩溃恢复测试或群体实验。
- AST将`strategy.get("focus")`定位到`GreenAgent._chat_enhanced_impl`第1208行；`chat_enhanced`在第558行调用该实现。旧测试仅inspect包装方法而未见字面focus，不能据此断言整条实现缺少合并。同时能源、日常行动、ReAct、LangGraph、出行、定位及其他早返可以发生在合并前，不能据静态定位宣称所有路径均获得相同策略。
- 探针总耗时6.4704秒；该耗时包含组件导入、SQLite读写和新进程读取，不是在线模型延迟。实验单位是合成配置和事件序列，没有真实参与者，也没有行为转化或减排结局。
