# 小绿形象定制实施记录

2026-12-06。设计见 ../design/companion-appearance-customization-2026-12-06.md；应用green-agent-frontend技能，用户截图为既有角色。实现范围为web/pet-companion.js、web/pet-companion.css、web/index.html，不修改模型、业务画像或服务器上传接口。

功能：小绿左上角✎定制按钮在收起态可用；原生dialog支持昵称（12字符）、经典小绿/既有头像伙伴两预设、四主题色、本地栅格图上传、预览/保存/取消/Esc/默认恢复。同步陪伴角色、欢迎区与当前/新增助手消息头像。localStorage键green_companion_appearance_v1，明确本浏览器保存；不承诺账号隔离或跨设备同步。图片限制PNG/JPG/WebP及2MiB，解码像素上限16M，最长边512px重新编码，存储异常不宣称成功。恢复默认需点击保存，避免取消意外覆盖。

测试：tests/companion_appearance_ui_20261206.cjs验证1440/1280/390/360无横溢出，昵称/预设/主题、保存刷新、上传后刷新、取消/Esc焦点恢复、错误类型/超大图、栅格上传、后续消息同步、存储异常、恢复默认；pageErrors=[]，冻结候选同样通过。首测因夹具缺UTF8 meta导致中文按钮乱码超时，修正夹具编码后通过；没有把失败归因产品。原tests/pet_companion_ui.cjs拖动/滚轮/拖拽柄/复位/触控/双指/边界/持久化/设备尺寸隔离/减少动态回归通过。目视检查手机与桌面编辑器，图片只用合成色块及项目已有公开资源，截图 .dev-run/companion-appearance-20261206/。未调用图片生成模型或真实用户上传图，不称AI文字生图。

发布：scripts/publish_companion_appearance.py从当前release构建848文件候选，仅三目标，845非目标不变；缓存版本20261206.5。候选回归及预检通过。备份/切换/公网最终结果见后续补充；回退必须核对当前run/manifest和无在途任务，保留用户数据库。

## 完整官网检查发现与修正

首次发布run bbb73b1d447244a49daf2bd686ffc0bb，18库备份、三目标/845非目标保持、回退0；完整官网390px检查未找到可访问入口，原因是现有移动布局将整个悬浮宠物display:none。局部组件夹具未加载chat-experience/visual-system，未覆盖此边界。因此首次发布不称移动入口验收完成。

补设计后新增更多菜单独立入口，并复用同一编辑器。完整页面测试又发现菜单按钮点击后自动关闭，原恢复焦点到隐藏入口失败；修正为回到更多summary。首次v2候选保留、不发布，新v3候选独立构建。最终版本20261206.6，四屏宽完整页面入口/预览/Esc/焦点测试通过；定制功能及原宠物交互再回归通过。修正版官网与发布状态待后续补充。

## 最终完成与公网验收

v3受管发布成功，新run 0d02e40950074dacb75d3f58e48c52cc，status running/local_ready true，server/tunnel重启均0。第二次独立备份18库、三文件限定发布，845非目标保持，rollback_starts=0。完整官网游客窗口1440/1280/390/360验证更多入口、完整样式、昵称实时预览、Esc关闭和返回更多summary焦点全部通过；未登录、未写真实用户资料、未上传私人图片。公网JS/CSS按LF归一后逐字匹配本地，ready HTTP200。手机官网截图 .dev-run/companion-appearance-20261206/public-390.png 已目视核对；长内容在dialog中滚动。

当前入口：更多→定制小绿形象；桌面悬浮小绿✎也可进入。功能为预设或上传已有图片、昵称及主题，不含文字生图、换装骨骼动画或跨设备账号同步。设置属于当前浏览器公共展示偏好，共用浏览器账号之间也共用；界面已写明仅本浏览器。恢复默认后保存即可清回经典形象。

最终回执与回退文件 .dev-run/companion-appearance-release-v3-20261206/；当前发布仍有效且无在途任务才可python scripts/publish_companion_appearance.py rollback，回退只撤销本次v3到前一版，不删除用户本地设置或恢复旧数据库。首次v1发布和未发布v2候选证据原样保留。
