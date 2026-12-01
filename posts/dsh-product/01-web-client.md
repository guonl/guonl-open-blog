# DeepSeek Harness 的界面是怎么拼出来的：client-modules、slots 与 api-gateway

![深色背景上，一张运行期生成的插件清单被送进浏览器，浏览器据此现场拼装出界面](images/01-web-client/cover.png)

*2026-12-01 · 产品形态与工程*

## 你在源码里找不到那个按钮

`dsh web` 起来之后，浏览器里是一个对话界面。左侧栏折叠着项目，项目下面是会话行，鼠标移上去才浮出一个归档按钮。

假设你想把这个按钮挪到行尾，第一步当然是找它的组件。你去 `apps/web` 目录里搜，搜不到。那里只有一个 `index.html` 和一个 40 行的 `src/main.ts`，后者做的事是从 `@deepseek-ai/dsh-client-web` 拿一个 `AppWebEntry` 挂到 `#root` 上。整个目录里没有一处 `import` 指向这个按钮所在的包，也没有一份路由表或菜单配置提到它。

按钮确实在页面上，也确实由某个包渲染。只是「页面里装了哪些包」这件事不在构建时定死，而是每次页面加载时现算一遍。

这一条差异会把整套前端架构带偏很远。常规单页应用是构建产物，`import` 关系写死在 bundle 里，谁引谁在编译期就确定了。DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写）的 Web Client 不是这样：它自己就是一个跑在浏览器里的 Cordis 应用，插件图由 Host 在响应 `index.html` 的那一刻生成，浏览器拿到清单再去把应用拼起来。

这篇拆的是那张清单和它下游的三层：清单怎么来（client-modules）、插件之间怎么说话（api-gateway）、界面怎么由互不认识的包拼成（slots）。结尾顺着一个真实的归档按钮，从 React 一路走到 Host 的业务服务再走回来。

基于仓库当前的 developer preview 版本，接口会变；代码片段都标了文件路径。

## 两个应用，一条边界

先立骨架。在 DeepSeek Harness 里，一次 `dsh web` 起来的是两个 Cordis 应用：一个在 Node 进程里，一个在浏览器里。它们之间没有共享内存，只有 HTTP 请求和一条 WebSocket。

Host 那个应用拥有全部权威状态：会话日志、工具执行、审批策略、持久化。浏览器那个应用没有任何一份自己的业务真相，它做的是镜像和渲染。把这条边界记牢，后面所有看起来绕的设计就都能找到理由：为什么改个归档状态要绕一趟网络，为什么前端要维护一份「最后一次请求序号」。

`docs/subsystems/web-client.zh.md` 给了六层分工：

| 层 | 职责 |
| --- | --- |
| Host 应用 | 权威状态、持久化、mutation 顺序、访问策略、stream 生产 |
| 传输与 API assembly | 建立 generation，公开生成的 `ctx.remote`，转发选定事件 |
| Client model | React 无关的镜像，处理一元调用与推流之间的竞态 |
| UI adapter | 把 observable 转成 Slot 的数据源，管视图级导航 |
| Conversation 数据 | 把标准 event 与紧凑批次拼成各 target 自己的 snapshot |
| 组合与渲染 | 声明扩展位置、把 observable 绑成 hook、挂载组件树 |

看这张表的方式是从下往上读：越靠下越是事实，越靠上越是投影。

依赖方向是单向的，用户操作靠 callback 反向流回注入的 Client service 或生成的 Remote namespace。文档里有一句硬规定值得抄下来：presentation component 绝不接收 Cordis `ctx`、transport object，或其他功能插件的实现。这一句是后面所有「插件之间不互相 import」的前提。

![Host 应用拥有权威状态，传输层转发，Client model 镜像，Slot 与 React 只负责渲染，用户操作沿 callback 反向流回](images/01-web-client/fig-1.png)

*图 1：六层分工与单向依赖。越往下越是事实，越往上越是投影；箭头只有一个方向，反向只走 callback。*

## client-modules：一张运行期生成的插件图

界面上的包来自一个约定：想加入这张图，在自己的 `package.json` 里写 `dsh.client`。下面是 `packages/client/ui-workspace/package.json` 里的真实声明，删掉了中间几条依赖：

