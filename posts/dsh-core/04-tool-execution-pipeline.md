# 一个工具调用要过九道关：DeepSeek Harness 的受控执行流水线

![一条纵向的流水线，调用从模型发出后依次经过策略、审批、执行与结果处理](images/04-tool-execution-pipeline/cover.png)

*2026-11-30 · Harness 脊梁：会话与工具*

## 看起来只是调个函数

假设你刚写完第一个工具：名字、描述、参数都齐了，`execute` 返回一个字符串，模型调得通，结果也对。你会觉得事情到这里就结束了。

换个角度看同一件事。模型说一句「读一下 package.json」，harness 就去执行 `read`，把文件内容塞回上下文。到这一步，工具调用像是远程过程调用：一个名字，一份参数，一个返回值。

真去翻 `packages/core/tools/src/pipeline.ts`，中间横着的是一整条流水线。参数要先做无损快照再冻结，身份要先发一个 token，策略要过三层瀑布，审批可能在半路插进来问人，超时和重试包在最外层，文件写入还要再过一道意图门，结果要被投影、替换、阻断、追加，末尾才落进会话日志。

这条流水线是 DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写）的主干。每一关都有自己的失败方式，而绝大多数失败不会中断这一轮对话。调用自己失败，模型收到一条 `Error: ...`，然后决定下一步做什么。这个设计选择贯穿全篇。

这篇按代码顺序把这九道关走一遍。基于仓库当前的 developer preview 版本，接口会变，片段都标了文件路径。

## ToolDefinition：一个工具由什么拼成

`ToolDefinition` 继承 `ToolSchema`，后者只有三个字段：`name`、`description`、`parameters`，定义在 `packages/llm/llm/src/types.ts`。名字是模型用来点菜的那个字符串，描述是它唯一的说明书，`parameters` 是一份 JSON Schema。

面向模型的投影走白名单。`projectToolSchema()` 只搬 `name`、`description`、`parameters`，外加一个 `deferLoading`。`output`、`execute`、`projectContent`、`finalizeContent`、`timeoutMs`、`guidance`、`isConcurrencySafe`、`presentCall`、`presentResult` 这些都不许进请求。函数、闭包、宿主侧的调度元数据留在进程里，请求体里只有文字和形状。

剩下的字段分四类。

输出契约是 `output`。`schema` 声明工具产出的规范形状，`render(args, value)` 把校验过的值投影成 `ContentBlock[]`，可选的 `presentationMeta(args, value)` 再给出一份展示用的元数据，落进 `tool/result` 的 `meta`，界面重放时靠它还原卡片。工具主体只返回规范值，不返回给人看的文字。这条分离是后面所有策略的地基：值可以给程序消费，内容可以被人换掉。

执行身份是 `exec`。`ToolRunContext extends ToolExecution`，带 `callId`、`rootCallId`、`token`、`signal`、`definition`、`arguments`，还有 `deferContext(context)` 和 `concludeTurn()`。工具通过 `signal` 参与取消，通过 `deferContext` 把上下文挂到自己的结果上，通过 `concludeTurn` 声明这一轮到此结束。

内容钩子有两个。`projectContent` 在 `tools/post-execute` 之前把执行期准备好的内容装进结果。`finalizeContent` 在那之后跑，是收尾那道只改内容的不变量。前者只在正常路径上跑，后者连绕过 post-execute 的流水线失败也要跑，所以它拿到的不是类型化参数，而是不可变的 `ToolExecution` 和完整的归一化结果，并且必须同步、必须不抛。

给宿主看的元数据单算一块。`timeoutMs` 只是声明，注册表从不据此掐表，真正计时的是 `@deepseek-ai/dsh-tool-call-timeout-policy` 这个 `tools/execute` 包装层，超时的错误码是 `TOOL_TIMEOUT`。`isConcurrencySafe` 只有返回字面量 `true` 才算数，省略、抛错、返回 `"yes"` 都按独占处理。`guidance` 是跟着工具一起上线的系统提示词段落，被限制掉的工具连它的引导语一起消失。`presentCall` 和 `presentResult` 必须是纯函数，因为界面既会在实时流里调用它们，也会在会话日志重放时调用它们。

![ToolDefinition 的字段分成四个部分：面向模型的 schema、输出契约、执行上下文、宿主元数据](images/04-tool-execution-pipeline/fig-1.png)

*图 1：一个 `ToolDefinition` 的四块字段，以及哪些字段能出现在模型请求里。*

## schema 为什么要自己收窄一个子集

一份参数 schema 同时服务四个消费者：模型照着它写参数，运行时照着它做校验，TypeScript 照着它推类型，文档照着它生成工具目录。

