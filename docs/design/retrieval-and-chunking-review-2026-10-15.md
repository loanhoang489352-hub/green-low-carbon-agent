# 公共混合检索与切块：真实参数、输入截断和分步决策

日期：2026-10-15，核查约22:53–23:02（Asia/Shanghai）。状态：**只读审计及候选设计；未选定或实施优化参数**。上位约束见[检索、评测与Jev学习方案](retrieval-evaluation-jev-learning-plan-2026-10-15.md)。

本轮只读实际托管release、公开知识索引元数据、本地模型缓存配置和已安装库源码，并访问维护方模型卡与官方文档。另执行不加载权重的本地tokenizer统计；没有下载/切换模型、初始化第二个RAG、发送生产检索、付费模型请求、重建索引、改生产数据或部署。本任务只新增本文；项目记忆和综合决策记录由主集成任务更新。

## 1. 本轮最重要的发现

1. 当前并非“关键词10＋向量10＝20”。普通问答的向量池最多40、语义通道最多20、关键词通道最多20，按ID合并后取最多20，再条件重排、过滤、最终最多5。不同入口有3/5/8等参数，详见第3节。
2. **现有MiniLM实际模型配置上限是128 token，而切块是1200字符。**底座位置长度/tokenizer元数据中的512不能替代SentenceTransformer的128配置。项目encode没有覆盖该配置。
3. 仅对现有819块做离线分词：465块（56.8%）超过128 token；中位174、P95 792，最大862。这是输入超长比例，**不是检索失败率或回答错误率**。
4. BGE重排器的512是问题与文档拼接后的总token预算。使用一个公开合成问题离线分词时269/819对超过512；没有运行重排推理，不能声称已观察到这些对在生产里失败。
5. 检索、重排与模型回答有三次不同的信息截断：MiniLM输入128、BGE问题/文档对512、回答上下文每块前约200字符。命中正确块，也可能把关键公式、单位、例外条件裁掉。
6. 有H1–H3分区和150字符目标重叠，**没有公共RAG父子块/邻块补齐、表格/公式完整性守卫**。标题分区不等于完整语义保真，重叠也不跨标题边界。
7. 现有默认模型可以解释其技术特点；未找到本项目当初通过对照实验选出“最优模型”的证据，不能补写成已经比较验证过。

## 2. 核查对象与证据分级

- 实际服务release：`D:\green-agent\.public-run\releases\20261013-002655-93aa2b`，由`.public-run/state.json`确认。下文源码行号均指这个release；不能只看工作区另一个版本或旧AGENTS描述。
- 公共库：`D:\green-agent\data-prod\knowledge_base`；Chroma：`D:\green-agent\data-prod\vector_db\chroma.sqlite3`。此前同日只读对账为71个可索引MD、819块，缺失源/孤立索引源均0。详见[组织与消费链路核查](../operations/public-kb-organization-audit-2026-10-15.md)。
- 生产运行快照：此前同日本机GET stats确认MiniLM384维、fallback=false、Chroma持久化、BM25/向量均819；BGE配置开启，但`rerank_status=not_attempted`、本次进程`total_queries=0`。本轮不发查询人为改变统计，沿用该时间点证据，不冒称实时永远不变。
- 本轮新实测：只读819块正文和本地缓存tokenizer JSON，在内存中分词并统计；没有加载SentenceTransformer/FlagReranker权重。第8节给版本、输入hash、结果和可复现命令。
- 风险推断：输入上限、截断和代码缺失所能导致的后果，不当作已经发生的召回/回答错误。后续需用隔离标注集逐条检验。

## 3. 检索每一环节的真实参数

### 3.1 单例实际配置

`src/rag/rag_engine.py:48/1045`，生产通过`get_rag_engine()`单例使用：

- embedding provider：sentence-transformers；模型`paraphrase-multilingual-MiniLM-L12-v2`。
- 向量库：Chroma；collection=`green_agent_knowledge`；384维。
- hybrid_search=true；semantic_weight=0.6，BM25权重默认0.4。
- default_top_k=5；initial_fetch_multiplier=4；min_similarity=0.05。
- post_filter_threshold=0.005；relative_threshold_ratio=0.3。
- rerank_enabled=true；模型`BAAI/bge-reranker-base`；rerank_top_k_input声明20；FP16=false。

