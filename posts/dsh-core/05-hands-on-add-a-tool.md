# 动手：给 DeepSeek Harness 加一个自己的工具

![六个步骤把一个工具从空壳做到能落盘、能被拦住、能显示成卡片](images/05-hands-on-add-a-tool/cover.png)

*2026-11-30 · Harness 脊梁：会话与工具*

## 加一个工具，不止是加一个函数

假设你打开一个空文件，想给自己的 agent 加一个「存笔记」的工具。照教程的写法，一个 `defineTool` 就够：一个名字、一段描述、一个 `execute`。

挂进 DeepSeek Harness 之后，问题才一个个冒出来：这个工具该不该让检索子代理看见，描述要写到什么程度模型才会调，界面上它显示成一行字还是一张卡片，写文件的时候沙箱为什么拦不住它。dsh 是它在仓库和命令里的缩写，这几问会在六个步骤里陆续有答案。

上一篇《[一个工具调用要过九道关：DeepSeek Harness 的受控执行流水线](04-tool-execution-pipeline.md)》站在流水线的位置拆过一遍：pre-execute、guards、approval、execute wrapper、工具体、post-execute、finalizeContent，收在 `tool/result`。这一篇换个位置，站到工具作者这边，从空文件开始把一个工具挂上去。

多数教程写到第一件事就收尾：写个函数，注册进去，模型能调。真在 dsh 里做一遍，另外两件事一直跟着你：这个工具在哪些 agent 眼里存在，以及在界面上长什么样。前者落在 restriction 上，后者落在 presentation 上。三件事共用同一个 `ToolDefinition`，缺一件都能跑，但只在演示环境里能跑。

下面用一个工具走完六步：`save_note`，把一段 Markdown 存进工作区的 `notes/` 目录。它够小，也够真：有参数、有副作用、有卡片。

基于仓库当前的 developer preview 版本，接口会变。引用的仓库片段都标了文件路径，自己写的片段标了「教程代码」。

![六步成型：从最小注册到落盘与卡片](images/05-hands-on-add-a-tool/fig-1.png)

*图 1：前三步让工具能被调用，后三步让它在一个真实部署里说得通。*

## 第一步：注册一个能跑通的最小工具

cookbook 给的最小形态是这样的：

```ts
// docs/cookbook/adding-a-tool.md
import { readFile } from 'node:fs/promises'
import type { Context } from '@deepseek-ai/cordis'
import { defineTool } from '@deepseek-ai/dsh-tools'

export const name = 'my-tool'
export const inject = ['tools']

export function apply(ctx: Context) {
  ctx.tools.register(defineTool({
    name: 'read_file',
    description: 'Read a file from disk.',          // what the model sees
    parameters: {
      path: { type: 'string', required: true, description: 'Absolute path' },
      limit: { type: 'number' },                     // optional by default
    },
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: value }],
    },
    async execute(args, exec) {
      // args is TYPED from the schema: { path: string; limit?: number }
      // exec carries immutable identity + token; signal is the operational field
      return readFile(args.path, { encoding: 'utf8', signal: exec.signal })
    },
  }))
}
```

五个字段各管一段事实。`name` 是模型要打出来的字符串，也是作用域过滤和卡片认的钥匙。`description` 是模型判断「要不要调」的唯一依据。`parameters` 既是给模型看的参数表，也是注册时校验实参的规则。`output` 声明返回值，`render` 把规范值翻成模型读得懂的文本。`execute` 只返回规范值。

`inject = ['tools']` 不是装饰。Cordis 会等 `ctx.tools` 就绪再调用 `apply`，所以 `apply` 里可以直接用。注册本身是一个 effect：插件卸载，工具跟着消失，不用手动反注册。

空壳版本先只把名字和描述定下来：

```ts
// 教程代码：scratch-plugin/src/save-note.ts
import type { Context } from '@deepseek-ai/cordis'
import { defineTool } from '@deepseek-ai/dsh-tools'

export const name = 'save-note-tool'
export const inject = ['tools']

export function apply(ctx: Context) {
  ctx.tools.register(defineTool({
    name: 'save_note',
    description: '把一段 Markdown 存成一条笔记。',
    parameters: {
      title: { type: 'string', required: true, description: '笔记标题，也用来生成文件名。' },
      body: { type: 'string', required: true, description: '笔记正文，Markdown 原文。' },
    },
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: value }],
    },
    async execute(args) {
      return `saved: ${args.title}`
    },
  }))
}
```

挂进 Web 的方式沿用插件教程那套：写一个 overlay，`insert` 一个绝对路径的模块，然后带着它起服务。

