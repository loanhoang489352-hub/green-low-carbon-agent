# 公共知识库组织、检索与消费链路核查

核查日期：2026-10-15，约22:28–22:35（Asia/Shanghai）。性质：只读调查、归档现状；未修改运行时代码、来源配置、知识正文或数据库，未抓取网页、触发问答或重建索引，未初始化第二个RAG/知识图谱实例。

## 1. 对象、证据与结论边界

- 托管状态来自根目录`.public-run/state.json`。实际服务release是`D:\green-agent\.public-run\releases\20261013-002655-93aa2b`；目录名称为旧日期，不代表未接收10月15日补丁。
- 生产公共知识目录是`D:\green-agent\data-prod\knowledge_base`，向量库是`D:\green-agent\data-prod\vector_db`。`scripts/public_server.py:474`明确将生产子进程的`KNOWLEDGE_BASE_DIR`设为上述目录；release的`src/paths.py:17`支持该覆盖。不能把release自带的另一份`knowledge_base`当作当前唯一数据源。
- 通过本机GET `http://127.0.0.1:8001/api/knowledge/stats`读取已有运行进程的统计；首次受沙箱套接字限制，获自动审批后只重试同一个只读GET。未调用reload/query/sync端点。
- SQLite调查全部使用标准库`sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)`，直接读取公开知识元数据，不导入应用模块，不执行schema初始化或PRAGMA checkpoint。
- 代码行号均指上述实际托管release，除非另行注明。知识库内容只保存必要的公共材料例子，不含真实用户对话、账号、画像或密钥。

结论：**公共库仍是Markdown原文/策展文档→标题与字符切块→MiniLM向量与BM25混合检索；画像LLM Wiki是另一个账户隔离的系统。现有71个可索引MD全部有向量索引，未见当前文件源级漏接；但家庭节能解释走的独立知识图谱为空，另外旧栏目页、弱来源元数据和冲突内容会影响公共检索质量。**

## 2. 生产语料的实际组织

磁盘共78个Markdown，其中`_quarantine/policies`有7个，按代码规则排除；可索引文件71个。按目录计数如下（文件数/索引块数）：

- `basic`：5/78。碳基础、生活常识、碳足迹标准、CBAM、绿色认证。
- `guide`：3/48。家庭节能、绿色出行、2024–2025补贴指引。
- `evidence`：3/13。2023中国电力排放因子、2018北京交通历史情景、家庭粗估公式及假设。
- `policy`直属：4/41。全国/北京及较早碳市场、以旧换新材料。
- `policy/national`：7/112。全国碳市场、GHG因子数据库、CCER、碳足迹、清单、适应气候变化等专题。
- `policy/regional`：7/127。北京、广东、上海、深圳等地区材料。
- `policies`：31/118。旧导入库，既有政策条目，也有网站首页/栏目页快照。
- `policy/synced/news`：4/8。10月12日由新华网能源频道抓取的4篇具体新闻正文。
- `synced/basic`：1/11。IPCC AR6减缓气候变化Summary for Policymakers。
- `synced/data`：1/4。Carbon Monitor页面。
- `增量更新`：5/259。旧更新器留下的网页更新快照。

统计接口快照：`vector_store_count=819`、`bm25_doc_count=819`、`document_file_count=71`、`is_enabled=true`。这些是**块数与文件数**，不能称为819个独立政策/事实。

接口另给`knowledge_base_files=46`和较浅层分类统计。`src/knowledge/manager.py:82`只扫描各一级子目录的`glob('*.md')`，且文档ID按分类和标题派生；它不递归统计嵌套同步目录，并可能合并同标题。因此46不是完整的生产文件总数，不构成“71份中只有46份被RAG使用”的证据。`src/agent/core.py:3422`已让主数字优先取RAG块数，但辅助统计口径仍不一致。

## 3. 实际切块规则

`src/rag/rag_engine.py:357`：

