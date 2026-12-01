# 会话怎么存：DeepSeek Harness 的代际、迁移链与崩溃自愈

![三代日志文件叠放在同一个会话目录里，最新一代带勾选标记](images/02-session-persistence/cover.png)

*2026-11-30 · Harness 脊梁：会话与工具*

## 一年前的会话，今天的程序还能打开吗

假设你三个月前用一段会话调完了一个迁移脚本，今天想接着问它当时为什么那样改。点开、继续聊，屏幕上一切正常。这个动作看起来平淡，实际要求程序同时做到两件互相拉扯的事：那份日志是按旧格式写的，一个字节都没动过；程序内部的类型、字段、事件名已经换过好几轮。

两件事各自都不难，难在它们必须同时成立。

长生命周期系统都会撞上这道题。数据库有 WAL 和 schema 版本，邮件客户端要读十几年前的 mbox，包管理器要装十年前发布的包。做法各不相同，底层的冲突是同一个：只追加意味着已提交的字节不可改写，格式演进意味着新写入必须换形状。两个要求同时成立，就只能让文件自己携带版本，并且允许同一个目录里躺着好几代形状不同的文件。

DeepSeek Harness 的会话层选了这条路。dsh 是它在仓库和命令里的缩写，这里拆的就是日志落盘那一层：文件名怎么带版本，旧格式怎么迁过来，进程崩在一半谁来收尾。

这篇基于仓库当前的 developer preview 版本，接口会变；文件路径和标识符都标了出处，以你手上的版本为准。

## 磁盘上并存着好几代

DeepSeek Harness 的 `dsh-session-persistence-jsonl` 给每个会话一个目录，目录里按代际放文件。命名规则只有两条：

- v0 沿用最早的名字：`session.jsonl`，压缩后是 `session.jsonl.zstd`
- v1 及以后带小写数字：`session.v1.jsonl` 或 `session.v1.jsonl.zstd`，一直到 `session.vN.jsonl`

规则的代码在 `packages/session/session-format/src/filename.ts`，规范名的正则写得很死：大写 V、前导零、`.v0` 都不算规范代际。

```ts
// packages/session/session-format/src/filename.ts
const CANONICAL_LOG_FILENAME = /^session(?:\.v([1-9][0-9]*))?\.jsonl$/u

export function sessionFormatLogFilename(version: number): string {
  const generation = sessionFormatVersion(version, 'Session log generation version')
  return generation === 0 ? 'session.jsonl' : `session.v${generation}.jsonl`
}
```

压缩后缀由 provider 拼上去，实现在 `packages/session/session-persistence-jsonl/src/format.ts` 的 `generationLogFilename()` 里。当前写入版本在 `packages/core/session/src/types.ts`，`SESSION_FORMAT_VERSION` 的值是 4，所以新会话的落点是 `session.v4.jsonl.zstd`。

关键约束是下一句：**已提交的代际路径永不改名、替换、删除**。迁移只做一件事，在当前版本对应的新文件名下发布一份后继，源文件原地不动。这条约束把格式升级和数据不丢分开了：升级失败最坏的结果是多一个临时文件，而不是旧日志被改到一半。

![同一会话目录下 v0 到 v4 并存，最新一代标为当前](images/02-session-persistence/fig-1.png)

*图 1：一个会话目录里 v0 到 v4 并存，程序只挑数值最高的那一代写。*

## 一个 open，两条路

服务接口是 `create`、`open`、`stat`、`list` 四个方法，加一个服务级的 `flush`（`packages/session/session-persistence/src/index.ts`）。`export` 不在这个 seam 上，导出走 `packages/session-query/session-log-export`，通过读句柄把逻辑日志序列化出去，换后端时导出格式不变。

`stat` 和 `list` 是轻量的。它们扫会话目录，挑出数值最高的规范代际，把支持的历史头部翻译成当前逻辑值，然后返回。不读事件体，不加载日志，也不发布后继。列表页因此不会因为一次格式升级变成全量扫描。快照里有两个字段有用：`formatStatus` 标明选中代际是 `current` 还是 `migration-required`，`revision` 是一个只能和同一后端实例比较的不透明变更令牌，写权抢占不会改动它。

`open(id, 'read' | 'write')` 才碰日志，三种走向：选中的代际就是当前版本，按当前格式直接读；比程序新，拒绝，错误信息指出方向并附上原始日志路径，让人至少能拿文本编辑器看见内容；比程序老，沿静态相邻迁移链解码一次，组合成当前逻辑事件。

读开和写开在这之后分岔。读开拿到的是内存里的结果，直接返回读句柄，不发布后继，源文件的字节和 inode 都不变。写开要先抢占进程内的单写权和跨进程的文件租约，复用同一份准备结果，编码到同目录的临时文件，交给 Worker 校验，复核源文件身份，再把最终版本命名的后继独占发布在源文件旁边，这之后才交出可写句柄。

独占发布在 POSIX 上用硬链接加紧目录同步，Windows 上用不覆盖的写穿透 `MoveFileExW`。目标已存在时，只有校验过的迁移前缀与暂存字节一致才接受。

