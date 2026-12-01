# 一句「你好」在 DeepSeek Harness 里走了多远：turn、step 与三层事件

![输入框里的一句话进入循环，经过认领、装配、请求、工具，最终落成一行行日志](images/03-turn-and-step/cover.png)

*2026-11-30 · DeepSeek Harness 入门*

## 一句「你好」，四次落盘

你敲下「你好」，回车。界面上只是多了一个气泡，几百毫秒后模型开始吐字。

在 DeepSeek Harness（仓库和命令里的简称是 `dsh`）内部，这句话走的路比看上去长：先进队列，被「认领」，触发一次提示词装配，发一次模型请求，判一次要不要调工具，最终变成日志里若干条只能追加的事件。推着它走的那个循环叫 agent loop，实现它的包是 `packages/core/agent-loop`，挂在 `ctx.agentLoop` 上。

容易被看错的是它的形状：看着像一次函数调用，其实是一个有明确阶段、有明确提交点的循环。阶段可以空转，提交点不能含糊，这条区别决定了后面几乎所有的设计。

先留一个悬念。假设你已经按了回车，消息进了队列，可这一步在发出模型请求之前被取消。日志里会剩下什么？一对开着又关上的 turn 和 step，中间没有一句系统消息，也没有你那条「你好」。模型从没看见过这句话，日志也不假装它看见过。

这篇基于仓库当前的 developer preview 版本，接口会变；代码片段都标了文件路径，以你手上的版本为准。

## 四级层次：turn、step、round、exchange

`docs/glossary.md` 把这四个词分得很清楚，直接照它的定义说：

- turn：一次输入排空，模型和它的工具停下来，或者某个策略终止它，这个 turn 才结束。
- step：一次模型请求，加上这次回应引发的工具执行。一个 turn 包含零个或多个 step。
- round：策略层的外层迭代，里面套一个 turn，比如一个 goal round，或者 Ralph loop 里的一次 fresh-agent 尝试。计数器归那个策略所有，不数会话里的每一个 turn。
- exchange：从某个「第一步就接纳了人类输入」的 turn 开始，连续几个 turn 算一段，直到下一个这样的 turn 为止。被子代理结束、goal round、定时任务这类通知唤醒的 turn，留在前一段里。

「零个或多个 step」这句话要多看一眼。很多实现里，一次用户输入必然对应一次模型调用，两者绑死。DeepSeek Harness 把它们拆开：turn 是记账单位，step 是花钱单位。有的 turn 开了头，一分钱没花就关了。

![exchange 套住 turn，turn 套住 step，round 是另一条轴上的外层迭代](images/03-turn-and-step/fig-1.png)

*图 1：turn 与 step 是包含关系，exchange 是横向连续，round 是策略加在外面的那一层。*

## 全景：八个阶段

把一次 turn 摊平。`docs/architecture.md` 的 turn flow 一节给了伪代码，压成八个阶段是：

1. 认领输入，从队列里取。
2. 装配并跑 pre-step，抓 ToolStep、装提示词、给监听器一次否决机会。
3. `step/start`，这一步正式开张。
4. `agent/request` 与 `prepareCall()`，绑定适配器。
5. 落盘并派生，写系统消息、用户消息、请求头、路由信息，再从日志派生模型历史。
6. 流式，`llm/stream` 边收边发 `agent/assistant-stream`。
7. 工具批次，`tool/call`、三道 `tools/*` 瀑布、`tool/result`。
8. 收尾，`step/end`；有欠账就再来一步，否则 `agent/turn-stopping` 与 `turn/end`。

![一次 turn 的八个阶段，标出模型可见输入的提交点](images/03-turn-and-step/fig-2.png)

*图 2：阶段 1 到 4 不产生模型可见记录，阶段 5 才是提交点。*

## 认领：turn 从队列里取东西开始

你按下回车，`followup()` 把消息放进 inbox，`agent/inbox/inserted` 发一次，driver 被唤醒，`agent/status` 切到 `running`。

driver 做的第一件事是写 `turn/start`。注意顺序：先把 turn 打开，再去取输入。这样即使取到的是空批次，日志里也有一个明确的边界可以关。

取输入有个细节：在 turn 边界，一次认领「待办的 next-step 输入，外加一条排队的 prompt」；在两个 step 之间，只认领 next-step 输入。排队的人类消息因此不会插进一个正在跑的工具循环中间，而是等到下一个 turn。认领本身是纯删除的 splice，发出 `agent/inbox/claimed`。这个事件只在 turn 里发生，如果随后这一步被拒，消息就到此为止，既不算丢弃，也不会变成 `user/message`。