这里还有容易误解的配置来源：`src/config.py:188`有另一份RAGConfig，`config/settings.yaml`也写了RAG条目；实际单例工厂并未把这些值统一接入，因此不能改一个YAML后就认为线上参数变了。要用真实实例配置和stats验证。

### 3.2 普通增强问答/ReAct预取：具体是40→20，加20→融合20→≤5

代码：`rag_engine.py:490`、`src/rag/retriever.py:78/286`。

1. 调用`retrieve(query, top_k=5)`，引擎计算`initial_top_k=5×4=20`。
2. Hybrid调用SemanticRetriever，要求语义结果最多20；SemanticRetriever再向Chroma请求`20×2=40`个近邻。
3. 语义通道按`0.05×0.5=0.025`过滤，保留最多20，未必有20条。
4. BM25另取最多20，要求原始BM25分数严格大于`0.05×0.3=0.015`。
5. 按稳定chunk ID合并。去重前最多40个不同块，融合后按分数排序，仅保留最多20。
6. 如BGE成功可用，精排当前融合候选；否则保留融合顺序。
7. 后置保留`score ≥ max(0.005, 本批最大score×0.3)`，再截取最多5个。

`min_similarity=0.05`不是“最终融合分必须≥0.05”，更不是5%的概率。它在两路中被缩放使用；最终阈值另算。

### 3.3 其他入口及最终送给LLM的数量

- 普通增强路径：`src/agent/core.py:1017`，引擎K=5；最终最多5个上下文片段。
- ReAct预取：`core.py:1487`，引擎K=5，候选流程相同；工具执行时还可能另检索，不能把预取和工具调用误认成一个固定总次数。
- LangGraph检索：`src/agent/graph/nodes.py:138`，K=8；向量池64、语义最多32、BM25最多32、融合最多32、引擎最多8。随后地区/兴趣软重排，仅取3块生成上下文（`:149/158`）。地区命中×1.3、兴趣命中×1.15，属于个性化加权，不是另一个神经reranker。
- `KnowledgeRetrievalTool`：`src/agent/tools/extended.py:64/77/92`，默认K=3，工具参数可覆盖；默认向量池24、语义12、BM25 12、融合12、最终≤3。当前工具未在execute内对调用方K加统一硬上限，故“大规模并发时固定最多20候选”也不是代码保证。
- 旧基础聊天`core.py:2987/3104`调用KnowledgeManager.search(K=3)；已初始化RAG时委托相同引擎。若RAG不可用或返回空，`src/knowledge/manager.py:182`仍会走旧关键词后备搜索（一级目录、本地静态加载），这条后备不是同一套语义/BM25阈值。
- 引擎辅助API `get_context_for_generation`：`rag_engine.py:595`默认K=3、每块默认200字符；`get_retrieval_info`默认K=5、展示preview100字符。它们不是生产聊天另外固定存在的一次检索。
- 家庭节能和出行有专门早返分支。家庭节能计算不经过这一公共RAG自由取数，解释读的是另一个KG；目前空KG的证据见前次组织审计。不能因为用了agent就默认每一轮都会走上述混合检索。

当前生产开关USE_REACT/USE_LANGGRAPH均为true，core对适合的请求优先ReAct，随后才是LangGraph备用路径；每轮先经过需求/意图门控。因此应记录实际入口/trace，不能用同一top-k描述所有场景。

## 4. 分值到底表示什么，过滤风险在哪里

### 4.1 向量分数不是余弦相似度

