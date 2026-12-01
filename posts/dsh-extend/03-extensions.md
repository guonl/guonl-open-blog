# 让 agent 自己写插件：DeepSeek Harness 的运行期扩展

![模型写下一段插件代码，经沙箱求值后成为进程里的插件，页面里同时长出界面](images/03-extensions/cover.png)

*2026-12-01 · 外延能力：MCP、模型与扩展*

## 你让它加个功能，它给你一段代码

假设你在用一个 agent 干活，顺手提了个要求：把这两个面板拼成一屏，再按项目名分组。它答应了，回你一段四十行的代码，还贴心地说明「放进 `src/plugins/` 下面，重启后生效」。

停在这一步的 agent 外壳很多。代码是它写的，落地是你的活：判断该放哪个包、找到注册点、跑一遍构建、重启、确认没把别的功能弄坏。它连自己写的东西能不能跑都看不见。

DeepSeek Harness（下文用仓库和命令里的缩写 `dsh`）在这个地方的选择不一样。模型写的代码可以在同一个进程里被求值，变成一个真的插件；也可以被送到浏览器里，长出一块界面；再往前走一步，还可以写成一份声明了 patch 的 npm 包，装进 profile，重启之后依然在。三条路都有，代价各不相同。

读完源码之后，有一件事和标题给人的想象有落差。当前预览版里，模型手上唯一和扩展直接相关的工具是只读的 `cordis_inspect`，它只能查、不能建。真正让「模型写的插件」落地的那条路，是模型用文件工具在磁盘上写一个目录，再让 `plugin_manager` 把它装进 profile。进程内动态定义的那套机器完整存在，只是调用者是程序，不是模型。

这篇拆 `packages/extensions` 这一组四个包，讲清两半怎么分、写代码之前查什么、沙箱到底拦住了什么，以及「让 agent 写代码并运行」到底是什么性质的操作。基于仓库当前的 developer preview 版本，接口会变。

## 两条路，四个包

先把地图摊开。运行期扩展在 dsh 里分成两种形态，它们共用一份词汇，但持久性完全不同。

一种是动态定义：进程内 `define` 一个带版本的 Cordis 包，`run` 起来，`stop` 掉，`undefine` 删掉。定义按会话隔离，重启就没了，历史日志里只留工具参数和回执。另一种是持久化组合包：磁盘上的一个目录，`package.json` 里声明 `"dsh": { "bundle": { "patch": "./cordis.patch.yml" } }`，由 Plugin Manager 装进 profile 的 `dsh.profile.bundles` 列表，改动跨会话保留。

四个包分别守在这两条路边上：

| 包 | 职责 | 落点 |
| --- | --- | --- |
| `tool-cordis` | 一个只读的运行时 API 发现工具 `cordis_inspect` | 注册到 `ctx.tools` |
| `cordis-host-runner` | host 半：定义注册表、`node:vm` 沙箱、host 半的生命周期、inspect 注册表 | 提供 `ctx.dynamicCordisRunner` 与 `ctx.cordisInspect` |
| `cordis-client-runner` | 浏览器半：把源码求值成页面里运行的插件，并应答运行请求 | 浏览器侧同名的 `ctx.dynamicCordisRunner` |
| `ui-cordis` | 面板与历史生命周期卡片 | 注册 slot |

`ui-cordis` 那格值得单独说一句：它渲染的是 `cordis_define`、`cordis_run`、`cordis_stop`、`cordis_undefine` 这四种历史卡片。也就是说，跑过动态定义的会话，回看时还能看到当时写了什么、有没有在跑。卡片是记录，不是能力：刷新页面之后，定义还在 host 手里，页面手上什么都没有，得有人再运行一次。

## 版本是不可变的包

动态定义的核心不是「运行一段代码」，是「运行一个带身份、可回看的版本」。

`packages/extensions/cordis-host-runner/src/registry.ts` 里，一个插件是一个容器，里面挂着若干不可变的包：

```ts
/** Stable plugin instance containing immutable package versions. */
export interface DynamicCordisPlugin {
  /** Stable identity. */
  pluginId: CordisDynamicPluginId
  /** Owning session. */
  sessionId: SessionId
  /** Versions in define order. */
  packages: Map<CordisDynamicPackageId, DynamicCordisDefinition>
  /** Client-bearing Packages individually authorized by the user. */
  approvedClientPackages: Set<CordisDynamicPackageId>
  /** Whether one user decision authorized future Package versions of this Plugin. */
  clientVersionUpdatesApproved: boolean
  /** Last successfully activated version. */
  currentPackageId?: CordisDynamicPackageId
  /** Failed or in-progress target version. */
  nextPackageId?: CordisDynamicPackageId
  /** Current activation. */
  run?: DynamicCordisRun
  /** Latest activation attempt, including approval and asynchronous failure state. */
  latestRun?: DynamicCordisRunAttempt
}
```

