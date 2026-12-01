# 模型看得见的，必须被记下来：DeepSeek Harness 的第一条铁律

![一条只追加的日志向下投影成模型请求，旁边的旁路没有被记录](images/01-session-is-the-truth/cover.png)

*2026-11-30 · Harness 脊梁：会话与工具*

## 一条不讲人情的纪律

假设你写了个插件，在模型调工具之前先塞一份检索结果进请求。功能当天就跑通，测试也过了。三个月后有人问「那次回答，模型到底看见了什么」，你翻会话记录，只翻得到用户说了什么，翻不到那份检索结果是什么时候进去的、内容又是什么。

这就是 DeepSeek Harness 最不肯让步的地方。dsh 是它在仓库和命令里的缩写，下文两个称呼混着用；这里拆的是 `packages/core/session` 这一层。

dsh 的源码里能商量的地方很多。配置能改，插件能换，提示词能重排，工具结果的呈现方式也能整套换掉。有一条几乎不留余地：模型看得见的，必须被记下来。

`docs/architecture.md` 的 Session log 一节把这句话写得很短：

> **Model-visible means logged.** Every model request must be reconstructable from the log. New model-visible inputs require session events.

拆开是两层要求。凡是进入模型请求的内容，都要在会话日志里留下记录。光留下还不够，得留到「照着日志能把这次请求原样拼回来」的程度。调用配置、工具 schema、系统提示词、每一条历史消息，一个都不能少。

这两层差得挺远。记一份聊天记录，只能回答「说过什么」；记到可重建，才能回答「模型当时究竟收到了什么」。后者才是这条纪律的落点。

这篇基于仓库当前的 developer preview 版本，接口会变。代码片段都标了文件路径，以你手上的版本为准。

## 会话日志：一条只往前走的事件流

`Session` 是一个只追加的日志，追加的单位叫 `SessionEvent`，类型取自 `SessionEventMap` 的键，每条带 `seq`、`time`、`data`。写进去之后没有修改接口，也没有删除接口。事件要表达「撤回」，办法不是改前面那条，而是在后面追加一条新的，比如一次 surface 替换。

只追加听起来像实现细节，实际是后面所有能力的地基。重放、分叉、审计都得从一个稳定的日志前缀出发，日志一旦能被就地改写，这三条路就没有共同的基准了。

日志先在内存里，由 `dsh-session` 的 `SessionStore` 管：`ctx.sessions.create()` 建会话，`get()` 和 `list()` 找会话。落盘是另一个包的事，它订阅 `session/event` 这个 feed，把连续的已提交事件收进有界的批次。内存里的日志和磁盘上的日志因此是同一串东西，只是位置不同。怎么排布、怎么迁移，留给下一篇。

在 DeepSeek Harness 里，模型历史不在日志旁边另存一份，它是算出来的：

```ts
// packages/core/session/src/index.ts（节选：deriveMessages，略去注释）
deriveMessages(): Message[] {
  const surface = this.surface
  const nodes = surface.nodes
  const generation = surface.contentGeneration
  if (generation !== this.derivedGeneration) {
    this.derived = []
    this.derivedNodes = 0
    this.derivedGeneration = generation
  }
  for (const seq of nodes.slice(this.derivedNodes)) {
    const msg = this.deriveEventMessage(this.log[seq]!)
    if (msg) this.derived.push(msg)
  }
  this.derivedNodes = nodes.length
  return [...this.derived]
}
```

读这段代码，能看到三件事。

它走的是 surface 的节点序列，不是原始事件顺序。surface 是「会产生消息的那部分事件」的排序投影，每个消息事件写入时都带一个 `surfaceOp`，说明它是追加进来的，还是替换了某一段。压缩就是用替换把旧节点遮蔽掉，日志本身一条没删。

缓存按节点推进。尾部增长只算新节点；一旦发生替换，或消息投影改动了内容，`contentGeneration` 变化，缓存推倒重建。