JSON Schema 本身太宽松。一份完全合法的 schema 可以写出校验器不想实现、模型也读不明白的东西：`patternProperties`、`$ref`、`dependentSchemas`、嵌套多层的 `allOf`。这些关键字对机器是明确的，对模型不是。

dsh 的做法是自己定一个子集，两端各有一套表达。作者侧是 `ValueSchemaSpec`，覆盖 `string`、`number`、`integer`、`boolean`、`null`、`array`、`object`，一个只有作者能写的 `json`，以及要求恰好命中一支的 `oneOf`。`enum` 和 `const` 的取值必须和节点类型对得上。显式的 object 节点必须写清 `additionalProperties: true | false`，不给「忘了写」留位置。

线上侧是 `JsonSchemaNode`，字段表更短：`type`、`oneOf`、`properties`、`required`、`additionalProperties`、`items`、`enum`、`const`，再加 `description`、`title`、`default`、`examples` 四个纯注解。`assertSupportedJsonSchema()` 在节点被当成可信输入之前拒绝非法组合，`validateJsonSchemaValue()` 负责执行，`JsonSchemaError` 指出每一条越界的路径。

收窄的代价很实在：表达力少了。收益也很实在。不支持的关键字是被直接拒绝，不是收下却不执行。一份声明了 `patternProperties` 的 schema 如果被静默放过，模型以为那里有约束，校验器却什么都没查，安全性就变成了错觉。

类型推导跟着子集一起走。`InferValue<S>` 在 16 层容器以内保持精确，超过就退化成 `JsonValue`，免得把 TypeScript 的类型实例化栈打穿。`InferArgs<P>` 把每个属性的 `required: true` 变成必选键。参数不匹配抛 `ToolArgsError`，错误码 `INVALID_ARGS`；工具主体返回的值不匹配抛 `ToolOutputError`，错误码 `INVALID_TOOL_OUTPUT`。两者都走普通工具错误路径，模型看到的是一条错误结果，不是一个崩掉的进程。

## 注册表与作用域：被裁掉的工具等于不存在

注册表不是一张平表。`ctx.tools.register()` 把工具注册进调用方所在的 scope，`include()` 把一个注册表整份借过来查。每个 scope 用 `ctx.tools.setRoot()` 选一个根注册表，每个模型步骤声明的是根注册表当时的条目。

`ToolRestriction` 只作用于继承来的那部分：部署全局层，加上这条 scope 链上的每一层祖先，包括那些层从别处 `include` 进来的条目。多个 restriction 按交集组合。scope 自己的注册和 include 在过滤之后并入，不受自己的 restriction 影响，这样被委托出去的子 scope 还能继续提供它负责的那些工具。

实现在 `packages/core/tools/src/index.ts` 的 `visible()` 里，三个动作很清楚：先收集全局层和祖先层的候选，再用 `layers.every(layer => layer.admits(name))` 筛一遍，再把 own 的候选覆盖上去。

只写 `deny` 的过滤器会放行后面才出现的继承工具；写 `allow` 等于列白名单，没列的一律进不来。`allow` 里的名字必须本来就继承得到，否则 `restrict()` 当场报错。`deny` 里的名字可以随便写，所以一个 scope 能在工具出现之前就把它拒掉。保留名 `run_code` 不能出现在过滤器里，要限制就去限制程序内部能调的那些工具。

被裁掉的工具会消失两次。`getAll(agent)` 不再列出它，模型步骤的提示词里就没有它的 schema；照着名字硬调，查表查不到，走完策略后在派发处失败成 `UNKNOWN_TOOL`。报错是 `unknown tool "name"`，和一个从来没注册过的名字一字不差。

这个不可区分是刻意的。如果被拒绝的工具回一句「你没有权限用 bash」，模型就知道 bash 存在，接下来会试着绕，或者反复索要权限。让它不存在，模型就不会去想它。

![作用域限制的效果：祖先层注册的工具被 deny 掉之后，既不进提示词，调用也失败成 UNKNOWN_TOOL](images/04-tool-execution-pipeline/fig-2.png)

*图 2：限制生效的两次：一次在提示词组装，一次在派发查表。*

## 受控执行流水线：九道关

`docs/tool-execution-pipeline.md` 的图和 `pipeline.ts` 的代码能逐节点对上。DeepSeek Harness 把这条流水线拆成九关，下面一关一关走。

第一关是落盘。`tool/call` 在执行之前就写进会话，代码在 `packages/core/tools/src/batch.ts` 的 `BatchSettlement.start()`，带 `turn`、`step`、`callId`、`name`、`arguments`。`arguments` 是模型原样产出的 JSON 字符串，没解析过。同一时刻，界面拿到 `presentCall(args)` 画出待办卡片。

