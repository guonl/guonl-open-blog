# DeepSeek Harness 的模型接入层：Message、StreamChunk 与适配器契约

![一条提供方响应穿过适配器变成内容块，再被写进会话日志](images/02-llm-layer/cover.png)

*2026-12-01 · 外延能力：MCP、模型与扩展*

## 想接一个自己的模型端点

假设你手上有个自建推理端点，接口是 OpenAI 兼容的。你想让 agent 用上它，于是打开 agent loop 的源码，准备找那个 `if (provider === 'deepseek')` 的分支。

翻了几百行，一个也没有。循环里没有提供方的名字，没有 URL，没有 JSON 字段名。它只认两样东西：一个 `GenerateOptions`，和一段 `AsyncIterable<StreamChunk>`。谁把这两样东西对上，谁就是提供方。

这个分界线是这套架构里最值钱的一处设计。它换来的东西很具体：接一个新提供方，你写一个适配器类，实现一个 `stream()` 方法，注册两个路由名，收工。循环、重试、计量、压缩、UI 全都不用动，因为它们看到的是同一套词汇。

代价藏在另一头。适配器必须自己把提供方的每一个怪癖翻译干净：参数要序列化成字符串还是对象，缓存 token 怎么从总数里扣出来，被截断的工具调用算不算有效结果，出错是抛异常还是发一个终止分片。这些没人替你。

这篇讲 DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写）`packages/llm` 这一组包的接缝：词汇是什么，流怎么拼，契约里哪几条不能商量，以及一次模型请求从发出到落进会话日志的全过程。

基于仓库当前的 developer preview 版本，接口会变。代码片段都标了文件路径，以你手上的版本为准。

## 换一个提供方，动的是最外面一层

先把结论放前面，因为它在源码里能逐条对上。

| 换提供方要碰的 | 位置 | 性质 |
| --- | --- | --- |
| 一个 `LlmAdapter` 子类，至少实现 `stream()` | 你自己的包 | 实现 |
| 一个注册调用 `ctx.llm.registerAdapter(['你的路由'], adapter)` | 你的插件 `apply()` | 实现 |
| 消息、内容块、流式分片、结束原因、失败类型 | `packages/llm/llm/src` | 契约，不要改 |
| 组装算法 `BlockAssembler` | `packages/llm/llm/src/assembler.ts` | 契约，不要重写 |
| 重试策略的形状与执行位置 | `packages/llm/llm/src/retry-policy.ts`、`llm-retry` | 契约，只填值 |
| 请求头与应用归属 | `packages/llm/llm/src/attribution.ts` | 契约，必须发 |

真正的分界是：**词汇归核心，协议归适配器**。这句话在 `dsh-llm` 的包 README 里写成了设计原则：逻辑约定是提供方无关的，适配器拥有协议。

注册是原子的。`registerAdapter()` 发现路由已经被别的适配器占了，会整体失败，不会留下半个注册。路由集合还能整体替换，`AdapterRegistrationHandle.replace()` 先完整校验候选集合，再在一个同步段里换掉，所以没有请求能观察到中间的空洞。设置页改路由、热更新换插件，用的都是这条路径。

![契约与实现的边界：核心定义词汇，适配器只翻译协议](images/02-llm-layer/fig-1.png)

*图 1：边界左边是契约，谁都不许改；边界右边是实现，随便你怎么写。*

## 词汇：一条消息是一串类型化的块

模型对话在 `packages/llm/llm/src/message.ts` 里只有五个角色：`system`、`developer`、`user`、`assistant`、`tool`。`MessageRoleMap` 是封闭的，注释写明原因：每一个模型可见的角色都必须有对应的会话事件和适配器投影。

一条消息的内容是块数组，块按 `type` 合并扩展：

```ts
// packages/llm/llm/src/types.ts
export interface ContentBlockMap {
  'text': TextBlock
  'reasoning': ReasoningBlock
  'image': ImageBlock
  'file': FileBlock
  'tool-call': ToolCallBlock
  'tool-addition': ToolAdditionBlock
  'tool-removal': ToolRemovalBlock
}
```