认领只发生在 turn 边界，这解释了一个常见疑问：工具跑到一半时你新发一句话，模型为什么没反应。那句话默认进的是 next-turn 队列，要等这个 turn 排空才会被领走。想插进当前 turn，得用 steer，那是另一个入口。

inbox 不是一个数组，是一份投影。队列和「为尚未开启的 step 领取了哪些消息」都从同一批 splice 派生，Host checkpoint 会把它们存下来。所以进程崩了再恢复，claims 能在 `agent/created` 之前还原。你那条「你好」，就是这里被领走的那条 prompt。

## 装配与 pre-step：有些 turn 一步都不花

拿到消息之后，循环先做两件准备。`ToolStep.capture()` 把当前根工具注册表里的条目抓成一个快照，这就是这一步能看见的工具；`systemPrompt.assemble()` 跑 `system-prompt/assemble` 瀑布，把提示词段落和工具 schema 装出来。两者一起进 `agent/pre-step`。

`agent/pre-step` 是装配之后、请求派生之前的那道否决口。它的 payload 里有被认领的 `messages`、`turn`、`step`、当前 turn 的 `signal`，还有装配前捕获的 `modelSelection`。返回值只有两种：`{ kind: 'reject' }`，或者 `{ kind: 'enter', messages, startsRequestSeries? }`。监听器可以改写这批消息，也可以塞一条自己的上下文进去，压缩插件就是在这里判断上下文压力的。

拒绝之后发生什么，代码写得很直白。

```ts
// packages/core/agent-loop/src/agent.ts（节选：turn 循环）
const step = phase.step + 1
const decision = await this.preStep(target, { turn, step })
if (decision.kind === 'reject') {
  turnEnds = { kind: 'blocked' }
  return false
}
if (turnEnds && decision.messages.length === 0) break
// A removed waking message or an enter decision rewritten to empty
// still owns the initial turn boundary, but it spends no model call.
if (phase.step === 0 && decision.messages.length === 0) {
  turnEnds = { kind: 'completed' }
  return false
}
```

路径很短：拒绝，`turn/end` 的 reason 记 `blocked`；enter 但首个批次被改写成空，reason 记 `completed`。两条路都不写 `step/start`，turn 开着，一个 step 都不花。日志里最终只有一对 `turn/start` 和 `turn/end`，没有任何 `step/*`。

## 提交点：step/start、agent/request 与 prepareCall

决定进入之后，循环先写 `step/start`，然后跑 `agent/request` 瀑布。这个钩子已经标了废弃，只留给既有监听器，能改采样之类的控制参数，但不能改 provider、model 或推理强度；改了会直接抛错，因为这三项在装配前就随模型选择一起固定了。

接下来 `ctx.llm.prepareCall()` 校验适配器自己的字段，解析推理强度和输出上限的默认值，并把这个适配器绑定到当前 step。文档里有一句很关键的话：在这两个异步阶段中任何一处被取消，系统消息和已接纳的用户消息都不会提交。

这句话要逐字读。`turn/start` 和 `step/start` 已经落盘了，所以日志里有一个开着的 turn、一个开着的 step，但里面没有 `system/message`，也没有 `user/message`。取消之后 turn 以 `aborted` 关闭，模型从没看见过这句话，日志也不假装它看见过。

两个异步阶段走完，准入变成同步操作，因为该等的都等完了。

```ts
// packages/core/agent-loop/src/agent.ts（节选：略去 runtime-context 分支）
for (const { message, intent } of assembly.systemUpdates(!firstAttempt)) {
  this.session.append('system/message', { turn, step, message }, intent)
}
if (firstAttempt) {
  for (const message of decision.messages) {
    this.session.append('user/message', message, { surfaceOp: 'append' })
  }
}
```

第一条 `system/message` 就是提交点。它之前，这一步可以无声消失；它之后，这句话成了模型可见的历史，删不掉，只能被后来的事件遮蔽或替换。

## 落盘与派生：历史是投影出来的

提交完消息，循环接着写 `request/header` 和 `request/context`，两件事都按需。`request/header` 记调用配置和工具 schema，只在首请求、封装变化、显式开新序列、surface 替换、恢复这几种情况下写全量，其余继承最近一次；你这条「你好」多半触发的是 `initial`。`request/context` 更省，只有 provider、model、`contextWindow`、`systemPromptUpdate` 变了才写。