```yaml
# 教程代码：cordis.yml
- insert:
    - id: save-note
      name: '/absolute/path/to/deepseek-harness/scratch-plugin/src/save-note.ts'
```

```sh
pnpm dsh web --patch ./scratch-plugin/cordis.yml
```

这一步没实机跑过，不贴终端输出。预期行为来自 `docs/user/develop/basic/tool.md` 里对同类工具的描述：服务起来后，在界面上让它用 `save_note` 记一条笔记，模型发来一次 `tool/call`，工具返回那行字符串，接着一条 `tool/result` 进历史。如果模型根本不调，先看 description 是不是太抽象，再看它有没有被某个作用域挡住。

## 第二步：把 schema 写成模型能读懂的样子

参数和返回值的类型不是 JSON Schema 原文，是一套收窄过的声明式 DSL。`docs/subsystems/tools.md` 把它列得很清楚：`string`、`number`、`integer`、`boolean`、`null`、`array`、`object`、只在作者侧用的 `json`，以及恰好匹配一支的 `oneOf`。`enum` 和 `const` 只用在标量上。

几条容易踩的规矩：

参数的根是一个隐式开放对象，你不声明它就永远开着；`required: true` 挂在每个属性上，不集中写在数组里。显式的 `object` 节点必须自己写 `additionalProperties: true | false`，没有默认值。`oneOf` 至少两支，值必须恰好匹配一支。写 `{ type: 'json' }` 等于放弃约束，编译器会把它标成 `JsonValue`。

不能写的东西同样重要。这套子集里没有 `minLength`、`maxLength`、`pattern`、`minimum`、`minItems`、`format`。「不支持的关键字会拒绝，而不是接受但不执行」：写了不认的关键字，注册阶段就报错，不会出现「schema 上写着限制、实际没人检查」这种假安全感。

补完参数：

```ts
// 教程代码
parameters: {
  title: {
    type: 'string', required: true,
    description: '笔记标题，会转成文件名。',
  },
  body: {
    type: 'string', required: true,
    description: '正文，Markdown 原文，不超过 8000 字符。',
  },
  tags: {
    type: 'array',
    description: '可选标签，最多五个。',
    items: { type: 'string' },
  },
},
output: {
  schema: {
    type: 'object',
    additionalProperties: false,
    properties: {
      path: { type: 'string', required: true },
      operation: { type: 'string', required: true, enum: ['create', 'update'] },
    },
  },
  render: (_args, value) => [{ type: 'text', text: `Saved ${value.path} (${value.operation}).` }],
},
```

为什么描述必须和 schema 一致。模型读到的只有三样东西：名字、描述、参数表。`projectToolSchema()` 用白名单拼出这份 `ToolSchema`，`output`、`execute`、`timeoutMs`、两个 present 方法一个都不会漏进请求。也就是说，描述里写的规则如果没有对应的强制检查，就只是一句建议；schema 里写的规则模型绕不过去，因为它连参数都拼不出来。

这条不对称有个直接后果：「8000 字符」「最多五个标签」这种话只能放到别处执行。我留给第四步的策略层，描述里照样写清楚，模型知道了会少犯错，犯错也不会被 schema 挡下来。

这一步也是全程唯一没法靠聪明补救的地方：schema 写歪了，后面所有策略都在给一份错误的契约兜底。

描述还有一层用法，容易被忽略。它决定模型调不调，而不只是怎么调。写得笼统，模型会拿它去做别的事；写得过细，模型又会把能一步做完的事拆成三步。仓库里的 `todo_write` 就是这么调的：描述由三段拼成，两种部署策略只改中间那句，它确实是唯一影响行为的一句。

`guidance` 是给老工具保留的提示词段落，新工具不该加：要说的话写进 description。

![一个定义，三个出口：模型读 schema，执行走 execute，用户看卡片](images/05-hands-on-add-a-tool/fig-2.png)

*图 2：三件套挂在同一个 `ToolDefinition` 上。这一步只写 schema 那一路。*

## 第三步：让它在某个作用域里不存在

工具注册在 `ctx.tools` 上，默认对每个 agent 可见。`save_note` 要写工作区，交给一个只做检索的子代理就不合适。收窄的办法是给那个作用域加一条 restriction：

```ts
// 教程代码：创建子代理时
childCtx.tools.restrict({ deny: ['save_note'] })
```

`restrict` 必须在有作用域的 context 上调用。仓库自己把这条限制的报错写得很直白：

```ts
// packages/core/tools/src/index.ts
throw new Error('tools.restrict() requires a scoped context (agent.ctx): a context-global restriction would mask every agent — deny the tool for the intended agent instead')
```

