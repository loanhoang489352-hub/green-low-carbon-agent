# 绿色行为改变理论与个性化更新：代码映射及设计建议

日期：2026-11-10（Asia/Shanghai）  
资料检索日期：2026-11-10

同日复核修订：以下已纠正TPB/ELM“设计引用”与“显式实现”的区别、感知/客观控制的混用，以及保护行为TTM综述的作者和期刊。进一步落地顺序、反例与恢复门禁见[优化方案](agent-recovery-map-behavior-optimization-2026-11-10.md)。

## 问题与结论

代码并非完全没有这些思想，但“有一个相似字段/机制”不等于已经实现或验证了一个完整理论模型：

| 理论 | 仓库现状 | 可支持的准确表述 |
|---|---|---|
| 贝叶斯动态更新 | `src/llm/client.py` 有 Beta-Bernoulli `ModelStats` / `BayesianModelRouter`，按模型调用表现做 Thompson Sampling/UCB 路由；成功质量还使用响应长度、中文字符等启发式信号。画像侧另有显式/推断偏好更新，但未见把行为后验接到推荐器的贝叶斯更新器。 | 有“LLM提供商路由的贝叶斯在线统计”，不能说系统已用贝叶斯方法动态学习用户低碳行为或个体干预效果。路由质量代理也不能当作行为结果标签。 |
| TTM 五阶段 | `UserProfileManager` 使用“无意向/意向/准备/行动/维持”；画像挖掘器有阶段关键词检测；推荐器按阶段变更建议焦点/复杂度。产品设计文档也明确提到 TTM。 | 有 TTM 启发的五阶段分层和差异化提示；目前是全局画像阶段、规则检测/用户填写加静态策略，不是按具体行为估计阶段转移的完整 TTM，也没有证据证明阶段匹配提升了真实行为。 |
| TPB 计划行为理论 | 论文2.1.2及既有设计明确参考TPB，以目标/评价/约束/计划组织设计；在 `src` 中未发现三构念的独立测量/估计流程。 | 已参考理论。客观交通供给不是感知控制本身；现有领域约束不能当作已测量的TPB模型。 |
| ELM 精细加工可能性模型 | 论文2.1.3/4.3.2及11月9日核对记录明确作为信息呈现辅助依据；代码落实回答详略/沟通风格，未测加工动机/能力或识别心理路径。 | 已参考理论并有相应呈现功能；尚未实现/验证加工路径机制，短/长文本不是外围/中心加工诊断。 |
| SHIFT | 画像/偏好、行为记录、反馈、碳足迹展示等与 Individual self、Habit formation、Tangibility 有零散相似点；未发现 Social influence / Feelings & cognition 等统一分层或 SHIFT 策略注册表。 | 有若干功能可作为候选机制，但没有完整的 SHIFT 设计/验证。不得把已有碳展示或画像功能直接称作 SHIFT 已落地。 |

## 参考文献要点

1. Prochaska 与 DiClemente 的原始阶段/变化过程研究以吸烟自我改变为对象。阶段可用于组织支持，但低碳行为的时间尺度、障碍和结果不同，须按目标行为具体定义，不能把一个全局“阶段”当作稳定人格标签。
2. TTM 在保护环境行为中的应用已有综述/概念性研究，说明迁移值得探索；有关离散阶段测量、阶段匹配优势和迁移范围也存在批评。工程需验证具体目标行为上的预测和收益，不能以理论名词代替实测。
3. Ajzen 的 TPB 将态度、主观规范、感知行为控制用于解释意向，并由意向和控制感解释行为差异。对绿色出行而言，意向与真正可执行路线之间仍会受供给、时间、天气、安全、费用和照护责任约束；应分别建模“想做”和“能做”。
4. Petty 与 Cacioppo 的 ELM 区分对论据进行认真加工的中心路径与较依赖情境线索的外围路径。对助手而言宜用于选择证据详略和交互负担，不应变成以“说服”为目标的操控；不论详略，事实来源、限制和不确定性必须保留。
5. White、Habib 与 Hardisty 的 SHIFT 综述框架包含 Social influence、Habit formation、Individual self、Feelings and cognition、Tangibility。每一类都需要真实、适配且用户可拒绝的机制：社会规范必须有可靠群体数据；身份表达由用户提供；碳/费用结果需给来源和不确定度；不能用羞耻或捏造“大家都这样做”。
6. 意向—行为关系的综述强调意向不是行为本身。因此建议把可行的实施计划、障碍处理、行动报告和后续反馈作为独立记录，不把计划提交/模型预测记成已完成行为。

## 建议的组合方式（待用户审阅，未启用）

不要把五套理论压成一个分数或一次“推荐最可能成功行动”的黑箱。分为四层：

