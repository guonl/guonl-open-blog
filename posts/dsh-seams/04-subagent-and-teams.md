# 子代理与 Agent 团队：DeepSeek Harness 的委托、任务 DAG 与谱系

![一个根代理分出一个子代理，旁边是一块共享任务板](images/04-subagent-and-teams/cover.png)

*2026-11-30 · 能力接缝与安全*

## 一个子代理，能力边界差在哪

父代理手上有个活：把这五个仓库的构建脚本过一遍，看有没有写死的内网地址。

自己一个个看也行。也可以开一个子代理，把孩子看到的东西收进一份报告拿回来。选后者之前先答一个问题：子代理和主代理，能力边界差在哪。

差的不在「会不会用 bash」，两边是同一个进程里的同一套工具。差的是谁在什么时刻决定了什么：子代理的权限范围在启动那一刻就定死，它自己没法从内部拓宽。每个进程内子代理的 runtime context 里都钉着这句话：

```markdown
You are a delegated subagent: your permission scope was fixed when you were started and cannot be
widened from inside this session — operations that require approval are rejected automatically.
```

这段在 `packages/subagent/subagent/src/child-agent.ts` 里，父代理的提示词里没有。

一句话概括这条边界：孩子不是缩小版的父代理，它是一个在启动那一刻被钉住权限、之后只能向上汇报的执行者。这是 DeepSeek Harness（仓库和命令里的缩写是 `dsh`）里最容易被忽略的一处设计。

子代理不是功能特例，它是一处接缝：一份「委托」契约，后面挂着一排差异极大的实现。这篇顺着这条委托链拆三件事：谁能干什么，任务之间怎么排队，谱系怎么记在日志里。读完会发现，这三件事决定了多代理到底省不省钱。

这篇基于仓库当前的 developer preview 版本，接口会变。

## 契约只有几个字段

`SubagentProvider` 在 `docs/subsystems/subagent.md` 里列全了：

```ts
interface SubagentProvider {
  readonly name: string
  readonly capabilities: SubagentCapabilities
  readonly inheritsParentContext: boolean
  readonly agentRouteDefaults?: Readonly<{ provider: string; model: string }>
  start?(request: ResolvedSubagentStartRequest): Promise<SubagentRun>
  prepareContinuable?(request: ContinuableCreateRequest): Promise<ContinuableCreateSpec>
}
```

两个执行方法，二选一或者都实现。`prepareContinuable()` 存在，就选了「本地可续子代」这条路：它只交出一份数据 `ContinuableCreateSpec.seed`，内容是父日志里那一段完整的已完成 turn 前缀，或者什么都没有。子代理的 Agent、句柄、回合、销毁，provider 一概不碰，归 continuation manager。`start()` 走另一条路：交出一次执行，一个 `SubagentRun`。

`capabilities` 是四道启动期旗标：`agentOptions`、`agentPreset`、`outputSchema`、`depthLimit`。服务在动 provider 之前先把请求和旗标对一遍，缺哪个就在启动前拒绝。DeepSeek Harness 里注册的六个 provider，旗标分布本身就是一张设计图。

| provider | 形态 | 启动期旗标 | 带父上下文 | 能续 |
| --- | --- | --- | --- | --- |
| `spawn` | 进程内新起，空对话 | 4 / 4 | 否 | 能 |
| `fork` | 进程内新起，播种父历史 | 3 / 4 | 是 | 能 |
| `acp` | 另一个进程，Agent Client Protocol | 0 / 4 | 否 | 不能 |
| `codex` | 另一个产品，app-server 协议 | 0 / 4 | 否 | 不能 |
| `claude-code` | 另一个产品，Agent SDK | 0 / 4 | 否 | 不能 |
| `dsh-sdk` | 另一个 dsh 运行时，stdio JSON-RPC | 1 / 4 | 否 | 不能 |

`acp` 的源码注释很直白：进程外的孩子兑现不了 `agentOptions`、`agentPreset`、`outputSchema`、`maxDepth`，所以它一个都不宣称。反过来，`dsh-subagent-dsh-sdk` 认了 `agentOptions`，因为它能把这条路由合并进独立运行时的默认值。

从「同一进程里再起一个我自己」到「把一次委托发给 Claude Code」，隔的是整套生命周期，不是几个参数。上层看到的却是同一个东西：挑一个 provider 名，交一份 spec，等一个结果。

![提供者契约在左，右侧六个后端差异极大](images/04-subagent-and-teams/fig-1.png)

