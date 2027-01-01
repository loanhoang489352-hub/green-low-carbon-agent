# 照片没有生成助手角色的核查

2026-12-06。已读PROJECT_MEMORY及形象定制实施记录，核对上传handler和服务器宠物/设置路由，未发现图生图调用。确认当前仅解码压缩并替换图片，不能称已生成个性角色；这与用户预期不符。只检查.env键名/是否占位，不输出secret；OPENAI_API_KEY为占位，无图片服务专用配置。不读取用户上传原照或原始账号密钥，不调用图片服务。

已写设计companion-photo-to-character-2026-12-06.md，并向用户询问平台名称/API地址（非审批、非要求聊天发送密钥）。缺该配置无法把聊天内置image_gen作为网页后端，未编造可用生图接口。本轮源码/配置/生产数据变更0，生成实现与发布未完成。用户回答后按正式provider合同实施并实际验收生成效果。

## MiniMax订阅与实现续办

用户询问能否复用MiniMax Coding Plan或Skill。2026-12-06官方网页核验：订阅页https://platform.minimax.cn/subscribe/coding-plan公开索引列出当前M Plan包含图像生成；图像指南https://platform.minimax.cn/docs/guides/image-generation提供MiniMax-H3-Image参考图编辑POST /v1/images/edits，b64_json返回。不能仅由普通文字聊天成功推定该账号所有旧订阅/Key都有图片权限；需实际调用校验。当前指南明确不支持透明背景。Skill组织提示与工作流，不能代替模型服务。此前只从OpenAI占位Key推断缺服务，未核对MiniMax权益，调查范围不足，已纠正。

新增server/routers/companion.py与注册：登录账号从已保存MiniMax profile读取Key，新增get_provider_key不切换当前聊天provider、无owner环境Key回退；env核查也未发现MINIMAX_API_KEY。参考照片格式/大小/像素校验与JPEG重编码；随机任务ID和owner绑定，2并发上限、同账号一次一个、10分钟内存有效期、不落原照或输出日志，服务重启任务丢失返回明确过期；同步provider调用在后台进行，错误不重试避免重复计费；只接受base64返回，不下载模型给的任意URL。生成输出缩小WebP返回浏览器。

UI改为上传参考图后必须选择生成或明确直接用照片，避免换图冒充生成；勾选将照片发送至MiniMax和个人Key额度说明后提交，生成候选预览再保存。关闭/换图/身份token改变后不应用迟到结果，生成请求提交后关闭不意味着停止计费。旧本地形象/拖动仍保留。当前角色生成是静态图，不含多帧动画或透明抠图；结果纯背景不是透明背景。

验证：8项后端通过（真实图片编码、provider请求合同、401/402/429/500无重试、坏输入、服务端owner/consent/并发限制、保存MiniMax Key读取不切换DeepSeek与账号隔离）。companion_generation_ui_20261206受控生成测试通过，覆盖参考图不能直接保存、明确生成/结果预览/应用；不是真实生成效果证据，测试图片为合成响应。完整页面四宽编辑器、鼠标/触屏/键盘移动及刷新回归通过。未调用真实账号MiniMax图片API，未取得真人风格质量/订阅权限结果；这是未验证项，不称全部配置完毕。

已为图片处理声明Pillow>=12.1.1，与当前安装版本一致。候选及发布脚本scripts/publish_companion_generation.py限定7目标；新router增加一个清单文件，数据库不迁移，仍备份全部当前库。设计已先更新，发布/公网最终结果待补。

## 首次发布失败与依赖修正

首次候选发布managed run failed，发布器自动回退源/清单到848文件并恢复公网旧服务，回执rolled_back/sources_restored=true/rollback_starts=1，rollback_run_id=d06509005cd548e4b546ce011090e982，18库备份保留。原因：系统Python有Pillow12.1.1，但生产.venv Python无PIL；此前检查了错误解释器。依赖已在requirements声明，现需在生产项目.venv安装固定Pillow12.1.1，用实际解释器验证后新stage v2发布，不能复用失败备份或回执。不删除原stage失败证据。

## 第二次发布完成

在项目.venv安装Pillow12.1.1后，该实际解释器8项专项全过；冻结候选src显式路径导入server.routers.companion成功，预检通过。第二stage .dev-run/companion-minimax-image-v2-20261206/，849清单/842非目标保持，7目标含一个新增router。再次独立备份18库，受管发布published、rollback_starts=0，新run1ad8f849e25c4f17825c8d657869a951；首次失败另有自动回退1次，不混称全流程0回退。

公网完整页面游客四屏宽入口/预览/Esc/焦点测试通过，官网新脚本按LF归一逐字匹配，/api/companion/generate游客POST{}返回401，ready200。未使用真实账号图片Key或用户照片发起生成，因此只证明接入流程、权限边界与部署，未证明该用户旧Coding Plan Key实际权益或真人输出质量。真实生成应由用户登录、使用自己的MiniMax Key、选择照片、勾选发送与额度说明后主动点击；不自动切换付费方式。结果目前静态角色图片，无透明背景和多帧动画。

后续回退：仅新run/manifest仍当前且无在途任务时python scripts/publish_companion_generation.py rollback；恢复源/清单不恢复旧业务库。新路由被回退移除时内存任务不恢复，已发送图片可能产生服务消耗，不能承诺取消退款。真实生成失败需按权限/额度/网络错误进一步核查，不从当前受控测试推定所有订阅均兼容。
