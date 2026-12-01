# 沙箱与审批：DeepSeek Harness 怎么做到默认拒绝、fail-closed

![深色封面：一个被边界围住的终端，旁边浮着一张只允许一次的审批卡片](images/02-sandbox-and-approval/cover.png)

*2026-11-30 · 能力接缝与安全*

## 一个能跑任意命令的 Agent

假设你在自己的机器上给它开了一个 `bash` 工具，让它去修一个构建脚本。它读文件、跑构建、改配置，一路顺畅。某一刻你忽然想到：刚才那三条命令，任意一条换个参数就能删掉你的目录，而中间没有任何一步停下来问你。

`bash` 工具的参数就是一个字符串。模型写什么，shell 就执行什么。删目录、改 SSH 配置、把网上的脚本喂给 shell，都在能力范围之内。

这不是缺陷，是卖点：能干活就得能动手。问题是，边界划在哪。

DeepSeek Harness（仓库和命令里的缩写是 `dsh`）的回答分三层。哪些文件效果可以发生，由进程沙箱回答。这一次调用是否放行，由审批接缝回答，答案是一次性的。机器自己坏了怎么办，由 fail-closed 回答：拒绝，不降级。

三层叠起来才是一条能讲清楚的边界。这篇拆的就是这三层各管哪一段：范围、放行、坏掉之后不许变宽松。下面按这三层走，基于仓库当前的 developer preview 版本，接口会变。

## 沙箱承诺的只有文件效果

`SandboxMode` 是三个字面量：

```ts
type SandboxMode = 'read-only' | 'workspace-write' | 'danger-full-access'
```

`read-only` 要求后端拒绝写入，只留 `/dev/null` 这类 shell 必需的接收器；`workspace-write` 放开工作区根目录、受支持的额外目录，以及后端承诺的临时区；`danger-full-access` 直接绕过隔离。

类型 `ConfinedSandboxMode` 只能出现在 `SandboxPolicy` 里。提供方永远收不到「不沙箱」这个指令：`danger-full-access` 的消费方自己 spawn 原始 argv，根本不调用 `ctx.sandbox`。

它承诺的范围很窄：只有文件效果。网络、进程可见性、系统调用都不在词汇里。写清不承诺什么，比假装什么都管更可靠。

`SandboxEnforcement` 取 `full` 或 `partial`。`partial` 表示后端只管控了承诺的一部分，当前是较旧的 Landlock ABI 与 Windows ACL 后端。强制执行是后端报告的事实，不是承诺；要求绝对边界的消费方看到 `partial` 必须拒绝或告诉用户。

这一节讲的全是限制，读起来最像免责声明，实际最省时间。看到 `partial` 你就知道这条路上有一个分支必须由消费方自己判断，接缝不会替你兜住。反过来说，一个把边界写成「全部生效」的接口，会让每个消费方都以为自己可以不做这个判断。

## 三个后端，三种拦法

DeepSeek Harness 的 `dsh-sandbox-local` 按平台挑后端：Linux 是 bwrap，然后是 Landlock；macOS 是 Seatbelt；Windows 是 ACL 受限令牌。先看平台，再做探针。只有一个候选时不探针，有多个就按顺序各探一次并缓存结论。没有可用后端，或探针全部失败，`confine()` 就 fail closed。

bwrap 靠挂载命名空间。策略被翻译成一组挂载参数，`packages/sandbox/sandbox-local/src/profiles.ts` 里就是这几行：

```ts
const args = ['--ro-bind', '/', '/', '--dev', '/dev', '--unshare-pid', '--proc', '/proc', '--die-with-parent']
if (policy.mode === 'workspace-write') {
  args.push('--tmpfs', '/tmp')
  for (const root of workspaceWritableRoots(policy)) args.push('--bind', root, root)
}
```

根目录整个只读挂进来，工作区再 bind 成可写。写入被拒是内核在只读挂载上拒的，所以报错文本是 `read-only file system`。`--unshare-pid` 顺手把进程可见性也隔开了：命令能管自己的子进程，看不见宿主进程。

Landlock 靠内核的 LSM。它不是命名空间，是一套允许列表：进程声明以后只碰哪些路径，剩下的全部拒绝。`landlock-run` 提供启动器和探针，这个包只把模式映射成授权，`readOnly: ['/']`、`readWrite: ['/dev/null']`，`workspace-write` 再往里加 `/tmp` 和工作区。好处是不需要特权，坏处是能力跟着内核 ABI 走，老内核只能管住它暴露的那几类访问。