然后是 `deriveMessages()`。它把日志投影成 `Message[]`，每个 surface 节点只投影一次，重建时再算；返回的数组每次都是新的，里面的消息是深冻结的。请求体因此就是三样东西：`header.config`、`deriveMessages()`、`header.tools`。没有 `system` 字段，系统提示词本身是 surface 上的 `system/message` 节点。

这里藏着一个设计取舍。历史不从内存里的对话数组来，而是每次都从日志重算，多花一点 CPU，换来的是「日志能完整解释这次请求」这个性质。恢复、分叉、导出、遥测，全都能拿同一份日志对齐。

## 流式与工具：一个 step 的后半段

请求发出去，走 `llm/stream` 瀑布，适配器开始吐 chunk。一次模型尝试只发一个 `start`、若干 `chunk`、一个 `end`，这些帧走 `agent/assistant-stream`，是进程内的，不落盘。

落盘的是结算。成功时先 append `assistant/message`，里面内嵌这次尝试完整、紧凑、带时序的 stream，然后才发 committed 的 end 帧。失败、重试、取消时 append `assistant/attempt`，它只进日志，不进模型历史。取消时如果已经有交付给用户的文本，会记一条 `assistant/message` 并标 `interrupted: true`，让下一次请求包含用户实际看到的内容。

这个先后顺序是为了让 UI 和重放不打架：UI 收到的 end 帧永远对应一条已经写进日志的结算，回放时读日志就够了，不需要另一条通道。

回应里没有 tool call，step 就结束了。有的话，整批交给 `ctx.tools.execute()`，每个调用先写 `tool/call`。每个调用要过三道瀑布：`tools/pre-execute` 管策略、权限和沙箱，`tools/execute` 包住工具本体，适合超时、重试、指标，`tools/post-execute` 决定接受、阻断、替换还是追加上下文。

调度上，调用分两类。`exclusive` 独占执行，形成一道屏障；`parallel` 进有界滚动池，默认上限 10（`DEFAULT_MAX_PARALLEL_TOOL_CALLS`），可以用 `maxParallelToolCalls` 调，配成 1 就是串行。启动之前还会按注册表的当前状态重新分类。不管实际怎么并发，结果按模型给出的顺序回填：先 post-execute，再写 `tool/result`，顺序、持久结果、结果里附带的上下文都保持模型顺序。

多步 turn 是要付钱的。每个 step 都把当前派生出的整段历史重新发一遍，工具调用越多，重发的次数越多，系统提示词和工具 schema 也在每一步重新计价。缓存能救回一部分，只要求前缀没被改动。这也是上下文压缩存在的理由。

工具执行中追加的 `additionalContexts` 会被 splice 进 next-step 队列。这就是下一次认领要拿的东西，也是「工具跑完还能顺手塞一句话给模型」的实现方式。

## 收尾：step/end，然后呢

`step/end` 在 finally 里写，失败也写。之后循环看两件事：工具是否欠了下一轮请求，或者 next-step 队列里是否又来了输入。任意一件成立，就回去认领，开下一个 step。

都不成立，`agent/turn-stopping` 上场。它是 serial 事件，所有监听器依次跑完并被等待。有监听器不同意关闭，就 `agent.steer()` 一条消息，机器重读 inbox：有新输入就再跑一步，没有就关闭。工具侧也有对称的开关，一个 `concludesTurn` 的结果能让 turn 在当前 step 结束。

零 step 的 turn 不是异常。你发了一条消息，某个监听器在 pre-step 里把批次改写成了空，turn 就空转一次。日志会诚实记下这次空转，turn 编号照常加一。

然后写 `turn/end`，带上原因。常见的是 `completed`、`aborted`、`blocked`、`error`、`max-tokens`；`interrupted` 和 `forked` 由恢复和 fork 合成，循环自己不会写。如果整个 turn 一个 step 都没花，日志里就只有 `turn/start` 和 `turn/end` 这一对。

## 三层事件各管什么

同一段流程里，DeepSeek Harness 的事件分三层，职责不同。

持久事件写进 session 日志，通过 `session/event` 广播，进程重开还在：`turn/start`、`turn/end`、`step/start`、`step/end`、`system/message`、`user/message`、`assistant/message`、`assistant/attempt`、`tool/call`、`tool/result`、`request/header`、`request/context`。

活的事件带一个 live `Agent`，只在进程内，用来观察或拦截飞行中的工作，比如：`agent/inbox/inserted`、`agent/inbox/claimed`、`agent/status`、`agent/pre-step`、`agent/request`、`agent/request-error`、`agent/turn-stopping`、`agent/assistant-stream`。架构文档把这层承载的东西概括成 inbox、step、status、request、validation、continuation 六类。

