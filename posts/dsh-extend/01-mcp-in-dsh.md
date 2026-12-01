# DeepSeek Harness 怎么接 MCP：外部服务器怎样变成模型手里的工具

![一张配置卡片经过连接、发现、命名三步，最终变成模型工具表里的一行](images/01-mcp-in-dsh/cover.png)

*2026-12-01 · 外延能力：MCP、模型与扩展*

## 两行配置之后

你在组合文件里加了两行：一个 `serverName`，一条 `npx` 命令。重启之后，模型的工具表里多了一个叫 `mcp__github__create_issue` 的东西，有描述，有参数 schema，调用完还能拿到返回值。

看起来像转发。模型调工具，harness 把参数递给外面那个进程，再把结果搬回来。中间加一层胶水，谁都会写。

实际发生的事情比转发多好几步。那个工具能出现在工具表里，是因为它被注册进了 `ctx.tools`，和 `bash`、`read` 待在同一张表里。取消、权限检查、结果记录、进历史、被压缩，一条都不少。外部服务器没有被当成特例代理，它被翻译成了一个原生工具。

还可以再往前看一步。如果那台服务器在握手时返回了一段 instructions，那段文字会变成系统提示词里的一个具名分段，位置由一个叫 `MCP_SERVERS` 的编号决定。服务器作者写的"调我之前先做这些"，就这样进了模型的认知范围。

这一篇拆的是 DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写）`packages/mcp` 这一组包：一台外部服务器从配置到变成模型手里的工具，中间过哪几道手，哪一步归官方 SDK，哪一步归 harness 自己。

基于仓库当前的 developer preview 版本，接口会变。代码片段都标了文件路径。

## 一行配置到模型工具，中间有四步

插件拿到配置之后，第一件事不是注册工具，是先连上、先发现。`apply()` 末尾那句把插件激活卡在初次连接和初次工具同步之后：

```ts
// packages/mcp/mcp-client/src/index.ts（节选）
ctx.effect(() => dispose, 'mcp-client.connection')
registerServerContext(ctx, config.serverName, connection)

// Block plugin activation on the initial connection + tool discovery so
// Cordis consumers observe the tools immediately after the fiber activates.
const outcome = await connection.ready
if (outcome.error !== undefined && config.failOnStartupError) {
  throw new Error(`mcp-client(${config.serverName}): initial connection or tool synchronization failed`, { cause: outcome.error })
}
```

注释说的是一件很实在的事：Cordis 的消费方要在这根 fiber 激活之后立刻看见工具。所以激活必须等发现完成，否则"插件已加载但没有工具"这个中间态会漏给下游。

反过来，`failOnStartupError` 默认是 `false`。初始连接失败时 harness 照常启动，只是那台服务器的工具不出现，日志里留一条错误。这个默认值是有意的：一台会崩的记忆服务器不该把整个 agent 拖住。要严格，就在那条配置上把它打开。

四步是：按 `transport` 起一条连接（`stdio` 起子进程，`streamable-http` 连端点），让官方 SDK 完成协商和 `tools/list` 发现，把每个上游工具翻译成一个 `ToolDefinition`，然后注册进 `ctx.tools`。

![传输、协商与发现、翻译、注册四步链路，两条传输在第一步分叉](images/01-mcp-in-dsh/fig-1.png)

*图 1：四步里只有第一步按传输方式分叉，后面三步完全共用。*

## 四个包，各管一段

`packages/mcp` 里四个包，职责按"一台"和"一群"切开。

| 包 | 服务键 | 管什么 |
| --- | --- | --- |
| `mcp-client` | 不发布共享服务 | 一台服务器一个实例：连接、工具、指令、资源操作 |
| `mcp-client` 宿主 | `ctx.mcpClientHost` | 供管理器类插件校验、挂载、探测、授权服务器 |
| `mcp-manager` | `ctx.mcpManager` | 设置驱动的实例编队：运行时增改启停删、状态、重启、探测 |
| `mcp-resources` | `ctx.mcpResources` | 三支共享工具，按显式服务器名发现与读取资源 |
| `mcp-account` | `ctx.mcpAccounts` | 把连接器的 OAuth 账号注册到插件页 |