七个块各有各的约束。`ReasoningBlock` 是思考内容，和可见文本分开存，因为有的提供方要求把签名一起带回去。`ImageBlock` 里没有字节，只有一份附件引用，字节归附件服务。`FileBlock` 是原样文件，永远不到达提供方，请求组装会把它投影成一行句柄文本，说明文件名、大小和只读保存路径。`ToolCallBlock` 的 `arguments` 是原始 JSON 字符串，不是解析后的对象。

这一条规矩看着琐碎，实际是整个流式协议的基石之一。模型可能吐出半个 JSON，解析器无从下手，只有字符串能一边流一边攒。

工具结果不在块里。它是一等消息 `ToolResultMessage`，带 `toolCallId` 和可选的 `isError`。理由是工具结果有自己的来源、自己的身份，塞进内容块会丢掉这两样。

消息还带 `source`，回答"谁产生的"：`user`、`model`、`tool`、`system-prompt` 四种，同样合并扩展。assistant 消息的来源里多两样东西：生成它的 `provider` 和 `model`，以及可选的 `replayState`。后者是适配器私有的回放数据，harness 不读，只负责存和按位置裁剪。

## StreamChunk：一个刻意封闭的联合

适配器往外吐的是分片。分片类型在 `types.ts` 里是一个封闭的联合，不是映射表：

```ts
// packages/llm/llm/src/types.ts
export type StreamChunk =
  | { type: 'block-start'; index: number; blockType: ContentBlockType }
  | { type: 'text-delta'; index: number; text: string }
  | { type: 'reasoning-delta'; index: number; text: string }
  | { type: 'tool-call-delta'; index: number; id: ToolCallId; name?: string; argumentsDelta: string }
  | { type: 'block-end'; index: number; block: ContentBlock }
  | { type: 'usage'; usage: TokenUsage }
  | {
    type: 'finish'
    reason: FinishReason
    replayState?: ReplayEnvelope
  }
```

`index` 是做交错的钥匙。一次响应里可能同时有文本块和两个工具调用块，delta 交叉到达，靠 `index` 归位。`block-end` 携带组装好的完整块，消费方不需要自己再拼一遍。

封闭是刻意的。新增一种分片，所有对 `type` 做 `switch` 的消费方会在编译期报错，因为那些 switch 都以 `assertNever` 收尾。这比在运行时发现"某个新分片被静默忽略"要便宜得多。

两条顺序规矩写在 `StreamChunk` 的类型注释里：`usage` 必须在终止 `finish` 之前，`finish` 之后不许再有任何分片。这不是风格问题。把 usage 推迟到流末尾，尾部那种只带用量的分片就不会违反顺序。

## 组装：唯一一份 fold

分片到块的折叠只有一份实现，就是 `BlockAssembler`。循环一边把原始分片记下来，一边喂给它，结束后读 `blocks()`、`usage`、`finish`。

里面有一处判断要单独说：

```ts
// packages/llm/llm/src/assembler.ts（节选）
private assembled(): { blocks: ContentBlock[]; replay: ReplayEnvelope | undefined } {
  const all = this.order.map(index => this.assemble(this.mustGet(index), index))
  const kept = this.finish.kind === 'max-tokens'
    ? all.map(block => block.type !== 'tool-call')
    : undefined
  const blocks = kept === undefined ? all : all.filter((_, position) => kept[position])
  const envelope = this._replayState
  if (envelope?.blocks === undefined) return { blocks, replay: envelope }
  if (envelope.blocks.length !== all.length) return { blocks, replay: undefined }
  return {
    blocks,
    replay: kept === undefined || blocks.length === all.length
      ? envelope
      : { response: envelope.response, blocks: envelope.blocks.filter((_, position) => kept[position]) },
  }
}
```

`max-tokens` 结束意味着输出被截断。被截断的工具调用不能执行，因为参数可能只吐了一半，调了就是拿着半截的参数去改文件。所以它被整块丢掉。

丢掉之后跟着丢 replay 数据里的对应条目。这一手是整段代码的关键：内容和元数据共用同一个保留决定，`blocks()` 和 `replayState` 不可能对不上。否则存储的元数据会描述一份并不存在的内容，等下一次请求把 `replayState` 带回去，提供方看到的就是一段对不上的历史。

