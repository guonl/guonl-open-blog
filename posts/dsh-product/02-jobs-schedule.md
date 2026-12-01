# 后台任务与定时：DeepSeek Harness 怎么让 agent 不在场也能干活

![深色背景上，一条命令被交给后台进程，另一条定时规则挂在宿主上等待未来某个时刻](images/02-jobs-schedule/cover.png)

*2026-12-01 · 产品形态与工程*

## 关机三天，回来只收到一条提醒

你给自己设了一个定时任务：每个工作日早上九点，让 agent 检查一遍部署状态。

周五下班关机，周一请了一天假，周二上午十点才开机。这中间错过了周一和周二两个九点。你打开界面，等着看会不会一口气涌出两条提醒，结果只有一条，讲的是最近那个错过的时刻。

这个行为不是漏了。`docs/subsystems/schedule.zh.md` 里写得很直白：只追赶最新一次的策略保留已提交的下界，投递最新到期时点一次，再提交第一个未来时点。错过的间隔被合并，不逐次重放。

同一套系统里还有另一种「不在场」。你让 agent 跑一遍完整测试，它把命令丢进后台，回一句「跑起来了，我接着看别的」，然后继续改代码。这时候你关掉浏览器去开会，回来打开界面，那条命令的输出还在，一行没丢。

两种不在场长得很像，其实是两条完全不同的路：一个活在进程里，进程没了就没了；一个存在磁盘上，跨重启还在，但投递那一刻系统必须在运行。DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写）把它们做成了两个子系统，`packages/jobs` 和 `packages/schedule` 两个包组各自一套。

这篇分别拆这两条路，然后说清一件容易混淆的事：它们和子代理的委托不是一回事。

基于仓库当前的 developer preview 版本，接口会变；代码片段都标了文件路径。

## 两种不在场，都不是云端

先把最容易误读的地方钉住。

后台任务没有跑到别处去。`dsh-jobs-local` 是进程本地实现，注册表在内存里，输出环也在内存里，harness 进程一退出，全部环与名册就没了。定时任务好一些，它落在 `<DSH_HOME>/storages/schedule.json`（或 SQLite 的同一个域里），重启后还在，但它的调度器是宿主里的一个定时器。宿主不跑，什么都不会发生。

写进 Session 日志的只有生命周期元数据，`job/registered` 和 `job/settled` 两条记录，执行资源始终在进程里。schedule 写进去的是任务本身，所以它跨重启还在，但也因此必须有个宿主在跑才会到点。

![后台任务活在进程内，随进程消失；定时任务存在磁盘上，跨重启还在，但投递仍需宿主在运行](images/02-jobs-schedule/fig-1.png)

*图 1：两种不在场的时间轴。上面那条在进程结束时一起结束，下面那条跨过重启继续等，但等待的场所始终是宿主。*

## `bash-3f2a9c1d4e5b6a7c`：id 故意可猜

后台任务的 id 长这样：一个 kind，一个短横线，16 位小写十六进制。分配代码就在 `packages/jobs/jobs-local/src/index.ts`：

```ts
let id: JobId
do {
  id = brandString<JobId>(`${spec.kind}-${randomUUID().replaceAll('-', '').slice(0, 16)}`)
} while (this.store.has(id))
```

`JobId` 本身在 `packages/jobs/jobs/src/brand.ts` 里只是一个品牌化字符串，构造函数不做任何校验。

16 位十六进制，猜是猜不出来的。问题在于这种 id 会出现在工具输出里、会话日志里、界面列表里，被人看见一次就等于交出了地址。这套设计没有假装它是秘密，而是把边界放在授权上。

所以 `list`、`get`、`read`、`readAt`、`kill`、`wait`、`remove` 每一个都收一个可选的调用方 `SessionId`。不传，你只能看见无主任务；传了，你还能看见那个会话拥有的任务。看别人的任务会拿到 `JOB_FOREIGN_SESSION`，不是「找不到」。

