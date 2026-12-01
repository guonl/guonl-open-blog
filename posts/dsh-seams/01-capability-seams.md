# 换一个提供者，为什么能换掉整个产品：DeepSeek Harness 的能力接缝

![一个服务定义居中，两侧分别连着多个提供者与多个消费者](images/01-capability-seams/cover.png)

*2026-11-30 · 能力接缝与安全*

## 一套代码，四种产品形态

假设你在浏览器里用过这个产品，也见过它在命令行里跑一次任务。现在有人说这两个东西是同一份代码，bash 工具也没有两份实现，你多半会先怀疑自己看错了。

再假设一次。你要把命令搬到一台远程主机上跑。按直觉，得给 bash 开一条远程通道；实际改的是两个提供者，搬完之后连 PTY 和语言服务器都换了地方。

撑住这两件事的机制叫 seam（接缝）。它在 DeepSeek Harness（仓库和命令里的缩写是 `dsh`）里是一等公民，也是整个架构里最漂亮的一处设计：不漂亮在实现有多巧，而在于它把「替换的代价」压到了一个不太自然的位置。

dsh 的仓库里有四个 profile 模板：`web`、`headless`、`sdk`、`acp`。它们底下压着同一层 `dsh-base`，模型适配器、工具、会话持久化、沙箱与审批策略、设置、凭据都在这层里配好。往上各加一件外套：`dsh-web-app` 装浏览器应用，`dsh-headless` 装一次性运行器，`dsh-sdk-app` 装 JSON-RPC 服务端，`dsh-acp-app` 装只跑自动化的 ACP 服务端。

浏览器里的那个产品、命令行跑一次任务的那个产品、被 TypeScript 或 Python SDK 调用、被编辑器通过 ACP 驱动，四个形态共用同一套 bash 工具、同一套文件系统工具、同一条会话日志。差别只在最外面那层适配器。

这篇拆的就是这块接缝：三个角色怎么分工，换一个提供者为什么能顺带换掉整个产品，以及一份能力在哪一刻才配做成接缝。前面那两个假设能不能站住，全看这一层有没有划对。

这篇基于仓库当前的 developer preview 版本，接口会变。代码片段都标了文件路径，以你手上的版本为准。

## 三个角色，缺一个就不算接缝

接缝是一份可以被整体换掉的能力，它由三个角色构成。

Service Definition（服务定义）拥有 `ctx.<key>` 这个服务键，也拥有这门能力说的是什么话。它是一个 Cordis `Service` 子类，通常是抽象类，比如 shell 接缝的 `ShellExecutor`、文件系统接缝的 `FileSystem`；也可以是一个具体注册表，比如 `packages/web/web/src/index.ts` 里的 `WebRuntime`。它绝不能是 TypeScript 的 `interface`。这一点常被写错。`interface` 只在编译期存在，运行时没有 `ctx` 上的那个键，插件没法往上面挂，也没法在加载时检查「你是不是已经挂过一个了」。

Service Provider（提供者）是一份实现。可以有一个，也可以有多个，同一份组合里通常只挂一个。

Consumer（消费者）注入这个服务，然后调用它。最常见的是模型能看到的工具。

三个角色齐了才叫接缝。缺提供者，那只是一份没人实现的契约；缺消费者，那只是一个自己玩的注册表。文档里对这一点卡得很死：`docs/glossary.md` 明说接缝指的是完整能力，永远不是其中某一个角色，要指某个角色就用角色名、类名或者服务名。

角色默认分居不同包，因为它们变化的节奏不一样。也有例外：`dsh-user-approval` 把审批接缝的服务定义和一份具体实现放在同一个包里，因为那就是一件事。

![服务定义、多个提供者、多个消费者三者的关系](images/01-capability-seams/fig-1.png)

*图 1：接缝是这三者的整体。定义拥有服务键和词汇类型，提供者可以不止一个，消费者只认定义。*

## 把 shell 拆开看

`packages/shell` 是 DeepSeek Harness 里标准的范例，十来个包里角色分得干干净净。

服务定义是 `dsh-shell`（`@deepseek-ai/dsh-shell`），落地成 `ctx.shell`。`packages/shell/shell/src/index.ts` 里只有两件事：构造时登记服务名，然后声明两个抽象方法。