1. 去除开头YAML frontmatter，避免元数据混入正文。
2. `MarkdownHeaderTextSplitter`按H1/H2/H3分区，保留标题文字，标题层级写入`h1/h2/h3`元数据。
3. 每个标题区再用`RecursiveCharacterTextSplitter`按段落、换行、句号等递归切分，**目标1200字符、重叠150字符**；`length_function=len`，不是token计数。
4. 分块ID由相对源路径与块序号稳定派生，同一源在BM25和Chroma使用同一ID。
5. splitter缺失或出错时使用有界字符/段落后备切分，保留同样大小及重叠参数。

实际调用点`rag_engine.py:271/694/823/905`（首次加载、只补BM25、add、upsert）均只传`content, metadata`，因此使用上述1200/150默认值；不是800/100，也不是由`settings.yaml`另配的值。生产819块正文长度只读统计为32–1200字符，没有超过1200字符的块；628块有h2、545块有h1、311块有h3，支持标题分区已实际使用。

重叠是同一标题区内递归切分的参数，不表示每个短标题区之间固定重复150字符。此链路没有公共主题Wiki页的LLM重写、自动主题综合或Wiki链接导航步骤。

## 4. Embedding、持久化及混合检索

生产GET快照及启动日志相互印证：

- embedding：`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`，384维，接口`fallback=false`。当前使用真实本地模型，并非简单哈希后备向量。
- 向量存储：Chroma集合`green_agent_knowledge`，位于`data-prod/vector_db`；实际启动日志明确`persistent=True`。
- 主配置来自`src/rag/rag_engine.py:1045`的单例工厂及该文件的`RAGConfig`。`src/config.py`还有另一份RAGConfig、`config/settings.yaml`有声明，但不能仅凭这些配置文件推断运行值；本次用生产stats核对。
- BM25按中文相邻双字、英文词和数字分词；参数k1=1.5、b=0.75（`src/rag/retriever.py:143`附近）。
- 融合使用原始向量得分×0.6 + 原始BM25得分×0.4，按块ID去重后排序；**未做RRF或两路分数归一化**。0.6/0.4是系数，不代表两路实际影响一定为60%/40%。

引擎默认及普通/ReAct调用`top_k=5`的流程（`rag_engine.py:490`、`retriever.py:86/294`）：

1. `initial_fetch_multiplier=4`，请求混合候选20。
2. 向量层先取最多40，语义通道过滤后保留最多20；BM25通道取最多20。
3. 两路按ID合并，按上述加权分数保留最多20个融合候选。**不是两路各取10再拼20**，合并去重前最多可有40个不同块。
4. 若重排模型可用，对实际候选精排。
5. 后置阈值为`max(0.005, 当前最大得分×0.3)`，最终最多返回5个，允许不足5。

入口不同，候选量也不同，不能把默认20→5当作所有场景的常数：

- `src/agent/core.py:1017`普通增强问答、`:1487` ReAct预取：top_k=5；每块调用默认`get_summary()`仅取约200字符后送模型。
- `src/agent/graph/nodes.py:138`：先向引擎请求top_k=8，即向量池64、语义32、BM25 32、融合最多32、引擎最终最多8；再按地区/兴趣软重排取3，每块约200字符送模型。
- `src/agent/tools/extended.py:69/92`：工具默认top_k=3；对应向量池24、语义12、BM25 12、融合12，最后最多3，工具正文预览约300字符。
- 当前`.env.prod`的非敏感开关`USE_REACT=true`、`USE_LANGGRAPH=true`；core优先对适合的请求走ReAct，家庭节能/出行等有更早的专门分支。因此不能把备用LangGraph的8→3称为当前所有聊天的实际路径。

## 5. Rerank的声明与当前运行证据

代码配置为`rerank_enabled=true`、`BAAI/bge-reranker-base`，通过FlagEmbedding的`FlagReranker`懒加载；FP16关，max_length=512，推理normalize=True。加载/推理异常保留原顺序，主聊天不因重排失败中断。证据：`rag_engine.py:121/528`、`src/rag/reranker.py:106/144`。