这条原则值得单独记一句：把 id 当密码用，是这类系统最常见的一处假安全。

## kind 是一张能被别人往里加的表

id 的前缀叫 kind，它不是枚举，是一张可合并扩展的 map。`packages/jobs/jobs/src/view.ts`：

```ts
export interface JobKindMap {
  bash: 'bash'
}
export type JobKind = JobKindMap[keyof JobKindMap]
```

仓库里自带的那一项是 `bash`。其他包在自己文件顶部声明合并就行，`packages/workflow/tool-workflow/src/index.ts` 加了 `workflow`，`packages/experimental/tool-terminal/src/index.ts` 加了 `pty-send`：

```ts
declare module '@deepseek-ai/dsh-jobs' {
  interface JobKindMap {
    workflow: 'workflow'
  }
}
```

注册表把这些值当作不透明的 id 命名空间，一个也不认识。它不需要认识：控制命令对任何 kind 都一样。这正是「加一个新生产方不用改注册表」的实现方式，也是 DeepSeek Harness 里所有「可合并扩展的表」共用的形状。

有个细节对得上：`JobView.kind` 的类型是 `string`，不是 `JobKind`。浏览器 bundle 或 Remote codec 只看得到自己那份程序编译进来的合并结果，跨进程那一侧必须留成开放字符串。

## 生产方交一份 spec，拿回一个 handle

发起一个后台任务只有一个入口：`ctx.jobs.start(spec)`。spec 里写 kind、一行给模型看的 label、拥有者会话、可选的 `toolCall`、可选的字节上限，以及一个同步的 `run(job)` 启动器。

`start` 的顺序是刻意的：先把所有可能失败的检查做完，再调 `run`，`run` 返回之后注册不可能再失败。`packages/jobs/jobs-local/src/index.ts` 里能看清这几道检查：

```ts
if (!this.servesOwner(owner)) {
  throw new JobError(
    'background jobs unavailable: no job controller serves this agent (load @deepseek-ai/dsh-tool-jobs in its composition)',
    'JOB_CONTROLLER_UNAVAILABLE',
  )
}
```

`servesOwner` 这一道最容易被跳过。一个 agent 的组合里如果没有任何 job controller，它的生产方就不许启动工作，因为启动了也没人能收、没人能停。加载 `dsh-tool-jobs` 就是附加一个 controller。

接着才是并发上限 `maxConcurrentJobsPerOwner`（默认 10，按精确拥有者统计运行中与停止中的记录），再往后才分配 id、创建环、调 `run`。

子系统文档把这条原则写成一句话：访问控制依赖拥有者授权，而非 id 的保密性。

看一个真实生产方。`packages/shell/tool-bash/src/index.ts` 里，bash 工具把命令注册成 job：

```ts
const id = registry.start({
  kind: 'bash',
  label: args.command,
  toolCall: { callId: exec.callId, rootCallId: exec.rootCallId },
  ...exec.agent ? { owner: exec.agent.id } : {},
  output: processSources(() => proc),
  run: () => {
    const job = processJob(/* 省略：把 spawn 结果接成 job 的 done 与 cancel */)
    hooks = job
    return { done: job.done, cancel: (reason) => { stopped = reason; job.cancel(reason) } }
  },
})
```

注意 `output: processSources(...)` 那一行。生产方不需要自己把子进程的输出搬进环，它交出一个非消耗的偏移读取器，注册表按自己的节奏（`pumpPollMs`，默认 150 毫秒）去泵，结算之前再排干一次。所以生产方的 `done` 里不用折任何输出进去，只要保证资源释放了。

这个分工可以概括成一句话：生产方拥有执行资源，运行时拥有身份、访问、生命周期状态和输出环。两边各自只被问到自己那一半。

还有一个可选能力的好例子。同一个文件里，`jobs` 服务是作为参数传进工具工厂的：组合里有 `ctx.jobs` 就注册带后台的版本，没有就退回只在当前调用里等的版本。注册表的装卸会在同一个 fiber 里换掉工具实现。功能不是硬依赖，是可以缺席的。