子代理组合里的真实用法只有一行：

```ts
// packages/subagent/subagent/src/child-agent.ts（节选）
if (composition.toolFilter !== undefined) childCtx.tools.restrict(composition.toolFilter)
```

过滤的范围要说清楚。它只作用于这个作用域继承来的工具，也就是部署全局层和整条祖先链上注册的东西，包括那些层从别的注册表 include 进来的条目。多个 restriction 取交集；作用域自己注册的和自己 include 的不受它影响。后半句不是漏洞，是必要设计：一个被委托出去的子代理得能调用自己赖以工作的工具，否则一加上限制就先失明了。

被过滤掉的工具，对调用方是什么样？文档里那句话建议原样记住：**被过滤掉的继承工具既不出现在提示词里，也拒绝执行，与不存在的工具无法区分**。

模型那边看到的是：这个工具的 schema 不在声明里了，连它的 guidance 段落一起消失，模型没有理由去调一个自己没见过的东西。万一它还是调了，比如凭历史记忆写了个名字，这次调用照样先过一遍 policy，再在 dispatch 阶段失败，错误码是 `UNKNOWN_TOOL`，跟拼错一个名字拿到的结果完全一样。

这是设计选择，不是省事。如果错误信息能区分「被限制」和「不存在」，模型就把 restriction 当成一张地图，一路试过去，把部署里藏了哪些能力摸出来。代价也很实在：排障变难。看到 `UNKNOWN_TOOL` 的调用方没法自己判断是名字错了、插件没加载，还是被策略挡了，只能去翻部署配置。

## 第四步：把校验和权限放进瀑布里

cookbook 对这件事的建议是一句话：尽量不要把部署策略内建到工具里，用 `tools/pre-execute`。仓库的示例插件长这样：

```ts
// docs/cookbook/extension-cookbook.md（节选）
export function apply(ctx: Context) {
  ctx.on('tools/pre-execute', async (exec, next): Promise<PreToolDecision> => {
    if (!(await isAllowed(exec))) {
      return { kind: 'deny', reason: 'Denied by policy.' }
    }
    return next()
  })
}
```

套到 `save_note` 上，就是第二步里那两条 schema 表达不了的规则：

```ts
// 教程代码：scratch-plugin/src/note-policy.ts
import type { Context } from '@deepseek-ai/cordis'
import type { PreToolDecision } from '@deepseek-ai/dsh-tools'

export const name = 'note-policy'

const MAX_BODY = 8000
const MAX_TAGS = 5

export function apply(ctx: Context) {
  ctx.on('tools/pre-execute', async (exec, next): Promise<PreToolDecision> => {
    if (exec.name !== 'save_note') return next()
    const args = exec.arguments as { body: string; tags?: string[] }
    if (args.body.length > MAX_BODY) {
      return {
        kind: 'deny',
        reason: `note body is ${args.body.length} chars; the limit is ${MAX_BODY}.`,
        info: { name: 'NoteQuotaError', code: 'NOTE_TOO_LONG' },
      }
    }
    if ((args.tags?.length ?? 0) > MAX_TAGS) {
      return {
        kind: 'deny',
        reason: `at most ${MAX_TAGS} tags.`,
        info: { name: 'NoteQuotaError', code: 'TOO_MANY_TAGS' },
      }
    }
    return next()
  })
}
```

同样的检查也能写在 `execute` 开头，两种写法都能拒绝，差别在五处。

能在 dispatch 之前拒。deny 之后工具体一行没执行，磁盘、网络、子进程都碰不到。写在 `execute` 里虽然也在副作用之前，但调用已进入执行阶段，`tool/call` 记了，wrapper 也包上了。

能被统一管理。策略插件挂一次对全站生效；写在 body 里就得每个工具各写一遍。仓库里限额、审批、沙箱边界能一处配置，靠的就是这个位置。

能接审批。瀑布可以返回 `ask`，交给审批服务做一次性确认，只有 `allowed-once` 才继续，其余算拒绝。工具体里没有这条通道，自己弹窗只会绕开审计。

不能被后续监听器翻案。pre-execute 之后还有一层 `ctx.tools.guard()`，它只能收紧不能放宽：返回一个拒绝理由就是终局，后面的监听器没法把拒绝改回允许。这两层一起构成了「策略可扩展，但最终判决单调」。

也有代价。瀑布里拿到的是 `unknown`，没有类型；参数已经快照、冻结、记进日志，不允许改。界面显示的和实际跑的参数必须一致，否则日志、审计、卡片三边对不上。所以瀑布适合判断，不适合清洗。

