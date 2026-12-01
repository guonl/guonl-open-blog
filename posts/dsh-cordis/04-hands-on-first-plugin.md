# 动手：给 DeepSeek Harness 写第一个插件

![深色背景上，一段插件代码接到 agent 循环旁边，循环本身没有被改动](images/04-hands-on-first-plugin/cover.png)

*2026-11-30 · Cordis 与插件化内核*

## 小到不能再小

假设你想在 DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写）的 agent 循环旁边加一行日志，看每一步花了多久。这件事不用改循环：插件挂在循环外面，循环一行代码都不动，也不知道你在。

上一篇[《一个二进制四种产品：DeepSeek Harness 的 profile、bundle 与 patch》](03-profiles-bundles-patches.md)把树讲完了：profile 是一个目录，bundle 是一层配置行，patch 按 `id` 改行。树读懂了，还剩一个动作没做：往树里放一个自己的插件。

一个 Cordis 插件的最小形态是两样东西，一个模块，一个导出的函数，函数带一个参数。

```ts
import type { Context } from '@deepseek-ai/cordis'

export function apply(ctx: Context) {}
```

就这些。没有基类，没有生命周期接口要继承，没有注册表要填。模块被加载时，Cordis 调一次 `apply`，把 `ctx` 递进去，剩下的全靠这个 `ctx` 说话。

门槛低到容易让人以为插件很简单。真正要花时间的是它背后那四条规矩：模块怎么被调用、资源怎么归还、依赖怎么排序、失败怎么出声。这四条不清楚，插件在临时目录里跑得好好的，装进真实的树里就会安静地不工作。

这一篇从这三行开始，一级一级加到能挂进真实的 dsh，在循环外面看它跑完每一步。每一级的代码都能单独跑，跑不起来时也知道该看哪儿。

版本限定照旧：仓库是 developer preview，接口会变。下面的代码取自 `docs/cordis-tutorial/` 那七章，文件名和标识符都能在仓库里对上。要跑它们，先按 `docs/cordis-tutorial/index.md` 的 setup 准备环境：clone 仓库、`pnpm install`、在 `tmp/cordis-tutorial` 里工作，每条命令都是 `node --import tsx ../../vendor/cordis/bin.js`。我这台机器上没装这个仓库的依赖，所以标着「教程预期输出」的终端片段直接引自教程原文，不是我的运行记录。

## 第一步：让它在终端里说句话

`hello.ts`：

```ts
import type { Context } from '@deepseek-ai/cordis'

export const name = 'hello'

export function apply(ctx: Context) {
  console.log('hello from my first plugin')
}
```

再写一份 `cordis.yml`，内容只有一行：

```yaml
- name: './hello.ts'
```

```sh
node --import tsx ../../vendor/cordis/bin.js
```

教程预期输出：

```
hello from my first plugin
```

跑完进程自己退了。为什么能自己退，因为树上没有别的东西在跑，Node 的事件循环空了。

这四样东西各管一段。`vendor/cordis/bin.js` 建一个根 `Context`，把 Loader 插件挂上去，告诉它读当前目录的 `cordis.yml`。`cordis.yml` 是一张插件清单，不是启动脚本。Loader 逐条解析 `name`（相对路径或 npm 包名），把每一条挂成子插件，挂到你这一条时调用 `apply`。

清单是一张表，表里每行只回答「装谁、给什么配置」，不回答「先装谁」。Loader 会并发启动各个条目，所以列表里的位置不保证加载顺序。真正决定顺序的是依赖，`inject` 声明了谁，Cordis 就等谁，这件事第三步再说。

`name` 那个导出是可选的，只在诊断和日志里给你看。

失败有两种，方向相反。让 `apply` 抛错，进程会直接带着你的错误死掉，失败的插件是响亮的失败，不会被安静跳过。另一种恰好相反：`name` 写错、模块解析不到，Loader 通过 logger 报一句就过去了，而 boot 早期还没有 exporter 在监听，这句可能丢。新加的条目毫无动静，先查拼写。

一个函数够用了。需要对外提供能力时，再考虑对象形式和 `Service` 子类，装载方式一模一样。

![七步递进：从三行 hello 到挂进真实 harness](images/04-hands-on-first-plugin/fig-1.png)

*图 1：七步是同一条路上的七个停靠点，前六步在教程的临时目录里，第七步才进真实的树。*

## 第二步：给副作用留一个归还的口子

`console.log` 不需要归还任何东西。定时器、连接、文件监听就不一样了。