1. **行为状态（TTM启发）**：键为 `(用户, 目标行为, 领域)`，而非全局用户阶段。每条含阶段候选/置信、直接自述与行为事件来源、时间、反证、用户确认状态；允许停滞、反复和回退。无消息不是放弃、行动失败或阶段转移证据。首次使用保留“未确定”，不因默认值伪造认知。
2. **行动决定因素（TPB启发）**：分别记录目标行为的用户评价（态度）、用户感受到的社交期望（主观规范）、用户对执行能力/控制程度的判断（感知控制）。交通供给、预算、设备与时段等客观条件由规划器独立核验；“我觉得赶不上”与实际末班时间必须保留各自来源，不把心理量和客观可行性合成一个字段。
3. **信息呈现（ELM启发）**：提供可核验比较、来源、假设和反例，也支持短摘要、下一步与可展开证据。详略依据本轮请求、已确认偏好和反馈选择；不把这些呈现选项直接命名为中心/外围路径，不推断能力/智力。两种长度必须保留同一事实和适用限制。
4. **行为支持手段（SHIFT启发）**：把社交支持、习惯提示、个体身份、情绪/认知负担、可量化反馈各自作为可选模板。只用经过许可、可审计的群体/家庭数据，不生成虚构社会证明；避免羞辱、恐惧和强迫；碳/费用计算展示来源、范围和估算状态。

### 贝叶斯更新边界

贝叶斯更新适合表达“对用户偏好/障碍/目标行为阶段仍有多大不确定”，但前提是事件定义清晰、来源可追溯且有适当样本。直接自述、计划、尝试、完成、未完成及障碍报告应分开；只对相应目标行为更新。计划或“喜欢建议”不能当成完成。推断低置信度并可被用户纠正；显式更正优先于推断。当前 provider 路由的 Beta 后验不可复用为用户行为先验。

首步建议仅做**只读/旁路事件账本与离线重放**，报告数据缺失、冲突、阶段校准和分群偏差；不先开启在线自动重排。任何新增先验、衰减、阈值、干预顺序和社交提示均须另行审阅。使用独立标注/用户确认的行为结果评估校准，而非 LLM 响应长度、中文比例或 pytest 通过率。

## 验收设计

- **状态与记忆**：同一用户两个不同目标行为不互相覆盖；明确更正/删除胜过推断；并发消息不丢事件；历史缺字段、未知理论标签、重复回执、停服后恢复均不破坏既有画像。
- **边界/异常**：冷启动保留未知；缺少意向/设施数据不编造；冲突的意向与历史完成事件进入不确定/澄清；少量事件不输出虚假高置信；行动反复、挫折、外部条件改变允许回退；事件写入失败时不得静默改变推荐排序。
- **事实安全**：高/低加工呈现、阶段模板和 SHIFT 模板的同一事实必须引用同一来源及假设；无群体数据时不出现社会规范断言；估算保持估算标签；计划不能冒充实际减排。
- **行为效果**：离线对照旧规则，报告阶段/障碍判断的独立标注一致性、概率校准（如 Brier/ECE）、用户确认率和明确的行动完成/失败事件；没有自然人纵向数据时不得声称行为改善、减排收益或干预效果。
- **部署门禁**：先执行项目规定的 Jev 20 题先审；检索排序/模型/阈值未获审阅前只运行 shadow，不让预测进入线上选择。用户可查阅、纠正、拒绝个性化并删除相应记忆。

本轮仅完成理论与代码映射及候选设计，没有修改推荐行为、概率参数、阶段阈值、排序、提示或画像字段，也没有运行用户对照/自然人实验。

## 来源

- Prochaska, J. O., & DiClemente, C. C. (1983). *Stages and processes of self-change of smoking: Toward an integrative model of change*. Journal of Consulting and Clinical Psychology, 51(3), 390–395. https://doi.org/10.1037/0022-006X.51.3.390
- Abrash Walton, A., Nageotte, N. L., Heimlich, J. E., & Threadgill, A. V. (2022). *Facilitating behavior change: Introducing the Transtheoretical Model of Behavior Change as a conservation psychology framework and tool for practitioners*. Zoo Biology, 41(5), 386–397. https://doi.org/10.1002/zoo.21704 （作者、期刊与页码核对：https://pubmed.ncbi.nlm.nih.gov/35608042/；前版误记作者与期刊，已更正。）
- Sutton, S. (2001). *Back to the drawing board? A review of applications of the transtheoretical model to substance use*. Addiction, 96, 175–186. https://doi.org/10.1046/j.1360-0443.2001.96117513.x
- Ajzen, I. (1991). *The theory of planned behavior*. Organizational Behavior and Human Decision Processes, 50(2), 179–211. https://doi.org/10.1016/0749-5978(91)90020-T
- Sheeran, P. (2002). *Intention–Behavior Relations: A Conceptual and Empirical Review*. European Review of Social Psychology. https://doi.org/10.1002/0470013478.ch1
- Petty, R. E., & Cacioppo, J. T. (1986). *The Elaboration Likelihood Model of Persuasion*. Advances in Experimental Social Psychology, 19, 123–205. https://doi.org/10.1016/S0065-2601(08)60214-2
- White, K., Habib, R., & Hardisty, D. J. (2019). *How to SHIFT Consumer Behaviors to Be More Sustainable: A Literature Review and Guiding Framework*. Journal of Marketing, 83(3), 22–49. https://doi.org/10.1177/0022242919825649

补充核对：Prochaska & Velicer (1997), https://pubmed.ncbi.nlm.nih.gov/10170434/ ，该版含termination第六阶段；项目采用五阶段是明确的应用范围，不能说所有TTM版本都只有五阶段。Ajzen本人区分感知与实际控制：https://people.umass.edu/aizen/pbc.html 、https://people.umass.edu/aizen/abc.html 。ELM作者原文：https://richardepetty.com/wp-content/uploads/2019/01/1986-advances-pettycacioppo.pdf ，本轮核对动机/能力、加工连续体与变量多重作用段，不声称全文系统综述。