```json
{
  "client": {
    "platform": "web",
    "inject": [
      "@deepseek-ai/dsh-api-remotes",
      "@deepseek-ai/dsh-api-workspace-controller",
      "@deepseek-ai/dsh-client-ui-renderer",
      "@deepseek-ai/dsh-client-ui-session"
    ]
  }
}
```

`platform: 'web'` 是入场券，`inject` 是包名之间的依赖边，另外还有两个可选字段：`immediately` 标记第一阶段预取，`external` 声明它要的非基线模块。`packages/client/ui-slots/package.json` 就写着 `immediately: true`，因为渲染器不等到第二阶段。

Host 侧的服务叫 `ctx.clientModules`（`ClientModuleRegistry`，在 `packages/client/modules/src/index.ts`）。它跟着 Loader 的 entry 增删做增量对账：每次 Cordis 的 `internal/plugin` 事件把那个 fiber 的 entry 名标脏，下一次非空 flush 重新枚举一遍，组合出 `WebBootGraph`。

图里有 `entries` 和 `batches` 两部分。每个 row 带一个 `rev`，而 `rev` 是从 bundle 文件的 mtime、ctime 和大小派生的，不对可执行字节求哈希。所以同一份产物跨 Host 重启会保持同一个 revision，浏览器缓存不会无故失效。

图的送达方式很朴素：监听 `webserver/index-inject`，往表里塞一行启动数据。

```ts
ctx.inject(['webServer'], registerWebCarrier)
ctx.on('webserver/index-inject', (table, peer) => {
  table.push(...bootInjections(this.graphFor(peer.principal)))
})
```

`graphFor(principal)` 那一步别漏。图不是所有人看到的一样：拥有者拿到配置里同步过来的值，其他 Peer 拿到的是每行的 schema 默认值。密码类字段在生成图的时候就被剔掉了。

浏览器拿到的是 `window.__DSH_BOOT__`。模块系统是一张 lazy CommonJS 表：加载 `/plugins` 下的 combo 脚本只**注册 factory**，只有 materialize 某个 entry 时才用同步 `require` 跑 factory。脚本本身由 Host 现拼，一次 GET 拼一次并缓存。

路径是前缀路由，注册代码在 `packages/client/modules/src/index.ts` 里只有一行：

```ts
() => webCtx.webServer.register({ kind: 'prefix', path: PLUGIN_ROUTE, auth: 'anonymous', resource: request => this.fetchBundle(request) }),
```

`PLUGIN_ROUTE` 就是 `/plugins`。`auth: 'anonymous'` 是刻意的：这里出的是构建产物，不含业务数据。但匿名不等于免检，来源检查对匿名路由同样生效，这一点后面讲到 `webserver/authorize` 时再说。

![从 package.json 里的 dsh.client 声明，到扫描、组合启动图、注入 index.html、切成 combo 脚本、在浏览器里物化成 Cordis 应用的整条路径](images/01-web-client/fig-2.png)

*图 2：插件图的生成与消费。左边全部发生在 Host 的一次 index 渲染里，右边全部发生在浏览器的启动阶段。*

## api-gateway：`ctx.remote` 是生成出来的

插件的 UI 要读会话、要改工作区，都得跟 Host 说话。这里的接缝是装饰器。

业务服务继承 `TypertRemoteService`，给想开放的方法挂 `@Remote`。`packages/api/workspace-controller/src/index.ts` 里是这样开头的：

```ts
export class WorkspaceController extends TypertRemoteService {
  static inject = ['remoteAccess', 'typert', 'workspaceRegistry']
  constructor(ctx: Context, config: Config = {}) {
    super(ctx, 'workspaceController', { namespace: 'workspace' })
```

`namespace: 'workspace'` 决定了 Client 侧的方法长在 `ctx.remote.workspace` 下面。未标记 `@Remote` 的方法不会进入生成的类型，也不会出现在运行时贡献里，压根调不到。