```ts
export abstract class ShellExecutor extends Service {
  constructor(ctx: Context) {
    super(ctx, 'shell')
  }

  abstract resolve(request: ShellExecRequest): ShellExecSpec

  abstract execute(spec: ShellExecSpec): Promise<ShellExecution>
}
```

`resolve()` 把调用方随手写的请求补全成一封字段齐全的执行规格，工作目录、超时、输出上限都在这一步定死。`execute()` 拿着这份规格去真的起进程。中间那道 request 与 spec 的分界是刻意的：调用方永远不依赖 `execute` 内部的隐藏默认值。

这道分界值得多想一秒。超时和输出上限要是写成 `execute()` 里的默认值，换个提供者就等于换一套默认值，调用方那句 `timeout` 会安静地失效。

提供者有两个，都注册到 `ctx.shell` 上。`dsh-bash-local` 把每条命令起成一个全新的 `bash -c` 进程，不读 rc 文件，用完就没了；它跑在 harness 进程自己的权限上，什么也不限制。`dsh-bash-sandbox` 换了一条路：每条命令都先交给 `ctx.sandbox` 包一层，结果里带回选中的模式、被拒绝的文件操作、以及这一层有没有真的生效。它自己不带沙箱配置，默认模式和可写根目录来自 `ctx.sandboxPolicy`。

消费者是 `dsh-tool-bash`。它注册 `bash` 工具到 `ctx.tools`，然后调 `ctx.shell.execute(...)`。

换掉提供者会发生什么？模型那边什么也不会变。模型的提示词里，`bash` 的名字、描述、参数、返回值形状一个字都不变。同一段 `ctx.shell.execute(ctx.shell.resolve({ command: 'ls -la' }))`，在 `dsh-bash-local` 下面是一条裸命令，在 `dsh-bash-sandbox` 下面是一条被 Landlock 或 Seatbelt 圈住的命令。工具不知道区别，也不需要知道。

只有一处例外，而且是有意留的：`dsh-bash-sandbox` 挂上之后，`bash` 工具会额外暴露 `sandbox_permissions` 和 `justification` 两个申请提权的字段。工具读的是 `ShellExecutor` 上的 `sandboxMode` getter，不是某个实现的名字。接缝自己长出来的差异，仍然藏在接缝的词汇里。

一份组合里只能挂一个执行器。挂两个会在加载时报重复服务注册的错。这看着像限制，其实是这一层能成立的前提：如果同时挂两份，`ctx.shell` 就变成了「哪一个」，消费者的代码立刻要长出分支。

![shell 接缝的四层结构，从服务定义到模型侧工具](images/01-capability-seams/fig-2.png)

*图 2：`ctx.shell` 一层层落下去。定义写契约，两个提供者实现，工具只认契约。*

## 最漂亮的地方：两个提供者共享一个执行世界

单个接缝能换实现，不足为奇。DeepSeek Harness 做得更狠的一步，是让文件系统接缝和子进程接缝共享同一个执行世界。

`ctx.fs` 的提供者除了 `fs-local`，还有 `fs-sandbox` 和 `fs-ssh`。`ctx.subprocess` 的提供者除了 `subprocess-local`，还有 `subprocess-ssh`。`ctx.sandbox` 也有 `sandbox-ssh`。三个接缝各有一份远程实现，指向同一台 POSIX 主机。

`docs/subsystems/subprocess.md` 把约束写成一句话：可执行文件的路径属于一个执行世界，那个世界由挂载的文件系统提供者共享。文件系统提供者为此专门给了消费者几个取坐标的方法，`processPath(target)` 返回子进程真的能打开的那个绝对路径，`contains(parent, child)` 判断包含关系。消费者拿到的是坐标，不是路径字符串。

于是搬家的动作变得很小：把 `fs-ssh` 和 `subprocess-ssh` 一起挂上，指向远程主机。然后 `dsh-bash-local` 起的每个 `bash -c` 落在远程；`terminal-bash` 这个 `ctx.terminals` 提供者起的 PTY 落在远程；`lsp-stdio` 起的语言服务器也落在远程。三者都没有为远程写过一行分支，它们本来就是通过 `ctx.subprocess` 起进程的。

![文件系统与子进程共享执行世界，换成远程提供者后 bash、PTY、LSP 一起搬走](images/01-capability-seams/fig-3.png)