*图 1：一份契约，六个后端。能力旗标声明各自能兑现什么，服务在启动前对账。*

## 启动期能力与运行期能力

界线划在这里：创建时确定的东西，和跑起来之后才有的动作。

创建时确定的都进 `SubagentStartRequest`：`cwd`、`prompt`、`agentPreset`、`agentOptions`、`outputSchema`、`maxDepth`、`parent`、`signal`。它们在子代理发布之前落定，写进会话日志。

跑起来之后才有的只有三个动作，而且都不在 provider 上，在 `ctx.subagents` 这个运行时服务上：`sendMessage()`、`interrupt()`、`selectModel()`。

为什么切在这里。很多事创建时就已冻结。`subagent/descriptor` 是一条只写日志的会话事件，不进模型历史，跨压缩保留，记身份和委托后端；模型选择不进描述符，进孩子自己的 `model/selection` 事件。于是重放一段历史只依赖日志本身，不依赖进程里还活着什么。

结构化输出更能说明问题。`outputSchema` 是 activation 级的：结果提交后输入关闭，冷恢复不继承 schema。它是一次执行的配置，不是孩子的长期属性。

这条界线看着像分类癖，其实决定了重启之后还能恢复什么。凡是需要先问「进程里还有谁在跑」才能确定的状态，都没资格写进描述符。

![启动期冻结的能力与运行期才有的动作分列两侧](images/04-subagent-and-teams/fig-2.png)

*图 2：左侧写进日志，右侧每次都要重新鉴权。*

## 激活请求与本地子代

一次委托在代码里叫 activation。`startActivation(spec)` 收一份 `SubagentActivationSpec`，回一个 `SubagentActivation`：

```ts
interface SubagentActivation {
  readonly childId: SessionId
  readonly name: string
  readonly messageId?: MessageId
  readonly result: Promise<SubagentResult>
  dispose(): Promise<void>
}
```

`messageId` 只有本地孩子有，因为有本地收件箱。`dispose()` 只停这一次激活，不是后来的某次恢复。

拥有运行期树成员资格的是 `SubagentManager`（`packages/subagent/subagent/src/manager.ts`）。它持有启动、消息准入、容量、所有权和销毁。一个本地孩子有一份持久会话和至多一个活着的激活，管理器替它预留身份和容量，管输入准入和冷恢复，也管它必须先于父级销毁。

容量是硬约束。`maxActiveSubagents` 默认 8，`capacityOf(caller)` 返回 `{ running, limit }`。满了就报 `ACTIVATION_LIMIT_REACHED`，不排队：一个等着孩子的父代理，不该去等自己被占住的那个槽。

`delivery` 决定结果发给谁：`'parent'` 会给模型发完成通知，`'caller'` 只把结果还给调用方。

## 作用域与谱系：两件事，别混

这段最容易被写成「子代理继承父代理的能力」。不对。

一次注册要么全局，要么归属恰好一个 scope key。两级，扁平，没有第三种。`docs/glossary.md` 把这点和继承写在同一行：scoped 注册不会往子代理那边继承，子树行为用谱系数据表达，永远不用 scope 结构。

实现上，`ScopedLayers.merge()` 会顺着 `scopeChainOf` 把祖先层叠进来，但 DeepSeek Harness 不靠这个表达子树。生产代码里调 `bindScopeParent` 的只有一处：`packages/preset/agent-preset-registry/src/index.ts` 的 `join()`，把 agent 的 scope 键绑到预设那一代的键上，服务的是预设换代。子代理这边没有这层绑定，`packages/core/agent-loop/src/agent.ts` 里就是一句 `createScope(loopCtx, this)`，不带父级。所以子代理的 scope 链实际是单节点，「父的注册漏给孩子」这件事不存在。

孩子能看见什么，由它的 preset 装配决定，加上显式的收窄。`child-agent.ts` 装配孩子时，历史描述符里的 persona 和 `toolFilter` 会被重新贴上，`childCtx.tools.restrict(composition.toolFilter)` 就是收窄的落点。要给孩子换一套工具，改它的 preset，或者在它自己的 `agent.ctx` 上注册。

子树关系走的是另一套数据，`docs/glossary.md` 管它叫 lineage：`parentSession`、持久的 `delegationDepth`、运行期的 `subagentDepth`。`packages/subagent/subagent/src/depth.ts` 里，`delegationDepthOf()` 取这两者的较大值，运行时的值只能加深不能减。