`define` 铸出 `pluginId` 和 `packageId`，源码从此不再改。想改一版，是追加一个新的 `packageId`，旧的那版仍然躺在 `packages` 里。于是 `currentPackageId` 和 `nextPackageId` 两个指针就能同时表达「在跑的是哪一版」和「想换到哪一版」，`mode: 'run'` 与 `mode: 'update'` 只是在说目标等不等于当前。

这个结构解决的是一个很容易被忽略的问题：改一版插件，和在跑的那一版是什么关系。朴素做法是就地覆盖源码、重新挂载，好处是省事，坏处是出问题之后没人知道刚才跑的是哪份代码。把版本做成不可变的包，回退就是把 `nextPackageId` 指回旧包，面板上也能如实显示「目标版本启动失败、当前版本还在跑」。

`approveFutureVersions` 也是从这个结构里长出来的：一次批准可以覆盖同一插件后续的包版本，因为授权记在插件上，不记在某一份源码上。

这里能看出[「一切皆插件」](../dsh-intro/01-what-is-dsh.md)被推到了什么程度。前 16 篇里那句话说的是功能都住在包外面；到了这里，连「什么是插件」本身都变成了运行时的数据：一份文本被求值成插件，被赋了 id，被挂进 `cordis-dynamic` 这个 fiber 组下面，卸载时和普通插件一样按 effect 回滚。

![一个插件容器里叠着几个不可变包，两个指针分别指向在跑的版本和想换的版本](images/03-extensions/fig-1.png)

*图 1：`define` 只追加包，不改包；`run` 与 `update` 的区别只是目标是否等于当前。*

## 两半：host 在 vm 里，浏览器在闭包里

一份扩展往往同时要两样东西：宿主进程里的文件、网络、进程，页面里的组件和样式。dsh 的做法是把一份源码切成两半，各走一条完全不同的执行通道。

host 半在 `node:vm` 里求值。`packages/extensions/cordis-host-runner/src/sandbox.ts` 的 `createSandbox()` 建出一个新领域，往里塞的东西逐项可数：带包 id 前缀的写穿 console、`harness` 帮手、`btoa`/`atob`/`TextEncoder`，以及一组 Node API 陷阱。求值动作本身很短：

```ts
return await runInContext(
  `(async () => {\n${code}\n})()`,
  sandbox,
  { filename: `cordis-dyn-${id}.js`, timeout: vmTimeoutMs },
)
```

外面套一层 async 函数体，`vmTimeoutMs`（默认 5000）只约束同步那一段。异步函数体跑出这个上限是允许的，模块开头的注释里写得很坦白：这与「基于协作的信任立场」一致。

浏览器半完全是另一套机制。`packages/extensions/cordis-client-runner/src/client/evaluator.ts` 把源码当 async 函数体求值，而函数的参数就是它能看到的一切：

```ts
const parameters = ['React', 'console', 'styles', 'host', 'harness', ...Object.keys(traps), 'process', 'Buffer']
```

`React`、`console`、`styles`、`host` 是给它的四个工具，后面的陷阱是 `setTimeout`、`fetch`、`require` 这些被顶掉的名字。`harness` 那一格更绝，它是一个 Proxy，碰任何属性都会抛错，并告诉你 `harness.handle` 属于 host 半。`process` 和 `Buffer` 显式传 `undefined`，保留 `typeof process` 这种探测不炸。

两半之间只有一条通道：`host.call(method, args)` 调到自己那一半的 handler，host 半用 `harness.handle(method, fn)` 注册。网络访问被赶到 host 半，页面里连 `fetch` 都没有。

为什么非要切两半。一份代码如果同时能读宿主文件系统、又能往页面里塞组件，那么任何一次「只加个按钮」的改动都要按最高权限审。切开来之后，host 半的权限边界是沙箱和审批，浏览器半的权限边界是它拿到的四个符号，两边都好审。

![左侧 host 半在 vm 里，右侧浏览器半在函数闭包里，中间只有 host.call 一条通道](images/03-extensions/fig-2.png)

*图 2：同一份源码的两半走两条通道，`harness` 只在 host 侧存在，网络只能留在 host 半。*

## 写代码之前先查表

模型写插件的第一个障碍不是语法，是不知道这个运行时里到底有什么。