拒绝之后模型看到什么？流水线把理由包成 `Error: note body is 12000 chars; the limit is 8000.`，`isError` 为真。`info` 里的 `NoteQuotaError` 和 `NOTE_TOO_LONG` 只进结构化错误身份，不进模型可见的内容。

![同一个检查放在两处：瀑布里能早拒、能统一管理，工具体里只能自己管自己](images/05-hands-on-add-a-tool/fig-3.png)

*图 3：在瀑布里校验，拒绝发生在分发之前，副作用为零；写在工具体里，检查只能覆盖这一个工具。*

## 第五步：给它一张卡片

到这一步，工具能跑、能被拦，界面上还是一行「工具调用」。补上呈现需要两个纯函数。

界面这块最像装饰，其实它决定了用户能不能一眼看出这次调用干了什么。一个只有名字的调用，和一张标着目标路径的卡片，读起来是两回事。

真实例子来自 `write`：

```ts
// packages/fs/tool-fs/src/write.ts（节选）
presentCall(args): DiffCallView {
  return {
    card: 'diff',
    title: `Write ${args.file_path}`,
    diffs: [{ path: args.file_path, oldText: null, newText: args.content }],
    locations: [{ path: args.file_path }],
  }
},
```

返回的是一个带 `card` 判别字段的渲染意图：待定状态有 `generic`、`terminal`、`diff`，完成状态还多了 `read`、`search`、`web`。写文件的场景，用 `diff`：

```ts
// 教程代码
presentCall(args) {
  const path = notePath(args.title)
  return {
    card: 'diff',
    title: `Save note ${path}`,
    diffs: [{ path, oldText: null, newText: args.body }],
    locations: [{ path }],
  }
},
presentResult(args, result) {
  if (result.isError) return undefined
  return { card: 'generic', title: `Saved ${notePath(args.title)}`, content: result.content }
},
```

`oldText: null` 不是偷懒。这两个方法不只在实时流里跑，回放会话日志时也会跑，所以必须是 args 和结果的纯函数：不能读盘、不能读时钟、不能看会话状态。呈现器手里根本没有旧文件内容，写 `null` 是唯一诚实的选择。`write` 的完成态卡片另走一条路：`presentationMeta` 把应用后的 hunk 投影成可序列化的 JSON，落在 `tool/result` 的 `meta` 上，回放时读 `meta` 就能复原。

所以模型看到的和用户看到的，是两件不同的事。模型看到的是 schema 里的名字、描述、参数；用户看到的是卡片。两者都挂在同一个 `ToolDefinition` 上，但走两条完全不同的通道，`projectToolSchema()` 的白名单保证呈现回调永远不上线路。

还有一层：内置的 Web 客户端不吃 `presentCall` 和 `presentResult`，它按 wire 工具名去 keyed slot 里找组件：

```ts
// packages/client/ui-skill/src/client/index.ts（节选）
ctx.slots.inject('tool.call.toolview', () => ctx.slots.register(
  { name: 'tool.call.toolview', key: 'skill', locale: NS },
  SkillRow,
))
```

没注册的工具用通用卡片兜底。「给一张卡片」在 Host 侧和 Client 侧是两小步，认的是同一个工具名。

## 第六步：让它带副作用并落盘

前面几步都停在内存里。真正写文件时，最省事的写法是 `node:fs` 直接 `writeFile`，但那会绕开整个文件子系统：沙箱看不见这次写，版本守卫也没机会介入。DeepSeek Harness 的写法是先解析目标，再过意图门，然后交给 provider：

```ts
// 教程代码：execute 里
async execute(args, exec) {
  const input = parseNoteArgs(args)          // 归一化标题；slug 为空则抛错
  const target = await ctx.fs.resolve(input.path, { signal: exec.signal })
  const intent = await ctx.waterfall('fs/write-intent', target, exec, () => undefined)
  const outcome = await ctx.fs.writeText(target, input.text, intent, exec.signal)
  return { path: target.displayPath, operation: outcome.operation }
}
```

`parseNoteArgs` 补上 schema 表达不了的那部分：标题去掉空白后算出来的 slug 为空就抛 `ToolArgsError`，错误码 `INVALID_ARGS`；`tags` 拼成正文末尾一行。这类「非空字符串」检查文档里点名要求自己写。

`fs/write-intent` 是个单槽决策 waterfall。工具分发时带一个返回 `undefined` 的默认 thunk，第一个返回 intent 的监听器就独占这次决策，`undefined` 意味着裸提供方的无条件写。仓库自带的策略插件 `dsh-fs-observation-policy` 就挂在这个槽上：