Seatbelt 靠 macOS 的 `sandbox-exec` 加一份 SBPL 策略，写法是「默认允许，禁止所有写入，再按白名单放开」：

```ts
const forms = ['(version 1)', '(allow default)', '(deny file-write*)', `(allow file-write* (literal ${sbplString('/dev/null')}))`]
```

放开的路径必须先规范化，因为 Seatbelt 匹配解析后的真实路径，`/tmp` 其实就是 `/private/tmp`。它依赖的 `sandbox-exec` 已被 Apple 标记废弃，macOS 还在发，哪天拿掉，这个包既换不掉也探不了。

三种后端轮一遍，会发现它们拦的是同一件事：写文件。手段从挂载命名空间、内核 LSM 到策略框架各不相同，能拦的范围也就跟着不同。这解释了为什么这个词汇表只承诺文件效果，多承诺一条，就有一个后端兑现不了。

![三种沙箱后端与平台对照](images/02-sandbox-and-approval/fig-1.png)

*图 1：bwrap、Landlock、Seatbelt 各自靠什么拦、在哪个平台、拒绝时长什么样。*

共同的前提是执行世界只有一个。进程和 harness 共享宿主内核与文件系统，隔离的是文件效果，不是整个环境。要独立环境，容器、microVM、远端执行器是替换掉 `ctx.shell` 和 `ctx.fs` 整组能力。

## 策略在会话级解析，每次调用再收一次

`ctx.sandboxPolicy.resolve()` 的优先级很清楚：一次已批准的显式模式最高，下面是会话日志里最近一条 `sandbox/mode` 事件，再往下是部署默认值。工作区根目录来自调用会话的不可变 cwd，没有会话的调用退回部署配置。

解析出的 `SandboxExecutionPolicy` 每次调用携带，不钉在提供方上。`SandboxPolicy` 的注释说明了理由：两个消费方可以在同一瞬间用不同策略约束进程，比如 bash 跑在 `read-only`，而一个被约束的子 agent 需要自己的状态目录可写；一次经批准升级的重试，是一条策略更宽的新调用。

两级收窄就是这个意思。会话级给出默认与上限，每次调用解析时再确认一遍，交给提供方时 `mode` 已被类型限死在两种受限模式里。最小权限在工程上就是这个样子：默认给最窄，每次再确认，要更多就逐次申请。收窄是默认方向，放宽只有一条合法路径：带着理由申请一次性批准。目标模式等于当前模式或更弱时，`approveEscalation` 直接返回当前模式，连提示都不发。

额外写入目录走 `registerWritableRoot(session, directory)`，返回一个 effect disposer。它是运行期授权，resume 或 fork 之后必须重新注册。

![策略解析的两级：会话级默认与每次调用收窄](images/02-sandbox-and-approval/fig-2.png)

*图 2：部署默认、会话覆盖、一次性批准合成一次解析结果，提供方只看到受限模式。*

## 方言：同一个命令，不同后端判得不一样

`ConfinedArgv` 是 `confine()` 的返回值，消费方拿它去 spawn。除了替换后的 `argv` 和 `enforcement`，它还带两组互不相同的 stderr 分类器。

`denialSignatures` 是「后端拒绝了这次文件效果」的方言，三个后端各说各的：bwrap 是 `read-only file system`，Landlock 是 `permission denied`，Seatbelt 是 `operation not permitted`。文档特意强调不要取并集，并集会声明某些后端根本不会产生的拒绝，把一次正常的运行误判成被拦。

`runnerFailureRules` 是另一回事：运行器在执行命令之前就失败了。规则要求非零退出、可选的退出码门槛、某一行 stderr 里出现大小写不敏感的致命签名，三条同时满足。匹配前先按整行精确相等剔除 `informationalLines`，一句无害的运行器提示不会自己证明失败。前缀分别是 `bwrap: `、`sandbox-exec: `、`windows-acl-run: `。

顺序不能反。运行器失败意味着命令根本没跑，拒绝意味着命令跑了但被挡住，前者不能报成任务失败。消费方先查 `runnerFailureRules`，再查拒绝方言。