第二关是 `tools/pre-execute` 瀑布。监听器拿 `(exec, next)`，默认走向 `{ kind: 'allow' }`，可以返回 `PreToolDecision` 的四种之一：`allow`、`deny`、`cancel`、`ask`。钩子、权限、沙箱策略都挂在这一关。参数不能在这里被改写，原因是历史、审计、界面和执行必须看到同一份参数。

第三关是审批。`ask` 会走 `ctx.approval` 的一次性提示，只有 `allowed-once` 才继续。没有审批服务、没有一个可路由的 agent、`rejected`、`cancelled`、`unavailable`，全部退化成拒绝，错误码分别是 `APPROVAL_REJECTED`、`APPROVAL_CANCELLED`、`APPROVAL_UNAVAILABLE`，名字统一是 `ApprovalError`。一次批准只对这一条请求有效，不会顺延成「以后都行」。

第四关是单调守卫。`ctx.tools.guard(guard)` 注册的函数返回一个理由，或者返回 `undefined` 什么都不做。它是派发之前那道收尾策略，`checkGuards(exec)` 在审批落定之后才跑。返回类型里故意没有 allow，一次拒绝之后，后面任何监听器都翻不回来。顺序因此不构成漏洞。

前三关在源码里紧挨着，出自 `packages/core/tools/src/pipeline.ts` 的 `prepare()`：

```ts
const gate = await this.ctx.waterfall(
  carrier, 'tools/pre-execute', exec,
  () => Promise.resolve<PreToolDecision>({ kind: 'allow' }),
)
const askResolution = gate.kind === 'ask'
  ? await this.serviceAsk(exec, gate)
  : { decision: gate, approvalCancelled: false }
const { decision } = askResolution
// …取消检查…
const denial = decision.kind === 'allow' ? this.tools.checkGuards(exec) : decision
if (denial !== undefined) { /* 变成 isError 的最终结果 */ }
```

读这段代码，顺序就不会记混：瀑布先给决策，`ask` 去要审批，审批落定后守卫再收一次。任何一步不是 `allow`，函数直接返回一个 `post-result`，后面的环绕、主体、后置策略都不执行。

第五关是 `tools/execute` 环绕瀑布。`next()` 给出归一化后的结果，包装层可以做超时、重试、打点，但只能改 `exec.signal`。注册表在调工具主体之前会把调用方的信号重新融合回去，换信号换不掉调用方的取消。

第六关是工具主体，`tool.execute(args, exec)`。参数在这里已经冻结，`exec.definition` 是策略运行之前捕获的那一份定义，派发只跑这一份。如果这个名字此刻已经解析到另一个定义，调用失败成 `UNKNOWN_TOOL`，不会跑错东西。

第七关是文件系统写意图门。会改文件的工具在真正动手之前发 `fs/write-intent` 或 `fs/edit-intent`，代码在 `packages/fs/tool-fs/src/write.ts`，策略在那里决定新建、带版本替换还是拒绝。`packages/fs/fs-observation-policy` 在这一关检查「改之前读过没有」：没见过的源报 `FS_NOT_OBSERVED`，确认不存在的报 `FS_NOT_FOUND`。只读工具根本不经过这一关。

第八关是工具自己的事件。`todo/write`、`fs/observed`、`hook/invoked`、`hook/result`、`tool/ptc-dispatch` 都属于工具在会话里留下的痕迹，和 `tool/result` 不是一回事。

第九关是内容投影与后置策略。`projectContent` 先把执行期准备好的内容装进结果，接着是 `tools/post-execute` 瀑布。后者可以接受、替换内容或值、阻断并附上纠正反馈、追加 `additionalContexts`。内容和值不能同时替换；阻断会把结果变成 `isError` 并丢掉值。

收尾的是 `finalizeContent`。它同步、必须不抛、必须对每一个归一化结果都给出答案，包括那些绕过 post-execute 的流水线失败。改完内容立刻做无损物化并冻结，然后 `tools/result` 通知观察者，`tool/result` 写进会话，界面用 `presentResult(args, result)` 换成完成态卡片。`additionalContexts` 的注入排在更后面：这一批结果全部落盘之后，那批上下文才按 FIFO 顺序追加进去。

![一次工具调用依次经过的九道关，其中审批无人应答即拒绝，守卫只能更严](images/04-tool-execution-pipeline/fig-3.png)

*图 3：九道关的顺序。审批的每一种非批准结果都等于拒绝，守卫只能收窄。*

## 并发：屏障与有界滚动池

模型一次可以给出好几个调用，`ctx.tools.execute()` 收的是一批，返回 `ToolBatchResult`，里面是 `results`、`additionalContexts` 和 `concluded`。

