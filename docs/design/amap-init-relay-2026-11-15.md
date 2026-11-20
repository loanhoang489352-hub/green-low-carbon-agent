# 高德初始化配置的单资源中转候选

2026-11-15，承接两次已批准SDK验收。第一轮观察窗口不足，第二轮完整35秒仍捕获jsapi.amap.com/web/init net::ERR_TIMED_OUT；SDK1/Map1/10跳，补服务器GET两次各含本机配置最多4跳，累计14/40。服务器同一带已配置JS公钥GET约0.15–0.2秒拿到JSON icon/tile/style；不能把HEAD200当SDK成功，也不能据此断言浏览器唯一网络原因。

候选：保持官方SDK在线脚本原样加载，不改DNS/系统代理/隧道。后端新增GET /api/map/sdk-init，固定HTTPS jsapi.amap.com/web/init，使用现有配置JS公钥，忽略客户端key/URL，不接收任意上游或坐标/对话；验证TLS、拒绝重定向、8秒/64KiB边界，仅返回包含icon/tile/style的JSON，不转发Cookie/Authorization。新增纯应用Service Worker，只匹配https://jsapi.amap.com/web/init、GET、唯一key查询字段，改向同源只读配置资源，credentials=omit，不缓存、不拦截其他请求、不动态改SDK源码或全局fetch/XHR原型。

加载器在SDK前可选注册自有worker；已有其他root worker则不覆盖，缺安全上下文/超时/失败走旧加载路径。worker只用于该app origin/browser context；404表明后端回退时停用并注销，再走原始初始化URL，其他失败最多原请求一次回退。不注册与地图无关的代理，不外发生产资料。

先验证后端固定host/key/无用户凭据/超限/非法JSON/缺字段/重定向与Service Worker真实本地HTTP拦截、其他请求保持、Cookie省略、缺代理回退。新增实际静态路由测试，避免B1先前404漏项。分两阶段限定发布：先后端代理+worker资源，旧前端不注册worker；以隔离公共示例上下文覆盖候选前端，另获新1SDK/1Map/40资源批准后实测。只有真实SDK道路、拖缩与叠加成功才发布候选前端/等待35秒；未通过保留已有原生道路，不声称SDK修好。

参考平台规范：https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerGlobalScope/fetch_event 、https://developer.mozilla.org/en-US/docs/Web/API/FetchEvent/respondWith 。这是候选网络适配，不是已完成的高德验收。SDK真实额度单独明确，不复用已用的两个SDK批准。

接续验收结论：用户已明确批准新中转验收，通过后限定上线；实际1 SDK/1 Map、上限38/40跳，真实SDK道路、拖动、缩放和示例路线叠加成功。前端两目标在成功之后发布，过程、失败边界和原图见[操作记录](../operations/amap-init-relay-2026-11-15.md)。前述“候选/未验收”为设计时状态，参数和安全边界保持。