返回的数组每次都是新的，里面的 `Message` 却是共享且深冻结的。调用方拿不到改日志的把手。

所以「模型看到的历史」不是一个长期活着的对象，而是每次从日志现算出来的一份快照。

![日志经 surface 投影成模型历史，再拼成请求，箭头只有一个方向](images/01-session-is-the-truth/fig-1.png)

*图 1：日志、投影、请求是单向的。反方向没有入口，想改历史只能追加事件。*

## 为什么这条纪律不嫌麻烦

三个角度，一个比一个实际。

可重放。分叉（fork）从一个稳定的日志前缀复制事件，起一个新会话；恢复（resume）把日志读回来重新算历史；转录、遥测、持久化，也都落在同一份事件上。要是历史另外存一份，这五条路各有各的真相，早晚对不上。`ctx.sessions.fork()` 的边界参数就是一个包含式 `SessionSeq`，它敢这么设计，前提是任何一个前缀本身就是一段完整历史。

可审计。用户问「模型当时到底看见了什么」，答案不是翻聊天记录，而是把日志重新投影一遍。日志里连请求外壳都存着：`request/header` 是全量快照，含调用配置、adapter 解析出的默认值、装配好的工具 schema，`foldRequestHeader()` 取最近一份就能还原。系统提示词不在这个快照里，它是 surface 上的 `system/message` 节点，属于派生历史。分开存有原因：提示词会随上下文变化，请求外壳不常变。

可演进。`SessionEventMap` 可以合并扩展，插件用 declaration merging 加自己的事件。加新能力时旧日志照读，因为旧事件的含义没有变，只是多了一种以前没见过的类型。

这里有一条硬边界，正好说明这套设计有多认真。读取方遇到不认识的类型，默认必须拒绝重建，不能悄悄跳过。只有当写入方显式标了 `ignorable: true`，表示这条记录丢了也不影响重建，读取方才可以跳过。默认从严，宁可多报一次错，也不要在用户不知情时把会话读成一个空壳。

## 每个事件管一段事实

事件分两类。一类进模型历史，一类不进。

进历史的是 surface 事件，一共五种：`system/message`、`developer/message`、`user/message`、`assistant/message`、`tool/result`。它们必须带 `surfaceOp`，因为派生历史只认这份排序。其余都是 log-only，带 `surfaceOp` 反而会被类型拒绝。

这张表的用处不在于背下来，而在于每加一个能力时先回答一句「它属于哪一行」。分类错了不报错，只会让半年后重放出来的历史悄悄不对。

| 事件 | 记什么 | 进不进历史 |
| --- | --- | --- |
| `turn/start`、`turn/end` | turn 的开合，以及结束原因 | 不进 |
| `step/start`、`step/end` | 一次模型请求加它引发的工具执行 | 不进 |
| `system/message` | 模型可见的系统提示词节点 | 进，空内容不进 |
| `developer/message` | 开发者角色的增量消息，记工具增删的名字 | 进 |
| `user/message` | 人类输入，或注入的上下文 | 进 |
| `assistant/message` | 组装好的助手消息，内嵌产生它的紧凑时序流 | 进，空内容不进 |
| `assistant/attempt` | 没成为消息的那次尝试 | 不进 |
| `tool/call` | 模型给出的工具名与原始参数 JSON | 不进 |
| `tool/result` | 工具结果，一等公民的 tool 角色消息 | 进 |
| `request/header`、`request/context` | 请求外壳与路由元数据 | 不进 |
| `session/end-seed` | 继承前缀与本会话自有工作的分界 | 不进 |

表里最该解释的是 `assistant/message` 和 `assistant/attempt` 这一对。

一次模型尝试走到结算，只会落成一条事件。成功产出可见内容，写 `assistant/message`，它带组装好的消息、这次请求的 `usage`、以及产生这段内容的完整紧凑时序流，字段名 `stream`。时序流不合并 delta 边界，事后能按原来的节奏重放出来，界面想复现逐字吐字的效果，不必另存录像。

