# 《基于消费者偏好建模的绿色智能体设计与实现》实验复核材料

本附件用于复核第3至5章和附录A、B。解压后在 replication 文件夹内运行。这里的输入只有合成案例和公开调查的汇总值。没有原始问卷、账号资料、对话、位置、密钥、在线调用、生产程序或部署步骤。

## 一　无需联网的核对

使用 Python 3.10 或更新版本。核对脚本只用标准库，运行时请保留断言。发布前的核对环境为 Python 3.14.3。

~~~
python -B verify.py
~~~

先验算 SHA256SUMS.txt，再从公开频数逐项重建异题比率，从已导出的决策记录重算错误计数，从原始行动属性重建排序。程序还会重放按标识撤回的参考算法，对照正文所用的判定与排序文件。脚本显示 PASS 说明相应的数值关系成立。离线核对不能单凭汇总结果独立训练消费者选择模型，也不能运行原型的自然语言提取器。

可单独运行 python -B replay.py。该文件的 project_ids 函数取自研究参考实现，输入已按账户和领域分离。重放用合成事件替代存储库对象。每个撤回操作给出要取消的记录标识，撤回全部则列出整组标识。读取时以当前条件重判存活理由。该算法没有包含在冻结原型中。

## 二　从公开问卷重新估计

原数据来自 Jan Wiesenthal、Julian Sagebiel 与 Özgür Yildiz 于2026年9月25日发布的 *Willingness to pay for key attributes of energy sharing in Germany: data and materials*，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可署名使用。研究者在2025年进行了调查。本文对数据重新编码、遮蔽题目、分组建模、重抽样和再分配名额。原调查者未对本文分析作出背书。