**当前GET快照显示`rerank_status='not_attempted'`，`total_queries=0`，`last_retrieval={}`，没有reranker运行统计。**它表示本次进程内尚无可证明的公共RAG检索/重排调用；不能据此声称BGE已经成功加载、已执行精排，也不能断言模型加载失败。本次不发问答或检索来人为改变这些计数，故尚未验证真实BGE效果和延迟。

`RerankConfig.top_k_input=20`虽然被传入，但reranker未以它对候选再次截断，`RAGEngine`直接传实际结果列表并指定`top_k=len(results)`。所以普通5条入口通常最多精排20，Graph的8条入口可精排32；不能把该配置字段当作全局硬上限。

## 6. “已爬取但没被RAG使用”的核对

### 6.1 当前公共MD到向量索引：没有发现文件源级缺口

SQLite只读关联`collections → segments → embeddings → embedding_metadata`，限定集合`green_agent_knowledge`，比较`metadata.source`与可索引MD的相对路径：

- 可索引MD源集合71，索引源集合71，索引块819。
- `missing_md_sources=[]`，`orphan_index_sources=[]`。
- 10月12日的4篇具体新闻全部有索引（1、3、3、1块），不是只有政策数据库记录而没有检索文档。
- IPCC新同步文档11块、Carbon Monitor新同步文档4块均已入索引。
- 具有`index_content_hash`的13份文件与当前UTF-8正文SHA256均一致。其余58份没有该字段，不能用这一检查宣称其内容哈希也已全部验证；源路径覆盖同样不等于逐个块语义正确或已经被模型引用。

代码接线完整：

- `src/policy/updater.py:817`将正文写入政策库，并在`:830/873`写`policy/synced/<kind>/<id>.md`，随后`:882`发布带真实MD路径的`KNOWLEDGE_UPDATED`。
- `src/knowledge/updater.py:807`保存`synced/<category>/<URL哈希>.md`，`:843`发布更新事件。
- `src/rag/rag_subscriber.py:29/83/91`合并事件后对同一个RAG单例执行upsert，具体路径事件不是另建一套聊天不用的collection。
- `src/agent/core.py:200`复用该单例；`rag_engine.py:203`启动时会对现存MD做upsert协调。因此服务停机时外部策展的MD也有启动对账路径。
- `_versions`和`_quarantine`被按目录规则排除，是有意不把旧版本/隔离材料送入公共检索，不是漏接。

### 6.2 家庭节能的知识消费存在独立缺口

`src/agent/core.py:1759`家庭节能早返到专门规划器；确定性行动与数字来自`src/agent/energy/policies.py`的`APPLIANCE_SAVINGS`、`emission_factors.py`及家庭参数，不是从公共RAG自由取数。

模型解释在`core.py:1898`附近调用`ContextBuilder`；其“知识上下文”由`src/agent/context_builder.py:303`围绕action_ids从`rag/kg_store.py`知识图谱查询。**这一分支没有调用公共RAG.retrieve()。**生产`data-prod/knowledge_graph.db`的只读计数为：`kg_entities=0`、`kg_relations=0`、`kg_sources=0`。所以当前该解释分支的knowledge_section会落到`(no knowledge entries for the given action_ids)`。

在现有知识更新器、政策更新器、scheduler和RAG订阅者中，未找到将新正文抽取并写入该KG的自动接线。因此“新闻已经爬取且进入公共RAG”并不表示“家庭节能解释已经读到对应新知识图谱依据”。这不是公共MD漏索引，但确实是需要单独设计的知识消费缺口；既不能称整个系统已有实时GraphRAG，也不能让新闻自动修改确定性计算参数。

### 6.3 意图门控和片段截取也会影响实际使用

