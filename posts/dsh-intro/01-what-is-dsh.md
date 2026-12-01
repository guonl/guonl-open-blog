# DeepSeek Harness 是什么：一个把「一切皆插件」做到底的 Agent 外壳

![封面：深色背景上，模型适配、工具注册、会话日志、Agent 循环四个插件围在同一层，中间是共享上下文](images/01-what-is-dsh/cover.png)

*2026-11-30 · DeepSeek Harness 入门*

## 先看一个反常识的地方

假设你刚 clone 下来 DeepSeek Harness，想找到「推着模型一轮一轮干活」的那段代码。直觉是往仓库最深处挖，挖到一个所有东西都绕着它转的中心。

`packages/core/` 下却并排放着两个包。`core/agent` 只定义 `Agent` 接口和活跃注册表，管的是「一个 agent 对外长什么样」；`core/agent-loop` 才是真正推它往前走的驱动器。UI 插件、钩子插件、工具插件全部只依赖前者，谁都不 import 后者。

于是那个循环本身成了一个可以整块换掉的插件。换掉它，围绕 agent 写的扩展一行都不用改。连「一个 agent 怎么一步步跑」都不算核心，这是整套架构最反常识的地方。

模型只会读一段文本、吐一段文本。它能查文件、能跑命令、能连着干十几步活，靠的全是外面那一圈：谁把工具说明塞进提示词，谁把命令执行出去，谁把结果写回对话，谁判断什么时候该停。这一圈听着像比喻，拆开是一堆有名字、有位置、一个个都能换的零件。

下面就把这套骨架拆开看实物。

## dsh 是什么

DeepSeek Harness 是 DeepSeek AI 开源的 agent harness，仓库和命令里都简称 `dsh`，MIT 协议，代码在 GitHub 上公开。装好 Node.js 之后，命令行里跑一句：

```sh
npx @deepseek-ai/dsh web
```

默认在 `http://127.0.0.1:3080` 起一个 Web UI，本地启动时会顺手打开浏览器。想从源码跑，就是 clone 下来 `pnpm install`、`pnpm run build`，再 `pnpm dsh web`。

有一条声明必须放在前面。README 里写得很直白：项目处于 developer preview，迭代很快，**会有破坏性变更**，原文用的是全大写。下面提到的所有包名、`ctx.*` 键、结构描述，都基于仓库当前的 developer preview 版本，接口会变。真要照着写插件，先看当时那份 `docs/architecture.md`。

## 「一切皆插件」到底意味着什么

大部分开源 agent 项目的结构是：核心一个仓库，工具、模型适配、界面长在外面，核心改不动，想要新能力就提 PR 或者 fork。

DeepSeek Harness 反过来，而且反得很彻底。`docs/architecture.md` 第一节只有三句话，可以直接抄下来：

> Every part of the product is a plugin, including the model adapter, the tool registry, the session log, and the agent loop itself, so each is replaceable from configuration.
>
> There is no privileged core to patch: you extend dsh by mounting a plugin beside the others, and registrations are effects that unwind when their plugin unloads.

翻成中文：产品的每一部分都是插件，模型适配器、工具注册表、会话日志、agent 循环本身，都能通过配置替换。没有可供打补丁的特权核心，扩展方式是在其他插件旁边并排挂一个，而注册是可逆副作用，插件卸载时一并撤销。

三个信息，份量不一样。

一是范围。模型适配器是插件，好理解，不少 harness 都这么做。工具注册表是插件，也还行。会话日志是插件就有点反直觉，日志不是最底层的持久化吗。agent 循环本身是插件，这句最狠，意味着"一个 agent 怎么一步步往前跑"可以整体换掉，不只是可配置。

二是"没有特权核心"。这不是说 dsh 没有核心代码，是说没有一个"只有它能改、别人只能围着它转"的位置。想改行为，不必找到那个中心点动手术，在旁边挂一个插件就行。这两件事的代价完全不同，前者是改别人的代码，后者是加自己的代码。