*图 3：换的是两个提供者，跟着走的是三个别的接缝。省下的分支代码没法估量。*

这是接缝设计对了才有的回报。要是当初给 bash 单独开一条远程通道，给终端再开一条，给 LSP 再开一条，今天要维护三份「本地还是远程」的判断，每一份都会慢慢长出各自的特例。

## 子代理：差异可以有多大

`ctx.subagents` 是另一个例子，它把「差异极大而接口不变」演到底。

服务定义是 `dsh-subagent`，一个具名提供者的注册表。提供者有六个。`dsh-subagent-spawn-in-process` 在进程内新起一个干净的子代理，跑在 `ctx.agents` 上。`dsh-subagent-fork-in-process` 新起的子代理带上父级日志的一段前缀。`dsh-subagent-acp` 走子进程，用 Agent Client Protocol 驱动一个外部代理。`dsh-subagent-codex` 走官方 app-server 协议，一次性委托给 Codex。`dsh-subagent-claude-code` 走官方 Agent SDK，一次性委托给 Claude Code。`dsh-subagent-dsh-sdk` 通过 stdio JSON-RPC 驱动另一个 dsh 运行时。

从「同一进程里新起一个我自己」到「把一次委托发给另一个产品」，中间隔着的不是参数差别，是整套生命周期。但上层看到的是同一个东西：选一个 `provider` 名，发一份 `SubagentActivationSpec`，等一个结果。消费者 `dsh-tool-subagent` 只管挑后端、发请求；`dsh-tool-subagent-control` 只管后续的追问和打断。

## 想加新东西，先找接缝

接缝这张网在 DeepSeek Harness 里铺得够密，所以「加功能」这件事大部分时候不用碰核心代码。`docs/architecture.md` 有一张表，标题是「新行为该挂哪」，逐条把目标和机制对上。

| 想做的事 | 该挂哪 |
| --- | --- |
| 加一个模型提供者 | 在 `ctx.llm` 上注册适配器 |
| 加一个模型能用的能力 | 注册到 `ctx.tools`，schema 自动进提示词装配 |
| 给单个会话换一套能力 | 组装 agent preset；里面的服务行需要 `isolate` realm |
| 加一种 shell 后端 | 注册 `ctx.shell` 后端，本地那份通过 `ctx.subprocess` 起进程 |
| 加持久终端 | 注册 `ctx.terminals` 后端，再配 `dsh-tool-terminal` |
| 加一条人来用的命令 | 注册到 `ctx.commands`，它不经过模型回合 |
| 管理后台任务 | 注册到 `ctx.jobs`，`job_*` 工具负责读和停 |
| 收窄某个 agent 的可见工具 | 用那个 agent 自己的 `agent.ctx` |
| 加文件系统访问或策略 | 注册 `ctx.fs` 提供者，或者监听 `fs/*` 事件 |
| 约束起子进程 | 用 `ctx.sandbox` 后端，消费者在起进程前包一层 argv |
| 拦一次请求、工具或回合 | 用对应的 `agent/*` 或 `tools/*` 事件 |
| 加一份模型能看见的上下文 | 调 `agent.inject()`，下一封被放行的请求里就有 |
| 加 UI 或编辑器集成 | 驱动 `ctx.agents`，从 `session/event` 渲染 |
| 换会话存储后端 | 实现 `SessionPersistence` |

这张表的用法是反过来念的。不是想到一个功能再去表里找位置，而是先在表里认出它属于哪条接缝，然后照着那条接缝写一个提供者。写提供者的成本远低于改循环，因为循环没有分支给你加。

`isolate` 那一行要单独说一句。agent preset 允许一个会话拥有和别人不一样的装配，但服务是全局单例的，两份 `ctx.shell` 没法共存。realm 就是给这种情况准备的隔离层：预设里的服务行带上 `isolate` 之后，它的实现存在一个私有的 symbol 下，不落进根 realm。`packages/preset/agent-preset-registry/src/mount.ts` 里那句 `Preset services require isolate realms: ${leaked.join(', ')}` 就是这个规则的执行点，漏出去的服务名会被点名。

![扩展点总表精选，把常见需求对到具体机制](images/01-capability-seams/fig-4.png)

*图 4：先找接缝，再写提供者。表里的每一行都指向一条已经有定义的接缝。*

