# DeepSeek Harness 的插件内核：Cordis 的五件事

![context 位于中心，ctx.tools、ctx.llm、ctx.agents、ctx.sessions 四个服务键围在四周](images/01-cordis-in-five-ideas/cover.png)

*2026-11-30 · Cordis 与插件化内核*

## 读不动 `packages/` 的原因

假设你 clone 了 DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写，下文用这个短名），一个把「一切皆插件」讲到底的 Agent 外壳，想搞清楚它凭什么能这么讲。最直接的动作是翻源码，然后会撞上一件怪事。

打开 dsh 的仓库，`packages/` 下面按业务分成几十组，合起来几百个包。随手翻一个，`src/index.ts` 常常只有二十行，`apply` 里就一句 `ctx.tools.setRoot(...)`。这么点代码，能撑起一个 Agent 外壳？

撑起来的不是这二十行，是它背后那套框架。dsh 把 Cordis 整个 vendor 进了 `vendor/cordis`，用 `@deepseek-ai` 前缀重新发布，跑在 `vendor/cordis/src` 那近三千行 TypeScript 上。不走 npm 依赖是刻意的：框架层要可审计、可打补丁、可钉版本，`vendor/README.md` 记着上游是 `cordis` 4.0.0-rc.12，还记着每一处本地改动。

所以想读懂 `packages/`，得先把 Cordis 这门方言学会。它其实只有五件事。

学会之后有个立竿见影的好处：扫一眼代码就知道它在干什么。看到 `ctx.xxx` 是在取服务，看到 `inject` 是在等谁，看到 `ctx.on` 是要插手一件事，看到 `ctx.effect` 是在申请一块需要归还的资源。五件事认全，一个陌生包大概能读懂七成。

这篇基于仓库当前的 developer preview 版本，接口会变；代码片段都标了文件路径，以你手上的版本为准。

## 第一件事：插件是一个实现了 Service 的对象

`vendor/cordis/src/registry.ts` 里，`Plugin` 只有三种形状：函数、类、带 `apply` 方法的对象。三种都能挂，挂的动作统一成 `ctx.plugin(...)`。

最小的插件长这样，来自 `packages/core/tool-registry-native/src/index.ts`：

```ts
import type { Context } from '@deepseek-ai/cordis'
import type {} from '@deepseek-ai/dsh-tools'
import { NativeToolRegistry } from '@deepseek-ai/dsh-tools/pipeline'

export const name = 'native-tool-registry'
export const inject = ['tools']

export function apply(ctx: Context): void {
  ctx.tools.setRoot(new NativeToolRegistry())
}
```

函数本身就是入口，没有 `apply` 方法也行，Cordis 直接调用这个函数，`name` 只用来在诊断和日志里显示。

另一种写法是 `Service` 子类。`vendor/cordis/src/service.ts` 的构造函数里那一句 `self.ctx.reflect.provide(name, self, ...)` 就是全部魔法：实例在构造时按名字登记进 `ctx`，随宿主插件一起卸载。教程 `docs/cordis-tutorial/03-services.md` 给了个干净的例子：

```ts
export class GreeterService extends Service {
  constructor(ctx: Context) {
    super(ctx, 'greeter')
  }

  greet(who: string) {
    return `Hello, ${who}!`
  }
}

export function apply(ctx: Context) {
  ctx.plugin(GreeterService)
}
```

Service 子类自己也是一个插件，所以还能被 `ctx.plugin` 再挂一次。

三种形状里，对象写法多一层用处：`apply` 只是对象上的一个方法，`ctx.plugin({ apply(ctx) { /* ... */ } })` 这样临时挂一段逻辑，不用另起文件，也不用凑个名字。函数写法适合单文件插件，类写法适合需要状态和方法的服务。

为什么这么设计？插件不需要继承一个基类，不需要谁去注册表里登记，只要有一个能接收 `ctx` 的入口。DeepSeek Harness 的 YAML 加载器对每一行配置做的动作，和手写代码里 `ctx.plugin()` 做的是同一件事，手写组合与配置组合因此走同一条路。

省掉的正是最容易腐化的那一步。天真做法要维护一张插件注册表，代码加一处、表里加一行，两边迟早对不上；这里没有第二份清单可以跑偏。