三是"注册是可逆副作用"。插件挂上去时会往共享上下文里塞东西，一个工具、一段提示词、一个监听器、一个服务。这些不是永久写进去的，插件卸载时会被逐个撤销。这条纪律决定了热重载能不能成立，也决定了"临时装个插件试试"安不安全。

![图 1：没有特权核心，模型、工具、会话、循环排在同一层](images/01-what-is-dsh/fig-1.png)

*图 1：四块都并排挂在共享上下文上，谁也不是被围着的中心，都能从配置里换掉。*

## 底下那层叫 Cordis

"一切皆插件"说起来轻，做起来要有个框架兜住。DeepSeek Harness 底下用的是 Cordis，设计出处是一篇论文：《A Programming Paradigm for Spatiotemporal Composability》。

Cordis 对使用者的承诺可以压成三件事。插件向共享 context 贡献服务，服务用 `ctx.<key>` 这种稳定的键被找到，别的插件按键取用而不导入具体实现。服务之间通过类型化事件通信。所有注册都是可逆副作用。

这三件事组合起来，才有"并排挂一个插件"这个动作。插件 A 需要 `ctx.tools`，它在配置里声明依赖，Cordis 等服务出现之后再激活它，不用在启动脚本里排顺序。插件 B 想拦一次工具调用，它去监听 `tools/*` 事件，不改调用方。插件 C 中途被卸载，它注册过的东西随作用域一起收走。

Cordis 的细节留给后面那个专题，这里只要知道它是一个为可组合设计的插件框架。反过来就难受了：插件之间直接 import 对方，装上就绑死，卸一个带走一片，热重载和"临时装个试试"都没法谈。

## 五个出厂 profile

插件框架给的是自由度，但没人想从空配置开始。dsh 用 profile 把常见组合预置好了。

profile 是一份具名的组合，存在 Harness home 里，列出它叠了哪些 bundle，装过哪些树外插件，以及用户自己的 `cordis.patch.yml`。出厂带五个模板：`web`、`headless`、`sdk`、`sdk-minimal`、`acp`。

- `web`：浏览器界面。聊天、模型与设置管理、会话历史。启动时打印一个带 token 的 URL，正常会自动开浏览器。
- `headless`：一次性任务。`dsh --profile headless "run the tests"`，跑完把最终答案打出来就退出，不开端口，不留后台进程。适合脚本和 CI，也支持 `--json` 事件流和 `--session-id` 续接。
- `sdk`：给 SDK 客户端用的 stdio 应用，上面跑 JSON-RPC 服务器。TypeScript SDK 会解析同版本的 `dsh` 依赖并选中它。
- `sdk-minimal`：同样给 SDK，但它是一个自带完整插件树的独立 bundle，故意不叠 `dsh-base`。
- `acp`：只做自动化的 ACP stdio 应用，面向需要持久 agent 的外部编码工具。

前四个里除了 `sdk-minimal`，都以 `dsh-base` 作为共享的第一层，装的是模型适配、工具集、持久化、沙箱与审批策略、设置、凭据、遥测。然后各自再叠一层应用 bundle：`dsh-web-app` 加浏览器应用，`dsh-headless` 加一次性 runner，`dsh-sdk-app` 加 JSON-RPC 服务端，`dsh-acp-app` 加 ACP 服务端。

`sdk-minimal` 是那个刻意的例外。它不叠 `dsh-base`，自己拥有一棵完整的显式插件树，把 Web、设置、托管凭据、遥测、文本文件工具、工作区指令、技能、后台任务、子代理全都排除掉，默认只留一个平台自选的持久 shell、`read_image`、自动上下文压缩和一个会话工作目录工具。

为什么留这个例外？"最小"和"共享"本来就冲突。想让改一处就全端生效，需要一层公共底座；想让 SDK 客户端拿到一个可预期、可审计、启动快的小运行时，公共底座反而是负担。dsh 没有二选一，把两种诉求都做成出货组合。这也顺带说明，在这个架构里连"官方推荐组合"都不是特权。