谱系不影响可见性，但它管着另外三件事：深度上限，超了报 `DEPTH_EXCEEDED`；谁能打断谁，`SubagentInterruptAuthority` 里的 `ancestor` 必须是一个活着的、精确的创建祖先；消息能不能送到，目标必须和发送者在同一个根树里。

![左侧是谱系数据，右侧是各自独立的 scope](images/04-subagent-and-teams/fig-3.png)

*图 3：可见性归 scope，层级关系归数据。孩子的工具集不来自父链的叠层。*

## 消息、中断、换模型

`sendMessage()` 要求精确活着的发送者，目标 Session id 在同一棵根树里。根和可续成员可以跨分支发消息。目标在跑，消息作为 Steer 在下一个 step 到达；目标空闲，起一个 turn；目标不在，冷恢复。冷恢复只恢复目标自己，它的创建祖先可以一直离线。

消息进日志时带 `AgentMessageSource`（`kind: 'agent-message'`，`form: 'relay'`，带真实发送者的 Session id）。子代理结束时那条不是它说的话，而是运行时对「这孩子怎么了」的陈述，用另一个 kind：`SubagentSettledMessageSource`（`kind: 'subagent-settled'`，`form: 'notice'`）。合并会让一份记录把子代理没说过的话算在它头上。

`interrupt()` 的鉴权是 `user` 或者精确活着的祖先。它是 fire-and-return：cancel 信号在函数返回前发出，但目标可能还在跑，直到它自己观察到信号。未认领的排队消息、activation、已经发布的子代都保留，认领过的工作不回队。

`selectModel()` 改的是孩子后续 step 和冷恢复用的模型，不产生消息，不动用户默认值。已经备好的那个 step 保留旧模型。

对长任务，父代理可以在半路把孩子的方向掰回来，不必杀进程重来；可以前半程给他一个便宜的模型，卡住了再换强的；孩子也能主动发消息说「这里有个发现会改你的判断」。代价是每个动作都要过孩子的锁和持久化屏障，`selectModel` 还有一个 `PERSISTENCE_UNCONFIRMED` 的中间态：选择可能已经生效，耐久性未知。

## Agent Teams：多出来的是任务政策

模式记在根会话里：`team/mode` 事件保存选择，投影成 `agentTeam.enabled`。新会话默认关闭，只有根能调 `setEnabled()`，后代共享这份选择。关掉之后，Team 的工具和引导从后续 step 里消失，任务和孩子都还在。

打开之后拿到的是共享任务板。每条任务是一份完整快照：

```ts
interface TeamTaskSnapshot {
  readonly id: TeamTaskId
  readonly revision: number
  readonly subject: string
  readonly description: string
  readonly status: TeamTaskStatus
  readonly ownerId?: SessionId
  readonly ownerName?: string
  readonly blockedBy: TeamTaskId[]
  readonly writeScopes: string[]
}
```

`id` 是 `task-<n>`，`TeamId` 只是根 `SessionId` 的品牌类型，Team 不维护第二套成员身份，成员来自 subagent 运行时的发现。

四个状态：`pending` 是还没开工或被释放，`in_progress` 带所有者，`completed` 能解锁下游，`deleted` 是留在历史里的墓碑。`blockedBy` 必须指向非删除的任务，图要保持无环。`writeScopes` 是归一化的、建议性的路径前缀，不是锁。

每次变更都是 compare-and-set：`revision` 每次改动加一，拿旧版本提交会撞上 `TEAM_TASK_STALE_REVISION`。领任务只能领 `pending` 且依赖全完成的任务，否则 `TEAM_TASK_BLOCKED`。改派只有根能做，其他成员自己领自己的。没有自动释放：空闲、被中断、进程退出、任务失败，都不会放掉所有者。

对比一下就明白这一层为什么必须有。两个成员同时领同一个任务，没有 compare-and-set 的话，后提交的那个会静默覆盖前一个，而两个人都以为自己手上有一份活。

![共享任务板上四个任务的依赖关系与所有者](images/04-subagent-and-teams/fig-4.png)

*图 4：任务、归属与依赖都记在根会话日志里，变更走整体快照加 compare-and-set。*

历史邮箱还在，但不再投递。`TeamMessageSnapshot`、`TeamMessageSource` 仍然可解码，Team 永远不送它们。成员之间说话用的就是前面那套 `send_message`。

