"""Map every cited work to an actual sentence and a bounded claim. Internal aid only."""
import re, json
from compile_source import parse, refs, P, W
rec,keys,anchors,_=parse()
notes="""中国家庭特征与消费排放差异。无法推出某次调温因果效应
消费结构与居民消费碳足迹。家庭能源服务只是其中一个具体任务
计划行为与绿色消费干预的中文实证背景。未测本系统
家电购买与日常节能分列。不同维度的关系不能视作本系统的长期干预效果
清洁电力来源、费用与支付意愿的取舍。不能据此估计本样本的选择率
问题识别、设计、演示和评价的组织依据。按该路径组织不保证算法有效
控制数据来源、问卷、题目、年份与样本。本文的遮蔽划分、保留率和配额分析均为二次研究
态度、主观规范、感知控制与意向和行为的关系。区分意向与执行
低碳行为按任务类型分别测量。本文没有估计生态人格
行动便利条件与节能行为的相关性。不能推出某项提示的因果效应
外部便利条件如何改变回收态度与行为关系。类比约束，未跨领域移植参数
亲环境行为影响因素的汇总。不要将潜在因素简化为一次未选
构造性选择随任务变化。为情境性判断提供解释
消费者的考虑集筛选。程序候选可外部观察，心理考虑集没有被直接测出
住宅光伏采纳中的收益和意向。不同于节能行动的持续执行
节电信息的金钱框架与环境框架。未验证本文四类权重
低碳标签认知、意愿和购买转化的区分。未观察本研究家庭购买
从已表达的关注中建立画像。未出现于评论的属性不能直接判作不喜欢
服务画像的图书馆场景案例。仅借用服务组织思路
交互样本受展示机会影响。未将原论文在电影数据上的算法结果用作本研究对照
隐式反馈须考虑接触机会。陈述选择的题目由调查明确展示
推荐反馈的选择偏差。本文无平台随机展示试验，不估计展示因果效应
负偏好的不同逻辑语义。支持区分调低排序和排除资格
序列推荐对负反馈的响应。未替代逐条撤回试验
对临时过滤被记为长期的顾虑及偏好修订。未推断本研究用户分布
随时间变化的协同过滤。时间相关性不等于某条记录到期
时间、地点等使用条件。未检验多个同类限制的编辑
推荐长度可以随用户选择。与固定总量且有个体下限的目标区别
消费者侧服务差异。本文零机会人数是单个覆盖指标
大模型推荐中的表示、交互和解释背景。未证明大模型产生净增益
问答中的知识使用。保持公共事实与个人陈述分开
检索增强生成的基本机制。引用事实不能自动核实家庭意愿
改写查询与选择知识。未进行本地算法优越性比较
元数据在电力文档检索中的使用。未将该方法的性能写成本文结果
长期对话中的跨会话事实与推理评测。未借用其样本量
分层记忆管理。与多条限制分别编辑的目标不同
长期记忆组织与更新。采用原预印本版本说明概念
时间敏感的对话记忆。记录新近与当前有效须分开
修订后的信念及其历史关系。约束创新的起点
以程序组织对话事件并核对原始证据。未在该论文任务上作优越性主张
事件驱动的偏好变化与任务情境。只使用评估对象作为参照
再次使用时区分记忆、核验和询问。对应未知条件，不以此声明已解决
真值维护中结论对依据的依赖。多个理由独立保留有理论先例
查询结果与输入贡献。未宣称本文实现一般来源半环
节能措施难度、倾向与界面。未使用其量表给本文家庭赋值
节能推荐后选择拟实施措施及随访自报。与表计节能区分
个人水平与项目难度可分离。本文用历史次数且未拟合Rasch潜在特质
游戏化绿色消费参与过程。没有给出本系统的行为因果证据
节能反馈效果的汇总研究。未由现有模拟推断效应
社会影响的现场实验及其调节条件。26项为该文纳入研究数
习惯、社会影响及行动情境。未检验本文的干预策略
行为准备阶段。现有输出含阶段词不足以说明行为转变
场合与行动计划。计划不能代替执行
何时支持、支持什么的干预决策。未实际实施自适应干预
候选变化引发存续方案逆序有先例。本文跟踪具体评分路径
考虑集启发式可以用主动学习识别。本研究未识别家庭心理筛选规则
第5个文件页定理2的询问与推荐集合关系。本文将目标限定为二元意愿的单项覆盖，按人和按项分别检验
二元选择模型的形式。具体的题目项和次数项由本研究指定
二元概率预报的平方损失。与保留的肯定回答数分开
评分规则与概率评估。Brier改善不确保同人顺序变化
Imai和Li在保持处理比例时比较个体化与随机分配。本文只比较已答题目在清单中的保留，没有随机实施干预
画像中的个人信息保护问题。仅作研究背景，不作为合规结论
复核原作者字段与题目映射。后续配额模型和重抽程序独立编写
分层或聚类样本按推断单位划分的理由。本文按人不按题
组内相依数据的整簇重抽。未将题对当独立样本
第二轮调查的问卷、原始数据与在线配额抽样方法。第15题与第16题的重新分组、询问和计算由本文设计
原报告第XII页的调查时间与中国在线样本限制。不能推断本原型在中国家庭的采纳率
表3中北京2023年省级电力因子。只核算条件间接排放差
居民阶梯电价指定第一档及电压条件。不是原型内置值或住户实付
消费侧碳公平的测度对象。本文缺少各群体实际减排负担""".splitlines()
assert keys==["3","yaohh","1","miuse","clean","peffers","data","16","weiuse","shiconv","19","31","18","hauser","30","33","labels","xiaoaspect","11","liexposure","20","treat","cena","wang","57","koren","aware","perk","fair","48","7","8","62","63","loco","51","12","14","58","prog","52","59","tms","prov","starke","oonk","rasch","37","karlin","bi","32","15","goal","jit","aires","dzy","evoi","train","brier","gneit","imai","21","dsR","roberts","field","eibdata","eibreport","80","81","43"] and len(notes)==len(keys)==70, 'check the author notes against the new order'
positions={}
for r in rec:
    if r[0]=='heading':heading=r[2]
    if r[0] not in ('p','tab','note'):continue
    items=([r[1]] if r[0]!='tab' else [v for row in r[5] for v in row])
    for text in items:
        for s in re.split('(?<=。)',text):
            for m in re.finditer(r'\[([0-9,-]+)\]',s):
                for segment in m[1].split(','):
                    a,*b=map(int,segment.split('-'))
                    for i in range(a,b[0]+1 if b else a+1):
                        positions.setdefault(i,[]).append((heading,s))