```ts
import type { Context } from '@deepseek-ai/cordis'

export const name = 'lifecycle-demo'

function heartbeat(ctx: Context) {
  console.log('heartbeat plugin loading')
  ctx.effect(() => {
    const timer = setInterval(() => console.log('tick'), 200)
    return () => {
      clearInterval(timer)
      console.log('heartbeat cleaned up')
    }
  })
}

export function apply(ctx: Context) {
  const fiber = ctx.plugin(heartbeat)
  ctx.effect(() => {
    const timer = setTimeout(async () => {
      await fiber.dispose()
      console.log('disposed')
      process.exit(0)
    }, 700)
    return () => clearTimeout(timer)
  })
}
```

`ctx.effect` 收一个函数，函数在装载时执行，里面申请资源，然后返回一个 disposer。卸载时 Cordis 替你调那个 disposer，你永远不用自己调。定时器这样，数据库连接、文件监听、子进程也一样。

`ctx.plugin(heartbeat)` 是从代码里挂一个插件，和 YAML 里加一行是同一个动作。它返回一个 fiber，一个已加载插件实例的运行时句柄。`fiber.dispose()` 会等这个插件的清理全部结束才 resolve，包括异步的 disposer，并且递归卸载它挂的子插件。

每个 fiber 都在状态机里走：

```
PENDING → LOADING → ACTIVE → UNLOADING → DISPOSED
                 ↘ FAILED
```

`PENDING` 是声明了但依赖的服务还没到，`FAILED` 是 `apply` 或配置校验抛了。后面第六步还会碰到 `PENDING`，那时它是「我的插件为什么什么都不打印」的标准答案。

大部分时候你根本不用手写 `ctx.effect`，因为内置的注册接口本身就是 effect：`ctx.on` 注册的监听器随插件卸载而移除，`ctx.plugin` 挂的子插件随父插件卸载，服务登记同样是 effect，harness 里的 `ctx.tools.register(...)` 也会把返回的 disposer 挂到调用它的插件上。只有 Cordis 管不到的外部资源，才需要你亲手包一层。

有一个顺序上的坑：disposer 按注册的逆序开始执行，但多个异步 disposer 是并发跑的。拆除步骤之间如果有先后要求，把它们写进同一个 disposer 里按顺序 await。

这件事在热更新时变成硬要求。重载的做法就是卸载再装载，上一份实例如果留下了一个没清掉的定时器或监听器，新实例起来之后你会看到两份输出，或者一条事件被处理两次。热更新看起来是「改一行代码」，实际考的是你的清理写没写干净。

![插件的生命周期：装载时登记，卸载时按相反顺序归还](images/04-hands-on-first-plugin/fig-2.png)

*图 2：apply 里发生的每次登记都挂着一个归还动作，fiber 卸载时从后往前执行。*

## 第三步：把能力挂到 ctx 上

插件之间不互相 import，它们通过 `ctx` 上的名字见面。这个名字叫服务。

```ts
import { Service, type Context } from '@deepseek-ai/cordis'

declare module '@deepseek-ai/cordis' {
  interface Context {
    greeter: GreeterService
  }
}

export class GreeterService extends Service {
  constructor(ctx: Context) {
    super(ctx, 'greeter')
  }

  greet(who: string) {
    return `Hello, ${who}!`
  }
}

export const name = 'greeter'

export function apply(ctx: Context) {
  ctx.plugin(GreeterService)
}
```

两件事同时发生。运行时，`super(ctx, 'greeter')` 把实例按名字登记，从这一刻起任何插件都能写 `ctx.greeter`，这条登记是 effect，卸载提供者，服务就消失。编译时，`declare module` 那段是 TypeScript 的声明合并，把 `greeter` 加进 `Context` 接口，让 `ctx.greeter` 在别处能过类型检查。它不生成任何代码，删掉它服务照样工作，只是消费方丢了类型。

消费方这样写：

```ts
import type { Context } from '@deepseek-ai/cordis'

export const name = 'consumer'
export const inject = ['greeter']

export function apply(ctx: Context) {
  console.log(ctx.greeter.greet('world'))
}
```

关键是这里只有字符串 `'greeter'`，没有 `import { GreeterService }`。消费方认识的是按键，不是实现。换一个提供者，只要它还叫 `greeter`，消费方一行都不用改。天真做法是直接 import 那个类，少写一行声明，代价是换实现时所有消费方跟着改。DeepSeek Harness 里 `ctx.tools`、`ctx.llm`、`ctx.agents` 都是这么用的，所以换模型适配器、换 shell 提供者，上层插件感觉不到。