尝试失败、被重试、被取消，或者流中途出错，没有产出可见内容，写 `assistant/attempt`，同样带着时序流。它不伪造历史，只把「试过、没成」这个事实留下。一次失败的请求因此既保留了 provider 报的 token 用量，又不会在模型历史里凭空多出一条空的助手消息。

两条路收在同一个原则上：一次尝试，一条结算记录。

空内容还有一道单独的处理。一个被输出上限截断的 step，可能只带回用量和时序流，消息内容为空。这种情况照样写 `assistant/message`，把流、用量、provider、model 都存住，派生历史却会把它跳过。原因很直白，一条没有内容的助手消息进了 provider 转写，只会让后续请求变得莫名其妙。空的系统节点同理，留在 surface 上，但不产出消息。

还有一个诚实的缺口，文档没有回避：进程在结算之前硬崩，这段尝试流就没有了，日志里查不到。能保证的是已结算的事实，不是内存里正在发生的事。

![事件分成进历史与不进历史两类，助手消息走成功与尝试两条路径](images/01-session-is-the-truth/fig-2.png)

*图 2：进历史的是五种 surface 事件；一次尝试只结算一次，成功写 message，失败写 attempt。*

## 两条推论，比纪律本身更有用

纪律是原则，落到写代码时是两条具体推论。

第一条，新增任何模型可见的输入，就必须加会话事件。想让模型多看见一样东西：一个检索结果、一段文件变更提示、一条技能说明、一次外部系统的回调，都得先回答「它记在哪个事件里」。答不上来，说明它还不该进请求。`user/message` 的 `source` 字段就是为这件事准备的：注入的上下文和人类输入走同一个事件类型，靠 `source` 区分来源，各自带上生产者自己的数据。

第二条，插件要改已有消息的内容，得注册纯消息投影。不是监听事件再改内存里的对象，那是另一回事。声明事件时标 `@messageProjection`，再通过 `ctx.sessions.registerMessageProjection()` 注册一个纯定义。Session 在接受事件之前先用这个定义验一遍完整决策，通过了才提交，并把不可变的更新缓存起来。缺定义就拒绝写入，恢复和离线折叠也一样拒绝。卸载一个正在用的定义，还会让缓存读被阻塞。

后半句是这条设计的关键：分离的读取方必须显式提供同样的定义。别人拿着日志离线重建，如果没有那套投影，算出来的内容和在线时不一样，一致性就断了。`foldSurface(events, projections)` 的参数列表把这件事摆在明面上：历史不是一个函数，历史是事件加上解释事件的规则。

## 投影接缝：一致切比监听器可靠

上面的投影在 DeepSeek Harness 里有一个专门的家：`dsh-session-projection`，服务键是 `ctx.sessionProjections`。

这一层最容易被跳过。插件监听事件、顺手改个内存变量，五分钟就能跑起来。代价要等界面、导出、分叉、遥测同时读同一份状态才显形，那时错位已经变成一条没人解释得清的差异。

注册的单元是一个 `ProjectionDefinition`：

```ts
// packages/session/session-projection/src/index.ts（节选：省去 JSDoc 与 wire 的完整类型）
export interface ProjectionDefinition<K extends string, S> {
  key: K
  stateSchema: ZodType<S>
  init(header: SessionHeader, inheritedEventCount: SessionLogOffset): NoInfer<S>
  apply(state: NoInfer<S>, event: SessionEvent): NoInfer<S>
  wire?: { viewSchema: ...; view(state: NoInfer<S>): ...; summary?: boolean }
  stateVersion: number
}
```

`apply` 是纯函数：上一个状态加一条已提交事件，得到下一个状态。单元对某条事件不感兴趣，必须返回同一个引用，框架靠 `Object.is` 判断，引用没变就一点下游工作都不做。