关键是这套东西不是手写的。构建期 `@deepseek-ai/dsh-typert-generator` 以 Host 的 `ts.Program` 为种子，严格分析每个 Remote 签名、类型图、lookup 和源码位置，把产物写进业务包自己的 `lib/`：`typert.host.js` 给 Host Loader，`typert.remote-client.js` 给 `api-remotes` 挂载，还有一份 `.d.ts.map` 让编辑器能从 Client 的调用跳回 Host 的真实实现，而不是停在生成的类型声明上。

严格到什么程度：Remote 必须是公开、非静态、有具体实现的实例方法，不能泛型，参数必须是具名且必填的简单标识符，不许解构、默认值、rest、可选。所以「随便加个方法就能调」这条捷径是不通的，你得先让类型系统满意。

传输落在一个前缀路由上，`packages/client/connection/src/index.ts`：

```ts
const route: WebRoute = {
  kind: 'prefix',
  path: API_PATH,
  auth: 'required',
  handler: async (req, res, peer) => {
    if (peer === undefined || res.destroyed) return
    await webCtx.waterfall('connection/request', req, res, () => bridge(req, res, fetchHandler, peer, maxRequestBodyBytes))
  },
}
```

一次一元调用是 `POST /api/<namespace>/<method>`，payload 只有一个 `args`。流式方法用 `@Remote({ mode: 'stream' })`，Host 每个产出项走多路复用的 `/api/remote.mux`，Client 拿到的是 `RemoteStreamHandle`；上行项由生成的 codec 校验，因为那些字节来自浏览器。

这里有个分工容易混淆：Connection 拥有 carrier、请求关联、取消和信任检查，Gateway 拥有 Remote 数据协议和业务分发。换掉 carrier 不需要改描述符，也不需要改 Client 的编程接口。

这套生成换来了什么，可以算一笔账。手写 RPC 的常见后果是三层各有一份「接口定义」：Host 的方法签名、Client 的封装、以及两者之间那份没人维护的字段约定，任何一层改了另外两层都不报错，直到线上少传一个字段。DeepSeek Harness 把中间那份约定从人手里拿走，交给一个只看 Host 源码的生成器，Client 侧的类型和运行时 codec 都从同一份分析结果里出来。代价是构建顺序变成了契约的一部分，收益是「签名改了但前端没跟上」这类问题在编译期就消失。

## slots：互不认识的包怎么拼出一个界面

插件包之间不许运行时互相 import，那界面怎么组合？DeepSeek Harness 的答案是 Slot：位置和内容分开，谁拥有位置谁就能声明子位置，谁想放内容就自己注册，两边从不需要认识。

`SlotMap` 是编译期注册表，包通过声明合并往里写 key、cardinality、scope 和 owner props。运行时声明由拥有那个渲染位置的组件在自己的 `children` 里给出。声明一个 child 会同时产生三件事：让这个 key 生效、授权父 entry 调用 `renderSlot` 或 `renderSlotChain`、记录运行时 dispatch 规格。向未声明的 slot 注册，或者重复声明别人已经拥有的 child，都会在插件激活时直接失败。

cardinality 有五种，各自的语义差别不小：

| cardinality | 含义 |
| --- | --- |
| `single` | 单个格子，渲染当前 priority 胜者 |
| `list` | 按必填 `id` 定址，先按 `order` 再按注册顺序 |
| `keyed` | owner 传 `entryKey`，匹配的格子用对应 props 渲染 |
| `chain` | 每个 entry 提供 `select(owner)`，第一个非 null 结果获选 |
| `hoc` | entry 层层包裹 owner 传进来的内容，最小者在最外层 |

scope 是另一个维度，`root`、`session`、`session-maybe` 三种，决定组件拿到的 Session 值是不是必填。两个维度互相独立，一个 `list` 可以是 `session` 作用域的。

看一段真实注册。`packages/client/ui-workspace/src/client/index.ts` 里，侧边栏占住 `sidebar.workspaces` 这个位置，同时声明五个子位置（下面只留两条）：

```ts
ctx.slots.inject('sidebar.workspaces', () => ctx.slots.register(
  {
    name: 'sidebar.workspaces',
    children: {
      'sidebar.workspaces.session.row.action': { kind: 'list', scope: 'root' },
      'sidebar.session.row.hover': { kind: 'list', scope: 'root' },
    },
    store: viewStore,
    inject: browserInjected,
    locale: NS,
  },
  WorkspaceBrowser,
))
```