现实后果：同一条命令、同一份策略，在 bwrap 上被拒，换到较旧内核的 Landlock 上可能只放行一部分，报错文本也换了一套。风险判定不能写死在某一个后端的字符串上。还有一个诚实的限制：运行器诊断是带内的，一个模仿前缀的被约束子进程可以造成误判，虽然绕不过隔离。

## fail-closed：坏掉的时候不许变宽松

`ctx.sandbox.confine(argv, policy, signal)` 的契约只有两种结局：返回一个可执行的 `ConfinedArgv`，或者抛错。没有第三种。DeepSeek Harness 在这一处不留「尽力而为」的余地。

错误分得清楚。没有可用后端抛 `SandboxUnavailableError`，码 `SANDBOX_UNAVAILABLE`，文本会点名这个平台缺哪个运行器，并明确写「拒绝在无沙箱的情况下运行命令」。提供方无法准备宿主状态抛 `SandboxPreparationError`，码是 `SANDBOX_PREPARATION_FAILED` 或 `SANDBOX_INVALID_TEMP_ROOT`。目录不合格抛 `SandboxInvalidRootError`，码 `SANDBOX_INVALID_ROOT`。

文档里有一句可以原样抄：对受限策略来说，静默的无沙箱直通永远不合法。

为什么这么强硬？因为这里要防的失败，长得像成功。沙箱没起来，命令照样跑完，输出照样合理，结果里没有任何字段告诉你边界其实不在。这类失败不会被发现，只会被积累。

拒绝的代价是可见的：一条错误，一个错误码，模型知道这次没跑成。误报会疼，但误报会被看见。降级在这个位置比不可用更危险，因为一个部分生效的沙箱比没有沙箱更糟：你以为有。

恢复路径只有一条，升级。被拒的调用带上 `sandbox_permissions` 和一句 `justification` 重试。`WIDER_MODES` 是闭合的表，`read-only` 只能升到 `workspace-write` 或 `danger-full-access`，`workspace-write` 只能升到 `danger-full-access`。检查发生在执行时，不写进工具 schema：schema 是全局的，有效模式是每次调用的真相。拿不到批准就抛 `SandboxEscalationError`，四种码都发生在执行之前。

![fail-closed：提供者失败时直接拒绝，不降级成不加沙箱运行](images/02-sandbox-and-approval/fig-3.png)

*图 3：出口只有拒绝或受限执行，被禁止的是静默直通。*

## 审批：一个问题，四种答案，只有一种放行

沙箱管能碰什么，审批管这一次是否放行。`ctx.approval` 只回答一个问题：这个具体操作可以继续吗。每个请求拿一个新的 `ApprovalRequestId`，专门用来把 `approval/asked` 和 `approval/decided` 配对，而不与工具调用 id、agent id 混用。

`ApprovalOutcome` 是闭合的四个值：`allowed-once`、`rejected`、`cancelled`、`unavailable`。只有 `allowed-once` 放行，而且只放行被问的那一个动作。`unavailable` 不是「不确定」，是拒绝：应答者缺失、不负责这个 agent、抛异常、返回词汇表之外的值，全归到这里。一个坏掉的应答者不会把门打开。

按会话的策略是 `ApprovalPolicy`，两个值。`ask` 把问题交给应答者链，链上没有应答者时的默认结果就是 `unavailable`。`never` 谁都不问，确定性地返回 `rejected`。生效值是日志里最近一条 `approval/policy` 事件，回落到服务配置，回放能重建覆盖值。`never` 在服务内部、瀑布分发之前就判掉，后注册的 `prepend` 监听器也绕不过去。

`ApprovalRequest` 有意不带工具参数，UI 应答者靠 `callId` 把提示挂到已经流式输出的工具卡片上，不再渲染一份可能对不上的副本。`reason` 是审计文本，`displayReason` 是本地化文案，改文案不动审计。

`request()` 要求会话处于打开的 turn 内，先追加 `approval/asked`，拿到唯一一个结果，再追加 `approval/decided`。审计事件对必须被日志的提交边界包住，两个 turn 之间的一条孤立事件，在重放时和崩溃残尾分不开。审计事件只进日志，不进模型上下文。UI 提供人类应答者，ACP 桥接为自己拥有的 agent 提供机器决策，两者走同一个 `approval/request` 瀑布。