框架只订阅一次 `session/event`，把每条已提交事件喂给每个注册单元。领域插件不订阅，只提供计算。文档把这句概括成「框架驱动，领域计算」。

读取方调 `snapshot(session)`，拿到一个 `ProjectionSnapshot`：`asOfSeq` 是最近一条被反映的事件序号，`values` 是各 key 的完整当前值。这个函数是同步的，所有值和 `asOfSeq` 反映同一个日志位置。

同步在这里不是风格问题，是正确性要求。投影单元一律不许异步，因为一个 await 就会把一致切撕开：A 单元反映到第 100 条事件，B 单元还停在第 96 条，中间那四条造成的差异没人能解释。

变更走 `onChanged` 和 `onEventChanged` 两个 feed。前者按单元报，后者按事件报，一条事件驱动完所有单元之后统一通知一次。视图用 `Object.is` 比较，内部状态变了但对外值没变，就不会发一次空通知。

跟「随便挂个 listener 改状态」比，差别在三处。执行顺序上，所有单元按注册顺序被确定性地驱动，不依赖谁先订阅。失败边界上，一个单元抛错，已完成的变更仍然可见，不必回滚半张表。一致读上，一次读取拿到的每个值都在同一个水位，不会读到一半新一半旧。

还有一层，是 checkpoint 加尾部重放。`restore()` 从持久化的投影状态出发，只折叠水位之后的事件，结果必须和全量折叠一致。这条等价关系能被测试，也让投影缓存有了独立于日志的生命周期，`stateVersion` 变了就重新折叠。

![注册单元被框架统一驱动，读取拿一致切，变更走两个 feed](images/01-session-is-the-truth/fig-3.png)

*图 3：一个订阅驱动所有单元，一个快照给出一致切，变更流只报真正变了的视图。*

## 反例：让界面的状态当真相

把 DeepSeek Harness 的这条纪律撤掉，换个做法，会发生什么。

比较自然的做法是让界面自己维护一份对话状态。收到流式片段就往数组里 push，工具返回了就改对应那条，用户发消息就追加。日志只当调试用的旁路，能写就写，写漏了也没人管。

第一周没什么问题。界面很顺，逻辑也简单。

重连先出问题。客户端断线重连，拿不到断线期间的事件，本地拼出来的状态和真实历史差了几条。再开一个窗口，两边显示不一致。用户刷新页面，看到的内容又变了。

重放出问题的方式更彻底。想从一个中间位置分叉试试另一条路，得知道边界在第几条消息。界面的状态数组里没有序号，也没有「哪些消息被替换过」的信息，切不出一个稳定前缀。

审计出问题的时候，往往已经晚了。有人说模型泄露了一段不该看的上下文。查日志，日志是旁路，缺了那一段。查界面，界面已经被滚动加载覆盖过。没人能证明模型看到了什么，也没人能证明它没看到。

这三件事不是三个 bug，是同一个结构缺失的三种表现。状态如果没有一个会被完整记录、可重算的来源，它迟早会漂。

![左边是状态当真相，右边是日志当真相，重连与重放的结果完全不同](images/01-session-is-the-truth/fig-4.png)

*图 4：状态当真相，三条路各自断一次；日志当真相，三条路都回到同一个投影。*

## 收尾

这条纪律不复杂，代价却是实打实的：多写事件，多算一遍历史，多守一层一致切。换来的是一个很硬的性质，任何一个模型请求都可以从日志重建，任何一次「模型看到了什么」都能被回答。

会话日志在内存里，写得很快；一旦要落盘，问题就变成另一个量级。代际怎么编号，旧格式怎么迁移，进程崩在一半怎么收尾，这些都不是加一条事件能解决的。

下一篇《[会话怎么存：DeepSeek Harness 的代际、迁移链与崩溃自愈](02-session-persistence.md)》，把这份日志从内存搬到磁盘上，看看它要付出什么。