`ctx.slots.inject` 而不是直接 `register`，是因为注册要跟着 Cordis effect 的生命周期走。owner 折叠时贡献一起消失，owner 重新挂载时回调再跑一次。不这么写，热更新一次界面上就会多出一份重复行。

DOM 上留了两个属性作为诊断面：`data-slot` 标位置，`data-plugin` 标这个位置的内容来自哪个包。样式隔离靠它，排查「这个按钮是谁画的」也靠它。

顺带说清一件事：slot store 只承载共享的视图与交互状态。业务数据和传输状态必须留在所属的 Cordis service 或 Client model 里。这条规则被破坏之后，同一个 Session 会出现两份真相，补起来比重写还贵。

## conversation：把一段日志变成视图

会话界面最难的部分不是画气泡，是把一份只追加的日志变成视图。

`ui-conversation` 对每个 `SessionBinding.eventSource` 只绑定一次。它的 event registry 把持久 Session event 和 Client-only 的 `assistant/live-chunk` update 关联成稳定的业务 Context，view registry 再 materialize target snapshot。Chat 和 Trajectory 两个 target 各自注册自己的 Definition 和 builder，可以解释同一个 event family，但不导入也不共享彼此的最终 display model。这是故意的重复：两条视图线的数据形状本来就该分头演化。

持久事件那条路是这样走的：Host 打开 `follow()`，首帧带当前 header、tail page、cursor 和完整 projection baseline；之后按 seq 追加标准实时 event；`page()` 只在补更早历史和修 gap 时用。每次物理重连都以新 baseline 整体替换保留窗口，不做增量对齐。

## webserver：谁被允许进来

Host 侧的 HTTP 服务是 `ctx.webServer`，激活时立刻监听，监听失败会让整个初始化被拒。

路由只有两种匹配方式：`exact` 逐字匹配，`prefix` 匹配 `p` 和 `p/<anything>`。查找顺序是精确、最长前缀、唯一 owner 的回退。upgrade 只认精确路径。

匹配上之后，`auth` 解析成三态：`anonymous`、`required`（默认）、`deny`。`deny` 连准入事件都不发，直接 403。另外两态会发一个同步的 bail 事件：

```ts
'webserver/authorize'(request: WebAuthRequest, policy: WebAuthPolicy): WebAdmission | undefined
```

声明在 `packages/host/webserver/src/index.ts`。bail 的意思是首个决策获胜，Connection 就是这个事件的监听者，它提供来源检查和有序的凭据验证。没有监听者决策时，匿名路由放行，认证路由返回 503。

注意一个细节：来源检查对匿名路由同样生效。所以 `/plugins` 下的 bundle 不要凭据，但不能绕开活动 Connection 的 Host/Origin 策略。准入通过之后，handler 从末尾参数拿到一个 Peer（`peer?`），resource 拿到的就是它本来就有的第二个参数。整个链路里不构造请求上下文容器，Peer 直接往下传。

![请求进来先过路由匹配，再解析 auth 三态，其余策略交给 bail 型的准入事件，首个决策获胜，最后把 Peer 交给 handler](images/01-web-client/fig-3.png)

*图 3：一次请求的准入路径。`deny` 在发事件之前就返回 403，所以它从来不会出现在准入事件里。*

## 一次点击，五跳

挑一个真实功能：取消归档一个会话。

第一跳在组件里。`packages/client/ui-workspace/src/client/session-actions/ArchiveSession.tsx`：

```tsx
export function ArchiveSessionRowButton({
  sessionId, useArchived, useSessionAccess, archiveSession, unarchiveSession, t,
}: SessionRowActionProps<ArchiveSessionInjected>) {
  const archived = useArchived(set => set.has(sessionId))
  const allowed = useSessionAccess(sessionId, archived ? 'workspace/unarchiveSession' : 'workspace/archiveSession')
  if (!allowed) return null
```

组件拿到的不是 `ctx`，是 `inject` factory 产出的数据与 callback：一个 observable hook（`useArchived`）、一个访问判定 hook（`useSessionAccess`）、一个回调（`unarchiveSession`）。`'workspace/unarchiveSession'` 这个字符串是 `<namespace>/<method>`，和后面 Remote 的方法路径一致。

