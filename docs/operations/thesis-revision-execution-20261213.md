# 2026-12-13　固定题目论文逐章实改

依据[执行设计](../design/thesis-revision-execution-20261213.md)与[完整修改计划](../design/thesis-revision-plan-20261213.md)实施。本轮只处理论文、合成证据与记录。不联系导师，不改题、业务源码、数据库、网站或线上配置，未部署或招募。

## 实际产物

- [Word 清稿](../../output/thesis-revised-20261213/论文修订稿.docx)、[PDF](../../output/thesis-revised-20261213/论文修订稿.pdf)、[逐章对照](../../output/thesis-revised-20261213/逐章修改对照.md)、[独立复算包](../../output/thesis-revised-20261213/实验复算与文献对照.zip)。输出目录依仓库规则忽略，研究资料另存 docs/research/thesis-revised-20261213。
- 桌面 114 页稿为内容基准。未发现该版可编辑源，使用既有 101 页 Word 作为格式和正文基础。[版本比对](../research/thesis-revised-20261213/align.json)为按长段抽取片段的差异筛查，不代表逐字相同。恢复封面及声明、数据表等前后材料，保留原开题图，封面改为修订月 2026 年 12 月。未替填空缺个人信息或代签。
- 六章和中英文摘要改写，新增附录 D。以历史反馈改变下一轮推荐机会为问题，区分资格、排序与选择，加入误录、相同信息与不同机会代价的反例。保留原 73 条的研究身份，题录取自 114 页稿。修订 [10]，新增 [18]—[20] 和 [57]—[59]，详见[来源](../research/thesis-revised-20261213/sources.md)、[校对](../research/thesis-revised-20261213/ref-check.md)、[原稿编号](../research/thesis-revised-20261213/original-map.json)与[新编号](../research/thesis-revised-20261213/mapping.json)。原刊未全面重核，[10]期页仍属间接核对。
- 合成规则与周行动记录函数分开。每类关联状态 36 种转换共 144 组，两个日期及两个输入次序共 576 次求值。初版复算检查错误地将调用次数作为行数，已将断言修为 144 行并复算，未改观测结果。48 种主条件下 A/B/C/D 首位错误 29/15/11/4，简单到期规则与 D 相同。故意误录另 48 种，D/C 资格错误 20/12。未提供日期时等权等代价下界 4/16。另做事后损失推导，提前代价设为两倍时，5 日与 10 日总损失分别为 7 与 5。原序前三项可区分 0/10 对，完整 7/10，事后调整首位为 10/10。仅为程序结果，未外推用户。

## 执行与核验

在根目录运行，以下以 R 指代 docs/research/thesis-revised-20261213。Word 构建使用随附 Python 及 python-docx、Pillow，PDF 核对使用本机 Python 与 PyMuPDF。原始文件哈希、完整目录定位及输出哈希见[验证记录](../research/thesis-revised-20261213/validation.json)。

1. 运行 python -X utf8 R/align.py、python -X utf8 R/bibliography.py，对照原始稿和可编辑版本，73 条题录逐一配对。对文献与页码疑点另存来源。未写入真实用户对话、位置或密钥。
2. 运行 python -X utf8 R/offline/replay.py、python -X utf8 R/offline/cost.py、python -X utf8 R/component.py 和 python -X utf8 docs/research/thesis-comparison-20261213/probe.py。未发起模型、业务或生产请求。匿名构造记录和指标说明在[实验目录](../research/thesis-revised-20261213/offline/README.md)。沿用 10 月的 186 通过 1 失败，没有重跑这 187 项。
3. python -X utf8 R/build.py 生成新副本。PowerShell 运行 R/export.ps1，通过独立隐藏 Word 16 更新目录、总页数并导出。python -X utf8 R/inspect_pdf.py 渲染全稿，检查拼页及重点大图。修复两张表只留表头的问题，压缩附录 C 多余单页，改正图 5-7 图题。最终 108 页，六章正文 84 页，段落中 60323 个汉字，不含表格。12 张编号插图，27 张编号表，另有校名图和数据表，21 个 Word 公式。
4. python -X utf8 R/bundle.py 在独立目录解压并运行复算程序，数据及来源校验通过，见[输出](../research/thesis-revised-20261213/bundle-check.txt)。演示脚本副本改为相对项目路径，仅供复核，不包括历史完整网页。python -X utf8 R/audit_final.py 通过，117 个数字目录项、39 个图表标题、79 条引用与顺序、主表数字、封面题名、总页数和两份原始输入哈希均核对。3 个跨页表均有续表表头和实质数据行。

## 仍需验证

未把离线规则并入产品。未开展独立自然语言测试、通勤独立迁移评价、重新抽取知识题、真人选择、阶段盲评、行动追踪或减排实测。第 6.4 节写明必要的后续检验。正式提交前仍应补真实个人字段、确认封面月份和学校格式、复核存疑原刊。回退只涉及新副本、本轮研究资料及相应记录，不改源稿和项目既有材料。