assert set(positions)==set(range(1,71))
dest=P/'citation_support_bank.md'
old=dest.read_text(encoding='utf-8-sig')
archive=P/'reading_notes_before_layout.md'
if not archive.exists():
    assert '旧文献键' in old
    archive.write_text('# 排版前的候选资料笔记\n\n此为早期检索记录，部分条目著录尚未更新。现用版本见 citation_support_bank.md。\n\n'+old,encoding='utf8')
t=['# 70 条实际引文的主张、原句与适用范围','',
   '按定稿首次出现的次序编号。原句从同一份排版源读入，保留合并引文组。联合引文只支持所在分句的相应部分。所有引用小节见 citation_audit.md。题录中的 DOI 或链接可用于回查，表内“原句”均指本论文的句子。','',
   '2026 年 12 月 26—27 日。数据、编码脚本、排放因子和电价按原始材料查验，理论近邻按原刊、公开摘要或既有研究笔记交叉核对。沿用题录未全部重获全文。此表确认归属和限制，不代替作者逐项阅读。','',
   '|No.|Reference|Claim|Sentence|章节|出现次数|入口|','|---|---|---|---|---|---|---|']
for i,k in enumerate(keys,1):
    h,s=positions[i][0]
    assert h in anchors[k]
    ref=refs[k]
    doi=re.search('DOI: (.+)',ref)
    url=re.search('https?://[^ ]+',ref)
    link='https://doi.org/'+doi[1].rstrip('.') if doi else (url[0].rstrip('.') if url else '')
    extra={"2":["https://html.rhhz.net/hjkxxb/html/20160915003.htm","原刊全文"],"19":["https://www.lis.ac.cn/EN/article/downloadArticleFile.do?attachType=PDF&id=23238#page=1","刊物或作者源"],"22":["https://proceedings.mlr.press/v48/schnabel16.html","刊物或作者源"],"32":["https://proceedings.neurips.cc/paper/2020/hash/6b493230-Abstract.html","刊物或作者源"],"47":["https://www.rasch.org/models.htm","著作版本"],"48":["https://glxy.gdut.edu.cn/info/1292/28947.htm","作者主页"],"57":["https://proceedings.neurips.cc/paper_files/paper/2010/file/550a141f12de6341fba65b0ad0433500-Paper.pdf#page=5","会议原文定理2"],"58":["https://eml.berkeley.edu/books/choice2.html","刊物或作者源"],"59":["https://journals.ametsoc.org/view/journals/mwre/78/1/1520-0493_1950_078_0001_vofeit_2_0_co_2.xml","刊物或作者源"],"62":["https://globallawreview.ajcass.com/UploadFile/Issue/3kefpqcm.pdf#page=5","刊物或作者源"],"70":["https://xfjy.cbpt.cnki.net/portal/journal/portal/client/paper/1ff4496e389858092f575de24beb91a3","刊物或作者源"]}
    if link:
        assert str(i) not in extra
        entry='[题录链接](<'+link+'>)'
    else:
        link,label=extra[str(i)]
        entry='['+label+'](<'+link+'>)'
    row=[str(i),ref,notes[i-1],s,h,str(len(positions[i])),entry]
    assert not any('|' in x or '\n' in x for x in row)
    t+=['|'+'|'.join(row)+'|']
