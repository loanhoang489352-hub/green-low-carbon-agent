# 右上角“连接异常”调查、修复与静态发布

2026-11-04，Asia/Shanghai。[先行设计](../design/connection-status-diagnosis-2026-11-04.md)。用户确认故障位置为页面右上角；本轮优先处理此定向问题，无重叠架构执行。

已设计、已实现、已验证、已限定部署。仅修改实际release的web/index.html连接检查代码块；不代表公网网络间歇故障已根治，也不代表11项架构或动态地图SDK已完成。

## 调查结论

原函数每30秒检查/api/health，仅依据HTTP成功与否，所有非2xx均“连接异常”，fetch异常均“未连接”。没有响应码留痕，不能还原用户报告那次的精确原因。模型调用日志另见401/auth_error；健康metrics状态不因该错误改DOWN，故不能把右上角提示归因于密钥，更不能据此认定当前用户的某把key无效。未读取、导出或替换账号凭据。

初次本机与公网ready/health四探针均200；后续公网同类浏览器User-Agent健康JSON为ok，六子项ok；默认Python User-Agent一次403，同请求其他头200，保留差异但不据相关性断言用户浏览器被拦。后续只读访问确实出现一次TLS EOF、一次连接超时，另一次浏览器头首页TLS EOF，而邻近health/ready仍200。说明本次公网访问有间歇失败，不能把当前200当持续稳定性结论；没有改DNS/隧道/网络以消除现象。

## 改动与验证

成功同时验证HTTP与health JSON；degraded、down/503、429、403、其他HTTP错误、坏JSON、网络中断、10秒超时分别显示具体状态，title给出HTTP码/说明，避免渲染任何响应正文或内部错误。cache=no-store，单在途请求、最终清理、页面恢复可见且上次检查已超过30秒时重查；原30秒周期保留。未改健康标准、限流、模型、检索、定位、地图或账号。

测试命令：

```
node tests/connection_status_ui_20261104.cjs .dev-run/connection-status-20261104/release-before.html
node tests/connection_status_ui_20261104.cjs
node tests/connection_status_ui_20261104.cjs .dev-run/connection-status-20261104/candidate.html
```

实际执行页面原函数的Node vm/合成fetch与DOM，不启动真实浏览器、不请求GPS/生成模型/地图。首测试夹具误选登录函数内注释，后又把CSS注释中<script>文字当标签；保留首失败，修正锚定/提取后，冻结修前**18项中2通过、16失败**。工作区与实际release单块候选均**18/18通过**，含全部inline JS语法、失败分类、不伪报成功、信号超时、并发合并、恢复及可见状态。没有新浏览器布局验收或真实模型输出质量验收。

## 候选、发布与回退

工作区web/index.html包含其他未发布dirty；只抽取连接块，替换实际release原块。构建时确认root其余部分与冻结root前文件一致，候选反向替换完整等于原release字节。唯一目标文件SHA：

- 原始：4248b1eebec6a30fc0cd8f49c9f729deea61673ae93135e7750b14e6b31879dc
- 发布：0526154dd94d22ac833972330a685a553f1bec717d7f2005b18d381d342d6396

通过`.dev-run/connection-status-20261104/publish.py check/backup/apply/verify`完成；脚本复用现有public_server受管身份/状态检查与原子JSON机制，没有调用restart或start/stop。备份单HTML及manifest，保护663个非目标文件及.env.prod/release.json/network.json/命名配置/受管脚本SHA。生产仅原子替换这一块所在HTML并更新manifest补丁记录，data-prod无写入/迁移；已有七源出行上下文修复保持。

首次核验失败：将原始CRLF文件SHA直接与现有read_text后LF响应比较。核对后本机完整响应SHA为e82b14da8ee353d36eadd5b82ed18ee9023e1e163528050f3c20d21a6f2e7ed7，精确等于候选经原路由转换的输出；只修核验脚本。第二次核验本机通过、公网失败；有界线性比较确认仅多367字符的既有Cloudflare Insights空外链script，0原文字替换。公网校验只允许这一条固定来源/属性/JSON字段结构、关闭body前的插入，去除后要求全文精确匹配，不放宽任意差异，不关闭Cloudflare。

较慢字符diff诊断主动停止，无结论；后续线性替代一次TLS EOF，正常TLS读取后确认差异。第三次verify有一次网络连接超时，不能当产品测试通过。最终核验保存逐端点/尝试记录，每个端点最多两次、正常TLS；最终六个端点各第一次成功。**北京时间2026-11-04 00:40完成验证**：本机/公网首页200且归一内容精确匹配，health均200/ok，ready均200/true。文件SHA与完整响应SHA分别记录，不能混用。

进程身份与计数核对保持：app28480、supervisor13132、tunnel37180，原run_id；应用重启3/3、隧道25，使用额外重启0。保greenagent.top、data-prod、8001和原命名网络。静态路由每次读取HTML，新页面刷新可用。回退命令为同目录`publish.py rollback`，恢复单HTML/manifest并核对非目标，无需应用重启；本次未回退。

## 证据与剩余项

[限定差异](evidence/connection-status-20261104/candidate.diff)、[候选与测试绑定](evidence/connection-status-20261104/candidate-sources.json)、[候选18项](evidence/connection-status-20261104/candidate-tests.json)、[部署记录](evidence/connection-status-20261104/publish-record.json)、[实际端点](evidence/connection-status-20261104/deployment-probes.json)。证据不含.env、生产数据库、原始对话、定位或密钥；只有静态源、SHA、脱敏诊断与合成测试。

公网间歇连接失败的完整链路根因尚未确定；新提示便于下次区分响应状态，不宣称网络已根治。模型401独立待凭具体账号/载荷与新授权预算处理，本轮0新增真实模型/地图请求，未复用旧4次额度。动态SDK仍等待安全控制台上下文；CUA没有重试或换通道。11项架构继续按原台账，未关闭automation。