## 作用域要写准

讲到这里得把 scope 说清楚，因为它最容易被想成树。

一次注册要么是全局的，要么归属恰好一个 scope key。两级，扁平，没有第三种。scope key 是一个不透明对象，按对象标识比较，harness 的约定是活的 `Agent` 对象做自己 scope 的 key。

扁平不只是省事，它把「这条注册属于谁」变成能当场算出来的问题。允许嵌套的话，读代码的人就得在脑子里维护一棵树。

实现在 `packages/core/scope`。`ScopedLayers` 有一个一开就建好的全局层，和按需创建、空了就回收的 exact-scope 层。读取时的 `merge()` 会顺着 `scopeChainOf(scope)` 把祖先层也叠进来，最远的祖先在前，本 scope 排在末尾，所以最近的层说话最响。链式合并这件事是写在实现里的。

但 dsh 的约定是不用 scope 结构表达子树继承。生产代码里调 `bindScopeParent` 的只有一处：`packages/preset/agent-preset-registry/src/index.ts` 的 `join()`，把 agent 的 scope 键绑到预设那一代的键上，服务的是预设换代。子代理那边没有这层绑定，`packages/core/agent-loop/src/agent.ts` 里就是一句 `createScope(loopCtx, this)`，不带父级。所以子代理的 scope 链实际是单节点，父代理加的工具不会顺着链漏给子代理。

子树的那些事实不走 scope，走谱系数据：`parentSession`、持久的 `delegationDepth`、运行时的 `subagentDepth`。它们记录谁是谁的孩子、深到第几层，`docs/glossary.md` 明说谱系从不影响可见性。可见性归 scope，层级关系归数据，两件事被彻底拆开。

拆开的好处是省事。想给子代理换一套工具，不用去算父链上叠加了什么、哪层盖住了哪层，直接在那个子代理自己的 `agent.ctx` 上注册就行，答案唯一。

## 代价与判断标准

接缝不是免费的。

每加一层间接，读代码的人就要多跳一次。「谁实现了这个」不再是文件里往下翻三十行，而是去 `docs/capability-seams.md` 那张生成出来的图里查。这个仓库的做法是把图生成出来当文档用，接缝图和那张 `ctx key / 角色 / 拥有者 / 实现 / 消费者` 的表都由脚本从包关系里算出来，所以查起来不用猜。

还有一层代价是启动顺序。消费者不再是同步拿到服务，而是声明依赖然后等。`dsh-tool-bash` 在 `tools`、`shell`、`systemPrompt`、`shellEnv` 四个服务都出现之前一直挂着不干活。这套机制让替换变得可组合，也让「为什么我的工具没出现」变成一个要先查依赖的问题。

回报是另一种量级：换一个提供者，影响整个产品。换 `ctx.subprocess` 的提供者，bash、PTY、LSP、三个外部子代理后端一起搬走。

所以某份能力该不该做成接缝，有两个很朴素的判据。会不会有第二个实现？会不会有不止一个消费者？两个都是「会」，做成接缝几乎稳赚。两个都不会，直接写一个函数调用就够了，多套一层只会让人多跳一次。介于两者之间的，看第二个实现是不是可预见的：沙箱和远程执行这类，早早晚晚要来的，先留好接缝比事后拆便宜得多。

## 写在最后

接缝是一份可换的能力，不是一段可换的代码。它要三个角色：定义拥有服务键和词汇，提供者至少一份，消费者只管注入。`packages/shell` 把这三者摆得最整齐，从 `ShellExecutor` 到 `dsh-bash-local` 和 `dsh-bash-sandbox`，再到 `dsh-tool-bash`。

它的价值在做乘法，不在做加法。文件系统和子进程共享一个执行世界，于是一次指向远程，就把 bash、PTY、LSP 全带走了。作用域两级扁平，子树关系交给谱系数据，于是「给这个 agent 换一套工具」有唯一答案。

接缝还留了一处没讲透：`dsh-bash-sandbox` 把命令交给 `ctx.sandbox`，那么沙箱的默认模式是什么，谁来批准提权，跑不起来的时候是拒绝还是降级。这些凑在一起就是下一篇的题目。[《沙箱与审批：DeepSeek Harness 怎么做到默认拒绝、fail-closed》](02-sandbox-and-approval.md)。