第二跳进 Client model。`packages/api/workspace-controller/src/client/model.ts`：

```ts
async unarchiveSession(
  sessionId: WorkspaceUnarchiveSessionRequest['sessionId'],
): Promise<RemoteResult<WorkspaceArchiveValue>> {
  const requestSeq = ++this.archiveRequestSeq
  const result = await this.remote.unarchiveSession({ sessionId })
  if (result.ok && requestSeq === this.archiveRequestSeq) {
    this.installArchived(result.value.archivedSessionIds)
  }
  return result
}
```

`this.remote` 是生成的 Remote namespace，不是 HTTP 客户端。那个 `requestSeq` 是本篇最实用的一行：一元调用的响应和推流送来的新状态会赛跑，序号对不上就丢弃响应，只认后到的那份。少了这一行，快速点两下就会出现「归档集被旧响应覆盖回去」的鬼现象。

第三跳过网络，`POST /api/workspace/unarchiveSession`。

第四跳在 Host：`WorkspaceController` 的 `@Remote('unarchiveSession')` 转给 `WorkspaceCommands`，后者调 `ctx.workspaceRegistry.unarchiveSession`，返回的是完整的归档集合 `archivedSessionIds`。

第五跳回来。这一跳有两条路同时走：一元响应把完整集合直接交给 Client model；Workspace 的 follow 流也会推一个 `archived` increment。两条路都会落到 `installArchived`，靠的就是第二跳那个序号来裁决。

渲染的最后一步不经过任何手工订阅。`ui-workspace` 在根作用域上 `ctx.slots.provideRoot({ hooks: { workspaces: workspaces.list } })`，渲染器把它变成所有组件都能拿到的 `useWorkspaces`。模型数组一变，侧边栏的 `useWorkspaces` selector 重算，行从置灰恢复成正常，图标换成归档。

整条链上没有任何一处「前端自己算一遍状态」。归档集的真相只在 Host 的 workspace registry 里，浏览器里那份是它的镜像，序号只是让镜像别被迟到的回包写回去。

![一次取消归档点击的五跳：React 组件、Client model、/api 路由、Host 业务服务、回流的一元响应与流式 increment](images/01-web-client/fig-4.png)

*图 4：一次点击的往返。最后一跳有两条并行回程，它们的仲裁靠 Client model 里的请求序号。*

## 这套拼法的代价

好处很清楚：给界面加一块东西，不用改主仓；一个插件包被卸载，它的 UI 和它声明的子位置一起消失；Host 与 Client 只共享生成出来的 wire 类型，容器里的业务对象永远不出进程。

代价有三条，都写在明面上。

第一条是跨包边界极硬。功能包之间只能用 `import type` 共享声明，不许运行时导入或转发另一个功能插件的值。跨包行为走注入的 Cordis service，跨包 UI 走 Slot，传输状态和视图状态分开放。违反之后不会编译失败，会在某次热更新里表现为两份状态不同步。

第二条是启动期的失败模式变了。以前 bundle 打包失败在构建期就炸；现在畸形声明、缺失 bundle、flush 枚举失败会被聚合成一个组合错误，让那个 fiber 失败，再由启动审计报出来。浏览器必需名单里的 entry 没激活会拒绝启动，其他 entry 没激活只打一条控制台警告。这个分级是有意的：少一个可选面板不该让整个界面打不开。

第三条在构建流程上。Remote 的类型是生成的，改实现体不用重生成，改装饰器、导出名、namespace、参数、返回值、lookup 或取消签名就得重跑有序的 lib 构建，让 Host 先生成严格约定，Client 再编译打包新的贡献。只重新编译前端源码推不出新类型，这条弯路每个新人都要自己走一遍。

一句话收：DeepSeek Harness 把前端拆成了「谁在什么顺序上被装进来」和「装进来之后各自画哪一格」两个问题，前者交给启动图，后者交给 Slot。两个问题分开之后，界面就变成了可以按包增删的东西。

下一篇讲另一种「不在场」：[《后台任务与定时：DeepSeek Harness 怎么让 agent 不在场也能干活》](02-jobs-schedule.md)。