`interruptedBlocks()` 是另一条路径，取消时用。它只保留已经流出内容且非空白的文本块和推理块，工具调用一律不要，因为中断发生在派发之前，保留它就得伪造一个结果。

![三条 index 交错的流，交给同一个折叠函数，得到内容和元数据](images/02-llm-layer/fig-2.png)

*图 2：三条 index 交错到达，一个折叠函数决定留下什么，内容和 replay 元数据共用一个决定。*

## 落进会话的是组装结果

发出去的请求也不是临时拼的。`prepareRequest()` 先把这一步的模型选择固定下来，交给 `ctx.llm.prepareCall()` 拿到一份绑定到某一次适配器注册的句柄；`buildRequest()` 再按已记录的 `request/header` 算出这次的工具表和调用配置，再把整份 `GenerateOptions` 深度冻结。冻结的道理和系统提示词的装配一样（[《系统提示词不是一段字符串》](../dsh-core/03-system-prompt-assembly.md)）：循环构建的请求必须是会话日志的纯函数，监听者只能读，不能改。

一次模型调用在 `packages/core/agent-loop/src/agent.ts` 里长这样：

```ts
// packages/core/agent-loop/src/agent.ts（节选）
const stream = preparedCall?.stream(request) ?? this.loopCtx.llm.stream(request)
signal.throwIfAborted()
live.start()
started = true
for await (const chunk of stream) {
  signal.throwIfAborted()
  live.push(chunk)
}
```

`live.push(chunk)` 做两件事：喂给 `BlockAssembler`，同时交给 `AssistantStreamAccumulator` 生成带时间戳的紧凑记录。原始分片在这里被记下来，不是等组装完再补记。

结束之后写日志：

```ts
// packages/core/agent-loop/src/agent.ts（节选）
const message = createAssistantMessage({
  content: live.blocks(),
  source: {
    provider: request.provider,
    model: request.model,
    ...live.replayState !== undefined ? { replayState: live.replayState } : {},
  },
})
live.settle(
  'assistant/message',
  () => this.session.append('assistant/message', {
    turn,
    step,
    message,
    ...live.usage === undefined ? {} : { usage: live.usage },
    stream: live.stream,
  }, { surfaceOp: 'append' }).seq,
)
```

一次事件里带齐四样东西：组装好的消息、用量、回放数据和紧凑流。会话是唯一真相，说的就是这里：模型看得见的必须被记下来，这条事件就是「被记下来」的执行点（[《模型看得见的，必须被记下来》](../dsh-core/01-session-is-the-truth.md)）。模型这次看到了什么、产生了什么，全部可以从这条事件重建，不需要再问提供方要一遍。

失败也不留白。流以 `error` 或 `aborted` 结束时，先提交 `assistant/attempt`，把失败前收到的分片照样记下来，然后才进错误处理。成功有 `assistant/message`，失败有 `assistant/attempt`，两种都不会出现"日志里这一段时间是空的"。

## 契约里几条不好商量的

适配器约定有几条写在 `docs/subsystems/llm-streaming.zh.md` 里，每条都能对应到一个真实故障。

usage 在 finish 之前，finish 之后不再有分片。反例是尾部只带用量的分片，它会让"流已结束"和"还有数据"同时成立，消费方只能靠时序猜。

工具参数全程保持原始 JSON 字符串。如果提供方的 SDK 给你的是已解析对象，你在 `block-end` 时自己重新序列化。同一条词表里，pi-ai 适配器的文件头注释就写了这个差异：pi-ai 的工具参数是解析后的对象，harness 保留原始 JSON 表示。

一次适配器调用就是一次提供方尝试。适配器禁用库内重试。这条最容易违反，因为多数 SDK 默认会重试，而重试会破坏"持久日志能重建请求"这件事：日志里只有一条请求，实际发出去三次。

错误有两条路径，共用一个 `LlmFailure` 类型：从 `stream()` 里抛，或者以 `finish { kind: 'error', failure }` 结束。后面的做法是给那些没法在流中途抛异常的适配器留的。两种情况最终都变成终止分片，调用方的处理路径只有一条。