`inject` 让 Cordis 把插件扣在 `PENDING`，直到列表里的服务全部就位。于是 `apply` 里 `ctx.greeter` 一定可用，`cordis.yml` 里的行序也就不重要了。把 `greeter.ts` 那行删掉，consumer 停在 `PENDING`，不打印，不报错，也不拖住事件循环。服务不是启动时检查一次就完，它在运行中一直被跟踪：提供者被卸载或被替换，所有依赖它的插件一起卸载，服务回来时再重新加载。这就是「换一个 provider 能换掉整个产品」在插件层面的样子。

可以不要的能力别写进 `inject`，用 `ctx.get('greeter')` 在使用处探一下，没有就降级。

服务名是一个平铺的命名空间。harness 已经占了 `tools`、`llm` 这种朴素名字，自己的服务加个前缀。

![两个插件通过 ctx 上的一个键连接，而不是通过 import](images/04-hands-on-first-plugin/fig-3.png)

*图 3：提供者把实例登记成 ctx 上的一个键，消费方按键取用，两边互不 import。*

## 第四步：发一个事件，但不认识听众

服务是点对点的调用。还有一类交流是广播：我这儿发生了一件事，谁关心谁自己接。

```ts
import { Service, type Context } from '@deepseek-ai/cordis'

declare module '@deepseek-ai/cordis' {
  interface Context {
    stats: StatsService
  }
  interface Events {
    'stats/report'(name: string, count: number): void
  }
}

export class StatsService extends Service {
  private counts = new Map<string, number>()

  constructor(ctx: Context) {
    super(ctx, 'stats')
  }

  bump(name: string) {
    const next = (this.counts.get(name) ?? 0) + 1
    this.counts.set(name, next)
    this.ctx.emit('stats/report', name, next)
  }
}

export const name = 'stats'

export function apply(ctx: Context) {
  ctx.plugin(StatsService)
}
```

`interface Events` 的合并是第三步那套的孪生兄弟：它声明事件名和监听器签名，`ctx.emit` 和 `ctx.on` 就都有类型了。名字用 `namespace/action` 的写法，平铺的命名空间才读得下去。

监听方：

```ts
import type { Context } from '@deepseek-ai/cordis'
import type {} from './stats.ts'

export const name = 'reporter'
export const inject = ['stats']

export function apply(ctx: Context) {
  ctx.on('stats/report', (name, count) => {
    console.log(`[stats] ${name} -> ${count}`)
  })
  ctx.stats.bump('tool_call')
  ctx.stats.bump('tool_call')
  ctx.stats.bump('prompt')
}
```

`ctx.on` 是 effect，监听器随插件走，不用记着 `removeListener`。

`emit` 只是五种派发里的一种。一条事件用哪种派发是它契约的一部分，决定了监听器能不能返回结果、能不能并发、能不能把后面的人挡掉。旁观用 `emit`，包一层用 `waterfall`，串行裁决用 `serial` 或 `bail`，同时通知用 `parallel`。[《五种事件派发：DeepSeek Harness 怎么决定「谁能改道」》](02-cordis-dispatch-modes.md)把五个维度的差别拆开讲过。

这里只强调一条纪律：`waterfall` 的监听器如果只是看看、加个标注，必须调 `next()`。不调就是短路，下游的默认行为被你的日志监听器吞掉了，而且吞得没有声音。教程里那个 `waterfall-demo` 用两个监听器演示了两种意图，输出是 `HELLO` 和 `** BLOCKED **`，前者包了一层，后者在 `blocked` 上主动截断。

## 第五步：配置也是插件的一部分

```ts
import type { Context } from '@deepseek-ai/cordis'
import Schema from '@deepseek-ai/schemastery'

export interface Config {
  greeting: string
  targets: string[]
}

export const Config: Schema<Config> = Schema.object({
  greeting: Schema.string().default('Hello'),
  targets: Schema.array(String).default(['world']),
})

export function apply(ctx: Context, config: Config) {
  for (const target of config.targets) {
    console.log(`${config.greeting}, ${target}!`)
  }
}
```

导出的 `Config` 同时是类型和运行时 schema，消费方拿到类型，Cordis 拿到校验器。`cordis.yml` 里给一段 `config`，没写的字段由默认值补齐，所以 `apply` 收到的永远是完整且合法的配置。省掉的是每个字段后面那句 `?? 默认值`，也是那种跑到一半才发现配置写错的故障。

写错就响亮地失败：

```
ValidationError: invalid config:
  - $.targets expected array but got not-an-array (at targets)
```

