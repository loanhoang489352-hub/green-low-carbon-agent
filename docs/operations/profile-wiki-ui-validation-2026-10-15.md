# 画像 Wiki 前端专项验收

日期：2026-10-15。范围：`web/profile-wiki.js`、`web/profile-wiki.css`、`tests/profile_wiki_ui.cjs`。已按 [方案第13.3节](../design/profile-llm-wiki-implementation.md) 先记录方案，再实现与验证。该子任务未部署。

## 实际改变

- 状态支持平铺或 `status` 嵌套对象，合并保留外层 `editable_fields` 与 `synthesis`；字段兼容 `name/field/path`。使用 `last_success_at` 展示真实同步时间，后台各域按返回状态显示等待、生成中、不可用、输出未过核验等，不以功能启用替代模型成功。
- 枚举/布尔采用中文选项；数值支持范围与整数检查；列表说明分隔格式。显示当前值，提交只创建建议，后续显示旧/新值并由用户确认。
- 人工说明保存携带正文 hash。409时保留当前草稿，明确提示冲突和“重新读取最新版本”；不会误报保存成功。人工说明支持最多10000字。
- 打开前清旧schema、资料和模型状态，并禁用编辑动作至新状态到达。关闭、Escape、退出或切号使请求失效并中断；页面内容、搜索和草稿被清空。页面世代阻止旧读取或动作结果在新页面回填。

## 合成浏览器试验

浏览器：本机 Microsoft Edge（Playwright `channel: msedge`，隔离无痕上下文），桌面1280×980、手机390×844。页面、JS、CSS从当前工作区直接加载；所有 API 为该测试文件中的合成拦截，其他外部地址中止，没有读取生产账号、定位或真实对话。

```powershell
$env:NODE_PATH='C:\Users\25034\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules'
node tests/profile_wiki_ui.cjs
```

实际进程 exit code 0，五组 PASS：

1. 查看/搜索页面、嵌套状态仍保留外层 schema 与模型状态，原始HTML经过转义。
2. 笔记提交实际读到的 hash，409保留草稿，用户显式重读后拿到新版本。
3. 枚举和布尔下拉、整数失败提示、旧/新值预览、明确确认后才改变合成事实。
4. 手机表单/列表未产生页面横向溢出。
5. 退出后旧账号资料和表单清空；迟到的旧页面响应不出现在新账号；新账号不显示旧提议。

截图已使用图片工具目视核对：`tests/.artifacts/profile-wiki/desktop.png`、`mobile.png`，测试页面明确使用合成用户。桌面展示已应用建议，手机展示电器列表更正表单，内容可读、布局无裁切。

## 限制及交付边界

API响应是合成夹具，这能验证真实前端交互和竞态处理，不能代替真实服务鉴权或供应商总结效果验证。后台API与存储专项另见 [存储验收](profile-wiki-storage-validation-2026-10-15.md)。没有修改生产配置或 index.html 资源版本；主集成任务负责统一版本、按文件清单发布与公网验收。
