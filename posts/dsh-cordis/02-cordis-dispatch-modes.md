# 五种事件派发：DeepSeek Harness 怎么决定「谁能改道」

![一个事件从中心发出，分成五条路，分别通向旁观、包装、扇出、串行与裁决](images/02-cordis-dispatch-modes/cover.png)

*2026-11-30 · Cordis 与插件化内核*

## 同一句 `ctx.on`，五种脾气

假设你在 `agent/pre-step` 上挂了一个监听者，任务只是打一行日志，看看每一步耗了多久。日志有了，功能却少了一半：下游本该发生的默认决策没了，不报错、不告警，类型检查也全过。排查到很后面才发现，原因只是少写了一次 `next()`。

这类问题不是手误，是模式没想清楚。在 DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写）里，`ctx.on('agent/status', ...)` 这句在每个插件里都长得一样。监听同一个名字的人可以很多，谁先谁后、能不能改结果、能不能把后面的人挡掉，全都不由监听者决定，而由发事件那一方选的方法决定。

`dsh` 的插件内核 Cordis 给了五个方法：`emit`、`waterfall`、`parallel`、`serial`、`bail`。名字看着像同义词，其实在回答五个不同的问题。插件作者关心的是「我在这条链上算老几」，内核作者关心的是「这条链允不允许有人改道」。

差别来自监听者的角色。有人只是旁观，想知道刚才发生了一件事；有人要给结果套一层，加日志、加超时、加脱敏；有人要扇出，把一件事同时通知所有关心的人；有人要按注册顺序跑完，因为后一个依赖前一个留下的痕迹；还有人要的是一票否决，第一个给出答案的人把问题结束掉。

五种模式就是对这五种角色的回答。下文用到的接口与行为，基于仓库当前的 developer preview 版本，接口会变，以你手上的版本为准。

## 五个维度，一张表

`docs/cordis-primer.md` 里那张 Mode 表是三列，这里扩成五列，多出来的两列才是一线写插件时真正要看的。读法可以偷个懒：从最右一列往回看，先定「谁有权提前收尾」，剩下三列基本跟着就定了。

| 模式 | 是否 await | 派发顺序 | 有返回值 | 谁能提前收尾 |
| --- | --- | --- | --- | --- |
| `emit` | 否 | 注册顺序 | 无 | 没人 |
| `waterfall` | 否 | 注册顺序，外层先 | 有 | 不调 `next()` 的那个 |
| `parallel` | 是 | 全部同时 | 无 | 没人 |
| `serial` | 是 | 注册顺序 | 有 | 第一个返回非空值的 |
| `bail` | 否 | 注册顺序 | 有 | 第一个返回非空值的 |

第三列好理解，第四列要咬一下字。「非空值」在源码里是一个非常具体的判断，`vendor/cordis/src/events.ts` 写着：

```ts
export function isBailed(value: any) {
  return value !== null && value !== false && value !== undefined
}
```

也就是说 `null`、`false`、`undefined` 都算「我不管，下一个」，其它任何返回值都算「我说了算，到此为止」。监听者不想参与决策时什么都不用写，函数自然返回 `undefined`。

第一列的「是否 await」容易读歪。`waterfall` 不 await，但它的返回值是链上最外层监听者的返回值，DeepSeek Harness 里的瀑布事件几乎都声明成 `Promise`，于是调用点自己写 `await ctx.waterfall(...)`。等的是那个返回值，不是派发器在替你排队。`serial` 和 `parallel` 才是派发器自己把异步拉平。

![五种派发的对照：是否 await、派发顺序、有无返回值、谁能提前收尾](images/02-cordis-dispatch-modes/fig-1.png)

*图 1：五种模式的五个维度。最右一列是选模式时最先要问的那个问题。*

## emit：广播出去，不问结果

`emit` 是最朴素的一种。它的实现就是一个 for 循环：

```ts
emit(...args: any[]) {
  const [thisArg, callbacks] = this._resolve('emit', args)
  for (const callback of callbacks) Reflect.apply(callback, thisArg, args)
}
```

返回值被丢掉，监听者返回 Promise 也没人接。监听者的顺序就是注册顺序，`prepend` 的那批排在前面。

`session/event` 是 DeepSeek Harness 里最典型的 emit：每往会话日志里追加一条事件，就把这条事件原样广播出去。日志是真相，广播只是通知。谁在听、听完做什么，会话存储不关心。`tools/result`、`agent/status` 也一样，前者广播冻结后的最终工具结果，后者广播 agent 状态翻转。

代价在错误处理上。`emit` 自己不 try，监听者抛错会顺着 for 循环传出去，后面的监听者收不到这次广播。所以 `session/event` 的契约里专门写了「observer failures are logged and contained」：容器不是 emit 给的，是会话存储在调用点自己包的一层 `invokeContainedSessionObservers`，逐条 try 住再往下走。想让观察者互不干扰，生产者得自己负责。

## waterfall：环绕，而不是排队

`waterfall` 是五种里唯一能「包住」别人的。它不是把监听者排成一队依次跑，而是让每个监听者站在下一个的外面，最里面才是发起方给的默认行为。

