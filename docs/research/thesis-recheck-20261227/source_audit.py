"""Map every cited work to an actual sentence and a bounded claim. Internal aid only."""
import re, json
from compile_source import parse, refs, P, W
rec,keys,anchors,_=parse()
notes={
    "moh": "用另一种聚合处理归一化与排名保持。本文固定既有计分规则，评价何时结果已确定。",
    "sauer": "极值集族的一般计数背景。上界和取等例在正文用直接构造给出，未将一般增长界列为本研究首创。",
    "1": "计划行为与绿色消费干预的中文实证背景。未测本系统",
    "3": "中国家庭特征与消费排放差异。无法推出某次调温因果效应",
    "7": "问答中的知识使用。保持公共事实与个人陈述分开",
    "8": "检索增强生成的基本机制。引用事实不能自动核实家庭意愿",
    "11": "服务画像的图书馆场景案例。仅借用服务组织思路",
    "12": "长期记忆组织与更新。采用原预印本版本说明概念",
    "14": "时间敏感的对话记忆。记录新近与当前有效须分开",
    "15": "行为准备阶段。现有输出含阶段词不足以说明行为转变",
    "16": "态度、主观规范、感知控制与意向和行为的关系。区分意向与执行",
    "18": "构造性选择随任务变化。为情境性判断提供解释",
    "19": "外部便利条件如何改变回收态度与行为关系。类比约束，未跨领域移植参数",
    "20": "隐式反馈须考虑接触机会。陈述选择的题目由调查明确展示",
    "21": "画像中的个人信息保护问题。仅作研究背景，不作为合规结论",
    "30": "住宅光伏采纳中的收益和意向。不同于节能行动的持续执行",
    "31": "亲环境行为影响因素的汇总。不要将潜在因素简化为一次未选",
    "32": "习惯、社会影响及行动情境。未检验本文的干预策略",
    "33": "节电信息的金钱框架与环境框架。未验证本文四类权重",
    "37": "游戏化绿色消费参与过程。没有给出本系统的行为因果证据",
    "43": "消费侧碳公平的测度对象。本文缺少各群体实际减排负担",
    "48": "大模型推荐中的表示、交互和解释背景。未证明大模型产生净增益",
    "51": "分层记忆管理。与多条限制分别编辑的目标不同",
    "52": "事件驱动的偏好变化与任务情境。只使用评估对象作为参照",
    "57": "对临时过滤被记为长期的顾虑及偏好修订。未推断本研究用户分布",
    "58": "修订后的信念及其历史关系。约束创新的起点",
    "59": "再次使用时区分记忆、核验和询问。对应未知条件，不以此声明已解决",
    "62": "改写查询与选择知识。未进行本地算法优越性比较",
    "63": "元数据在电力文档检索中的使用。未将该方法的性能写成本文结果",
    "80": "表3中北京2023年省级电力因子。只核算条件间接排放差",
    "81": "北京不满1千伏居民阶梯第一档、第二档费率。各情景为条件代入，未取得实际用电账单",
    "yaohh": "消费结构与居民消费碳足迹。家庭能源服务只是其中一个具体任务",
    "miuse": "家电购买与日常节能分列。不同维度的关系不能视作本系统的长期干预效果",
    "clean": "清洁电力来源、费用与支付意愿的取舍。不能据此估计本样本的选择率",
    "peffers": "问题识别、设计、演示和评价的组织依据。按该路径组织不保证算法有效",
    "data": "合同选择原题、样本和实验设计。附录A的划分、预测及名额比较属于二次研究",
    "weiuse": "低碳行为按任务类型分别测量。本文没有估计生态人格",
    "shiconv": "行动便利条件与节能行为的相关性。不能推出某项提示的因果效应",
    "hauser": "消费者的考虑集筛选。程序候选可外部观察，心理考虑集没有被直接测出",
    "labels": "低碳标签认知、意愿和购买转化的区分。未观察本研究家庭购买",
    "xiaoaspect": "从已表达的关注中建立画像。未出现于评论的属性不能直接判作不喜欢",
    "liexposure": "交互样本受展示机会影响。未将原论文在电影数据上的算法结果用作本研究对照",
    "treat": "推荐反馈的选择偏差。本文无平台随机展示试验，不估计展示因果效应",
    "cena": "负偏好的不同逻辑语义。支持区分调低排序和排除资格",
    "wang": "序列推荐对负反馈的响应。未替代逐条撤回试验",
    "koren": "随时间变化的协同过滤。时间相关性不等于某条记录到期",
    "aware": "时间、地点等使用条件。未检验多个同类限制的编辑",
    "perk": "推荐长度可以随用户选择。与固定总量且有个体下限的目标区别",
    "fair": "消费者侧服务差异。本文零机会人数是单个覆盖指标",
    "loco": "长期对话中的跨会话事实与推理评测。未借用其样本量",
    "prog": "以程序组织对话事件并核对原始证据。未在该论文任务上作优越性主张",
    "tms": "真值维护中结论对依据的依赖。多个理由独立保留有理论先例",
    "prov": "查询结果与输入贡献。未宣称本文实现一般来源半环",
    "starke": "节能措施难度、倾向与界面。未使用其量表给本文家庭赋值",
    "oonk": "节能推荐后选择拟实施措施及随访自报。与表计节能区分",
    "rasch": "个人水平与项目难度可分离。本文用历史次数且未拟合Rasch潜在特质",
    "karlin": "节能反馈效果的汇总研究。未由现有模拟推断效应",
    "bi": "社会影响的现场实验及其调节条件。26项为该文纳入研究数",
    "goal": "场合与行动计划。计划不能代替执行",
    "jit": "何时支持、支持什么的干预决策。未实际实施自适应干预",
    "aires": "候选变化引发存续方案逆序有先例。本文跟踪具体评分路径",
    "dzy": "考虑集启发式可以用主动学习识别。本研究未识别家庭心理筛选规则",
    "evoi": "第5个文件页定理2讨论询问与推荐集合的关系。本文采用确定有序清单的目标，不移用其效用假设",
    "train": "二元选择模型的形式。具体的题目项和次数项由本研究指定",
    "brier": "二元概率预报的平方损失。与保留的肯定回答数分开",
    "gneit": "评分规则与概率评估。Brier改善不确保同人顺序变化",
    "imai": "Imai和Li在保持处理比例时比较个体化与随机分配。本文只比较已答题目在清单中的保留，没有随机实施干预",
    "dsR": "复核原作者字段与题目映射。后续配额模型和重抽程序独立编写",
    "roberts": "分层或聚类样本按推断单位划分的理由。本文按人不按题",
    "field": "组内相依数据的整簇重抽。未将题对当独立样本",
    "eibdata": "第二轮调查的问卷、原始数据与在线配额抽样方法。第15题与第16题的重新分组、询问和计算由本文设计",
    "eibreport": "原报告第XII页的调查时间与中国在线样本限制。不能推断本原型在中国家庭的采纳率",
    "ttmf": "五阶段概念和反复经历阶段的可能性，研究对象为成瘾行为，不能直接迁移为节电干预增益",
    "bamstage": "环境行为的四阶段自我调节模型，阶段数和观察任务均有别于本文，未验证本系统五种提示",
    "alce": "生成回答和引用质量分开评价。本文仅做目标片段查找与数值核验，未套用ALCE分数",
    "bm": "词项相关性检索模型。本文分词和参数来自冻结程序，卷页按原版与DBLP交叉核查",
    "ecd": "等价类判定与EC²贪心策略。本文仅核对确定回答、等权假设、同一单问代价的特例",
    "dtest": "平均代价与最坏代价的不同目标。本文的两三项小问题直接穷举，不移用其近似保证",
    "uncertain": "不确定数据上的排序与前列结果上下近似。本文用两个最大值分组，未声称一般数据上改进该方法"
}
extra={
    "8": [
        "https://proceedings.neurips.cc/paper/2020/hash/6b493230-Abstract.html",
        "刊物或作者源"
    ],
    "11": [
        "https://www.lis.ac.cn/EN/article/downloadArticleFile.do?attachType=PDF&id=23238#page=1",
        "刊物或作者源"
    ],
    "21": [
        "https://globallawreview.ajcass.com/UploadFile/Issue/3kefpqcm.pdf#page=5",
        "刊物或作者源"
    ],
    "37": [
        "https://glxy.gdut.edu.cn/info/1292/28947.htm",
        "作者主页"
    ],
    "43": [
        "https://xfjy.cbpt.cnki.net/portal/journal/portal/client/paper/1ff4496e389858092f575de24beb91a3",
        "刊物或作者源"
    ],
    "yaohh": [
        "https://html.rhhz.net/hjkxxb/html/20160915003.htm",
        "原刊全文"
    ],
    "treat": [
        "https://proceedings.mlr.press/v48/schnabel16.html",
        "刊物或作者源"
    ],
    "rasch": [
        "https://www.rasch.org/models.htm",
        "著作版本"
    ],
    "evoi": [
        "https://proceedings.neurips.cc/paper_files/paper/2010/file/550a141f12de6341fba65b0ad0433500-Paper.pdf#page=5",
        "会议原文定理2"
    ],
    "train": [
        "https://eml.berkeley.edu/books/choice2.html",
        "刊物或作者源"
    ],
    "brier": [
        "https://journals.ametsoc.org/view/journals/mwre/78/1/1520-0493_1950_078_0001_vofeit_2_0_co_2.xml",
        "刊物或作者源"
    ],
    "ttmf": [
        "https://pubmed.ncbi.nlm.nih.gov/1329589/",
        "补充核查入口"
    ],
    "bamstage": [
        "https://www.hsbi.de/media/fachbereiche/sozialwesen/dokumente/ueber-uns/personen/bamberg/joep-changing-environmentally-harmful-behaviors.pdf",
        "补充核查入口"
    ],
    "alce": [
        "https://aclanthology.org/2023.emnlp-main.398/",
        "补充核查入口"
    ],
    "bm": [
        "https://dblp.org/pid/11/4382.html",
        "补充核查入口"
    ],
    "ecd": [
        "https://proceedings.neurips.cc/paper_files/paper/2010/file/1e6e0a04d20f50967c64dac2d639a577-Paper.pdf",
        "补充核查入口"
    ],
    "dtest": [
        "https://proceedings.mlr.press/v32/cicalese14.html",
        "补充核查入口"
    ],
    "uncertain": [
        "https://www.vldb.org/pvldb/vol16/p1346-feng.pdf",
        "补充核查入口"
    ]
}
assert set(keys)==set(notes) and len(keys)==79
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
assert set(positions)==set(range(1,len(keys)+1))
dest=P/'citation_support_bank.md'
t=['# 79 条实际引文的主张、原句与适用范围','',
   '按定稿首次出现的次序编号。原句从同一份排版源读入，保留合并引文组。联合引文只支持所在分句的相应部分。所有引用小节见 citation_audit.md。题录中的 DOI 或链接可用于回查，表内“原句”均指本论文的句子。','',
   '2026 年 12 月 26—28 日。数据、编码脚本、排放因子和电价按原始材料查验，理论近邻按原刊、公开摘要或既有研究笔记交叉核对。沿用题录未全部重获全文。此表确认归属和限制，不代替作者逐项阅读。','',
   '|No.|Reference|Claim|Sentence|章节|出现次数|入口|','|---|---|---|---|---|---|---|']