![图 2：五个出厂 profile 的形态对照](images/01-what-is-dsh/fig-2.png)

*图 2：五个 profile 用同一套插件机制，区别只在叠了哪些 bundle、要不要 `dsh-base`。*

## 脊梁上的七个包

profile 决定装什么，具体装的东西在 `packages/` 下面。56 个包组里最核心的是 `core/` 和 `llm/`，architecture.md 把它们列成一张表，七个包各占一个 `ctx` 键。

| 包 | 职责 | `ctx` 键 |
| --- | --- | --- |
| `core/session` | append-only 的 `SessionEvent` 日志与内存存储 | `ctx.sessions` |
| `core/system-prompt` | 提示词分段与工具 schema 的装配 | `ctx.systemPrompt` |
| `core/tools` | 作用域工具注册表与受控执行流水线 | `ctx.tools` |
| `core/agent` | `Agent` 接口、活跃注册表与 `agent/*` 事件 | `ctx.agents` |
| `core/agent-loop` | 实现该接口的默认驱动器 | `ctx.agentLoop` |
| `core/scope` | 每个 Agent 的作用域注册原语 | 库，无键 |
| `llm/llm` | 消息与流式词汇，加上适配器接缝 | `ctx.llm` |

这张表的排布方式说明了架构取向，有几处可以多看一眼。

`core/agent` 和 `core/agent-loop` 是分开的两个包，这点最容易漏。前者提供 `Agent` 接口和注册表，管的是"一个 agent 对外长什么样"；后者是唯一的具体驱动器，管的是"它内部怎么一轮一轮跑"。分开的好处写在依赖约定里：UI 插件、钩子插件、工具插件都只依赖 `dsh-agent`，不依赖 `dsh-agent-loop`。于是驱动器可以换，围绕 agent 写的扩展不受影响。

`core/scope` 是表里唯一没有 `ctx` 键的一项，它是一个库，管的是注册归属：一个工具、一段提示词、一个监听器，要么全局可见，要么只属于某一个 agent。只有两级，扁平，作用域注册不向下继承给子代理，子代理之间的关系用谱系数据表达。

`core/system-prompt` 的职责被描述成"提示词分段与工具 schema 的装配"，不是"拼一段字符串"。这个措辞讲究。提示词在 dsh 里是一次装配过程的产物，各方往 `ctx.systemPrompt` 注册分段，同名分段在最近的范围内胜出，工具 schema 由注册的工具声明推导出来。装配本身也是可插的。

`llm/llm` 拥有消息与流的词汇表，以及适配器接缝。接缝指一个可替换的能力，dsh 把 LLM 供应商也当成这样一种能力。省事的写法是在工具里直接 new 一个 SDK 客户端，两行跑通；接缝的写法要多写两个包，回报是换一家供应商时调用方一行不动。

![图 3：七个核心包与各自的 ctx 键](images/01-what-is-dsh/fig-3.png)

*图 3：七个包各管一件事，`core/scope` 是库，不占 `ctx` 键。*

## 规模：这不是一个 demo

看架构图容易觉得这是个精巧的实验。数一下就知道不是。

我在仓库里数了一遍：`packages/` 下按能力分组的目录有 56 个，`packages/<组>/<包>/package.json` 这类真正的包有 419 个，`docs/subsystems/` 下的英文子系统文档有 74 篇。这些数字是数出来的，不是从文档里抄的。

419 个包意味着什么。意味着沙箱有专门的组，里面按 bwrap、Landlock、Seatbelt 分后端。意味着 shell 一个组里就有 `dsh-shell` 这个定义、`dsh-bash-local` 与 `dsh-bash-sandbox` 两个提供者、`dsh-tool-bash` 这个消费者，外加 PowerShell 的对应四件套。意味着有单独的 `telemetry/`、`identity/`、`credentials/`、`account/` 组，管的是指标、匿名身份、凭据引用、账号登录这些跟"让模型干活"没关系、但上线必须有的事。