Web 那边看到的是根会话发布的 `agentTeam` 投影：非删除任务的视图，加一个 `failure` 字段报告第一条被拒绝的持久化记录。成员列表不在这份投影里，那归 subagent 的发现机制。重放时投影按 `TeamId` 挑出任务记录，叠上会话自己的模式选择，顺序和时间由会话事件的 `seq` 和 `time` 决定。

一句话收紧：团队是加在同一个根会话上的一层任务政策，不是另起一套并发。它不建隔离工作目录，不跨进程协调，不自动释放所有权，任务变更也不结束 `wait_agent`、不往收件箱塞消息。要有人行动，就得有人显式发一条消息。

## 为什么子代理关系要能持久查询

答案在父代理重启的那一刻。进程内激活全都没了，`ctx.agents` 里一个孩子也不剩，但这棵树还在日志里。

`subagentCatalog` 是父拥有的投影，列本地孩子和 `delivery: 'parent'` 的外部孩子；`caller` 交付的外部执行不进目录，它们的成员记录归调用方。目录条目在创建时记一次成员资格，不记执行状态。

`listDescendants(rootSessionId)` 递归读这些目录，稳定先序，保留每个父的事件顺序。每行带目录父 id、离根的边数 `depth`，以及当从根到它的每一段都有名字时的完整 `path`。读不到的分支只停那一条，报 `corrupt` 或 `unavailable`；模式未知的条目报 `unsupported`，但仍然是可以穿行的节点。

「存在」和「完成」在这里是两件事。目录不记执行状态，`list_agents` 报的 `running` 和 `inactive` 只说 turn 活跃度，说不了任务成败。这条克制是有意的：一个成员可能被另一个进程激活，快照本来就不该冒充承诺。

名字就是地址。根永远是 `lead`，后代的全名是从根开始的斜杠路径，比如 `reviewer/checker`。名字在一个创建者的孩子之间唯一，永久占用，不能改也不能回收。`resolveName(caller, name, signal)` 把名字换回 Session id，再由调用方鉴权，解析本身不授权。

## 一个判断：真实代价是协调成本

多代理的账通常算在 token 和延迟上，真正的成本在另外四处。

消息。一次委托至少三条消息：初始 prompt、完成通知、中途可能一次 relay。每条都进日志、进上下文，都占 KV cache 前缀之后的位置。

任务归属。没有自动释放，没有文件系统锁。`writeScopes` 只在你愿意听时有效，bash、格式化工具、代码生成器绕过它，冲突检测要人来做，最终 diff 要有人看。

失败传播。`stopReason` 有五档：`completed`、`aborted`、`error`、`max-tokens`、`refusal`。非 `completed` 意味着 `output` 可能只是半截。`dispose()` 失败不会覆盖已经捕获的结果，于是「结果拿到了、清理失败了」是一种合法状态，父代理得自己判；子代理再往下有子代理时，这个判断要递归着做。

可观测性。树有多深，谁在跑，谁卡住了，信息散在目录、状态、事件、任务板四处，没有全貌。

所以默认应该少开子代理。串行的活交给同一个代理，它本来就在那个上下文里。只有两种情况值得委托：任务真的能并行，孩子之间不互相等；或者需要隔离上下文，孩子不该看见父代理这一整段历史，比如要一份干净的第二意见。

`maxDepth` 默认 `1`、`maxActiveSubagents` 默认 `8`，DeepSeek Harness 这两个默认值就是这套判断的写法：只许一层，最多八个。

## 十六篇走完

从一个判断出发：一切皆插件，于是内核薄，功能都住在外面的包里。撑住它的是 Cordis，服务、注入、事件、副作用。装配靠 profile、bundle、patch 层层叠上去。运行时只有一份真相，就是会话日志，模型看见的必须被记下来。工具调用要过一条流水线，每一道都有位置可以插。能力做成接缝，换一个提供者就能换掉整个产品，而安全是接缝的边界：默认拒绝、fail-closed、最小权限。上下文会满，所以有压缩；任务可以拆，所以有子代理和团队。

到这一篇，被复制出去的是最小的一件事：一个会话，加一个能收消息的收件箱。谱系记在日志里，可见性留在各自的 scope 里，团队在根会话上加一层任务政策。三样东西都从「会话是真相」这一条长出来。

如果只记得一句：DeepSeek Harness 把复杂度放在了装配上，把简单留给了运行时。想加东西，先找接缝；找不到接缝，才去碰循环。

系列从这里开始，[《DeepSeek Harness 是什么：一个把「一切皆插件」做到底的 Agent 外壳》](../dsh-intro/01-what-is-dsh.md)。