能力事件把策略和适配器挂到接缝上：`fs/write-intent`、`fs/observed`、`tools/pre-execute`、`tools/execute`、`tools/post-execute`。它们的共同点是声明方不 import agent loop。写一个「写文件前先问一句」的插件，只需要监听 `fs/write-intent`，不需要知道 turn 是什么。

![三层事件：持久事实、活着的协调、挂在接缝上的能力](images/03-turn-and-step/fig-3.png)

*图 3：同一件事常在三层各留一次痕迹，事实、决策、策略分别归位。*

选哪一层，看你要什么。要能重放的历史，读 `session/event`；要屏幕上即时滚动，订 `agent/assistant-stream`；要拦一次请求，挂瀑布。SDK 用户需要可回放的 transcript 时，文档直接建议消费 `session/event`，把 `agent/*` 留给活的协调。

层选错的症状很难查：拿活的事件去拼历史，进程重开就空；拿持久事件喂 UI，一整段回复要等结算完才出现，打字过程就没了。

同一个动作在三层往往各留一次痕迹。模型要调一个工具：`tool/call` 是发生过的事实，`tools/pre-execute` 是允许不允许的决策，`fs/write-intent` 是文件系统那条接缝上的策略。三者可以各自替换，互不 import。

## 瀑布与串行：两种挂法

事件的派发方式不止一种，这一篇只关心其中两种。

瀑布式事件把 `next()` 交给监听器。调了 `next()`，请求继续往下走；不调，就地短路。读者熟悉的中间件就是这个形状。换成天真做法，把监听器一股脑全发出去，谁也不知道自己后面还有没有人要否决。这一段流程里挂成瀑布的有：`system-prompt/assemble`、`agent/pre-step`、`agent/request`、`llm/stream`，加上三个 `tools/*`，出错时还有 `agent/request-error`。`agent/pre-step` 短路返回 `reject`，这个 turn 就打住，一个 step 都不花。

`agent/turn-stopping` 是串行事件，没有 `next()`。每个监听器都会被调用并被等待，顺序固定，不存在「跳过下游」。想影响结果只能改数据：steer 一条消息，或者让工具结果带上 `concludesTurn`。文档里那句话说得干脆，数据决定结果，所以监听器的顺序改变不了结局。

瀑布里最不起眼的是 `llm/stream`。它包住整个流式响应，可以记账、可以改造 chunk，也可以在适配器前面再套一层，能力接缝那一篇会用到它。

两种挂法对应两类需求。瀑布回答「这一步要不要发生、以什么形式发生」，串行回答「事情要结束了，还有谁要说话」。

![瀑布与串行的区别：next() 委托与短路，串行没有 next](images/03-turn-and-step/fig-4.png)

*图 4：瀑布能短路，串行不能；串行保证每个监听器都被叫到，结果由数据决定。*

## 模型看得见的必须被记下来

DeepSeek Harness 的文档里有一句短话：**Model-visible means logged**。每次模型请求都必须能从日志里重建。

这条约束落到事件上就是：成功记 `assistant/message`，失败、重试、取消记 `assistant/attempt`，后者不进模型历史。两者都把原始 stream 内嵌进去，所以一次尝试到底发生了什么，日志里有完整证据。

好处很实在。恢复、分叉、transcript、遥测、持久化，全都从同一份结算派生，不需要各自维护一条真相。进程在结算之前硬崩，日志里就没有 attempt 流，也就不会编出模型没说过的话。

代价也很实在。日志会变胖，每条 `assistant/message` 都内含一份 stream，压缩、代际迁移、崩溃自愈这些机制都是为它还债的。这部分留到后面专门讲。

## 这一遍走完

一句「你好」走完了：进 inbox，被认领，装配，过 pre-step，`step/start`，`prepareCall`，四条落盘，流式，工具判定，`step/end`，`turn-stopping`，`turn/end`。花掉的可能是一个 step，也可能是零个。

这套阶段由 agent loop 实现，但能插进去的地方都是 Cordis 的扩展点，要么是一个事件，要么是一个服务。事件能挂、能换、能短路，服务能整个替掉，这也是它敢把「一切皆插件」说出口的原因。想再往下走，得先弄明白 Cordis 那套东西怎么把服务、注入、事件和副作用拼在一起。下一篇[《DeepSeek Harness 的插件内核：Cordis 的五件事》](../dsh-cordis/01-cordis-in-five-ideas.md)。