74 篇子系统文档也不只是目录。每篇讲一个子系统的数据结构、词汇和接线方式，标着 Cordis API 的段落由脚本生成，还要和源码做漂移校验。

一个 demo 不需要这些。这些是让 419 个包能被安全依赖和替换才必须付的成本。

## 三条设计纪律

前面那些机制可以归到三条纪律下面。它们是这套架构真正的骨头。

### 一：没有特权核心，一切可替换

这条前面说过，这里补一层它在实践中的样子。

architecture.md 末尾有一张"新行为该放哪"的表，每行是"目标到机制"的对应。想加一个模型供应商，在 `ctx.llm` 上注册适配器。想加一个模型能用的能力，在 `ctx.tools` 上注册，它的 schema 自动进入提示词装配。想给某一个会话换一套能力，组合一个 agent preset。想在请求、工具调用、轮次上做拦截，用对应的 `agent/*` 或 `tools/*` 事件。想给模型补一点临时上下文，用 `agent.inject()`。

这张表的意义在于它完备。没有一个需求要靠改核心来满足，所有需求都有指定的挂载点。能列出这样一张表，说明可替换在这里是契约，不是口号。

### 二：能力拆成接缝，换提供者能换掉整个产品

接缝在 dsh 里有精确定义：一个可替换的能力，含三个角色。Service Definition 声明接口，Service Provider 实现它，Consumer 使用它，通常是一个面向模型的工具。一个包可以同时承担多个角色，但只有角色不构成接缝；加一个能力，意味着三个角色都要设计。

为什么费这个劲？architecture.md 给了具体例子。文件系统提供者和子进程提供者共享同一个执行世界，把它们一起指向远程沙箱，Bash、PTY、LSP 就跟着搬过去了，不用给每个提供者各写一份分叉实现。

这就是"换一个提供者能换掉整个产品"的意思。你换的不是某个功能，是一整片能力的落点：同一个工具定义，本地跑还是远端沙箱跑，只取决于背后接的是谁。子代理的差异更大，从"起一个全新的子 agent"到"把这一轮委托给另一个产品"，都藏在同一个接口后面。

### 三：模型看得见的，必须被记下来

会话日志是 append-only 的 `SessionEvent` 序列，模型的消息历史从日志推导出来，不单独存储。architecture.md 里有一句硬规矩，原文全大写：**模型看得见的必须被记录**。

往下推一层。每一次模型请求都必须能从日志重建。新的模型可见输入必须对应新的会话事件。插件改了已有消息内容，要注册纯消息投影，不能在外面改写完再塞回去。

这条纪律的回报是可复现。会话能 fork，能 resume，能做转录、遥测、持久化，都从同一批已提交事件推导；出问题时有完整因果链，而不是"大概是模型那一步出了岔子"。代价是约束硬。任何"顺手在内存里改一下"的写法都会被挡回去，改过的东西没进日志，重建时就丢了。这不是风格问题，是架构红线。

![图 4：三条设计纪律互相支撑](images/01-what-is-dsh/fig-4.png)

*图 4：可替换需要接缝，接缝需要日志兜底，三条纪律是一套而不是三条。*

## 接下来

到这里骨架算是看完了。回看一遍：DeepSeek Harness 是 DeepSeek AI 开源的 MIT 协议的 agent harness，底座是 Cordis，出厂五个 profile，脊梁七个包，56 个包组、419 个包、74 篇子系统文档。核心主张是"一切皆插件"，并且真执行到了连循环本身、连官方组合都能换的程度。三条纪律撑着这套设计：没有特权核心，能力拆成接缝，模型看得见的必须被记下来。

版本问题再说一次：以上基于仓库当前的 developer preview 版本，接口会变。

概念有了，下一步该动手。下一篇[《从 npx 到源码：DeepSeek Harness 跑起来只要三步》](02-run-dsh.md)，从 `npx @deepseek-ai/dsh web` 走到从源码构建，再把上面这些包在目录里一一对上号。