空闲超时在传输层，两个远程适配器的 `streamIdleTimeoutMs` 默认五分钟。watchdog 只在 iterator 的 `next()` 还没完成时启动，整个请求用同一个稳定信号，自身到期映射成 `TIMEOUT`，调用方更早的中止保留为 `ABORTED`。

上下文溢出一个规范 code，`CONTEXT_WINDOW_EXCEEDED`。空 completion 也算错误，不是成功。两个适配器都把没有任何内容块的 `stop` 映射成带 `EMPTY_RESPONSE` 的终止失败，而 `EMPTY_RESPONSE` 默认在可重试集合里。

这几条合起来是一句话：适配器只负责翻译，判断留给上层。哪次失败可以重试、哪次该压缩、哪次该报给用户，都不该由适配器临时决定。

## 两个提供方，两种 wire，一套词汇

仓库里交付了两个适配器，结构完全不同。

`llm-deepseek` 是直连。它自己序列化 Messages 请求，自己解析 SSE，自己把提供方事件翻译成 `StreamChunk`：

```ts
// packages/llm/llm-deepseek/src/translate.ts（节选）
case 'tool_use':
  content = { type: 'tool-call', id: brandString<ToolCallId>(string(native.id)), name: string(native.name), arguments: JSON.stringify(object(native.input)) }
  if (!content.id || !content.name) return malformed('empty tool identity')
  replay = { type: 'tool-call' }
  break
```

盯住 `JSON.stringify(object(native.input))` 这一句。上游给的是对象，这里立刻转回字符串，因为契约要求字符串。翻译的活儿就是这种细碎的活儿。

`llm-pi-ai` 是库驱动。它把请求交给 pi-ai，再把 pi-ai 的事件翻译过来：

```ts
// packages/llm/llm-pi-ai/src/stream.ts
export function mapUsage(usage: PiUsage): TokenUsage {
  return {
    inputTokens: usage.input,
    outputTokens: usage.output,
    totalTokens: usage.totalTokens,
    ...usage.cacheRead > 0 ? { cacheReadTokens: usage.cacheRead } : {},
    ...usage.cacheWrite > 0 ? { cacheWriteTokens: usage.cacheWrite } : {},
  }
}
```

两个适配器的差别全在 wire 那一侧：一个直连 HTTP 自己解析 SSE，一个把请求交给库。词汇、契约、消费方都一样。同一份组合里两个都能挂，因为路由名不冲突。

pi-ai 那边的错误分类是一段正则匹配，文件里留了长长的注释解释为什么：pi-ai 把捕获的异常拍平成 `message`，原始 `Error` 和 `cause` 链在到达适配器之前就丢了，所以只能对着文本猜 HTTP 状态。这段代码不好看，但它是被上游限制逼出来的。这大概就是"适配器拥有协议"的另一面：谁离 wire 最近，谁承受 wire 的全部噪音。

![两个适配器，两种 wire，一套词汇](images/02-llm-layer/fig-3.png)

*图 3：左边直连，右边走库，出口是同一份分片协议。*

## 重试在步边界，不在流里

在 DeepSeek Harness 里，`llm-retry` 是个无配置的函数插件。它不包装 `ctx.llm.stream()`，而是挂在 `agent/request-error` 这个 waterfall 上。

位置的选择有明确理由：原始流没法持久地区分"哪些分片已经发出去了"。重跑一个流，你不知道上一次进行到哪，结果是重复的文本块或者丢掉半个工具调用。而 agent 的一个 step 是持久边界，重跑整个 step 是安全的，因为它的输入全部来自日志。

它的执行顺序是一句口诀：先持久，后等待。任何定时器启动之前，重试已经作为 `llm/retry` 事件写进会话；等待结束、真正重跑之前再写 `llm/retry-started`。进程在那段等待里被杀掉，恢复出来的历史里有一条可见的待办重试，而不是一段空白。