批里每个调用先问一次执行模式。`ToolExecutionMode` 只有两种：`{ kind: 'parallel' }` 和 `{ kind: 'exclusive' }`。

`exclusive` 的调用自己跑，前后形成屏障，后面的调用必须等它结束。`parallel` 的调用进一个有界滚动池，`maxParallelToolCalls` 不写就用 `DEFAULT_MAX_PARALLEL_TOOL_CALLS`，值是 10。池子的滚动方式很朴素：一个落定，补一个进来。

池里还有一次重新分类。后面的调用在真正开始之前会再问一次模式，遇到 `exclusive` 就停手，等当前池排空，把它留给下一道屏障。注册表在过程中改了内容，新加的屏障依然生效。

策略不并行。`batch.ts` 的注释写得很直白：有序的 pre-execute 可能 await，并行的只有派发和主体。十个调用会按模型给出的顺序依次过策略，然后十个主体同时跑。

这一节看着像性能调优，其实一半是为正确性服务的：池子管快慢，屏障和回填顺序管的是日志还能不能重放。

结果一定按模型给出的顺序回填。`commitReady()` 只沿连续下标往前走，第 3 个先跑完但第 2 个没完，就先不提交。顺序不能乱的根由不在美观：`tool/result` 用 `sourceEventSeqs` 指回自己那条 `tool/call`，模型的下一份历史里结果和调用靠 `callId` 配对，中间还夹着 `additionalContexts`。乱序回填会让这些配对和邻接关系全部错位。

取消时的收尾也按顺序。已经开始的调用排空，已接受的结果和上下文先提交，剩下的调用各补一条 `ABORTED_BEFORE_DISPATCH` 的合成结果。补合成结果是为了让日志仍然可重放：每一条 `tool/call` 都必须有一个 `tool/result`。

![两个并行调用重叠执行，第三个独占调用形成屏障，结果仍按模型顺序回填](images/04-tool-execution-pipeline/fig-4.png)

*图 4：滚动池让主体重叠，屏障让独占调用单独跑，回填顺序始终按模型给的下标。*

## 审计：先落盘，再执行

`tool/call` 在执行之前落盘，这一条决定了很多事。进程在执行中途挂掉，日志里也有这次调用的名字和原始参数，恢复时能判断哪些调用没有结果，而不是留一段无法解释的空白。

这是全篇最便宜的改动：把落盘往前挪一步。代价是多一次写，换来的是崩溃之后不必靠猜。DeepSeek Harness 在这里选的是先欠下这笔写，再谈执行。

`tool/result` 落的是面向模型的内容、失败身份 `{ name, code }`、以及工具私有的 `meta`。规范值 `value` 不落盘，它属于执行期。重放能复现界面卡片，复现不出中间值。`meta` 由工具自己定义形状，核心只要求它能无损序列化，`Session.append` 会用 `isJsonValue` 当场校验。

## 为什么是环绕和瀑布，不是写死在 execute 里

把这些关卡写进 `execute`，工具作者每加一个能力就要改一次实现，每个工具都要重复一遍超时、重试、审计的代码，策略要调整就得发版。

做成瀑布以后，策略挂在事件上。超时是 `tools/execute` 的一个包装层，重试是另一个，两者按注册顺序嵌套：超时注册在外层就覆盖整个重试操作，注册在内层就覆盖每一次尝试。文件写入的检查挂在 `fs/*` 上，不需要知道是哪个工具发的。拒绝逻辑写在 `tools/pre-execute` 上，一次覆盖所有工具族。

能叠加就带来一个风险：谁保证后挂上的监听器不会把前面的拒绝打开？单调守卫就是答案。它的返回类型里没有 allow，只可能更严，不可能更松。把这条安全性质写进类型，比写在文档里的约定可靠得多。

这也是 DeepSeek Harness 把策略挂在瀑布上、而不是写进 `execute` 里的实际理由：能力可以一段段加，安全只会越来越紧。

## 回头看这九道关

一个工具调用的分量，和它看起来的样子差得远。名字和描述要经过白名单投影才能进请求；schema 是收窄过的子集，不支持的关键字直接拒绝；被过滤掉的工具既不进提示词也报不存在；执行要过前置瀑布、审批、守卫、环绕瀑布、写意图门、内容投影、后置瀑布和收尾的内容不变量；并发靠屏障和滚动池，结果按模型顺序回填；调用在执行之前就已经落盘。

这些关卡的共同点是不改工具实现就能叠加，而叠加不会把安全性削弱。理解了这条流水线，再去写一个工具就会简单很多：你只需要把 schema 写准，把值返回对。

下一篇《[动手：给 DeepSeek Harness 加一个自己的工具](05-hands-on-add-a-tool.md)》，把这套机制用一遍。
