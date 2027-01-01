# 从稿件到证据

相对本层的上一级为研究目录，项目根目录在此处向上四级。研究记录不用于送审。原始答卷、个人文件路径及带身份的审读摘录均不随附件分发。

|对象|入口|实际用途|
|---|---|---|
|答辩早稿、12 月 17 日版、开题|../sources.json、../distribution.json、original_logic_map.md|26 个输入的前后指纹。基准正文自第 181 段至第 868 段，指标混用点见作者诊断第 2、3 页|
|本地同题论文|reference_materials/source_index.md、exemplar_learning_dossier.md、../reading_coverage.json|核对文件和历次精读记录，按可读程度区分，提取对照方法。没有把阅读样本量写成实证样本|
|外部选择|../annex_readme.md、../external.py、../check_external.py|问卷、编码、两套读取和估计，追溯第五章前三节|
|政策比较|../opportunities.py、../floor.py、../allocation_audit.py、../refit.py|同总量配额、同系数对照、人员覆盖、其他模型及双组重抽|
|清单与个人的匹配|../matching.py、../matching_check.py、../matching.json、../matching_check.json|式（3-23）、（3-24）和图5-4、表A-3。题组、题目、次数相同时重排，整人重抽，工作簿XML与逐对交换另核|
|原型与限制作业|../pinned.json、../mechanisms.py、../targeted.py、../edits.py、../replay.py|区分冻结程序、同信息分支、研究参考方法与匿名重放|
|语言与排序|../chain.py、../phrases_more.py、../boundary.py、../ranking.py、../basis.py、../case_inputs.py|输入提取、上下文、原型规划、同池排序、初始六例与扩展网格|
|原始属性核查|../sensitivity.py、../single_axis.py、../visibility.py、../factors.md|固定分母、同组删除交集、清单检出与节能算例|
|版本核查|../cross_release.json、../cross_release.py|两个冻结版本、11 个相关文件、30 份成对结果|
|论文|source、../compile_source.py、../word_build.py、../word_math.py、../figures.py、../export.ps1、../publish_paper.py|同源公式、表格、图形、校对、匿名稿和页级检查|
|引文|../reference_candidates.json、../source_audit.py、citation_support_bank.md、citation_audit.md|70 项按首引位置重新编号，按句复核用途与证据适用范围|
|评阅|review_prompts/submitted_manuscript.md、三个 reviewer 文件、editor_synthesis.md、../diagnosis.md|原样保留接受评阅时的中间稿，区分模拟审读、复评与外部盲审|
|可达上限与资格差异|../capacity.py、../list_bounds.py、../capacity.json、../list_bounds.json、../verify.py|式（3-20）至式（3-22）。表5-6、5-16和附录A.5。可转移名额与不可转移名额分开估计|
|六处原刊复查|[逐条核读](primary_source_review.md)、[主张与出处](citation_support_bank.md)|原第2、4、9、10、18、20条改引直接支持正文的研究，保留查阅深度|
|家庭意愿与一次确认|../home_ceiling.py、../home_check.py、[来源与重跑](../annex_readme.md)|按两种文件格式独立转换，复算第3.7.4、4.4.6和5.7.1节|
|接触总量|../mentions.py、../mentions_check.py、../mentions.json、../mentions_check.json|第3.7.5和5.7.2节。按边际覆盖排序，以逐组递推另核所有总额。图5-7由同一组分数计算|
|交付|[清单](final_artifact_manifest.md)、../completion.py、../completion.json|四个成品的哈希、101页双版本一致、作者诊断与复核包核验|