最容易被写错的是第一行那个"不发布共享服务"。`mcp-client` 故意没有 `ctx.mcp`，因为它的粒度就是一台服务器，而"所有 MCP"不是一个能被注入的东西。需要全局视角的插件去建 `McpClientHost`，这是它接触 `mcp-client` 的唯一途径：宿主挂载的实例跑在那个插件的 fiber 下，跟着它一起结束。

`mcp-resources` 是另一条思路。三支工具（`list_mcp_resources`、`list_mcp_resource_templates`、`read_mcp_resource`）由服务拥有，而不是由某一台服务器的连接拥有。道理很直接：连接断了，工具不该跟着消失，否则模型的工具表会因为一台服务器抖动而变两次。

## 名字是一次翻译

模型的工具表里没有命名空间这个概念，只有一堆扁平的名字。外部服务器的原始工具名叫 `create_issue`，两台服务器都叫 `search` 的时候就会撞。

`publicToolName()` 就是这次翻译：

```ts
// packages/mcp/mcp-client/src/tools.ts
export function publicToolName(serverName: string, rawName: string): string {
  const joined = `mcp__${serverName}__${rawName}`
  const normalized = joined.replace(INVALID_NAME_CHARS, '_')
  if (normalized === joined && normalized.length <= MAX_PUBLIC_NAME_LENGTH) return normalized
  const hash = createHash('sha256').update(`${serverName}\0${rawName}`).digest('hex').slice(0, HASH_LENGTH)
  return `${normalized.slice(0, MAX_PUBLIC_NAME_LENGTH - HASH_LENGTH - 1)}_${hash}`
}
```

三个常量各自有出处：`MAX_PUBLIC_NAME_LENGTH` 是 64，注释写明这是 DeepSeek 的函数名约定，属于协议常量而不是配置项；`INVALID_NAME_CHARS` 把 `[A-Za-z0-9_-]` 以外的字符换成下划线；`HASH_LENGTH` 是 12，取自 `(serverName, rawName)` 的 SHA-256 前 12 位十六进制。

有损规范化之后还要补一段哈希，是为了让两个不同的来源永远不会折叠成同一个名字。名字撞了会怎样？模型以为它在调 A，实际调到了 B。这种错误不会报错，只会安静地做错事。

原始名字只在一个地方出现：`tools/call` 的线上请求。公开名字绝不会发给服务器，也绝不会被反解回原始名字。这条规矩把"模型看到的"和"协议要的"隔开了，两边各改各的不会互相牵扯。

这样做的回报在重启和热更新时才显出来。服务器的名字不变，公开工具名就是同一个字符串，会话历史里的 `tool-call` 记录和权限规则都还认得它。名字要是每次加载都换一个，历史和规则会一起失效。

## 换代要么整代，要么没有

工具列表会变。服务器升级、重连、拿到新的 `tools/list` 通知，都会触发重新同步。

`syncTools()` 把同步切成两段：先把整代取回来，全部成功之后才销毁旧的、注册新的。

```ts
// packages/mcp/mcp-client/src/status.ts（节选）
register(ctx: Context, definition: ToolDefinition): () => void {
  const registrations = this.registrations
  return ctx.effect(function* () {
    yield ctx.tools.register(definition)
    // ...
  }, 'mcp-client: tool registration')
}
```

这一行 `yield ctx.tools.register(definition)` 是整条链路的关键。MCP 工具进的就是普通工具注册表，没有第二套执行路径。

