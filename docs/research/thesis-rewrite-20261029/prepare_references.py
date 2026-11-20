from pathlib import Path
import json,re,collections
ROOT=Path(__file__).resolve().parent
r=json.loads((ROOT/'proposal-references.json').read_text(encoding='utf-8'))
for x in r:
 x['display']=x['original'];x['status']='开题原条目保留，未完成原刊逐字段核验';x['checked_date']='2026-10-29';x['changes']=[]
 m=re.search(r'\d{4}\.\d{4,5}',x['original'])
 if m:
  x['url']='https://arxiv.org/abs/'+m.group();x['status']='原始预印本摘要与题录主题已核对';x['doi']='10.48550/arXiv.'+m.group()

links={
1:('https://ddxs.cbpt.cnki.net/portal/journal/portal/client/paper/389103bc7636125a6723ea379d015c9a','10.16493/j.cnki.42-1627/c.2013.05.020'),
3:('https://doi.org/10.2147/PRBM.S373123','10.2147/PRBM.S373123'),
5:('https://papers.nips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html',''),
9:('https://www.jsjkx.com/EN/10.11896/jsjkx.241000117','10.11896/jsjkx.241000117'),
10:('https://www.ecice06.com/EN/10.19678/j.issn.1000-3428.0070415','10.19678/j.issn.1000-3428.0070415'),
21:('https://aclanthology.org/2025.emnlp-main.1318/','10.18653/v1/2025.emnlp-main.1318'),
22:('https://aamas.csc.liv.ac.uk/Proceedings/aamas2024/pdfs/p2761.pdf',''),
30:('https://fis.uni-osnabrueck.de/vivouos/display/dissertation2506','10.48693/488'),
31:('https://doi.org/10.1177/0022242919825649','10.1177/0022242919825649'),
36:('https://www.zgglkx.com/CN/10.16381/j.cnki.issn1003-207x.2023.2191','10.16381/j.cnki.issn1003-207x.2023.2191'),
41:('https://xfjy.cbpt.cnki.net/portal/journal/portal/client/paper/1ff4496e389858092f575de24beb91a3',''),
42:('https://xfjy.cbpt.cnki.net/portal/journal/portal/client/paper/c9df20b85ea5803c41aa2777df5e889d',''),
46:('https://manu44.magtech.com.cn/Jwk_infotech_wk3/CN/lexeme/showArticleByLexeme.do?articleID=5951','10.11925/infotech.2096-3467.2024.0914'),
47:('https://doi.org/10.4278/0890-1171-12.1.38','10.4278/0890-1171-12.1.38'),
48:('https://orbit.dtu.dk/en/publications/a-meta-analysis-of-residential-pv-adoption-the-important-role-of-/','10.1016/j.erss.2021.102339'),
49:('https://doi.org/10.1016/0749-5978(91)90020-T','10.1016/0749-5978(91)90020-T'),
50:('https://doi.org/10.1016/S0065-2601(08)60214-2','10.1016/S0065-2601(08)60214-2'),
51:('https://www.openproceedings.org/2025/conf/edbt/paper-T4.pdf','10.48786/edbt.2025.117'),
52:('https://ojs.aaai.org/index.php/AAAI/article/view/40291','10.1609/aaai.v40i36.40291'),
53:('https://terra-docs.s3.us-east-2.amazonaws.com/IJHSR/Articles/volume6-issue12/IJHSR_2024_612_80.pdf',''),
54:('https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5909422','10.2139/ssrn.5909422'),
58:('https://ieeexplore.ieee.org/abstract/document/10506571/citations','10.1109/TKDE.2024.3392335'),
68:('https://aclanthology.org/2025.coling-main.102/',''),
71:('https://www.jsjkx.com/CN/article/openArticlePDF.jsp?id=22985','10.11896/jsjkx.240900064')}
for n,(url,doi) in links.items():
 x=r[n-1];x['url']=url;x['doi']=doi;x['status']='原始出版页、原刊门户或作者机构原始记录已核对'

def edit(n,s,why):
 x=r[n-1];x['display']=s;x['changes'].append(why)
edit(5,r[4]['original'].replace('[J].','[C]//'),'同一NeurIPS文献按会议论文类型整理，未替换文献')
edit(21,r[20]['original'].replace('25972-25981','25961-25970'),'ACL正式页和PDF页码25961—25970，覆盖原开题错页码')
edit(30,'Betzler S. Towards a Broader Understanding of Sustainable Consumption: Applying Psychological Insights for Evidence-Based Interventions[D]. Osnabrück: Universität Osnabrück, 2024.','作者所在大学原始记录为Dissertation，补载体并改为学位论文类型')
edit(36,'杨凯童,吴军,米志付,等.基于家庭特征视角的中国居民碳足迹评估[J].中国管理科学,2026,34(05):360-368.','同一文献已有正式刊载，以原期刊现刊卷页替代开题在线1—15页')
for n in [11,12]:
 x=r[n-1];s=re.sub(r'\s*doi:\s*10\.\d+\s*$','',x['display'],flags=re.I)
 edit(n,s,'删除原文残缺DOI字符串，不补造完整DOI；刊名、卷期和部分作者字段冲突仍待原刊核对')
 x['status']='存在题录冲突，保留开题条目待原刊核定';x['issues']='其他原始论文参考文献常引为图书馆学研究，原文未取得，不擅改卷页或第二作者'
r[31]['issues']='原开题191—204与部分二级目录191—202不同，未取得原刊核定，不据聚合页更改'
r[33]['url']='https://arxiv.org/abs/2507.08211v1';r[33]['changes'].append('固定开题2025初版，避免2026v2题名变动混入')
r[65]['issues']='原始arXiv页面提交日期显示2025-12-23，与2602编号不一致；保留原开题2025并记录冲突'
r[66]['url']='https://arxiv.org/abs/2408.04948';r[66]['status']='同题预印本已核对，会议版作者顺序与卷页待直接核定';r[66]['issues']='不以预印本作者顺序覆盖原开题会议版；ACM入口访问403'
r[69]['url']='https://arxiv.org/abs/2509.10467';r[69]['status']='同题预印本已核对，Springer会议版卷页待直接核定'
r[36]['url']='https://g-city.sass.org.cn/_upload/article/files/4e/e7/a241c4d54dc0a004f8d897dc0da9/da17e6d5-b09d-400d-8288-35fed1204ead.pdf';r[36]['status']='机构保存的原始论文PDF核对'
r[42]['url']='https://buu.irtree.com/articles/article_detail.aspx?id=b2cbe91ac4a84fe2aed9a023b50cb59d';r[42]['status']='作者机构题录及摘要核对，未取得原刊全文'
(ROOT/'proposal-references.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'original_entries':len(r),'status_counts':dict(collections.Counter(x['status'] for x in r)),'edited_same_paper_entries':[x['number'] for x in r if x['changes']]},ensure_ascii=False))