普通链路`core.py:997`、Graph链路`nodes.py:122`跳过寒暄、unknown、question、反馈等部分意图，出行/节能有独立工具/规划分支。检索成功后通常仅送每块前200字符，工具约300字符。故“索引中存在”只是可被召回，不保证任意一轮都查询、完整传给LLM或最终引用；本次没有发送真实或合成问答来验证召回质量。

## 7. 当前需要关注的语料质量

- 索引中62/71份文件、783/819块的`evidence_status=unverified`；6份/23块为source_linked，2份/8块为verified_historical，1份/5块为project_scenario。**这是现有元数据分类，不等于62份内容全部错误。**部分旧文件把来源写在正文而非frontmatter，当前解析器不会自动提升证据级别。
- 只有14/71份文件有结构化`source_url`。rag/retriever当前不会默认按`authority_tier`、`validity_status`、日期或证据级别筛选/重排；普通/Graph后续prompt会附使用限制，但ReAct预取片段`core.py:1489`未带同等证据等级说明。
- 旧`policies`及`增量更新`合计377块，占819块的约46%；不能认定全部是噪声，但抽样已能确认栏目导航污染。例：`policies/0249_新华能源_新华网.md`含栏目名称及大量新闻标题而非对应全文，`policies/0248_首页.md`主要是导航；`增量更新/中国节能信息网_更新_20260614_180502.md`实际内容来自CEPREI检测认证机构网站，题名“节能信息网”与正文主体不符。这些当前仍在正常索引中。
- `guide/home_energy_guide.md`把100kWh对应80kg等隐含0.8kg/kWh的值保留在表中，与`evidence/2023_china_electricity_emission_factors.md`明确的全国2023历史平均0.5306及其边界不一致。旧指南缺清楚年份和假设，仍能被召回；尚未清洗或降权。相关覆盖与公式证据的进一步审查由来源覆盖任务记录，不能在此次只读调查中静默删改。

## 8. 与画像LLM Wiki的区别及后续设计方向

当前画像Wiki配置入口是`src/user_profile/wiki_store.py:789`，默认目录`data-prod/profile-wiki`、派生索引`data-prod/profile_wiki.db`，确认事实来源仍为`data-prod/user_profiles.db`。它按账户隔离，维护分域投影、人工笔记、受控更正、后台LLM总结及其来源，不混入公共Chroma集合。

`wiki_retrieval.py:157/213`使用账户内BM25粗排12页，最多补2个直接链接邻居，最多返回4页，整个JSON资料上下文不超过2400字符；检查当前revision，模型总结/笔记只能作为背景，数值计算仍读结构化确认字段。后台总结通过`wiki_synthesis`有界队列调用LLM。这才是本项目目前已实施的LLM Wiki路径，与公共原文RAG并列。

后续若要给公共库增加LLM Wiki，可设计为**带来源与版本的主题综合层**：保留可审计原文及当前RAG，将政策/公式/生活场景整合成有引用的主题页，区分现行/历史、地区、核算边界及人工核验状态。主题总结不能替代原文证据，也不能直接覆盖排放因子、法规有效期或家庭确认数据。优先顺序应先清洗已发现的旧栏目页与冲突数值、补来源元数据和更新健康机制，再验证检索与真实重排，最后评估公共主题Wiki能否带来可测提升。此段为建议，未实施或发布。

## 9. 本次产出、限制及下一步

- 已完成：托管release链路审读、生产stats快照、公共MD目录清点、Chroma源覆盖与部分hash对账、空KG只读核实、本文档归档。
- 未执行：爬虫、外部网络源复抓、模型下载/加载、合成或真实问答、检索效果评测、代码/配置/生产内容修复、重建索引、发布。
- 不能据819块或71源覆盖宣称知识均权威、新鲜、无冲突或回答必然引用；也不能据rerank_enabled=true宣称重排实际健康。
- 后续实施需要先追加设计：抓取/调度健康修复；内容质量及数值口径治理；公共RAG与家庭节能证据消费路径；重排真实加载/降级可观测性；是否增加公共LLM Wiki的评测目标与成本预算。