这两条路共用同一次解码与迁移，差别只在要不要把结果落成新文件。只读的界面、分页、导出，都不该为一个只读操作去改存储。

把读和写拆开的好处不在性能，在边界：谁翻一下会话列表，都不会顺手触发一次迁移。

![open 之后读开与写开分成两条流水线](images/02-session-persistence/fig-2.png)

*图 2：读开只准备，写开才发布；发布完成之前不交出任一可写句柄。*

## 迁移链：一条边只走一步

`packages/session/` 下的迁移包按相邻版本切分：`session-format-v0-to-v1`、`session-format-v1-to-v2`、`session-format-v2-to-v3`、`session-format-v3-to-v4`。每个包声明一条边，声明本身不可变。

```ts
// packages/session/session-format/src/types.ts
export interface SessionFormatMigration {
  readonly name: string
  readonly fromVersion: number
  readonly toVersion: number
  migrateHeader(header: SessionFormatHeader): SessionFormatHeader
  createStage(input: SessionFormatMigrationStageInput): SessionFormatMigrationStage
  validateTargetHeader(header: SessionFormatHeader): void
}
```

真正干活的是阶段。每复原一份产物就新建一组 stage，状态（待定事件、序号重映射表、计数器）都挂在实例上，不跨会话共享。`transformEvent` 处理单条事件，`transformRun` 直接处理压缩的连续块，`finish` 收尾并回报继承切点。

一步之内也可能改基数。v1 到 v2 要把打包的 Assistant 增量块折成当前事件，九百多万条源事件折成七万多条目标事件，序号全部重映射。因此继承切点不能按物理行数算，它是逻辑事件个数，一块压缩数据展开成多少条目标事件只有阶段自己知道，切点由 `finish()` 回报，而不是从头部读一个数就用。

为什么不写一个任意版本互转的函数？理由有三个。

测试。一条边一个包，用例只断言 v2 到 v3 这一段发生了什么。换成矩阵式的两两互转，每加一版要补的用例成倍增长，而且断言很快会退化成"转完大概是这样"。

定位。迁移出错时，错误落在具体一条边上，修那个包，重跑那段输入，其余各段的转换结果不变，已经发布的后继也不受影响。仓库把这条写进了规则：来向转换器的修复只影响之后的转换，不改已有的目标文件。

发布。新版本只加一条边，老边冻结。构建期有个生成器检查从 0 到当前写入版本之间每一步都有且只有一个包，缺一步就在模块初始化时报错。第一方构建因此不可能带着一条断链上线。

![迁移链 v0 到 v4 由四个相邻包串联](images/02-session-persistence/fig-3.png)

*图 3：每个相邻包只负责一步，串起来才能从老版本走到当前。*

中间版本不落盘。整条链在内存里流过，v1、v2、v3 只作为阶段状态存在，最终只有当前版本的完整文件被写出来。这省下的不只是磁盘，还有清理中间产物这类永远清不干净的活。

反过来的克制也有：不是每次改动都要升版本。事件词汇取决于装了哪些插件，一个整数描述不了这件事，所以信封上留了 `ignorable: true`，让不认识的事件可以被安全跳过，普通地加事件类型不动版本号。真正触发升版的是那些会让旧读者误读的变化，比如头部结构、事件信封、重建语义。链短，是因为每次进链的门槛高。

## 崩在一半怎么办

崩溃点决定残局，残局决定谁负责。DeepSeek Harness 把这三种情况分给了三个不同的责任方：用户第二天打开程序时看到的是一个能接着聊的会话，还是一份读不动的文件，就取决于这条分工守没守住。

写路径不是每条事件一次 fsync。`session/event` 是同步通知，provider 按会话 id 把它放进写句柄的有界写后窗口，窗口到期才汇成一批落盘，`session/flush` 取消等待并排空到静止。崩溃丢掉的是窗口里还没落盘的那一小段，剩下的残局才是下面三种。

尾巴没封口。日志停在一个 `turn/start`，没有对应的 `turn/end`。持久化不会帮你补。原因不复杂：一个长任务里单个 turn 可能包含很多个 step 和很大的工具输出，这些事件在崩溃前已经持久写入了，截掉它们等于删掉真实发生过的事。provider 只保证物理上可读：完整记录全部保留，末尾那条没写完的物理尾巴被丢弃；如果结尾是一个撕裂的 Zstandard 帧，里面完整解出的记录会被写路径在第一次新追加之前重写一遍。

补语义的是消费方。`packages/core/agent-loop/src/index.ts` 恢复时先把日志读出来，算出还缺哪些收尾事件，再通过同一个写句柄当普通批次追加：

```ts
// packages/core/agent-loop/src/index.ts
// Semantic crash repair is the agent layer's job: persistence hands
// back the physically valid log; an interrupted final turn receives
// synthetic closers (missing tool errors, step/end, turn/end) that
// are appended through the same handle as an ordinary batch.
const coldRead = await handle.read(0, undefined, { signal: fused })
const persisted = coldRead.events
const closers = interruptedTurnClosers(persisted)
if (closers.length > 0) await handle.append(closers)
```

