# API Key缺失诊断、明确批准恢复与界面修复

2026-11-15，Asia/Shanghai。[先行设计](../design/api-key-recovery-2026-11-15.md)。用户截图是发送聊天后LLM_KEY_REQUIRED，而非仅密码框空白。

## 查明的事实

只读production accounts查询（URI mode=ro/query_only/单读事务）核当前管理员账号/画像关联存在，本人active key及provider profile均0行；另一个账号各有1行，不读取其明文、不挪用。主密钥文件存在；项目原服务器DeepSeek/deepseek-chat配置仍存在。因此可以确认当前账号无绑定，不能从0行推断何时被删或历史是否保存，也不能称密文解密失败。

发现前端真实缺陷：beta-features.js打开设置时，在GET本人配置之前就删除localStorage.api_key，可能清除尚未迁移的唯一旧副本。旧index同步又依赖此值。另该同步原来对无归属的浏览器key可静默写入当前登录账号，存在跨账号错绑风险。旧版服务本已有每用户key门禁，不能把这次缺失完全归咎于新引入的权限要求。

首次诊断工具把accounts主键误按id查询，SQL失败后依据实际account_id/account_profiles schema修正；失败发生在只读事务，没有写库或打印任何key。其后查询只输出存在性、数量、provider/model及解密布尔状态，无user_id、token、密文或密钥。

## 经用户明确批准的恢复

准备只读dry-run、4项隔离测试后，用户明确同意“恢复到当前管理员账号”。执行前私有SQLite在线backup保存在data-prod/.key-recovery-backups/20261115-owner-binding/accounts.db；不复制到论文证据。BEGIN IMMEDIATE内再次核管理员/账户关联/两表均无原记录，然后用既有主密钥加密项目原DeepSeek配置，INSERT本人active与provider两表，同事务提交；同事务比对其他账号行完整保持，已有记录则拒绝覆盖。

恢复后只读核验：本人两表各1行、provider=deepseek/model=deepseek-chat、file_decryptable=true；全表各2行、其他账号保持。没有使用另一账号密钥、修改全局默认、调用模型或重启服务。4项隔离测试含dry-run无写、加密/其他账号保持、非管理员拒绝、第二INSERT故障使首INSERT回滚，全部通过。

恢复仅证明本地加密记录可读，不代表已向DeepSeek验证额度、有效期或真实回答。用户刷新后可重试；已保存密钥不回显明文是正常行为。

## 前端修复与验证

打开设置不再删旧缓存。无后端配置且旧key未绑定他人时，密码控件可暂存本机旧值并明确提示点击保存才迁入本账号；取消、读取失败或保存失败保留。已知他人归属不填充；更换提供商不复用原provider key。POST成功且session/user/key仍一致后才删除本次已迁移旧缓存，失败或换号不清。不会新存明文。

自动同步仅接受api_key_owner等于当前userId的缓存，GET/POST之间及清理前重新核session、user、缓存owner和key；未绑定或属于他人的缓存需用户在设置确认。错误文案读取error.message。服务器已有加密记录时密码框保持空，只显示已保存提示。

验证：7项隔离真实Edge设置场景通过（缺配置/已有配置/读失败/存失败/异账号/换provider/迟到保存）；7项纯VM同步合同通过（无owner/foreign/owned/GET失败/PUT失败/切session/缓存owner改变）。旧完整市场/聊天key恢复回归通过，旧自动恢复夹具补显式同账号owner，另完整beta页面的画像/补数/模型切换/动态/语音/定位/手机布局回归通过。

修前设置测试真实复现5种场景打开即删除旧值。首次修后微型夹具缺少无关语音控件，DOMContentLoaded出现null.onclick；改为明确隔离设置模块生命周期，并用完整beta页面独立回归覆盖真实DOMContentLoaded。随后7项设置全部通过；不将该夹具错误当产品失败或删原断言。全部为合成key/API，外部provider请求0。

## 发布与回退

当前release20261115-005155-d2e329，仅替换index.html的同步逻辑/脚本版本及beta-features.js两静态文件、更新manifest；773非目标保持、.env.prod/网络/命名隧道/控制器/数据路径保持。备份及校验在.dev-run/api-key-recovery-20261115/publication。JS每请求读文件且no-cache，故无应用重启；当前server3预算不动、不重置、不另开维护。回退只还原两静态源/manifest，不能还原整个accounts库覆盖其他活动数据；本人凭据回退需单独确认且仅针对本次新增绑定。

网页新版beta资源20261115.3，发布后官网资源SHA/首页版本/ready/health核验另存[证据](evidence/api-key-recovery-20261115/result.json)。私有备份和凭据不进入研究材料。该修复不代表前序11项全部完成。