同步本身是原子的。取列表失败，上一代原地不动；注册时撞上别人的 `mcp__<serverName>__` 命名空间，整个尝试中的世代回滚，一台工具都不留，然后关掉这条连接走重连。所以模型看到的永远是完整的一代或者没有，不会出现"这个服务器只出来一半工具"。

上过插件的人知道半代有多难查。模型看到 A 没有 B，会合理地推断 B 不存在，然后用 A 拼一个错的方案出来。宁可全无，不要残缺。

![两阶段换代：取整代成功才交换，失败保留上一代，冲突回滚](images/01-mcp-in-dsh/fig-2.png)

*图 2：上半是命名翻译，下半是两阶段换代——`fetch` 阶段失败保留旧代，`swap` 阶段冲突回滚新代，中间没有第三种状态。*

## 结果不是一段字符串

工具返回什么，决定了模型能学到什么。

桥接层对同一个结果做了三重处理。规范值保留完整的 MCP JSON 块，给程序化调用方和 PTC 模式用。模型可见的文本从这些块投影出来：文本块直接拼接，资源链接变成"名字加 URI"的一行，音频和嵌入资源变成一句明确的说明，图片走附件系统。

图片这条路有条件。只有当前模型声明了图像输入、附件服务在位、字节能被解码校验，图片才被存成持久附件，并以图片块的形式进对话。任何一环不成立，图片变成一句诊断文本，说明为什么没进来。原始 base64 只存在于这次执行的局部值里，不会复制进会话事件。

错误也有讲究。服务器返回 `isError`，桥接层不是把错误文本当成功结果塞回去，而是抛出 `McpToolError`，code 是 `MCP_TOOL_ERROR`。请求本身失败则分得更细：`MCP_CONNECTION_CLOSED` 和 `MCP_TIMEOUT` 表示结果未知，`MCP_SERVER_UNAVAILABLE` 表示这次调用没执行，`MCP_INVALID_RESULT` 表示返回值违反了声明的 schema。

"结果未知"和"没执行"必须分开。前者可以谨慎重试，后者重试会重复副作用。把这两种混成一个 `failed` 的桥接层，调用方永远不知道该不该再试一次。

模型不会看到虚假的成功。服务器报错，这次工具调用就明确失败，它可以在下一轮改参数。

## 指令走的是系统提示词

服务器握手时能返回一段 instructions，写的是"用我之前先读 README"这类话。这段话不占工具描述的位置，它变成系统提示词的一个分段：

```ts
// packages/mcp/mcp-client/src/server-context.ts（节选）
ctx.inject(['systemPrompt'], (inner) => {
  const superseded = `The earlier instructions supplied by MCP server ${JSON.stringify(server)} no longer apply.`
  inner.systemPrompt.section({
    name: `mcp:${server}`,
    order: inner.systemPrompt.getSectionOrder('MCP_SERVERS'),
    interpolate: false,
    text: () => connection.instructions(),
    replacement: superseded,
    retirement: superseded,
  })
})
```

四个字段各有原因。`name` 用 `mcp:<server>` 的形态，一台服务器一个分段，卸载一台不影响另一台。`order` 从 `SECTION_ORDERS` 里取 `MCP_SERVERS`，那张表里它排在 3100，落在工具分段之后、仓库说明之前。`interpolate: false` 表示这段文字里的花括号一律当字面量，服务器作者写的模板语法不会被装配器吃掉。

`text` 是一个函数而不是字符串。装配时才求值，所以重连换了服务器、指令变了，下一次装配拿到的是新的。

`replacement` 和 `retirement` 是两条通知文本。指令变了，会话里追加一条"以前那份不再适用"；连接没了，同样一条。这跟 `packages/core/system-prompt` 的规则对得上（[《系统提示词不是一段字符串》](../dsh-core/03-system-prompt-assembly.md)）：分段的生命周期由装配记录，模型看到的每一句都有对应的 `system/message`，压缩之前它一直在历史里。

花括号还有一个连带的好处。指令保持字面，装配器就不会替服务器做它没打算做的替换。