`cordis_inspect` 就是为这件事准备的。工具描述写得很克制：写或配置插件之前先查运行时 API，省略 `query` 得到 provider 目录，再按目录里的精确条目查询，只读，不能调业务服务的方法，也不能改运行时；Client 查询需要一个连着的页面。

它能查的东西是有限的、被挑过的，这一点比「能查很多」重要。Host 侧注册五个 provider：`Service`（`listService`）、`Event`（`listEvents`）、`Config`（`listConfigs`）、`Runtime`（`getVersion`）、`Tool`（`listTools`）。Client 侧也是五个：`Service`、`Event`、`Builtin`（浏览器半能用的纯 JS 符号）、`Slots`（`listSubTree`，活的槽位树）、`Theme`（`listTokens`）。这些在 `packages/extensions/cordis-client-runner/src/client/providers.ts` 里一目了然。

`Service.listService` 返回的不是全部源码，是「精简目录」加上「单个 Service 的方法及其引用的类型声明」，分两步走。这套渐进式查询是刻意的：模型先看目录判断该看哪个，再拉那一份精确契约，而不是一次把整个运行时 API 塞进上下文。`api-catalog.ts` 那份一万三千行的目录是 `pnpm run gen-cordis-catalog` 的产物，查询结果从它里面切。

写代码之前为什么要多这一步。模型对没见过的框架有一种典型失败模式：照着记忆里的 Cordis 写法猜 API，猜错一个参数名，输出看起来完全合理，跑起来直接炸，然后它再猜一次。查表把这一轮来回换成了前置的一次读，顺便让它知道当前装了什么、哪个 Config 能改。

Client 查询还有个现实约束：得有活着的页面。没有 Gateway 时，Client 查询在发送之前就会失败，因为没人能答。有页面时要等 `clientInspectTimeoutMs`（默认 10000），首个有效应答生效，别的页面失败不挡住成功的那个；页面重连不会重放错过的请求，所以连接恢复后要重试。

![写代码前先查表：模型查 Host 与 Client 两侧的 provider 目录，拿到签名再动笔](images/03-extensions/fig-3.png)

*图 3：`cordis_inspect` 只读、渐进、两侧分列，查到的签名是写代码的输入。*

## 沙箱是一份白名单，不是一堵墙

host 半拿到的 `ctx` 不是真 ctx，是一份 Proxy。`packages/extensions/cordis-host-runner/src/guard.ts` 里先列出允许的动词：

```ts
const CTX_VERBS = new Set(['effect', 'on', 'once', 'provide', 'timeout', 'interval', 'setTimeout', 'setInterval', 'throttle', 'debounce'])
```

十个动词，全是会随 fiber 回收的注册：`effect` 申请一块要归还的资源，`on`/`once` 观察事件，`provide` 贡献服务，剩下六个是定时器，而且用定时器之前必须先 `inject: ['timer']`，否则走 `denyRead('timer')` 抛错。`ctx.get(name)` 是可选查询，属性访问则要求你在 `inject` 里声明过，错误文案会刻意区分「你没声明」和「框架内部不给」。

`ctx.tools` 也被剥了一层。它只有三个方法：受标记保护的 `register`、`schemas()`，以及返回 schema 视图的 `get()`。源码注释把原因写清楚了：如果把原始的 `ToolDefinition` 交给包代码，就等于把它的 `execute` 也交出去了，包可以绕过 `ToolsService.execute` 直接调另一个工具，跳过身份、pre-policy、around dispatch、post-policy、结果规范化这一整条流水线。

最见功力的是 `denyContext()`：任何注入服务如果返回一个 cordis `Context`，立刻拒绝。理由是一个 Context 就是一张没被包过的、通往运行时的门票，`guard` 这层存在就是为了关掉它。连 `set` 陷阱都堵上了，往 façade 上写字段会报「sandbox ctx is read-only」，免得包作者以为自己存下了状态。

而模块自己的注释第一段就写着：这套东西让合规的包可检查、可丢弃，但不是 containment，host 领域的辅助函数仍然是一条逃逸路径。

这句话必须原样记住。白名单拦的是「手滑」，比如忘了 `inject`、顺手 `require('fs')`、想直接拿别人的工具执行器；它拦不住处心积虑的代码。所以真正给风险定价的是审批，不是沙箱。

![白名单 façade 左侧是允许的十个动词与只读工具面，右侧是拒绝的框架内部与服务返回的 Context](images/03-extensions/fig-4.png)

*图 4：façade 的取舍，允许会回收的注册，拒绝通往运行时的门票；它不声称是安全边界。*

## 一次 run 要等谁点头