for i,k in enumerate(keys,1):
    h,s=positions[i][0]
    assert h in anchors[k]
    ref=refs[k]
    doi=re.search('DOI: (.+)',ref)
    url=re.search('https?://[^ ]+',ref)
    link='https://doi.org/'+doi[1].rstrip('.') if doi else (url[0].rstrip('.') if url else '')
    if k in extra:
        link,label=extra[k]
    else:label='题录链接'
    assert link.startswith('http'),(i,k,ref)
    entry='['+label+'](<'+link+'>)'
    row=[str(i),ref,notes[k],s,h,str(len(positions[i])),entry]
    assert not any('|' in x or '\n' in x for x in row)
    t+=['|'+'|'.join(row)+'|']
def no(k):return str(keys.index(k)+1)
def seq(items):return '、'.join(no(k) for k in items.split())
t+=['','## 核对对象与限制','',
   f"第 {seq('eibdata eibreport')} 条用于家庭问卷，核对第15题、第16题、国内权重、第二轮方法和报告第 XII 页。第 {seq('data dsR')} 条用于附录A。问卷均不涉及本原型。第 {seq('80 81')} 条核对表3北京省级因子及不满1千伏的两个阶梯费率。没有用公开政策填补未知的住户电量。",'',
   f"第 {seq('ttmf bamstage bm alce uncertain ecd dtest moh sauer')} 条补充阶段、引用评估、词项检索、不确定排序、等价类、决策树、归一化和计数上界等相邻工作。上表列出可复核的作者、会议、出版或数据库入口。片段命中试验不使用论文的生成质量指标。EC²只能按本文特例解释，未声明一般最优性。",'',
   f"保留原有题录核查记录。第 {no('bi')} 条按[原刊中英题录](https://journal.bit.edu.cn/sk/cn/article/doi/10.15918/j.jbitss1009-3370.2017.1615)与原文核对芈凌云的署名。第 {no('evoi')} 条核对会议原文第5页定理2。第 {no('imai')} 条核对[作者提供的原刊全文](https://imai.fas.harvard.edu/research/files/indtreat.pdf)第242至244页。第 {seq('yaohh miuse weiuse shiconv xiaoaspect liexposure')} 条早期中文来源核对见 primary_source_review.md，该笔记按原先版本记录，按作者与题名定位。",'',
   '各条均有文中位置、用途并可回查。有些旧条目依据原有材料、摘要或作者主页，不能据此认定79条文献都已逐页重读。']
dest.write_text('\n'.join(t)+'\n',encoding='utf8')
print('Numbered sources',len(keys),'cited work occurrences',sum(map(len,positions.values())),'linked',sum('](<' in row for row in t))