![生产方交出 spec 与启动器，注册表管身份、访问、状态和输出环，模型与人从两条不同的路读取](images/02-jobs-schedule/fig-2.png)

*图 2：生产方与运行时的分工，以及环上两条互不干扰的读路径。*

## 输出环：模型读的和人看的是两条路

每个 job 有一个有界环。`stdout` 和 `stderr` 会进模型的消耗式读取，`log` 只到观察者，永远不进模型。结算时环被封流，保留量裁剪到结算上限。

两个读方法差别在这里：`read(id, caller)` 从模型游标开始读并推进游标，`readAt(id, from, caller)` 按绝对字节偏移读保留块，不动游标。浏览器的任务面板走的是后者，所以人盯着输出面板看得再久，也不会消耗掉模型本该读到的那段。

游标只有一个，观察者可以有很多。环淘汰了字节之后，读者会拿到 `lossy` 而不是一个错误；拉取源保留的 spill 文件路径作为 job 元数据一直留着，所以缺口 chunk 被淘汰之后，提示里仍能点名字节去了哪个文件。

## 控制命令只有三条

模型看到的是三个工具，`job_output`、`job_list`、`job_kill`。人与浏览器看到的是同名的一层 Remote：`job.list`、`job.follow`、`job.kill`。

状态机很短：`running`，可能经过 `stopping`，然后恰好落在一个终态上，`completed`、`killed` 或 `failed`。生产方特有的事实不进状态机，运行期间放 `JobView.progress`，结算后放 `JobView.detail`。

`job_output` 的等待有三种结束方式：任务结算、到达超时、或者当前步骤排队了用户写的消息（steer）。后两种都返回当前状态、让任务继续跑，状态行会写成 `[status: running, user steered]`。这个设计解决的是一个具体的烦人问题：模型等一个长任务时，你插一句话进去，它不该卡在那里等满超时。

结算之后还有一步容易漏。通知发不发，取决于这次结算有没有被某个等待者收走。注册表的 `settled` 事件带一个 `awaited` 字段，为真表示刚释放了一个存活的 `wait`，它的调用方已经拿到了终态，负责播报的插件就跳过不发。少了这个字段，同一个完成会被报两次：一次在工具结果里，一次在通知里。

## schedule 不在 Session 里

现在换一条路。

定时任务的第一句话是：它独立于 Session 的激活状态。读、列、改、删都不激活目标会话，只有投递会创建或恢复一个。这也是 DeepSeek Harness 里少数几个不挂在会话上的服务，读它的管理 API 不会产生任何会话副作用。宿主打开时把全部任务读进内存校验一遍，之后所有筛选、排序、分页都在内存里做，SQLite 里那列 `value` 对它是不透明文本。

这一条决定了界面能做什么。自动化任务页面可以列出一个指向已删除会话的任务，可以查它的投递历史，而不会因为「读一下」把一堆会话唤醒。

七种时间类型共用一个求值器，值类型在 `packages/schedule/schedule/src/types.ts`：

```ts
export type ScheduleTiming =
  | { readonly kind: 'after'; readonly after_seconds: number }
  | { readonly kind: 'at'; readonly at: AtInput }
  | { readonly kind: 'every'; readonly every_seconds: number }
  | { readonly kind: 'daily'; readonly daily: DailyInput }
  | { readonly kind: 'weekly'; readonly weekly: WeeklyInput }
  | { readonly kind: 'cron'; readonly cron: CronInput }
  | { readonly kind: 'rrule'; readonly rrule: string }
```

`cron` 是规范五字段 Vixie 语法，`rrule` 是有界 RFC 5545 子集，两者都由 `packages/util/time` 负责解析和有界发生时点计算。这里有一条明确的规矩：Cron 记录从不转成 RRULE。读取、改名、改目标、重启，都保留它存下来的表达式和时区作为权威来源。转换会丢掉语义，特别是 Vixie 那条「月内日期或星期任一匹配即可」的规则。