代价是插件没有一份声明式清单，能力边界全靠约定。函数插件没有 `apply` 方法，报错栈里只有函数名，`name` 字段帮不上调试的忙。

## 第二件事：context 是服务仓库

`vendor/cordis/src/context.ts` 的注释说得很直白：context 是一个 proxy，普通属性读取都走服务解析器。所以 `ctx.tools` 不是字段，是一次按名查找。这句注释在翻源码时特别省事：`ctx` 上看到的东西多半不是谁存进去的字段，而是谁提供出来的能力，取不到就是没人提供。

服务登记时占下一个稳定的键。`packages/core/tools/src/index.ts` 里：

```ts
export class ToolsService extends Service implements ToolRegistry {
  constructor(ctx: Context) {
    super(ctx, 'tools')
  }
}

declare module '@deepseek-ai/cordis' {
  interface Context {
    tools: ToolsService
  }
}
```

两段各管一件事。`super(ctx, 'tools')` 是运行时登记；`declare module` 是 TypeScript 的声明合并，把 `tools` 加进 `Context` 接口，让 `ctx.tools` 到处都能通过类型检查。第二段不生成任何代码，删掉它运行时照跑，只是类型安全没了。

DeepSeek Harness 用到的键都在这个平面上：`ctx.tools`、`ctx.llm`、`ctx.sessions`、`ctx.agents`、`ctx.systemPrompt`。消费方按名字找能力，不去 import 具体实现，`docs/cordis-tutorial/03-services.md` 把这条当成服务的定义：配置可以换一个提供者，消费方的代码不用动。

代价有两处。名字只有一个扁平命名空间，没有目录层级，教程专门提醒给自己服务加前缀，因为 `tools`、`llm` 这种光秃秃的好名字已经被 harness 占完了。同名冲突没有协商机制，一个名字只能有一个提供者。另一处是 `ctx` 上不只有服务，`ctx.fiber`、`ctx.reflect`、`ctx.registry`、`ctx.events` 是框架自己塞进去的字段，读代码时要分清手上拿的是服务还是字段。

真需要两套同名实现时，`Context` 也留了口子。`ctx.isolate('llm')` 生成一个子 context，在本作用域内换一个标签解析 `llm`，父作用域不受影响；`ctx.intercept(name, config)` 则给某个服务挂一份拦截元数据。两者都在 `vendor/cordis/src/context.ts` 里，日常写插件很少直接碰。

![三个插件共享同一个 context，各自按键取用需要的服务](images/01-cordis-in-five-ideas/fig-1.png)

*图 1：插件之间不互相 import，只共享一个 context，按 `ctx.tools`、`ctx.llm` 这样的键取能力。*

## 第三件事：inject 声明依赖

`export const inject = ['tools']` 这一行说明这个插件要 `tools` 服务。`Inject` 类型收两种写法：数组，或者名字到拦截配置的映射。后者在 `vendor/cordis/src/registry.ts` 的注释里写明了用途，给当前插件上下文里的这个服务带一份拦截配置，不只是说「我要它」。

它的作用不是顺序提示，是硬约束。`docs/cordis-tutorial/03-services.md` 把实验做完了：`cordis.yml` 里把两行顺序调过来，输出一模一样；把提供者那行整个删掉，消费者停在 PENDING，什么都不打印，也不崩。加载顺序由依赖决定，不由列表位置决定。

靠 YAML 里的位置定顺序最省事，代价是要有人记住「这一行必须排在那一行后面」；`inject` 把这件事交给依赖关系，位置从此不用人维护。

每个插件实例背后有一条 fiber，状态在 `vendor/cordis/src/fiber.ts` 里写死：PENDING、LOADING、ACTIVE、UNLOADING、DISPOSED，出错进 FAILED。PENDING 的意思是「声明的服务还没到」，而且卡在这个状态的 fiber 不会拖着 Node 的事件循环，所以一个什么都没干的组合会安静地退出。

依赖是持续的，不是启动时查一次。提供者被卸载或者被热替换，所有依赖它的插件跟着卸载，等服务回来再重新加载。`docs/cordis-tutorial/03-services.md` 举的例子很实用：卸掉 `dsh-bash-local`，换一个 `shell` 提供者，所有注入 `'shell'` 的插件对着新实现干净重启。