从 [Zenodo 数据记录](https://doi.org/10.5281/zenodo.22829058) 取得原文件 Results_Survey_Final_Sample.xlsx，无需下载设计模拟文件。原作者的[字段处理代码](https://github.com/sagebiej/energysharing_dce/tree/main/analysis)可供对照。取用日期为2026年12月26日。原表 SHA-256 为 79f8f2f2653a0aa28a698c4942e5ac8d5c3d795006e3ee0e3accb63dc4f114cc。保留原始文件格式，另存可能引起校验变化。

原作者分析目录会更新。附录A采用以下两个原文件，核对时按下载字节计算 SHA-256。本附件只记录文件指纹与字段口径，不含原脚本。换行转换也会改变整个文件的摘要。

|文件|原文定位与用途|SHA-256|
|---|---|---|
|1_Data_Procession.R|第287至290行，原分析另用2199人协变量子集|530b445b9fcaacd8fa568738fb2f9db7f3b79ffb9a96ed45aeea66bd45a0e8bc|
|3_Status_Quo_choosers.R|第15至30行，F7.2A3为满意当前合同，F7.2A9为不愿支付更多|5623ebc16941dd7648d60eab3b781b8ba30ed437cfa4663657e045942bbd9861|

在独立环境中装好 requirements.txt 所列版本后，给出工作簿路径。程序仅读取工作簿，另建临时目录重跑，逐项核对九份汇总文件。不同数值库可能对浮点同分或优化退出条件产生影响。复核程序逐项核对数值，绝对容许误差为10的负7次方，相对容许误差为10的负8次方，跳过版本号字段。出现差异时输出名称及字段位置，不覆盖归档结果。

~~~
python -B rerun_survey.py "Results_Survey_Final_Sample.xlsx"
~~~

- external.py 生成 external.json。包含分题组频数、信息量、遮蔽、建模、条件区间、题组外检验及30次补充划分。主随机种子为20261226。没有用题号推定真实发生时间。已知与目标只是题目划分。
- check_external.py 直接读取工作簿XML，按另一种方法构造变量，核对选择和原因字段，使用迭代加权最小二乘另行估计。结果为 external_check.json。
- opportunities.py 给出不同预算、按人计数和行动去项的传播结果。floor.py 在1442个总名额下计算最低名额0、1、2的配置，检验位置总数、个人下限及最优性条件。
- allocation_audit.py 计算按人命中的期望、个人零机会组、固定方案系数后的比较，以及在同一次有放回抽样内四个保留率构成的两个增量之差。这里比较的是约束下的筛选增量，没有政策干预或平行趋势假设。profile 仅含方案，joint 包含方案及历史次数，frozen 置零个人共同项，price_split 为价格交互，cell 为平滑分格频率。尾数代表最低个人名额。计数含同分拆分，部分命中为期望值。
- refit.py 在相同人员与题目划分下，独立重抽建模组及评估组，每次重估模型并重算增量。两组的随机数种子依次为20261228和20261229。4000次及其分位数见 refit.json。固定拟合区间与重新拟合区间回答不同问题。
- capacity.py 基于同一套模型与主划分，计算各名额约束下的保留上限、每人最多两项的遗漏分解、实际换入换出，以及总量固定时开放与排除的对照。capacity.json 保存分组频数和重抽结果。所有目标答案只在排序形成后用于评价。补充检验属于探索性分析。
- matching.py 生成 matching.json。仍按原种子划分受访者。题组内穷举252种五题组合，建模者与评估者同时取这五题作已知，试验的每个目标题只用建模者的答案拟合。评估者十道题中每个肯定回答以目标题身份出现126次。重新划分后，方法 A 按题号计算训练频率，B 按已知五题的肯定数分组，C 按具体五题答法分组，T 是在题组、已知题和次数相同的评估者之间均匀重排 C 清单后的期望（含本人）。已知题的顺序按题号。B 和 C 均向 A 平滑，主值加2个伪观察，附0和10。B 空组回退到 A，C 空组回退到 B。个人两个名额，同分按可用名额均摊。增量均以比例保存，乘100转为百分点。by_count 的第一层按已知肯定数0至5，分母使用 yes。distinct_lists 是组内入选向量并非完全相同的受访者与划分组合数。uses_different_list 则指 C 和 B 的入选向量不同。每组内重排后各题总入选量与重排前完全相同。
- 另30次人员划分用主种子逐次加1至30。独立在建模、评估组内按题组分层重抽整名受访者，种子依次为20261230、20261231。每次将同一人的十个答案同时用于全部组合，重估分组频率和组内清单重排期望。4000次分位数限于该样本的探索性稳定检查。它们没有将重复划分当作独立人。这里的五题划分规则与主分析不同，两套结果不能相减或增添样本量。
- matching_check.py 从原工作簿的XML逐人读十道选择，用原始行独立估计主设定。按收件人和清单提供者逐对相乘，另对部分小组枚举全部排列。matching_check.json 仅保留频数合计、组别核对与排列计数。该脚本检查主划分原估计，双组重抽另由 matching.py 复跑。
- list_bounds.py 以 chain_outcomes.csv 确定表4-2每次实际与应有的资格，在 grid15、environment 对应的 grid_delete.csv 和 path_check.csv 读取两种清单。每个状态分别枚举合格行动的二元评价，用同一份评价比较两个清单。界的定义是修正资格后有资格且获肯定的项目数减修正前的数量。未使用评分值代替住户作答。
- 逐个分析脚本会向各自目录写出结果。建议使用上面的总入口以免改变附件内的文件。解释资料包括原作者的数据说明与文中引用。附件的新增代码与汇总分析同原数据的权利归属分开。

### 另行复算家庭行动

来源为欧洲投资银行（European Investment Bank，EIB）[气候调查第二轮](https://www.eib.org/en/surveys/climate-survey/all-resources) EDITION II 2019–2020。查看[报告第XII页](https://doi.org/10.2867/653713)、[问卷](https://www.eib.org/attachments/survey/eib-climate-survey-2019-2020-questions.docx)和[方法](https://www.eib.org/attachments/survey/eib-climate-survey-2019-2020-methodology.docx)可核对题意、样本与限制。下载[原始压缩包](https://www.eib.org/files/survey/Dataset-2019-2020.zip)，保留字节不变。资料核对日期为2026年12月27日。以下为本文自行设计的分组汇总与离线复演。EIB未对本文结论作出背书。本附件未收录原始答卷或问卷文件。取用时请查看[发布方说明](https://www.eib.org/en/terms-of-use.htm)。

|文件|SHA-256|
|---|---|
|原始压缩包|fefeaa5ffcb9f0bd1d8241fed212e9ffd0b1e4946483c78e90b6cc4a4ce99175|
|包内 DTA|7c9c9325a2b4eed108d2461a8aaf56df2904ba4e1099ec24974974f029f8c935|
|包内 XLSX|f722f0a8767ce6e7de4a3dc77d3b85ee3b48af7bd795e676b1e998dbc014f021|
|问卷 DOCX|78b0bdcd0cd934dcddad7df7a282ec2ce181fbbd82747f1f98dab9d2e7bad78c|
|方法 DOCX|d851020605f682a81ee988e9cc20ce4056af518ed2b35bdf5a5a953bd1f41241|

~~~
python -B home_check.py "Dataset-2019-2020.zip"
~~~

home_ceiling.py 只读 country、wght1、q15r1、q15r2、q15r3、q16，用三项活动对应的二进制位计算组内肯定集合。home_check.py 根据表内标签重建相同的六列，在内存中逐项核对含重复的组合和权重，并独立穷举问哪一项、肯定后给哪一项、否定后给哪一项。两种计算分别核对按人等权和按国内权重的结果。国内权重乘以一百万后取最近整数，排除表格小数保存差异。加权比例需用同一套权重的分母。程序只比较归档结果，不联网，不写出个人行。

H、C、S依次对应冬季少供暖、夏季少用空调、关闭电器避免待机。eligible_by_intent按尚未做的项数、其中想开始的项数从0开始排列。X只用三项当前做法，Z另给Q16，coarse把经常与偶尔合并。first为只给首项时的覆盖人数，ask_then_fallback为有两项可选才问第一项、得到否定则给第二项的覆盖人数。two_items按保留的肯定回答项计数。nonmatch开头的字段表示给出的建议中原填无此打算的项数。adverse_possible为误读回答可能使本次覆盖落空的人数，advantage_over_Z为固定顺序复演覆盖人数与Z上限的差。后者在本次两组中均可由相同数量的不利误读抵消，无法据此估计现实误读率。

### 相同接触总量下的对照

~~~
python -B mentions.py "Dataset-2019-2020.zip"
python -B mentions_check.py "Dataset-2019-2020.zip"
~~~

每个人的同一种行动提到两遍只计一次。每人最多两个不同的行动，有可选项者至少一个。确认时第一项回答无意且有备选才提及第二项。extra为因此多提及的项数。uniform在有多项可选者中均匀分配相同数量的第二项，仍按既定顺序。ceilings另允许看完组内合计后，选择最优单项、最优两项以及各组的第二项名额，同组每人获得第二项的概率相同。expected是最大期望覆盖人数，gap是确认复演覆盖人数减该期望，minimum_to_match是至少达到复演人数的最少额外位置。接触次数按策略计，不推断真实阅读或交互时长。

按人等权。mentions.py按每多给一个位置的组内期望增量排序，frontiers只存相同增量的合计容量和起点。mentions_check.py从工作簿按组重算，再按组递推，穷举当前组各种可行的新增名额数。两个算法用有理数在X和Z两种信息下逐一核对中国0至84、德国0至352的所有总额。verify.py从匿名合计再展开预算，另查1771种小规模组合。只凭合计无法恢复真实的组别与人数分配。

## 三　表图与文件对应

|正文位置|可直接核对的文件|计算单位|
|---|---|---|
|表5-1、5-2、图5-1、附录A|external.json、external_check.json|人、异题有序题对及组合|
|表5-3至5-5、图5-2、5-3|external.json、opportunities.json、floor.json、allocation_audit.json、refit.json|按人划分，保留率按肯定回答计，人员覆盖另计|
|表5-6、附录A.5|capacity.json、capacity.py|每人至多两项与总量相同可转移两种口径。仅前者允许名额空置|
|图5-4、表A-3、附录A.6|matching.py、matching_check.py及两份同名JSON|方案、次数、具体答法及同次数内清单交换。181692个受访者与划分组合只来自721人|
|表5-7、图5-5、附录B|scope_rows.csv、scope.json、priorities.csv|单条限制48个判断，目标优先顺序96个判断|
|表5-8|targeted2.csv、targeted3.csv、targeted.json、replay.py|各行对应给定事件顺序、撤回掩码、日龄与来客状态的一次判断|
|同类日期的辨别|edits_protocol.json、edits_cases.csv、edits.json|16组记录各读三个日期，共48次|
|第5.4.3节|visibility.py、grid_pool.csv、path_check.csv、grid_delete.csv|48种有调温建议的配置与四个目标交叉，192组输出比较，和表5-8的192个资格判断分开计数|
|表5-9、5-10|grid_pool.csv、grid_metrics.csv、single_axis.py、single_axis.json|每种方法96种配置，原有候选流程与固定集合分列|
|表5-11至5-13、图5-6|action_basis.csv、weights.json、grid_delete.csv、grid_priors.csv、path_check.csv、sensitivity.py、sensitivity.json|每条行动在四个目标下各移去一次。交集比较使用同一配置、目标和标识|
|表5-14、5-15|phrases_both.csv、boundaries.json、probes.json、chain_protocol.json、chain_events.csv、chain_outcomes.csv、chain.json|完整句子和同句的四个读取状态，禁止当作独立用户|
|表5-16|list_bounds.py、list_bounds.json|按第3.7节比较前两项，并检查首项、前三和补全条件的结果|
|表5-17、附录A.7|home_ceiling.py、home_check.py及两份同名JSON|EIB第二轮中、德样本分别计算，没有与合同问卷联结|
|图5-7、附录A.7|mentions.py、mentions_check.py及两份同名JSON|两组分别计算相同接触总量下的最优期望人数|

case_inputs.csv 逐项列出合成输入。six 对应早期对照中六个手工案例，grid 是表4-5的96种配置。保留合成代号以便关联其余表格，设备按名称排序。旧例 ac_temp_setting 留空时按原型默认的24 ℃处理，不能把空值视作零度。旧例 beijing_3p_all 与 grid15 的有效配置相同。两者的候选表12行、指标表3行、删除表32行、缺值表16行逐一相同。程序按两组分别复算旧规则舒适优先下的49项减到31项与576项减到384项。两组不合并，2304次去项全部来自 grid。

pinned.json 记录冻结版本的11项文件摘要与隔离条件。复核本附件不访问原系统。若要从设备模板重新生成行动、从句子重新提取记录、重现旧程序怎样合并撤回指令，仍需使用该版本原型。

2026年12月27日按同一套脚本、同样隔离条件重放另一版本。cross_release.json 给出两个版本的识别信息、测试脚本摘要和30份成对结果的摘要。评分器、家庭处理器及排序模块共3项指纹改变。30份结果逐字节相同，含单条限制、多条撤回、日期和措辞、同一输入重排、禁止路径与已做路径。两版家庭处理器传给条件判断的字段仍为城市和优先目标。verify.py 验证对应校验值与本附件收录的数据，无法仅凭摘要重建缺少的程序，也不据此认定线上请求、出行规划或任何未测功能保持一致。

## 四　容易混淆的字段

- 资格记录中 truth 为1表示应排除，release 表示冻结原型的判断，identified 表示逐条修订。withdraw_mask 从最低位起对应写入顺序，1表示撤回。missing_ask 为未判定，需要补充条件。错放与错挡分开。prior_pool_wrong、prior_head_wrong 与 prior_top3_wrong 分别检查候选、首项和前三次序。
- 行动编号只用于构造试验。cny、carbon 为空表示没有量化结果，另列可用性标记。金额以元计，排放以千克二氧化碳计，均按年估计。comfort、frequency 是原型常数，未测量住户评分。权重的顺序为费用、排放、舒适及便利。
- original 是初始顺序，anchored 沿用原最大值，rescaled 按剩余项重算。full 比较删除前后，indirect 比较固定与重算参照，outside 只看原前三以外。sensitivity.json 的 common_outside 与 common_change 只在权重保持原值时计算。
- 语句和日期均为人工设计。表中相同家庭、行动或题目的重复出现有明确目的，合成判断之间不满足独立抽样假设。这些数据不能推导自然人接受、长期坚持或实际减排。