目标只有三种：

```ts
export type ScheduleTarget =
  | { readonly kind: 'session'; readonly sessionId: SessionId }
  | { readonly kind: 'new_once'; readonly sessionId: SessionId; readonly create: ScheduleSessionCreateSpec }
  | { readonly kind: 'new'; readonly create: ScheduleSessionCreateSpec }
```

`session` 每次投到同一个会话；`new_once` 创建时先预留一个 Session id，首次投递创建它，之后复用；`new` 每次投递新建一个。省略目标时默认 `new_once`。后两种需要嵌入环境提供 Session 创建能力，SDK 组合缺这个能力时就在保存前拒绝，已有 `session` 目标的任务照常能用。

![七种时间类型与三种投递目标的正交关系，以及各自的准入约束](images/02-jobs-schedule/fig-3.png)

*图 3：时间与目标是两个独立的维度。改时间类型不必改目标，换目标也不必重写时间规则。*

## `submit` 等的是收件箱落盘

插件想往一个已存在的任务里送观察结果，调 `ctx.schedule.submit(id, candidate)`。这是本地服务方法，不是 Remote 方法。

它的语义有一句话必须记住：Promise 成功代表 Session 收件箱和任务回执都持久化了，不代表模型跑完了。源码注释写得很清楚：

```ts
/**
 * @returns Resolves when the Session inbox and task receipt are both persisted, not when the model responds.
 */
async submit(id: ScheduleId, candidate: AutomationCandidate): Promise<void> {
  this.ctx.fiber.assertActive()
  const runtime = this.runtime
  if (this.stopping || runtime === undefined) {
    throw new SourceError('The Schedule runtime is unavailable.', 'SOURCE_TASK_RECEIVER_UNAVAILABLE')
  }
  await runtime.deliverSource(id, candidate)
}
```

为什么要这样定？因为等模型跑完会把调用方和生产方绑在一条时间线上。一个监控插件每五分钟报一次状态，如果每次都要等模型答完，插件就被模型的推理速度绑架了。定成「等落盘」，责任边界就清楚了：自己限速、自己持久化观测状态、自己排空没结束的调用。剩下的不归它管。

准入的拒绝码也是照这个边界分的：任务不存在是 `SOURCE_TASK_UNAVAILABLE`，任务已暂停或结束是 `SOURCE_TASK_INACTIVE`，任务正在执行、还在最小投递间隔内、或正在恢复上一条没完成的投递，则是 `SOURCE_TASK_BUSY`。被拒的候选不会被排队，直接退回给调用方。观察文本的 JSON 编码上限是 10 MiB，超了以 `SOURCE_INPUT_TOO_LARGE` 拒绝，不截断也不偷偷改写。

这里有一个诚实的代价：准入没有公平性上界。一个以最小间隔不停发布的 source 可以无限推迟定时发生时点，而任务存的 `scheduledAt` 一直不变。文档把这条写在明面上，要求 source 生产方自己限速。

![submit 的回执边界：候选进入 FIFO、解析目标、写入会话收件箱、等 flush 确认、再写任务回执](images/02-jobs-schedule/fig-4.png)

*图 4：`submit` 承诺的那条线画在回执上，不在模型的回答上。线以下是生产方自己的责任。*

## 同一条 FIFO 管住所有写入

管理写入、定时投递、手动执行、source 投递，全都走同一个串行队列。实现在 `packages/schedule/schedule/src/index.ts` 里，短得可以整段看完：

```ts
private serialize<T>(work: () => Promise<T>): Promise<T> {
  if (this.stopping) return Promise.reject(new SourceError('The Schedule service is stopping.', 'SOURCE_CLOSED'))
  const pending = this.chain.then(async () => {
    const settled = Promise.withResolvers<void>()
    this.operation = { settled: settled.promise, controller: undefined }
    try {
      return await work()
    } finally {
      this.operation = undefined
      settled.resolve()
    }
  })
  this.chain = pending.catch(() => undefined) // Preserve FIFO progress after the caller receives the failure.
  return pending
}
```