代价是错字不报错。服务名拼错，插件永远停在 PENDING，没有任何提示，这也是最常见的「我的插件为什么什么都没打印」。另外 `inject` 只适合硬依赖，可以没有的能力别写进去，用到的地方 `ctx.get('greeter')` 探一下，没有就降级。

![两个插件的挂载顺序由依赖决定，与它们在配置里的位置无关](images/01-cordis-in-five-ideas/fig-2.png)

*图 2：列表位置不保证顺序，`inject` 才是排序依据；依赖不到，插件就停在 PENDING。*

## 第四件事：类型化事件

服务是直连，事件是广播。发的一方不需要知道谁在听。

DeepSeek Harness 把最需要多方参与的地方都交给了事件：工具结果、模型请求、审批决策。审批是个好例子，谁来回答「这次调用准不准」并不固定，可能是用户，可能是某条策略，也可能是个只做审计的旁观者。挨个 import 这些角色不现实，广播一个事件就够。

事件名和监听器签名同样靠声明合并，`docs/cordis-tutorial/04-events.md` 的例子：

```ts
declare module '@deepseek-ai/cordis' {
  interface Context {
    stats: StatsService
  }
  interface Events {
    'stats/report'(name: string, count: number): void
  }
}
```

`interface Events` 是 `interface Context` 的双胞胎。加进去之后 `ctx.emit` 和 `ctx.on` 都是全类型的，参数个数、类型、返回值都跟着走。命名约定是 `namespace/action`，`stats/report`、`tools/change`、`agent/pre-step` 都照这个写，靠书写习惯把扁平的事件空间撑出一点结构。

派发方式有五种：`emit`、`waterfall`、`parallel`、`serial`、`bail`。哪个事件用哪种，是事件契约的一部分，不由调用方临时决定。`docs/cordis-primer.md` 说得很明确，新事件要在注释里用 `@mode` 标签声明模式，生成的目录会拿声明和实际派发点对账。细节留给下一篇，这里只记住一句：模式选错了，监听器能不能拿到返回值、能不能拦住下游，全都会变。

代价是运行时很宽容。谁都能往 `Events` 里加名字，拼错了只有类型检查会拦，跳过类型检查的代码照样能编译、照样安静地收不到事件。

## 第五件事：注册是可逆副作用

插件会因为改配置、热重载、手动卸载、依赖消失而被摘掉，四种情况下都得摘干净。Cordis 的办法是把注册当副作用：挂上去的同时就准备好怎么拆。

这条最容易在第一个插件上漏掉：漏关一个定时器，热重载之后就会看到两份输出。

框架自己管的东西不用你操心。`ctx.on()` 加的监听器随插件消失，`ctx.plugin(child)` 的子插件随父插件卸载，服务登记本身也是副作用，连 harness 的 `ctx.tools.register(...)` 都把自己返回的 disposer 挂到调用方插件上。框架管不了的，比如定时器、连接、文件监视，用 `ctx.effect()` 包起来，把释放动作作为返回值交出去：

```ts
function heartbeat(ctx: Context) {
  ctx.effect(() => {
    const timer = setInterval(() => console.log('tick'), 200)
    return () => clearInterval(timer)
  })
}
```

效果体在加载时跑，返回的 disposer 在卸载时跑，中间的这段时间你什么都不用管。`fiber.dispose()` 要等所有清理，包括异步清理，全部结束才 resolve，还会递归卸掉它挂的子插件。

`ctx.effect()` 的第二个参数是一个标签，`fiber.getEffects()` 把它和它内部嵌套的注册整理成一棵带名字的树。热重载之后有东西没拆干净，从这棵树上一般能看出是哪一层漏了。

代价集中在顺序上。disposer 按注册的逆序启动，但多个异步 disposer 是并发跑的。拆除步骤有先后要求，就把它们放进同一个 disposer 里依次 await。DeepSeek Harness 还在 `vendor/cordis/src/fiber.ts` 打了补丁，`vendor/README.md` 的 P2 条记着：卸载期间新发起的注册会被拒绝，避免清理阶段的注册从卸载快照里漏出去。这类重入问题上游没兜住，得自己补。