`src/rag/embedder.py:112`调用`model.encode(texts, convert_to_numpy=True)`，未设置`normalize_embeddings=True`；缓存模块结构只有Transformer和mean pooling，没有Normalize层。已安装Sentence Transformers 6.0.0的encode默认normalize_embeddings=false，与[官方API说明](https://www.sbert.net/docs/package_reference/sentence_transformer/model.html)一致。

生产collection的schema只读记录为l2；代码`src/rag/vector_store.py:207/216`读取Chroma距离d，再转换`s_v=1/(1+d)`。Chroma[官方配置文档](https://docs.trychroma.com/docs/collections/configure)说明默认l2是平方L2距离。故当前s_v是距离的单调变换，范围通常(0,1]，**不是余弦、不是相关概率**，未归一化向量的范数也会影响距离。

语义门槛s_v≥0.025等价于平方L2距离d≤39；这里只是数学换算，39是否合适没有本项目分布标定。内存后备向量存储则用余弦，评分语义与Chroma不同，不能把跨后端同一个阈值当作等效。

### 4.2 BM25的分词及分数

`src/rag/retriever.py:143–255`：

- 中文按相邻双字；“家庭节能”形成“家庭/庭节/节能”。英文按`[a-z]+`，数字按`\d+`。
- 没有中文词典分词、停用词表、同义词改写或单位归一化。数字会被标点切开，例如0.5306形成0和5306，GB/T 2589-2020分成gb、t、2589、2020；需要在精确公式/标准号测试中检验影响，不能等同于保留完整数字实体。
- k1=1.5、b=0.75；idf=`ln((N-df+0.5)/(df+0.5)+1)`。对query里的每个term累加得分，没有概率标定；不同query的分布可不同。
- BM25扫描全块正文，语义embedding只看输入上限内的部分。两路看见的内容范围并不一致，BM25可能补回尾部关键词，却也可能召回只是在正文后段提到相关词的弱相关块。

### 4.3 原始分数融合和重排后阈值切换

当前融合是`score = 0.6×s_v + 0.4×s_BM25`。`retriever.py:319/320`虽然计算了两个除以权重的局部变量，但后续未使用，并未实施归一化。

因此0.6/0.4只是系数，不能理解成语义贡献60%、关键词贡献40%。教学用合成例：A有s_v=0.05、BM25=0，融合0.03；B有s_v=0、BM25=2，融合0.8。该算例只展示尺度问题，不是生产分布测量，也不能据此断言所有查询都被BM25主导。

BGE执行成功会把`RetrievalResult.score`覆盖为cross-encoder得分。项目调用`compute_score(..., normalize=True)`；[FlagEmbedding维护方源码](https://github.com/FlagOpen/FlagEmbedding/blob/master/FlagEmbedding/inference/reranker/encoder_only/base.py)说明这里是sigmoid压到0–1，仍未证明是校准后的“答案正确概率”。如果BGE加载失败，后置阈值用原始融合分；成功则用sigmoid重排分。相同0.005与0.3在两种状态下对应不同分布，需分别校准和验收。

当前公共入口未传证据等级、年份/地区有效期的硬filter，默认也未按authority_tier降权。普通/Graph会在prompt附证据使用限制；ReAct预取未附同等等级标签。分数、真实性、时效性是不同维度，不能靠更高相似度消除内容冲突。

## 5. 模型真实输入上限与选型依据

### 5.1 MiniLM：128，不是看到512就能认为全文被编码

实际本地缓存：

`C:\Users\25034\.cache\huggingface\hub\models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2\snapshots\e8f8c211226b894fcb81acc59f3b34ba3efd5f42`

- `sentence_bert_config.json`：max_seq_length=128，do_lower_case=false。
- `tokenizer_config.json`：model_max_length=512；底座`config.json`：max_position_embeddings=512、hidden_size=384。
- `modules.json`：Transformer＋mean pooling，384维。
- 项目`embedder.py:89/112`直接SentenceTransformer(model_name)，encode未设置max_length/max_seq_length或另行切token窗。
- 已安装库`sentence_transformers/base/modules/transformer.py:2703`会读取旧`sentence_bert_config.json`；`:866`把max_seq_length转换成processor的model_max_length；`:1258`默认开启truncation。128由这条实际配置/调用链确定，不是以tokenizer512替代。
- [维护方模型卡](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)和[其配置文件](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/blob/main/sentence_bert_config.json)同样给出128。Sentence Transformers[官方API](https://www.sbert.net/docs/package_reference/sentence_transformer/model.html)明确超出模型max_seq_length会截断。

128包含特殊token；本地tokenizer单序列加2个special，普通正文可用预算最多约126个token（还未算将来可能增加的标题/提示）。字符数、汉字数、token数不能固定等同，必须按所选模型的tokenizer测量。

本次未通过生产接口直接读取运行对象的max_seq_length（现有stats未暴露该字段），也未检查每个历史向量生成时的完整运行环境。结论依据当前缓存、实际代码无覆盖和已安装库行为；不伪装成抓取到线上张量的逐次观测。

### 5.2 BGE：512属于(query, passage)合计预算

项目`src/rag/reranker.py:49/129/182`配置max_length=512、batch_size=32、FP16=false，通过FlagReranker加载、归一化重排。当前只证明配置存在，前次生产快照为not_attempted，不证明已成功加载或有CPU延迟结果。

本地BGE缓存revision为`2cfc18c9415c912f9d8155881c133215df768a70`，tokenizer model_max_length=512；模型position为514是XLM-R结构细节，不能把可用文本长度增加成514。[维护方模型卡](https://huggingface.co/BAAI/bge-reranker-base)示例对问题/文档对设置max_length=512。

已安装FlagEmbedding 1.4.2的`inference/reranker/encoder_only/base.py:103–153`：query默认先限到max_length的3/4（384），passage先限512，再拼接并使用only_second截断到总长512。本地tokenizer问题/文档对有4个special；若问题占13 token，文档剩余预算约495，不是512。实际问题越长，文档可见部分越短；不能盲目统一大块后认为reranker会读全。

声明的rerank_top_k_input=20未在rerank函数中切片；引擎传实际候选列表，Graph可给32。max_length是输入长度上限，与“精排多少个块”的top-k是两个不同概念。

### 5.3 现在能解释的特点，和不能编造的历史理由

MiniLM官方说明其为多语句子/段落表示、384维，适合语义搜索；项目可在本地运行、不需每次远端embedding请求。BGE base是中英cross-encoder，用问题和候选联合判断相关性，适合作为有限候选的二阶段模型。这些是技术适用性，不能倒推成当初有完整模型选型实验。

本轮未找到本项目曾以同一低碳标注集比较MiniLM、BGE、E5后确认优胜的记录；也没有证据能支持代码注释中“CPU20条50–150ms”“30秒首加载”等成为本机已测结果。模型家族公开榜单、下载量、模型名称都不能替代本项目测试；准确率、冷启动/稳态延迟、RAM、中文/英文跨语召回及数值完整率都需要隔离评测。

### 5.4 历史切块对照确实存在，结果有取舍

“缺少模型选型对照证据”不等于“项目从未比较过切块”。已读[2026-06-14切分改造报告](../RAG_切分改造报告.md)，它记录在同一51条query上比较旧段落切分、分层800/100、分层1200/150：

- 旧基线：Hit@5=0.7255、MRR@10=0.5318、nDCG@10=0.5973。
- 800/100：Hit@5=0.7059、MRR@10=0.5219、nDCG@10=0.5850。
- 1200/150：Hit@5=0.6471、MRR@10=0.5497、nDCG@10=0.6057。

原报告保留1200/150的理由是政策Hit由0.4到0.6、碳交易0.4到0.8，以及MRR/nDCG略升；同时记录垃圾分类由1.0到0.2、CCER由1.0到0.6等退步。它是一次有目标类别取舍的历史实验，**没有证明1200/150在总体命中或所有类型最优**，总体Hit反而低于旧基线和800/100。

这些是历史报告中的结果，本轮没有复跑；当时原始逐配置产物、完整代码/KB/model版本没有在该报告中充分绑定，不能当作当前819块成绩。该51题曾用于比较与选择，也不能再称独立盲测。详见[评测审计与分层方案](evaluation-audit-and-plan-2026-10-15.md)。下一步应保留旧集做回归、另建封存测试，不能据本轮token上限风险直接宣称历史试验无效或把全部下降单因归于128截断。

## 6. 1200字符切块实际保留与未保留的东西

`src/rag/rag_engine.py:357`先去frontmatter，再H1/H2/H3分区，strip_headers=false，然后每个分区独立递归切分1200字符、overlap150，length_function=len。实际首次加载/BM25重建/add/upsert均不覆盖默认参数。

这有助于避免把完全不同标题直接拼一块，但不等于“保证语义完整”：

- 递归分隔符包括段落、换行、中文句号、部分ASCII标点及最后空串；当前列表有重复ASCII感叹/问号/分号，未覆盖中文逗号、分号、问号和顿号等完整集合。[LangChain官方递归切分文档](https://docs.langchain.com/oss/python/integrations/splitters/recursive_text_splitter)建议对无空格语言补充适合的标点。这是边界风险，并非已测断词比例。
- overlap是目标量，不保证所有块刚好重复150字符；短节可能不需要重叠，优先分隔符也会影响实际重叠。分区独立调用split_text并手工合并metadata，不跨H1/H2/H3分区重叠。官方[Markdown splitter说明](https://docs.langchain.com/oss/python/integrations/splitters/markdown_header_metadata_splitter)明确重叠不跨章节边界。
- h1/h2/h3存于metadata，不表示每个后续子块正文都重复完整祖先标题。向量、BGE都只编码content；普通prompt通常只发送200字符摘要，也没有主动补回完整标题路径。
- Markdown表格没有按语法树保护表头、单位列和表行。长表可从换行拆开，续块可能失去列名；行过长还可能落到标点/字符切分。
- 公式、变量定义、单位、例外条件、适用年份/地区没有原子性守卫。式子可能留在一块，“仅适用于2023/不含某边界”在前一标题或相隔数百字；检索单块容易脱离前置条件。
- 150字符尾部重叠不能弥补128 token截断：步长约为1050字符的长区间中，上一块多数尾部并不在其embedding视野，下一块又从相距较远的位置开始。精确覆盖范围依tokenizer和实际边界而变，不能按字符简单证明全覆盖。
- 当前没有parent_id/section_id、父块存储、按命中段落拉取父级条件、相邻chunk读取或受控证据窗扩展；只有source路径和标题metadata、按序号稳定ID。存在其他GraphRAG/entity_linking代码不等于这条公共混合检索已经调用它做邻块补齐。

上述风险需要对“表头+行”“公式+定义+单位”“适用条件+结论”“政策正文+附则例外”分别做证据完整性测试。不能以切块长度合规就称计算或法规结论合规。

## 7. 200字符上下文造成第二次语义丢失

`src/rag/retriever.py:28`的get_summary并不调用LLM提炼，也不按query定位窗口，只截正文前200字符；若最后一个句号在140字符后则提前到句号，其他情况加省略号。

- 普通/ReAct预取调用get_summary()；Graph明确`content[:200]`；工具显示/返回content[:300]。选中的1200字符块不会自动完整交给最终LLM。
- 本地819块中480块长于200字符（58.6%），409块长于300字符（49.9%）。这是会受到前缀裁剪的块比例，不能直接声称相同比例的回答缺证据。
- 公开最小例：某个`evidence/household_carbon_estimation.md`索引块里，字符串`0.5306`从第245字符（零基位置）才出现，该块长598字符、MiniLM token数373；另一个块的`kgCO2`在第585字符。若只取前200，即使块被召回，相关数值/单位也不会由该块送给LLM。这不证明最终回答一定错误，因为其他块也可能提供同一事实。
- 图谱/标题metadata、source_url、年份/边界若只留在元数据、未进入prompt，也无法指望回答模型自行恢复。相反，直接把所有块全文塞进去会增加上下文噪声、延迟和费用，需设计基于问题的证据窗与预算，而不是无限放大长度。

## 8. 本轮离线分词统计的可复现记录

### 8.1 方法、版本和输入标识

只读Chroma集合green_agent_knowledge的`embedding_id, chroma:document, source`，按embedding_id排序。加载本地两份tokenizer.json到tokenizers内存对象，禁用截断与padding，以便计数完整输入。没有运行embedding/reranker模型forward，没有生产query，也没有修改索引。

- 环境：项目`.venv`；tokenizers=0.22.2，sentence-transformers=6.0.0，transformers=5.15.1，FlagEmbedding=1.4.2，langchain-text-splitters=1.1.2。统计命令实际只import tokenizers和Python标准库。
- MiniLM缓存revision：`e8f8c211226b894fcb81acc59f3b34ba3efd5f42`。
- MiniLM tokenizer.json SHA256：`2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8`。
- MiniLM sentence_bert_config.json SHA256：`70f4448f31320443fe3557cacea5abf2dcc4915dda8c80646bec9f3bb0aa5a1f`。
- BGE缓存revision：`2cfc18c9415c912f9d8155881c133215df768a70`。
- BGE tokenizer.json SHA256：`9eb652ac4e40cc093272bbbe0f55d521cf67570060227109b5cdc20945a4489e`。
- BGE tokenizer_config.json SHA256：`a1d6bc8734a6f635dc158508bef000f8e2e5a759c7d92f984b2c86e5ff53425b`。
- 819行输入指纹：对上述排序rows执行`sha256(json.dumps(rows, ensure_ascii=False).encode('utf-8'))`，结果`7699e5ac911107402deeb2a8ecf10dbaaa4b2c285127141a4a1b2a84055149f9`。未来库变化后结果可不同，应比较指纹，不能沿用旧统计冒称新状态。

### 8.2 实际结果

- MiniLM单块token计数**包含2个special**，不截断：min19、P50=174、P90=769、P95=792、max862；超过128为465/819（56.8%），超过512为268/819（32.7%）。
- BGE只使用合成问题`家庭如何节约用电并估算减碳量？`，问题本身13 token（不含special）；问题/块对计数**包含4个special**：P50=189、P95=807、max877；超过512为269/819（32.8%）。不同问题长度会改变结果；没有声称这些819对实际都被选中重排。
- 正文字符：min32、P50=295、P95=1194、max1200；长于200为480，长于300为409。
- 分位数定义：排序后取`floor((N-1)×p)`索引，没有线性插值。
- “超过输入上限”说明按当前配置编码时会裁剪，**不是内容完全不可召回**；BM25可补回、其他块可重复信息、rerank还能看更多。未进行带答案的召回评测或生成评测，不能由此推出56.8%失败率。

### 8.3 最简复现命令（仅在同一公共库上只读执行）

以下PowerShell在项目根目录执行；没有创建脚本文件、访问模型Hub、修改生产库或调用应用引擎。tokenizer缓存不存在时应停止，不改成下载。输入更新时需先记录新的指纹。

```powershell
@'
import pathlib, sqlite3, hashlib, json
from tokenizers import Tokenizer
hub = pathlib.Path('C:/Users/25034/.cache/huggingface/hub')
mini = hub / 'models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2/snapshots/e8f8c211226b894fcb81acc59f3b34ba3efd5f42/tokenizer.json'
bge = hub / 'models--BAAI--bge-reranker-base/snapshots/2cfc18c9415c912f9d8155881c133215df768a70/tokenizer.json'
mt, bt = Tokenizer.from_file(str(mini)), Tokenizer.from_file(str(bge))
for t in (mt, bt):
    t.no_truncation()
    t.no_padding()
db = pathlib.Path('D:/green-agent/data-prod/vector_db/chroma.sqlite3')
c = sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)
rows = c.execute('''SELECT e.embedding_id,d.string_value,s.string_value
FROM embeddings e JOIN segments seg ON seg.id=e.segment_id
JOIN collections col ON col.id=seg.collection
JOIN embedding_metadata d ON d.id=e.id AND d.key=?
JOIN embedding_metadata s ON s.id=e.id AND s.key=?
WHERE col.name=? ORDER BY e.embedding_id''',
('chroma:document','source','green_agent_knowledge')).fetchall()
c.close()
query = '家庭如何节约用电并估算减碳量？'
mc = [len(mt.encode(text, add_special_tokens=True).ids) for _,text,_ in rows]
bc = [len(bt.encode(query,text,add_special_tokens=True).ids) for _,text,_ in rows]
chars = [len(text) for _,text,_ in rows]
def q(v,p):
    return sorted(v)[int((len(v)-1)*p)]
print(json.dumps({
 'chunks':len(rows),
 'input_sha256':hashlib.sha256(json.dumps(rows,ensure_ascii=False).encode()).hexdigest(),
 'mini_over128':sum(x>128 for x in mc), 'mini_over512':sum(x>512 for x in mc),
 'mini_p50':q(mc,.5), 'mini_p90':q(mc,.9), 'mini_p95':q(mc,.95), 'mini_max':max(mc),
 'bge_query_tokens':len(bt.encode(query,add_special_tokens=False).ids),
 'bge_pair_over512':sum(x>512 for x in bc), 'bge_pair_p95':q(bc,.95),
 'chars_over200':sum(x>200 for x in chars), 'chars_over300':sum(x>300 for x in chars)
},ensure_ascii=False))
'@ | & '.\.venv\Scripts\python.exe' -
```

## 9. 候选设计，尚未选定或实施

### 9.1 先确定质量目标，再选模型

候选A：保留MiniLM作为低成本基线，但把子块预算改为按其tokenizer控制；正文、标题、special合计≤128。可以比较80/110等总预算附近的实验点，需明确到底是否包含标题/special；不能先把110定成最终值。用较小检索子块命中后，再补足受控父节证据窗，避免只解决输入上限却丢掉前置条件。

候选B：以中文低碳资料为主时，增加中文检索专用模型对照，如[BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5)，核对512输入预算并评测中文政策/数值/同义表达、混合英文能力和本机成本。公开榜单仅为候选理由，不能称已比现有模型好。

候选C：如果IPCC等英文长文跨语检索是重要目标，可加入[BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3)对照；官方给出1024维/8192输入能力，但不是要求把所有文档做成8192大块，且当前512-token重排和200字符回答窗仍需一起处理。更高资源需求和迁移成本需实测，不先替用户选定。

更换模型/归一化/距离度量/切块规则都需要新版本索引，不能把新查询向量与旧语义空间混用，即使维度恰巧相同也不兼容。未来隔离生成新collection，保留旧collection回退；不得在生产里就地试验。

### 9.2 融合与候选量的比较方案

- 保留当前原始加权作为可复现基线。
- 对照按两路排名的RRF，减少原始分数尺度不可比；其[官方工程说明与公式](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion)可作为实现参考。RRF参数和窗口同样要评测，不把“无需分数校准”理解成所有超参数已最优。
- 或对照在开发集标定的分数归一化/加权；不得拿测试集反复调权重并报告同一测试集效果。
- 两路召回数、融合保留数、重排输入数、最终证据数分别命名，不再用一个top_k层层相乘。离线比较例如各20/40候选、最终3/5/8等有限组合；这是实验网格示意，尚未确定。
- 记录rank、两路原始分、融合分、rerank分、使用分值阶段、过滤原因及耗时，给BGE可用/降级分别设验收。未召回的正确块无法靠reranker凭空找回，因此先看候选Recall，再看重排和回答。

### 9.3 结构化切块与证据装配

候选设计是“稳定原文版本→标题/段落父节→受token预算控制的检索子块→按问题选证据窗”，并单独保护：

- 表格：列名/单位/标题随行保留，长表分行组；必要时把每行转换成可逆的字段叙述，并保留原行号。
- 公式：式子、变量定义、单位、因子年份/地区/边界、来源和假设组成可追溯卡片；卡片过长时分检索视图与完整证据视图，不能静默丢条件。
- 政策：正文结论与适用对象、地区、生效/失效、例外/附则保持关联；不得把新闻摘要当有效法规。
- 命中后补父节或至多相邻1节的候选机制，绑定同一source/revision并设预算；不是无边界扩展整篇。同源去重和多样性防止5条全是同一段重叠。
- 上下文不用固定前200代替“提炼”，可选择命中词/问题相关句附近的有界窗，同时补标题路径和必要上下文。最终预算按回答模型的tokenizer控制，不能沿用MiniLM token数作为所有模型通用预算。

这是一种待评测工程设计，不宣称只加父子块即可解决所有低碳数值问答；先要清理来源错配和互相矛盾的因子。公共主题LLM Wiki是可选综合层，不能替代原文、计算参数注册和来源版本。

## 10. 与用户逐步敲定的决策顺序

1. **先确认目标和验收优先级**：精确公式/年份边界、政策时效、个性化解释，哪个先做；相应标注证据与答案、确定延迟/硬件/费用约束。此时不要求用户猜top-k数值。
2. 确认隔离评测集和质量指标后，再确定模型候选与短块/父节的实验范围；说明128/512限制如何改变方案。
3. 依据候选Recall、重排提升、证据完整率、数值/单位/前提正确率和本机耗时，逐步确认融合、候选量、重排与上下文预算。
4. 确认来源分级、现行/历史规则、表格与公式保护；再讨论公共Wiki有无额外价值。
5. 最后才形成实现/迁移/回退设计，由用户确认后在隔离目录实现和测试，再独立决定上线。当前没有进入这一步。

每次讨论保留“问题、证据、可比选项、用户选择与理由”，不一次抛几十个参数。与评测、参考项目、Jev专项合并时，继续区分真实状态、设计意向、已验证和已部署。

## 11. 未验证项与本轮最终状态

- 本轮尚未运行模型选型对照、完整检索评测或BGE真实加载/推理；没有改任何运行参数。历史切块实验按第5.4节保留，不能误说从未比较。
- 尚未统计各类表格/公式/条件拆分的实际失败比例，未量化中文双字与替代分词器的质量差异，也未测本机并发下延迟/RAM。
- 本文只做有限官方资料核实，不将维护方的其他数据集成绩或示例性能迁移成本项目结果。
- 已新增本文并记录本地只读分词方法、hash和结果。没有修改PROJECT_MEMORY、其他文档、代码或生产配置；综合索引与用户交互由主任务继续。