一条 promise 链就是队列。`this.chain = pending.catch(...)` 那一行是全部要害：失败不能把队列卡死，否则一次写盘出错之后整个 Schedule 就再也不动了。

准入检查放在队列**里面**，不在外面。所以「任务还活动吗」「目标会话归档了没」这些问题的答案，是拿到槽位那一刻的答案，不是排队之前的。取消信号也在进队列之后、开始写盘之前再检查一次，已经开始写的写入不回滚。

## 投递至少一次，回执只证明落盘

两份存储，两次提交：Session 收件箱先持久化，任务回执后写。中间崩一次，重启后会再投一次。文档的结论很直接：投递至少一次。

所以回执的含义必须被收窄。`scheduledAt`、`deliveredAt`、`messageId`、`targetSessionId` 四个字段，确认的是「消息进了目标会话的收件箱」，不是「模型执行了」。界面上要把这句话讲清，否则用户看到一条成功回执，会以为提醒已经被处理。

重复投递这一面也有对应的防抖。单任务最小投递间隔 60 秒，`new` 目标可以用 `newSessionIntervalSeconds` 抬到最多一周。下界从哪算有明确定义：任务保留了已存发生时点，就按最新回执的 `scheduledAt` 算，投递延迟不会漂移重复计划。

指向某个会话的活动任务还会参与它的归档准入。归档一个还在被定时投递的会话，停止操作会在同一个 FIFO 里把这些任务删掉，而不是让它们继续往一个隐藏的会话里塞消息。

## 和子代理的分岔

这三件事经常被混成一件事，其实它们解决的是三个不同的问题。

子代理解决的是「谁来做」。委托有一份契约，有父子谱系，有明确的启动期能力旗标，返回值交回父代理。面向模型的委派工具会在当前调用者的收件箱上等一个结果，这条等待是委托语义的一部分。

后台任务解决的是「做完之前我先走开」。它没有父子关系，只有一个拥有者会话；它可以在没有任何人等待的情况下结算，然后靠通知去唤醒一个空闲的 agent，或者注入到正在运行的那一步里。

定时任务解决的是「未来的某个时刻」。它连拥有者都不绑定，只绑定一个投递目标；它的真相在宿主存储里，读它、改它都不会惊动任何会话。

一句话分辨：委托是同步的，任务是宿主级的，定时是跨时间的。三者在 DeepSeek Harness 里各有各的包，没有一个是另一个的特例。

## 这笔账

收益可以说得很具体：一个长命令不再堵住 agent 的下一步；输出可以同时被模型和人对读而不互相偷吃；定时任务跨重启活着，且只补最近一次，不会在开机时被三天的积压淹没；`kind` 是可合并的表，加一个生产方不用改注册表。

代价同样具体，而且都写在限制章节里。

后台任务是进程本地的，跨重启的持久执行需要另一个实现整份契约的后端，得先重新想清身份、重启、所有权和观察语义。已结算的记录会一直列着直到被显式移除，注册表对它们不设数量上限。

定时任务的管理范围是整个宿主，没有任务级授权；模型工具层拒绝委派调用方，Schedule 拒绝委派会话当目标。宿主必须运行，恢复、创建、入队或写盘失败会保留任务并告警，没有重试循环。JSON 后端打开时把整个单元读进内存，分页限制的是响应条数，不是内存和写入成本。

`new` 目标每次投递新建会话，可以重叠运行，没有并发上限。

这些不是待修的 bug，是这一层愿意承担的边界。判断一套 agent 系统能不能长期用，看的往往不是它能跑多快，而是它对「不在场的时候会发生什么」有没有明确答案。

上一篇讲的是界面怎么由互不认识的包拼出来：[《DeepSeek Harness 的界面是怎么拼出来的：client-modules、slots 与 api-gateway》](01-web-client.md)。