fiber 进 `FAILED`，教程的 launcher 打完这行以状态 1 退出。插件不会半配置启动。

配置里还能写 `!!js` 标签，在装载时算出一个值，比如从环境变量取问候语。

## 第六步：改一行，看它自己重装

到这一步，能力齐了：函数、effect、服务、事件、配置。组合它们的是 YAML。

```yaml
- id: logger
  name: '@deepseek-ai/cordis-plugin-logger-console'
- id: timer
  name: '@deepseek-ai/cordis-plugin-timer'
- id: hmr
  name: '@deepseek-ai/dsh-hmr'
  config:
    root: ['.']
- id: hello
  name: './hello.ts'
```

多了两个帮手。HMR 通过 Cordis 的 logger 服务打日志，没有 console exporter 就看不见它的消息。它还 `inject` 了 `timer` 服务来做防抖，少了 `cordis-plugin-timer` 它会永远停在 `PENDING`，而且一声不响。

`root: ['.']` 表示监听当前目录的模块。改掉 `hello.ts` 里那句日志再保存，教程预期输出：

```
hello from my first plugin
2026-07-22 15:44:36 [I] hmr watching [ '.' ]
2026-07-22 15:44:39 [I] hmr reload plugin at hello.ts
hello from my EDITED plugin
```

旧实例卸载，effect 全部归还，新代码装载，`apply` 又跑了一遍。改 `cordis.yml` 也会被接住，Loader 按 `id` 做 diff，只动真正变了的那几条。这就是上面每一行都写 `id` 的原因：没有 `id` 的条目每次读配置都会生成一个新 id，于是任何一次文件编辑都会把它算成「删一条加一条」，它自己没改也会重装。

依赖驱动装载的另一面是静默。`inject` 写了一个没人提供的服务，插件就永远 `PENDING`，不打印也不报错，因为提供者可能稍后才挂上来。想知道是谁卡住了，遍历一遍注册表：

```ts
import { FiberState, type Context } from '@deepseek-ai/cordis'

export function apply(ctx: Context) {
  setTimeout(() => {
    for (const runtime of ctx.registry.values()) {
      for (const fiber of runtime.fibers) {
        if (fiber.state === FiberState.PENDING) {
          console.log(`${fiber.name} is PENDING — a required service is missing`)
        }
      }
    }
  }, 500)
}
```

## 第七步：挂进真实的 DeepSeek Harness

前面六步都在教程的临时目录里，用那个一文件 launcher 启动。真实的 dsh 没有 launcher，树是 profile 叠出来的，插件从 profile 的 patch 层里来。

进树最容易的方式是覆盖文件。在仓库里建一个临时项目，写 `scratch-plugin/src/step-watch.ts`：

```ts
import type { Context } from '@deepseek-ai/cordis'
import type { PreStepDecision } from '@deepseek-ai/dsh-agent'

export const name = 'step-watch'

export function apply(ctx: Context) {
  ctx.on('agent/pre-step', async ({ turn, step }, next): Promise<PreStepDecision> => {
    const started = Date.now()
    const decision = await next()
    if (decision.kind === 'enter') {
      const ms = Date.now() - started
      console.log(`[step-watch] turn ${turn} step ${step}，${decision.messages.length} 条输入，下游 ${ms} ms`)
    }
    return decision
  })
}
```

它没有任何 `inject`。事件不挑提供者，根上的监听器能收到所有 agent 的派发。

`agent/pre-step` 是 `waterfall`，这是它和普通日志钩子的区别。你不是站在旁边看，你是这条链上的一环。调用 `next()` 表示「我放行，把下游的决定拿回来」；不调 `next()` 直接返回 `{ kind: 'reject' }`，这一步就不进模型请求，整轮结束。所以上面这段代码在 `next()` 之后才读 `decision.messages`，因为「有多少条输入进入这一步」这个答案由整条链决定，不由你。

它在循环里的位置也很具体：每次 step 被提出之后、`step/start` 落盘之前。也就是说你看到的 `turn` 和 `step` 是循环刚刚算出来的坐标，此刻模型还没被请求，用户消息也还没提交进历史。

把它挂进 `web` 这个 profile，写一份覆盖文件：

```yaml
- insert:
    - id: step-watch
      name: '/absolute/path/to/deepseek-harness/scratch-plugin/src/step-watch.ts'
```

```sh
pnpm dsh web --patch ./scratch-plugin/cordis.yml
```

路径必须是绝对路径。patch 文件只贡献配置，不改变 loader 解析模块的基准目录，相对路径会从 profile 目录算起，落到别处去。