```ts
waterfall(...args: any[]) {
  const [thisArg, callbacks] = this._resolve('waterfall', args)
  const inner = args.pop()
  const dispatch = () => {
    const callback = callbacks.shift()
    if (!callback) return inner()
    let called = false
    const next = () => {
      if (called) throw new Error('next() called multiple times')
      called = true
      return dispatch()
    }
    return Reflect.apply(callback, thisArg, [...args, next])
  }
  return dispatch()
}
```

几个细节值得记下来。派发的末尾那个参数被当作最内层的 `next`，也就是发起方的默认行为；监听者收到的是 `(...args, next)`，原来的参数一个不少，末尾多一个续延。不调 `next()` 就直接返回，等于短路，默认行为永远不会执行。同一个监听者里 `next()` 调两次会当场抛 `next() called multiple times`。

值怎么传？沿着 `next()` 的返回值往上传。监听者 A 里 `await next()` 拿到的是 B（或默认行为）的结果，A 可以对它做加工再返回，A 的调用者拿到的是加工后的版本。层层往外套，和 HTTP 中间件一个道理。

![waterfall 的环绕语义：监听者包裹 next，可以委托也可以短路](images/02-cordis-dispatch-modes/fig-2.png)

*图 2：瀑布里的监听者是层，不是队列项。委托要把值往上传，短路则让内层根本不跑。*

`agent/pre-step` 就是这条路的代表。调用点在 `packages/core/agent-loop/src/agent.ts`：

```ts
const decision = await this.dispatch.waterfall(
  'agent/pre-step', { messages: claimed, ...position, signal, modelSelection: selection },
  (): Promise<PreStepDecision> => {
    const sections = renderContextSections(assembly)
    const context = this.runtimeContext.project(sections)
    return Promise.resolve<PreStepDecision>({
      kind: 'enter',
      messages: context === undefined ? claimed : [...claimed, context],
    })
  },
)
```

末尾那个箭头函数是默认决策：进入这一步，消息是刚认领的那些，再加上运行时上下文的投影。监听者可以改 `messages`，也可以返回 `{ kind: 'reject' }` 把整步否掉。

真正按「单决策」设计的瀑布是 `approval/request`，它的契约只有一句话：返回一个结果就认领这个请求，或者调 `next()` 交给别人。SDK 服务端的实现就照这个写，不是自己的 agent 就 `return next()`，是自己的就等远端答复，拿到结果直接返回，不再往下传。策略监听者拥有决策权，观察者没有，这条分界就是瀑布模式的核心纪律。

协作式的监听者大多不整体替换，而是改共享对象再委托。`tool-jobs` 里有一个干净的样本，它用 `{ prepend: true }` 抢在普通注册之前，只为了先把输出上限记下来，然后照常 `return next()`：

```ts
ctx.on('tools/pre-execute', (exec, next) => {
  const maxBytes = visibleOutputLimit(ctx, exec)
  if (maxBytes !== undefined) outputLimits.set(exec, maxBytes)
  return next()
}, { prepend: true })
```

`prepend` 只在「必须比普通注册先跑」时才该用。它能抢到的只是位置，抢不到决策权，用多了会让别人对顺序的假设失效。

反过来的坑更常见：一个只想打日志的监听者忘了 `next()`，下游所有人的默认行为就被无声吞掉了，而且不会有任何报错。教程里把这条写成硬规矩：只观察或只标注的监听者必须委托，不委托是刻意的短路。

## parallel：同时扇出，全部等到

`parallel` 把监听者同时点着，然后等所有 Promise 落地：

```ts
const results = await Promise.allSettled(callbacks.map(async callback => Reflect.apply(callback, thisArg, args)))
```

用 `allSettled` 而不是 `all`，是为了让每个监听者都跑完再算总账。有失败就聚合成一个 `AggregateError` 抛出，错误信息里带事件名。返回值一律不收。

`session/flush` 用的是这个模式，契约原话是「每个监听者都跑，调用方等它们全部结束，没有瀑布否决」。落盘这件事天然可以并行：JSONL 后端、SQLite 后端、遥测各写各的，谁也不需要看别人的结果，谁也没有权力阻止别人写。会话存储的 `flush()` 在内部又包了一层 allSettled，跑完所有人之后再抛第一个失败，行为一致但错误更好读。

代价是顺序。并行意味着监听者之间不能有依赖，前一个写下的东西后一个未必看得到。要「先做 A 再做 B」就别用 parallel，用它只会让 bug 变成偶发。

## serial：按注册顺序，一个一个等

`serial` 是 await 版的有序派发。源码就是一个 for 循环加 await，每个监听者跑完再跑下一个，中间遇到非空返回值就停：

```ts
for (const callback of callbacks) {
  const result = await Reflect.apply(callback, thisArg, args)
  if (isBailed(result)) return result
}
```

`agent/created` 和 `agent/turn-stopping` 都是 serial。前者在新 agent 进注册表后按序初始化，全部跑完才放开队列里的输入；后者在 turn 即将关闭时按序检查，把要补的话说完再让边界提交。