`interruptedTurnClosers()` 会补上未应答的工具调用的错误结果、处于打开状态的 `step/end`，以及一条 `turn/end { reason: { kind: 'interrupted' } }`。`interrupted` 是循环在实时运行中永远不会发出的结束原因，只出现在事后修复里，看到它就知道这条 turn 是崩溃收尾的。只读观察方（session-query）做同样的事，但只在内存里配平，不回写一个字节。

迁移做到一半。编码写在同目录的临时文件里，Worker 校验过了才发布，发布排在收尾那一步。中途挂掉，源代际字节不变，也没人认领那个临时文件，下一次写开重来一遍。

跑得比程序新。选中代际的版本号比程序高，直接拒绝，不回退到目录里更老的可读代际。回退看着友好，实际会让用户以为看到的是全部历史。

![三种崩溃残局与各自的责任方](images/02-session-persistence/fig-4.png)

*图 4：三种残局，三种责任方。持久化只保证物理可读。*

## 责任切得有多细

拆开看是四层，各管一段，互不越界。

JSONL provider 管物理：帧怎么拼、压缩怎么选、代际怎么挑、怎么独占发布、撕裂尾巴怎么截。`session/flush` 的语义也落在这一层，会话层只负责在对的时机等它。

迁移包管版本步进：一个包一步，声明加阶段，不碰文件系统。格式目录管装配：把 codec 和边按顺序编成一条静态链，模块初始化时校验无缺无重。会话层管语义：turn 有没有收尾，工具结果缺不缺，什么时候算恢复完成。

四层里最难替代的是第三层的静态性。历史可读性不能依赖运行时装了哪些插件：如果迁移注册在插件上，一个精简部署就会读不了自己昨天写的日志。所以链是构建期生成的，`generated.ts` 是唯一所有者，运行时不接受增删改。

## 代价

这套设计不是免费的。

一笔开销是磁盘。每次迁移多留一份完整日志，旧的不删。这是有意的，旧文件是证据，出问题要能对照。代价是会话目录随版本推进变大，长期跑的用户尤其明显。日常写也有成本，每个批次落盘后要 fsync，这笔延迟换的是崩溃时最多丢一个批次。

另一笔是迁移本身的成本，而且第一版实现撞过墙。仓库的决策记录里留了一个真实案例：一份 116 MB 的 v0 日志被切成 317,540 个 Zstandard 帧，整块迁移的实现在同一时刻把明文、字符串、行数组、展开事件、目标事件全留在内存里；9,143,111 条展开后的 v0 事件要先全部在内存里立起来，才能折成 72,784 条当前事件。16 GB 的 Node 进程在拿到句柄之前就 OOM 了。改成有状态的流式阶段之后，物理解码从 7.5 秒、峰值 7.2 GB 降到 1.47 秒、908 MB；这份历史文件的冷开从跑不完变成 6.2 秒、峰值 2.1 GB。

还有一层能力上的克制。保留低代际不等于承诺降级：旧程序读不了新格式，也不该假装能读。回退、双写、混用压缩格式，这些看起来兼容的做法都被排除在外。

一类隐性成本藏在收尾处：源文件在准备之后被改动，发布必须失败，而不是重跑迁移换一份历史。已经给读者看过的逻辑历史，不能在背后被替换。

## 换成别的做法会怎样

三种常见替代，各有各的坏法。

原地重写。读到旧格式就地转成新格式，省磁盘。崩在中间就同时失去旧和新，而且没有任何证据能证明原来是什么。

读的时候宽松一点。未知事件跳过，未知字段忽略，遇到不认识的版本也照读。这正是 DeepSeek Harness 早期版本干过的事：`assertVersion` 对任何版本不匹配都回同一条不辨方向的消息，JSONL 解码器把未知事件类型原样放过去，重建时静默跳过它们，最终恢复出一个被掏空的会话，还没有任何诊断。宽松解析的失败方式不是报错，是让你以为一切正常。

一把梭的迁移脚本。跑一遍把整个目录转完，看着干净利落。它通常缺三样东西：每个会话的发布边界，转到一半断电怎么办；校验，怎么知道转对了；与在线写者的协调，有人在写的时候能不能转。这三样恰好是前面那套设计里最费力的部分。

## 能带走的三条

如果只记三句话：

新格式永远写新文件，旧文件只读。这条把不可逆操作压缩成"多一个文件"，把回滚成本降到接近零。

版本步进拆成相邻边，链在构建期闭合。一条边一个包，测试、定位、增量发布都变简单，代价只是多几个很小的包。

物理可读和语义完整分开。存储保证字节层面能读出来，至于这条 turn 有没有说完，交给读它的人补；补的时候还是走普通追加，不需要特权的修复入口。

会话的落盘讲完了，下一步要问的是这些事件在发出去之前是怎么被拼成一次请求的。下一篇[《系统提示词不是一段字符串：DeepSeek Harness 的一次装配》](03-system-prompt-assembly.md)，从提示词的节点、来源与替换规则讲起。