然后在浏览器里随便说一句话。启动 dsh 的那个终端里会出现以 `[step-watch]` 开头的行，带着 turn 和 step 的编号、这一步进入的输入条数，以及整条链在你下游花掉的时间。模型每走一步，就多一行。

这一刻的感觉很具体：你在 agent 循环的外面挂了一个钩子，循环本身一行代码都没改，甚至不知道你在。它只知道在固定的位置发出 `agent/pre-step`，谁接谁负责。

同一套位置上还有别的钩子，各有各的派发：`agent/created` 是 `serial`，新建 agent 后按顺序初始化，抛错会让创建失败；`agent/error` 是 `emit`，一步或一轮出错时通知，返回什么都没人收；`agent/turn-stopping` 是 `serial`，一轮没有后续时按顺序收尾；`agent/assistant-stream` 是 `emit`，模型流的每一帧都从这里过。想拦、想改、想决定，找 `waterfall`；想记账、想告警，找 `emit`。

另一条进树的缝是工具。教程第七章给了完整例子：`inject: ['tools']`，`ctx.tools.register(defineTool({...}))` 注册一个模型能调用的工具，卸载时自动反注册；另一个插件监听 `tools/result` 就能看到每次工具调用的结果。注册表是服务，结果是事件，两个插件谁也不知道谁存在。

如果要长期用，把它打成 bundle，用 `dsh plugin --profile web add <package>` 装进 profile，或者在 Web 侧栏的 Plugins 页里开关。装进去的 Host 代码在进程内执行，跑在 workspace 沙箱外面，这一点在装之前要想清楚。

还有一个和热更新有关的细节：profile 里默认只重载配置，模块根要显式打开。`packages/bundle/base/cordis.patch.yml` 里 HMR 那行的 `config.root` 是空数组，注释写着配置默认重载、模块根按需开启。所以在真实 profile 里改插件源码不会自动生效，改 `cordis.patch.yml` 会。要边写边看，把自己的模块目录加进 `root`。

![真实 harness 里，插件挂在循环外面，循环在固定位置发出 agent 事件，插件只负责接收和打印](images/04-hands-on-first-plugin/fig-4.png)

*图 4：循环不认识你的插件，它只是在 pre-step 这个位置发一次事件，接收方是谁与它无关。*

## 插件作者的检查清单

写顺手之后，下面这几条能省掉大部分返工。

每个外部资源都要有 disposer。定时器、连接、监听、子进程，问自己一句「卸载时谁来关」。Cordis 管的接口不用管，`ctx.on`、`ctx.plugin`、服务登记、`ctx.tools.register` 都会自己归还。

`apply` 里不做阻塞工作。装载串在依赖链上，一个 `apply` 里 await 一个慢请求，等它的插件全在 `LOADING` 或 `PENDING`，启动看起来就是卡住了。要起后台任务，交给 effect 或事件。

依赖写进 `inject`，不要靠 `ctx.get` 猜。硬依赖让 Cordis 帮你排序、帮你跟随提供者的生死；可选能力才用 `ctx.get(...)`，并且写清楚没有时怎么降级。

先想清楚这条事件允不允许你改结果，再选派发。要包一层或要否决，用 `waterfall`，并且记得放行时调 `next()`；只是记账，用 `emit`；要等所有人都做完，用 `parallel`。

排查从树开始。`dsh --profile <name> --dump-config` 打出你真正会启动的那棵树，行间夹着 `# ==` 注释，标出这一段来自哪个文件、被哪几层改过。插件不加载，先看它在不在树里；在树里但不打印，查 fiber 是不是 `PENDING`；`PENDING` 就去确认它 `inject` 的服务由谁提供。模块名写错属于第三类，树里有这一行，进程也不报错，只有 logger 里一句，先查拼写和绝对路径。

## 收尾

七步走下来，加的不是功能，是约束：模块要被调用，卸载要交出东西，找同伴靠键而不是 import，找陌生人靠事件，入口由 schema 守住，组装交给 YAML。走到头，是这一整套挂进真实的 agent 循环，看它转起来。

回头看，插件这个东西的价值不在于那三行代码，而在于那三行代码背后一套默认成立的约定：装载有顺序，卸载有回滚，依赖有跟踪，失败有声音。

不过前面七步都站在循环外面。下一步该往里走一层：模型到底看见了什么。它看见的每一条消息、每一次工具结果，都必须先被记下来，否则重放、压缩、审计都无从谈起。下一篇[《模型看得见的，必须被记下来：DeepSeek Harness 的第一条铁律》](../dsh-core/01-session-is-the-truth.md)。