有意思的是这两个事件的监听者返回 `void`，谁也 bail 不了。所以在这两处，serial 的作用不是投票，而是「按序 await」：保证顺序，保证都跑完，不保证谁能拦谁。`agent/turn-stopping` 的契约把这一点讲得很直白：结论由数据决定，所以监听者顺序改变不了结果，想让 turn 继续就调 `agent.steer(...)` 往收件箱里塞话，让循环自己再读一遍。

## bail：同步版 serial，第一个答案就收工

`bail` 拿出来单列，是因为「第一个答案赢」这件事本身就是语义。它的实现和 serial 几乎一样，只是不 await：

```ts
bail(...args: any[]) {
  const [thisArg, callbacks] = this._resolve('bail', args)
  for (const callback of callbacks) {
    const result = Reflect.apply(callback, thisArg, args)
    if (isBailed(result)) return result
  }
}
```

`webserver/authorize` 是标准用法，契约写的是「同步裁决一个匹配到的请求，第一个决定获胜」。`slash/input-begin-command` 这类客户端事件也是 bail，返回 `true` 表示这个命令 token 被某个监听者认领了，返回 `undefined` 表示不认领，编辑器继续问下一个人。

bail 的代价就写在签名里：同步。监听者里不能 await，要查数据库、要等用户点确认，这条路走不通，那种决策只能放到 waterfall 上做成异步。

![五种模式在同一条时间线上的样子：并行、串行与一票否决的差别](images/02-cordis-dispatch-modes/fig-3.png)

*图 3：同一批三个监听者，模式一换，时间线上的形状就完全不同。*

## 模式是公开契约，不是实现细节

看一眼 DeepSeek Harness 的事件生产消费矩阵 `docs/event-producer-consumer.md` 会发现，每个事件旁边都标着模式，还标着哪些包在用哪个方法派发它。这张表不是手写的，脚本扫源码里真实的 `emit`、`waterfall`、`serial`、`bail`、`parallel` 调用点生成，再和声明并排放。

为什么要费这个劲？因为改派发方式就是改契约。一个 `emit` 事件改成 `serial`，本来只是旁观的监听者突然能决定流程走向；一个 `waterfall` 事件改成 `parallel`，所有 `next()` 全部失效，包装逻辑当场碎掉。这类破坏不会体现在类型上，只能靠约定。

约定在 DeepSeek Harness 里被做成了可校验的东西。新事件必须在 JSDoc 里写 `@mode` 标签，`gen-cordis-catalog` 缺了标签就直接报错；标签和签名打架也报错，标了 `waterfall` 却没有末尾的 `next` 参数会被拒，有 `next` 参数却标成别的模式同样被拒。生成脚本还会检查每个声明的事件在源码里至少有一个派发点，声明了却没人派发，等于死词汇，同样过不了。

![真实事件各自用哪种派发模式](images/02-cordis-dispatch-modes/fig-4.png)

*图 4：几个真实事件和它们的模式。瀑布集中在「可以被拦截的决策」，bail 集中在「同步的一次性裁决」。*

## 一个容易踩的坑：包了一层，契约别跟着变

写包装型监听者时最常犯的错，是顺手重新拼一个返回值。

`agent/pre-step` 的决策对象不只有 `kind` 和 `messages`，还有一个 `startsRequestSeries`：它声明这一步要不要开启新的请求序列，决定循环会不会重新记一份 `request/header`。如果你这样写：

```ts
return { kind: 'enter', messages: [...messages, extra] }
```

`startsRequestSeries` 就丢了。下游看到的是一份「没有声明」的决策，循环照默认处理，本来该新开的一段请求序列不会新开，日志里少一条 `request/header`。编译器也不会提醒你，因为这个字段是可选的。

正确写法是把下游结果原样透传，只改自己真正要改的那一个字段。`packages/experimental/hooks-claude-code/src/index.ts` 里就是这么写的：

```ts
const downstream = await next()
const ours = contextFrom(merged)
if (!ours || downstream.kind !== 'enter') return downstream
return { ...downstream, messages: [...downstream.messages, ours] }
```

`docs/architecture.md` 把这句当成硬规则写了下来：包装型监听者用 `{ ...decision, messages }` 保留那份声明。一句话，包装的语义是「加上我的」，不是「换成我的」。

## 收个尾

五种派发，本质是五种问句。要不要等？要不要按序？要不要收返回值？谁能提前喊停？把这些问题的答案定下来，插件的作者才知道自己能做什么，内核的作者才知道别人能改什么。

`emit` 让步，`waterfall` 能包，`parallel` 扇出，`serial` 排队，`bail` 一票定音。选错模式不会立刻炸，只会在某个插件的组合下变得难以解释。你写监听者之前，先回答一句「我凭什么改道」，答案通常是「不该」，那就选 `emit`。

事件讲完，下一个问题是这些插件怎么被装到一起：一个 profile 里挂几个 bundle，bundle 里又怎么用 patch 覆盖别人的配置。下一篇[《一个二进制四种产品：DeepSeek Harness 的 profile、bundle 与 patch》](03-profiles-bundles-patches.md)。