```ts
// packages/fs/fs-observation-policy/src/index.ts（节选）
writeIntent(target: FsTarget, actor: object | undefined): FsWriteIntent {
  const owner = this.owner(actor)
  const prior = owner ? this.get(owner, target.targetKey) : undefined
  return prior?.kind === 'present'
    ? { kind: 'replaceIfVersion', version: prior.version }
    : { kind: 'createIfAbsent' }
}
```

看这段就明白先读后写怎么落地。它按「会话」和「目标」两个键记住每一次权威的读或存在确认，写入时据此给出守卫：见过就说「按我看过的那个版本替换」，没见过就说「只在不存在时创建」。比较和执行在 provider 的 `writeText` 里，是原子的。

有个容易误会的地方：这个插件默认没开。`docs/tool-catalog.md` 说随发行版交付的组合把这一行保持禁用，所以 `write` 默认无条件覆盖，除非部署显式启用。`save_note` 同理：没人挂策略插件，`intent` 就是 `undefined`。门装好了，是否上锁由部署决定。

一次调用里，事件什么时候记？

`tool/call` 在分发之前记，字段是 `turn`、`step`、`callId`、`name`、`arguments`。注意 `arguments` 是模型发来的原始 JSON 字符串，不是解析后的对象。`tool/result` 在归一化之后记，一条模型面向的 `message`，可选的结构化 `error`，可选的 `meta`。

这里有个刻意的不对称：规范值不进日志。`execute` 返回的 `{ path, operation }` 是执行期内的东西，循环只持久化 `content`、`error` 和 `meta`。回放能复原卡片和模型看到的文本，复原不了当时的中间值。原因和会话那篇讲的是同一条：模型看得见的必须被记下来，模型看不见的不必占日志体积。

工具还可以写自己的事件。`todo_write` 就是这么做的：

```ts
// packages/todo/tool-todo/src/index.ts（节选）
exec.agent.session.append('todo/write', { todos })
```

这行让待办清单成了会话日志的一部分，界面从事件渲染，回放和分叉都自动一致。`save_note` 不需要额外事件：一次写文件已经有 `tool/call` 和 `tool/result` 两条会话事件，中间还有 `fs/write-intent` 这道门。

## 定义工具前该问的六个问题

1. 幂等吗？同样的参数跑两次，结果一样吗？`save_note` 是幂等的，标题相同就落到同一个文件。不幂等的工具，重试要自带幂等键，或者干脆声明成不可重试。

2. 会改文件吗？会改就通过 `ctx.fs` 走意图门，不要绕过 provider 直接调 `node:fs`。绕过去的代价是沙箱、版本守卫、观察记录一起失效。

3. 要不要审批？要就在 pre-execute 返回 `ask`，别在工具体里自己弹确认。前者的授权结果有审计，后者没有。

4. 串行还是可并行？`isConcurrencySafe` 只认显式的 `true`，不写、抛异常、返回别的值，一律按独占处理。写共享状态、改文件、发消息的工具，让它保持独占。

5. 失败怎么回报？预期内的失败抛带稳定 `code` 的 `HarnessError` 子类，参数问题用 `ToolArgsError`。只有抛 `HarnessError` 的情况能保住 `error.name` 和 `error.code`，其余错误到了模型那里只剩一句话。

6. 输出多大？越界的结果会一直占着上下文。截断要在工具自己身上做，并且把「截断了」和「总数」一起报出来，别让界面把残缺结果当完整。

这六个问题的答案会直接改写定义：`timeoutMs` 要不要写（它只是声明，真正执行截止时间要挂 timeout 包装器），`presentCall` 返回哪种卡片，restriction 要不要动手，都从这里出来。

![六个问题对应定义里六个位置](images/05-hands-on-add-a-tool/fig-4.png)

*图 4：清单不是检查表，是六个会改代码的决定。*

## 收尾

回头看那三件事。schema 决定模型会不会调、怎么填；restriction 决定哪个 agent 看得见；presentation 决定用户看到什么。它们挂在同一个 `ToolDefinition` 上，投影到三个消费者：模型、作用域、界面。在 DeepSeek Harness 里，把三者隔开的是 seam（接缝）：工具不认识模型，也不认识界面，只认识 `ctx` 和 `exec`。

下一篇《[接缝：换一个提供者，为什么能换掉整个产品](../dsh-seams/01-capability-seams.md)》，把眼光挪到能力：一个工具背后的文件系统、沙箱、模型，凭什么能被整个替换掉。