纯 host 的包很干脆：在沙箱里求值，形状合格就立刻提交。带浏览器半的包走另一条路，因为它必须在某个页面里执行，而页面可能没开、用户可能不想装。

于是有了 `cordis/request-run`：服务发一条事件，把请求挂起来，等页面作答。作答的顺序在 `src/client/orchestrator.ts` 里固定成三步：先跑 host 半（host 半失败就在浏览器动作之前短路），再取源码，再跑浏览器半，一次结算带上发生的一切。中间对应 `runHostHalf`、`getClientCode`、`resolveRequestRun` 三个 Remote 方法。成功后 `currentPackageId` 落定，`cordis/request-run-resolved` 让其他每个页面撤下待作答的入口。

`stop` 是另一头：撤下 handler、`fiber.dispose()`、广播 `cordis/dynamic-retract`，定义保留，随时能再跑。`undefine` 连定义一起删。

这套流程里有几处刻意的粗糙，官方 README 自己列了。运行成功不等于 UI 已经渲染，React 是在装载回执之后才渲染的，所以渲染期崩溃要走另一条路回报给会话。没有页面连接的部署，比如 headless 和 ACP，会把 run 一直挂到提问的那轮被取消，而挂起的请求没有超时。页面刷新按设计从干净状态开始，host 手里还有定义，页面得再被要求一次。

放到[沙箱与审批](../dsh-seams/02-sandbox-and-approval.md)那套坐标系里看，这里的提问是框架级的：审批对象是「这个包要不要在你的页面里跑」，不是「这次工具调用准不准」。也正因为是框架级，任何页面都能答任何请求，某个标签页里的人可以批准另一个会话发起的 run，首个应答生效，其余收敛。收紧「谁有权答」这件事，README 明确写着延后。

## 持久化那条路才是模型在走的

回到开头那个落差：模型手上没有创建动态定义的工具，那它怎么给 dsh 加功能。

答案在组合包里。Web 端随发行版提供四个 agent preset：`standard`、`ptc`、`minimal`、`cordis`。前三个的差别在工具面和提示词，第四个 `cordis` 就是创造模式，它的 persona 在通用描述之后多加了一句 `You help the user customize DeepSeek Harness itself.`。`plugin_manager` 工具在这三个 preset 里启用（`standard`、`ptc`、`cordis`），其他 preset 默认关着。

于是模型的动作序列变成：先 `cordis_inspect` 查清当前装了什么、目标插件的 Config schema 长什么样；然后用文件工具在工作区写一个组合包目录，里面两份文件，`package.json` 声明 `dsh.bundle.patch` 指向 patch 文件，patch 文件里用 `insert` 或按 Loader 行 id 覆盖来声明插件行；再调 `plugin_manager`，`action: install_bundle`，`target` 是这个目录的绝对路径。剩下的 pnpm 安装、组合包选入、配置重载，都由这个工具自己做完。仓库里那份 `editing-cordis-compositions` 技能里甚至专门写了一句提醒：别用 shell 复现这些步骤。

这条路的代价明确写在文档里。改动落在 profile 上，影响使用该 profile 的所有会话；已安装的 Host 代码在宿主进程内运行，不受工作区沙箱限制；每次操作要求 `danger-full-access` 或本次调用的批准；pnpm 拦下的构建脚本还要单独批准一次。有 HMR 时改动立即生效，没有就返回 `restart-required`。

对比一下就清楚为什么两条路都得留。动态定义适合「试一下」，快、可丢弃、审批粒度细，但重启就没了。组合包适合「留下来」，跨会话生效、能带 npm 依赖、能被别人安装，但一次安装就是往宿主进程里塞常驻代码。

## 收束：扩展的边界画在审批上

把四个包连起来看，DeepSeek Harness 的扩展面是一条从「查」到「写」到「跑」到「留」的链。`cordis_inspect` 负责查，只读，两侧分列，渐进查询。`define` 负责写，不可变的包加两个指针，改一版就是加一版。host 半和浏览器半负责跑，各有各的白名单，中间只有 `host.call` 一条通道。Plugin Manager 负责留，把工作区里的目录变成 profile 里的常驻组合。

沙箱不假装自己是安全边界，这是这套设计里最值得记住的一句自白。它拦住手滑，让合规的包可检查、可丢弃；真正给「模型写的代码」定价的是审批：谁的会话、哪一次批准、覆盖到哪一版、要不要连带批准未来的版本。

技能是同一组问题的另一面：它也是「让 agent 带着额外能力干活」，但它小到只是一份 Markdown。下一篇[《DeepSeek Harness 的 Skills：技能是可选指令，不是会话事件》](04-skills.md)。