![两条出口：工具结果进工具历史，服务器指令进系统提示词分段](images/01-mcp-in-dsh/fig-3.png)

*图 3：同一台服务器，两条完全不同的出口，一条进工具历史，一条进系统提示词。*

## 作用域决定谁看得见

在 DeepSeek Harness 里，服务器配置写在哪个 scope，工具就只出现在那个 scope 的 agent 手里。这不是过滤，是注册的位置本身。

资源工具把这件事写在了派发之前：

```ts
// packages/mcp/mcp-resources/src/index.ts（节选）
private request(server: string, request: McpResourceRequest, exec: ToolExecution): Promise<JsonValue> {
  const provider = this.layers.merge(exec.agent, layer => layer.servers).get(server)
  if (!provider) throw new ToolArgsError([`server: MCP resource server "${server}" is unavailable in this agent's scope`])
  return provider.request(request, exec)
}
```

`exec.agent` 是这次调用的调用方，`merge()` 顺着它的 scope 链把可见的层叠起来。找不到就在发网络请求之前失败。这个顺序有讲究：先解析可见性，再决定要不要连。否则一个不该看见这台服务器的子代理，光靠猜名字就能探出它存不存在。

工具侧的约束更死。`serverName` 的预留在每个注册 scope 上记着，用一张 `WeakMap<object, Set<string>>` 存：

```ts
// packages/mcp/mcp-client/src/index.ts（节选）
const activeServerNames = new WeakMap<object, Set<string>>()
```

同一 scope 里两条配置用同一个名字，加载时直接抛错，并点名重复的那个 `serverName`。不同 agent 的 scope 可以复用同一个名字，因为它们的工具和传输本来就隔离。

这条设计的选择很清楚：可见性归 scope，全局唯一性只在一个 scope 内部成立。想给某个子代理单独接一台服务器，就在它自己的 `agent.ctx` 上配一条，不用去算父链上叠了什么。

![三种来源，三种可见范围：全局行、agent 作用域、管理器编队](images/01-mcp-in-dsh/fig-4.png)

*图 4：同一台服务器，配在根作用域是所有人的，配在 agent 作用域是一个人的，交给管理器就由设置决定。*

## 协议：SDK 挑一个，客户端只管后果

客户端不指定协议修订版，也没有这样的配置项。它在建连时把协商交给 SDK：

```ts
// packages/mcp/mcp-client/src/connection.ts（节选）
const client = new Client({ name: 'dsh-mcp-client', version: '0.0.1' }, {
  capabilities: {}, versionNegotiation: { mode: 'auto' },
  listChanged: { tools: { autoRefresh: false, debounceMs: 0, onChanged: () => { void refreshTools() } } },
})
```

`mode: 'auto'` 让官方 SDK 优先选它支持的 2026-07-28 修订版，选不到就回退到受支持的旧版。两个版本对工具行为的差别，落在"工具列表怎么变"这件事上：旧版靠通知，现代版靠订阅。`autoRefresh: false` 说明这条差异被收进了一处，两种来源最终都调同一个 `onChanged`，再由客户端把重新同步排进自己的队列。

排队是必要的。初始同步、通知触发的同步、重连后的同步走同一条队列，所以两次同步绝不会交错执行各自的"先销毁再注册"。交错一次，就会短暂出现一台服务器的半代工具。

所以"现代还是旧版"对模型几乎不可见。协议校验、取消、请求头这些脏活都在 SDK 里；客户端拿到的是一份规范化后的结果，它只需要管好自己的世代。

`stdio` 那边多一个细节：客户端 README 写明协商会先起一个临时探测进程，再起真正服务的进程。理由不难猜，先问清楚对面支持什么，再决定用哪种方式长跑。

## 管理器在运行时改队形

前面讲的都是一台服务器。实际部署里服务器会增删改，还可能在运行时被用户改配置。

`mcp-manager` 管的就是这件事。它的服务器来源有三个：`config.servers` 里由 Settings 编辑的条目，组合文件里以 `@deepseek-ai/dsh-mcp-manager/server` 独立成行的条目，以及已安装插件在自己生命周期内调 `register(name, entry)` 注册的条目。三条来源共用一个服务器名命名空间，重名会在写入处被拒绝。

它为每个启用的条目挂载一个 `mcp-client` 实例，然后对外提供四件事：`list()` 读状态，`restart(name)` 重建一台并重置重连预算，`probe(name)` 在不碰活实例的前提下试连一次，`watch(signal)` 把服务器列表推给远端界面。

`probe` 这个操作单独说一句。它解析模板、连接、读服务器身份和工具名、关闭，全程不注册任何工具，也不预留命名空间。管理界面因此可以在你按下"启用"之前先验一次配置。已停用的条目也能探测，这正是它存在的意义。

OAuth 的浏览器那半在 `mcp-account`。连接器插件把服务器注册进管理器，再通过 `ctx.mcpAccounts` 把账号注册到插件页，账号键是 `mcp:<server>`。授权、退出、重启都在宿主上执行，浏览器只提交意图，不指定要授权哪台服务器。

## 拿不到的东西，和要付的账

MCP 里有些能力，这个桥接层明确不支持：提示词模板、人工输入征询、基于任务的执行、资源订阅。要求基于任务执行的工具会在调用时被拒绝，而不是被悄悄降级。资源只能用工具按需读，读一次算一次，没有订阅推送。

代价有几笔。工具定义是进入每次请求的，一台服务器发现二十个工具，这二十份 schema 和描述就常驻在提示词前缀里，token 是要付的。工具集变化会让前缀从第一个变化的 schema token 起失去缓存，重连回到同一份列表则不会。

工具太多的话，可以给那台服务器设 `toolLoading: on-demand`。它的工具不进工具表，模型先用 `mcp__<serverName>__load_tools` 加载需要的，加载进来的工具只属于那个 agent。目录本身也要占地方，但每行只是一条摘要，长度由 `catalogDescriptionMaxLength` 截住。

还有一条不那么明显的账：重连预算。连续失败达到 `maxAttempts` 之后，那台服务器的工具会被撤下，重连停止，直到重新加载配置或重启 harness。服务器长时间稳定连接会重置计数。这个行为对本地会崩的服务器是保护，对远端偶发故障是风险，配置里能调。

## 收束

把外部服务器接成一个工具，难的不是协议。协议有官方 SDK，协商、校验、取消都替你做好了。

难的是接进来之后还很干净：名字要稳定，否则历史和权限规则一起失效；换代要原子，否则模型会看到半代工具；错误要分类，否则调用方不知道该不该重试；结果要投影，图片进附件，不支持的格式给一句能读的说明；指令要有归属，进系统提示词而不是拼进工具描述；可见性归 scope，不该看见的连"不存在"和"没权限"都分不出来。

DeepSeek Harness 在这条链上的做法可以概括成一句：外部能力被翻译成内部词汇，翻译之后就按内部规矩办事。翻译的边界写在 `publicToolName()`、`createMcpToolDefinition()` 和那个 `ctx.tools.register()` 上。边界这边，MCP 不复存在。

这套翻译的另一半在模型那一侧。工具被调用之后，请求和响应怎么变成 `Message`，怎么从流式分片拼回内容块，怎么落进会话日志，是下一篇文章的题目：[《DeepSeek Harness 的模型接入层：Message、StreamChunk 与适配器契约》](02-llm-layer.md)。

想先补 MCP 本身的背景，可以看这个博客早一点的两篇：[《MCP 是什么：给大模型插上 USB-C》](../mcp/01-mcp-intro.md) 和 [《手把手写一个 MCP Server 与安全避坑》](../mcp/02-build-mcp-server.md)。