策略在适配器那一侧配。`normal` 模式有界，默认对 `EMPTY_RESPONSE`、`INVALID_TOOL_ARGUMENTS`、`RATE_LIMIT`、`SERVER`、`TIMEOUT`、`TRANSPORT` 最多重试五次，退避从 500 毫秒到 10 秒带抖动。`always` 模式先问下游要不要恢复，然后不设上限。提供方给出的 `Retry-After` 在策略边界内会替换本地退避。

直接调 `ctx.llm.stream()` 的消费方不受这套影响，仍然只尝试一次。这不是遗漏：能重试的前提是重试动作本身可持久，绕过 agent loop 的调用方没有这个前提。

## 从日志里量压力

`token-meter` 提供了 `ctx.tokenMeter`。它不做模型调用，只回放持久日志，所以结果确定、可复现，压缩决策和界面占用条读到的是同一个数。

`measure(session)` 给出 `totalTokens`、`surfaceTokens` 和逐节点的 `nodes`；`contextPressure(session)` 同步读提供方报告的最新提示词规模和模型容量；`contextBreakdown` 拆成 `systemTokens`、`toolsTokens`、`messageTokens`。

数字有两套来源，混起来会出事。文本部分用固定启发式规则，四字符一个 token。图片部分只有在适配器声明了 `imageRequestPricing` 时才用提供方的视觉计价，`ctx.llm.imageRequestPricing(provider, model)` 同步解析。已成功的调用可以用提供方报的 usage 当锚点，条件很严：请求 envelope 必须完全一致，而且总量不能低于完整路由估算。

固定启发式规则会低估 CJK 文本和 JSON schema，包 README 把这条写成了明确的自我限定：构成数字是近似，不要当账单看。这个自我限定有必要，因为四字符一 token 在中文上错得很稳定。

## 模型看不见的那些字段

`deepseek-llm-api-extensions` 是给官方 DeepSeek 请求加顶层字段和请求头的注册表。贡献插件调 `register(field, provider)` 认领一个字段，适配器序列化完基础请求后调 `prepare(request)`，HTTP 之前把返回的字段合并进去。

它有两个设计细节可以抄。第一，`prepare()` 返回的是 `{ fields, accept }`，`accept()` 只在 2xx 之后运行。贡献方因此可以记"送达成功"，而不会把一次传输失败或者提供方拒绝当成接受。

第二，某个贡献方准备时抛错，注册表只省略它那一个字段，其他字段照常返回，并且只记录该字段的首次失败。一个插件写坏了不该让整个模型请求失败。

头这边同理：`registerHeader(name, provider)` 认领的必须是 `x-deepseek-harness-` 开头的名字，值不是可打印 ASCII 就这一次省略，不会让请求挂掉。仓库里用这条缝挂了子代理归因头。

这些字段和头都不进模型上下文，也不改变请求前缀，对缓存没有影响。它们是元数据，不是提示词。

![三个下游消费者读同一批事实](images/02-llm-layer/fig-4.png)

*图 4：重试读失败事实，计量读持久日志，扩展读请求本身，谁也不改词汇。*

## 收束

回到开头的假设。接一个自建端点，你要写的就是一个类：把 `GenerateOptions` 翻译成你端点的请求，把你的响应翻译成七个分片，然后在 `block-end` 里给出完整块。剩下的都由契约兜住。

这套设计能成立，靠的是三方都守规矩。适配器不发明语义的猜测，只翻译协议；核心不改词汇，只定义词汇和折叠算法；下游只读事实，不试图从流里推断状态。

代价也很清楚：所有提供方特有的脏活都被推到最外面一层，而且推得很彻底。截断的工具调用、被拍平的异常、折叠进总数的缓存 token、只有旧版通知的会话失效，全都要在适配器里处理干净。写适配器不难，写对一个适配器需要你把那个提供方的文档读两遍。

模型这一层往下还有一层。工具从哪来、MCP 服务器怎么变成工具，是上一篇的内容：[《DeepSeek Harness 怎么接 MCP：外部服务器怎样变成模型手里的工具》](01-mcp-in-dsh.md)。再往前是 agent 自己写代码扩展自己：[《让 agent 自己写插件：DeepSeek Harness 的运行期扩展》](03-extensions.md)。
