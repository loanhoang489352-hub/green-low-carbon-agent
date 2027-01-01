# 消费者偏好修订与推荐机会的文献依据

核对日为 2026-12-13。以桌面 114 页《基于消费者偏好建模的绿色智能体设计与实现》原稿的正文页码 91—95、PDF 页序 98—102 为底本核对 73 条参考文献，以下六项均未列入。编号仅供并稿对照，定稿宜按正文首次引文次序统一调整。检索消费者建构性选择、态度与环境条件、推荐曝光、临时负反馈、会话记忆修订和复用决策，优先查作者稿及出版机构记录。属于定向检索，不能据此宣称优先权。

## 可纳入绪论或理论章的研究述评

消费者在不同任务中可能采用不同的属性权衡方式。Bettman等[74]从认知加工能力的限制出发，说明任务要求如何参与偏好的形成。Guagnano等[75]以路边回收为情境，研究态度与外部条件如何共同作用，并提出外部条件极端有利或极端不利时，态度对行为差异的解释空间会缩小。由此看，若两户家庭都因设备条件无法实施同一节能措施，即使其中一户更加重视节约电费，也很难仅凭本次未实施区分两户的取舍。

当消费者经由智能体获取行动建议时，还要区分方案在现实中能否实施，以及消费者有没有机会看到它。Liang等[76]将用户接触项目的机会纳入隐式反馈模型，区分未接触与接触后的选择。Liu等[77]研究令人不适的内容推荐时，发现部分受访者担心一次暂时屏蔽使相关内容长期消失，并开发了能通过对话编辑的偏好画像。受访者的担忧提示了跨期误判的可能性，实际过滤持续多久仍须核对推荐过程。

在对话记忆研究中，Meng等[78]通过保留历史版本处理新旧陈述的冲突，并在查询时决定是否调取当前记录及其修订链。Li等[79]进一步把持久保存、限于当前任务使用、核验和向用户澄清区分为四类复用决策。沿着这一思路，本文跟踪反馈如何改变下一轮候选集合。临时障碍解除后仍被排除，与明确拒绝尚未撤回却再次被推荐，分别构成两类方向相反的错误。两者须同时核查，才能判断一种更新规则究竟改善了信息适用性，还是仅放宽了筛选条件。

## 讨论应区分的层次

现实限制会缩小消费者可行的行动集合。该限制解除后，若系统仍据旧记录排除相应措施，推荐界面提供的选择机会就可能滞后于现实条件的变化。比较规则前后的候选集能够识别这一程序后果。要把讨论推进到消费者偏好，还需在系统展示前用同一可行集合独立测量选择。若恢复资格却未被推荐，应再区分属性排序落后与展示位置不足。上述推论不意味着恢复资格就应排到首位，也不意味着提供机会必然改变行动。

## 书目

[74] BETTMAN J R, LUCE M F, PAYNE J W. Constructive consumer choice processes[J]. Journal of Consumer Research, 1998, 25(3): 187-217. DOI: 10.1086/209535.

[75] GUAGNANO G A, STERN P C, DIETZ T. Influences on attitude-behavior relationships: A natural experiment with curbside recycling[J]. Environment and Behavior, 1995, 27(5): 699-718. DOI: 10.1177/0013916595275005.

[76] LIANG D, CHARLIN L, MCINERNEY J, et al. Modeling user exposure in recommendation[C]//Proceedings of the 25th International Conference on World Wide Web. 2016: 951-961. DOI: 10.1145/2872427.2883090.

[77] LIU J, SHAO Y, ZHANG P, et al. Filtering discomforting recommendations with large language models[C]//Proceedings of the ACM on Web Conference 2025. New York: ACM, 2025: 3639-3650. DOI: 10.1145/3696410.3714850.

[78] MENG F, WU J, MCAULEY J. BELIEFMEM: Belief-revising memory for conversational LLM agents[C]//Findings of the Association for Computational Linguistics: EMNLP 2026. Budapest: Association for Computational Linguistics, 2026: 12152-12166. DOI: 10.18653/2026.findings-emnlp.576.

[79] LI B, YAO J, ZHENG Z. Remember, verify, or ask? Evaluating memory decisions at reuse time[C]//Proceedings of the 3rd Workshop on KNOwledge GRaphs Agentic Systems Interplay (NORA 2026). Hengqin: Association for Computational Linguistics, 2026: 15-25. DOI: 10.18653/2026.nora-1.2.

## 证据位置及限度

|键|材料与核对位置|适用边界|
|---|---|---|
|74|[Oxford Academic 题录与摘要](https://academic.oup.com/jcr/article-abstract/25/3/187/1795625)，任务需求与决策策略|不能据此假定所有偏好都随时变化|
|75|[SAGE 期刊原文摘要](https://journals.sagepub.com/doi/pdf/10.1177/0013916595275005)，态度、外部条件与行为的模型预测|采用理论预测，不能声称全部交互项显著，更不能移作本系统的实证结果|
|76|[会议论文首页](https://archives.iw3c2.org/www2016/WWW2016-Proceedings/proceedings/p951.pdf)、[作者摘要](https://arxiv.org/abs/1510.07025)、[DBLP 卷页](https://dblp.uni-trier.de/rec/conf/www/LiangCMB16.html)|隐式数据中的接触为潜变量。本文若只有函数返回记录，就不能宣称用户看到了候选|
|77|[作者稿第 3 页第 3.1 节](https://jhliu0807.github.io/paper/DiscomfortFilter.pdf#page=3)、[会议页码与 DOI](https://ir.webis.de/anthology/publications/rec%2Bconf%2Bwww%2BLiuS00G0DLG25)|形成性研究 15 人中 11 人表达担忧。与其后 24 人为期一周的研究不同，不把担忧写成观测到的平台效应|
|78|[ACL Anthology 论文摘要与题录](https://aclanthology.org/2026.findings-emnlp.576/)，版本链及按查询选择旧记录|保留修订链已有先例。没有依据将其基准问答成绩移作消费者选择预测|
|79|[ACL Anthology 论文摘要与题录](https://aclanthology.org/2026.nora-1.2/)、[作者论文首页](https://aclanthology.org/2026.nora-1.2.pdf#page=1)|MCB 已有临时请求与持久偏好之分，作者明确未评价下游效用。离线候选资格检验可延伸到规则后果，仍不能证明对人的效用|