一次性是刻意的。结果里没有 `allow-always`，没有记住的规则，也没有授权存储；挂起的审批是进程内的。批准永远是一个当下的决定。

## 默认拒绝为什么比黑名单可靠

为什么是白名单式的默认拒绝，而不是「默认允许加一份危险命令黑名单」？

黑名单的失效方式是漏。你要枚举所有危险的东西：`rm`、`dd`、`chmod`、`curl`、`python -c`、`bash -c`、`find -exec`、一个刚装上的新二进制、一个带空格的路径、一个符号链接、一个 git hook。集合无界，每天都在长。漏掉的表现就是命令正常跑完，不报警。

默认拒绝的失效方式是吵。新能力上线时它暂时不可用，人看到一条明确的错误，知道发生了什么，然后决定要不要放开。这条路把未知变成待决定，而不是已允许。

还有一层结构上的好处：新增能力的默认状态是安全的。加新工具时不必重新论证它不能被滥用，它默认就动不了；要动，得有人明确地开。评审的工作量从「每次新增都要审」变成「每次放开都要审」，后者不随功能数量增长。

代价也要说清楚：默认拒绝会带来误报，会让一些正常任务多一步。策略要尽量窄，提示要尽量具体。误报是可以被忍受的摩擦，漏报不是。

## 接进流水线：审批在前，守卫在后

`tools/pre-execute` 瀑布先跑，监听器返回 `PreToolDecision` 的四种之一：`allow`、`deny`、`cancel`、`ask`。`ask` 把问题交给 `ctx.approval`，只有 `allowed-once` 才继续；其余结果统一变成带 `APPROVAL_REJECTED`、`APPROVAL_CANCELLED` 或 `APPROVAL_UNAVAILABLE` 的拒绝。审批落定之后才轮到单调守卫：`ctx.tools.guard()` 注册的函数拿一次执行，返回一个理由、一个带结构化身份的 `ToolGuardDenial`，或者 `undefined`。

顺序的关键在守卫的返回类型：里面没有 allow，只能更严，不能更松。`packages/core/tools/src/pipeline.ts` 里那一行写得很清楚：

```ts
const denial = decision.kind === 'allow' ? this.tools.checkGuards(exec) : decision
```

守卫只在已允许的调用上再筛一遍。放在审批之后，是因为审批是昂贵、可撤销的人类判断，守卫是廉价、不可撤销的本地判断；把不可撤销的放在末尾，最终结果才是所有判断的合取。代价是守卫的拒绝会白白用掉一次审批提示，靠把守卫逻辑保持得又窄又便宜来控制。

被拒之后，结果被物化成一条 `isError`，内容是 `Error: <reason>`，可选的 `info` 带结构化错误身份。工具主体从未被调用，没有任何副作用。模型收到的是一条可以读的错误，可以换个办法，但不能假装执行过。

![流水线里的位置：pre-execute、审批、守卫、执行](images/02-sandbox-and-approval/fig-4.png)

*图 4：审批在 pre-execute 之后、守卫之前，任一环节拒绝，工具主体都不执行。*

## 一个判断

安全投入应该和风险等级匹配。一个只读的文档问答机器人不需要进程沙箱；给它加一套 fail-closed 的约束，只是多一层没人验证的代码。

但这个产品不一样。它能跑任意命令，能改文件，能在开发者的机器上活动。DeepSeek Harness 在这个前提下把默认拒绝当成廉价且必须的那一层：不需要威胁建模，只需要在三个地方各做一个选择。模式默认取最窄的，没有后端时拒绝而不是直通，守卫的返回类型里不给 allow。三个选择加起来，是几个类型和几条错误路径的成本。

剩下的是诚实。`SandboxMode` 只管文件效果，网络不在里面；同世界隔离不提供独立环境；Windows 的后端报告 `partial`；Seatbelt 依赖一个被标记废弃的组件。这些限制不是遗漏，是边界的一部分。一个自称什么都管的沙箱，比一个说清楚自己管什么的沙箱危险得多。

下一篇换一个方向：这套机器跑久了，上下文会满。[《上下文压缩：DeepSeek Harness 什么时候压、压什么、怎么接着跑》](03-context-compaction.md)讲压缩的时机与代价。