t+=['','## 查证深度和待核文献','',
    '2026 年 12 月 27 日补查 44 条带 DOI 的期刊、书章或会议文献，逐条比对检索记录中的题名、年份及页段或文章号。最初缺少页段的第 21、64 条另查对应会议和期刊记录。第 50 条按[原刊中英题录](https://journal.bit.edu.cn/sk/cn/article/doi/10.15918/j.jbitss1009-3370.2017.1615)及原文第 2、6、8、10 个文件页对照，第一作者为芈凌云（MI Lingyun），纸面 8 至 17 页。第 40、42 条补正了出版地与研讨会标题。另核 5 个 DOI 及 1 篇带卷期页码的原刊网页。第 57 条核对 NeurIPS 会议原文第 5 页的定理 2。第 61 条另核[作者公开的原刊全文](https://imai.fas.harvard.edu/research/files/indtreat.pdf)的第 242 至 244 页，比较的是相同处理比例下的非个体化随机分配。第 66 条按第二轮调查原题、方法与数据包交叉核对。第 67 条按报告第 XII 页核对在线调查范围。更新后共 51 条带 DOI，8 条直接列网址，11 条另给查验入口。','',
    '原稿中六处中文背景仅有二次著录核查。第 2、4、9、10、18、20 条均已换用能从原刊支持相应论点的独立研究，正文按实证对象改写，[六处逐项核查](primary_source_review.md)记录其原刊入口与查证范围。第 47 条核的是版本，第 48 条含作者成果页。部分记录按摘要及作者材料定位，不声称已逐字审阅 70 项全文。','',
    '本地智能体论文仅用于学习写法和检验设计。原始选择数据第 7 条、作者程序第 63 条、家庭问卷第 66 条、调查报告第 67 条、排放因子第 68 条、电价第 69 条与附件 README 一并核对。研究者自行附加的假定和统计均不得归入这些来源。']
dest.write_text('\n'.join(t)+'\n',encoding='utf8')
print('Numbered sources',len(keys),'cited work occurrences',sum(map(len,positions.values())),'linked',sum('](<' in row for row in t))