![注册时挂上副作用，卸载时按逆序回滚；异步 disposer 会并发](images/01-cordis-in-five-ideas/fig-3.png)

*图 3：`ctx.effect()` 和 `ctx.on()` 都是挂上即回滚；异步清理并发跑，有先后要求的步骤放同一个 disposer。*

## 五条能直接照做的规矩

`docs/cordis-primer.md` 的 Practical Rules 只有两段，拆开刚好五条，每条都能直接落到代码上。

- 行为封进插件。工具流水线的事件归 `ctx.tools`，模型流式归 `ctx.llm`，活着的 Agent 协调归 `ctx.agents`。
- 插件之间不 import 具体实现，按 `ctx` 上的键找能力。
- 要改别人的决定，用事件；要用别人的能力，用服务方法。
- 每个注册都要有 disposer，要么从 `ctx.effect()` 返回一个，要么用已经替你管好收尾的 helper。
- 拆除顺序要紧的时候，把相关工作塞进同一个 effect，让它按预期顺序解开。

这套分法能解决大部分「这段逻辑该放哪」的争执。写一个审批策略，它是事件监听器，挂在 `approval/request` 上；写一个工具，它是一次服务调用，走 `ctx.tools.register(...)`。前者可以被别人包一层，后者不该被别人插手。

这五条合起来还解释了一件事：为什么 `packages/` 里的 `apply` 那么短。它短不是因为逻辑简单，是因为所有需要收尾的东西都交给框架了。

![五条实践清单：行为封进插件、按键找能力、事件与服务分工、每个注册配 disposer、顺序靠同一个 effect](images/01-cordis-in-five-ideas/fig-4.png)

*图 4：五条规矩，前三条决定代码放哪，后两条决定卸载时会发生什么。*

## DeepSeek Harness 又加了一层：scope

服务键挂在扁平命名空间上，一个现实问题随之冒出来：两个 Agent 要看不同的工具集，怎么办。一个 `ctx.tools` 装不下两套答案。

dsh 的答案是 `packages/core/scope`。它在 Cordis 的 effect 之上加了一层作用域：一次注册要么落在全局层，要么属于恰好一个 scope key。两层，扁平。`packages/core/scope/src/store.ts` 的 `ScopedLayers` 一开始就建好全局层，scope 层按需创建、空了就回收；读的时候把全局层和该 scope 的层叠起来，近的那层说了算。

`ScopeKey` 是一个不透明的对象标识，每次 `ctx.agents.create()` 造出来的 `Agent` 对象自己就是自己的 key，`packages/core/agent-loop/src/agent.ts` 里是 `createScope(loopCtx, this)`。作用域同时管两件事：通过某个 scope 注册的工具只有那个 Agent 看得见，scope 一拆，这些注册一起回滚。可见性和生命周期绑在同一个 context 上，就不会出现「看得见却拆不掉」的注册。

扁平这一点值得单独说：默认情况下，子代理的 scope 不挂在父代理的 scope 下面，父代理加的工具不会顺着链继承给子代理。父链可以显式绑，`packages/core/scope/src/index.ts` 导出了 `bindScopeParent`，但那是给预设换代这类场景用的。它也不是沙箱或权限边界，`packages/core/scope/README.md` 写得很清楚：它路由的是同进程内的可信插件。

scope 的细节和它带来的取舍，留给「能力接缝」那篇。

## 五件事合成一套装配

五件事：插件是实现了 Service 的对象，context 是服务仓库，`inject` 声明依赖，事件按契约派发，注册是可逆副作用。合起来是一套自洽的装配方式：能力有名字，依赖有声明，通信有类型，撤装有回滚。

Cordis 里最容易读错的是派发。`emit` 不等返回值，`waterfall` 的监听器拿到一个 `next()`，`parallel` 一起等，`serial` 按序等到有人 bail，`bail` 是同步版的 serial。少调一次 `next()`，下游所有人的默认行为就没了。下一篇[《五种事件派发：DeepSeek Harness 怎么决定「谁能改道」》](02-cordis-dispatch-modes.md)，把这五种拆开看。
