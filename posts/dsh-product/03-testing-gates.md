# 没有密钥也能测：DeepSeek Harness 的快照回放与质量闸门

![封面：一台没有插钥匙的机器，正把一份录好的会话文件读进去，再原样跑一遍](images/03-testing-gates/cover.png)

*2026-12-01 · 产品形态与工程*

## 空着的钥匙孔

假设你给这个仓库提了一个 PR，改动很小：bash 工具输出截断时多留两行。你本地没配 `DEEPSEEK_API_KEY`，硬着头皮跑 `pnpm run test:snapshot`，它绿了。你第一反应大概是这测试是不是空跑。

它比你想的实。一个 `dsh` 进程被真的拉起来，读一份提交在仓库里的会话文件，把文件里的用户输入喂给自己，再把文件里记着的模型回复当成模型的回复。工具真的执行，`echo TERMINAL_OK` 真的落到一个 shell 里，结果真的写回一份新的会话日志，然后跟仓库里那份逐行比。

多数项目的无密钥测试是把模型换成一个返回固定字符串的 mock，断言的是桥接层在搬字节。这里的做法是把模型那一层换成一台录像机，其余全部照演。

于是出现一个反差：一个必须调大模型才有意义的 agent 框架，它的 PR 门禁里有一条主车道完全不碰模型 API，而且它测的是真的组装起来的产品。

这一篇拆这套东西。七道闸门各自回答什么问题，按文件 100% 覆盖率这条门禁到底在要求什么，快照回放为什么能成立，record 与 refresh 差在哪，浏览器那一层怎么比，文档为什么也在闸门里。以下内容基于 DeepSeek Harness 仓库当前的 developer preview 版本（`dsh` 是它在仓库和命令里的缩写），命令名和目录结构都会变。

## 七道闸门，只有一道要密钥

`AGENTS.md` 的命令表里排着一串，`docs/testing.zh.md` 给了分层理由。摊开是这样：

| 命令 | 它回答什么 | 密钥 |
| --- | --- | --- |
| `pnpm run test` | 这个模块对不对 | 不需要 |
| `pnpm run test:coverage` | 每一行代码有没有被执行过 | 不需要 |
| `pnpm run test:expected` | 这个进程打出来的东西对不对 | 不需要 |
| `pnpm run test:snapshot` | 整个产品组装起来对不对 | 不需要 |
| `pnpm run test:web` | 浏览器里看见的和念出来的是什么 | 不需要 |
| `pnpm run test:bench` | 性能预算有没有破 | 不需要 |
| `pnpm run test:e2e` | 真模型到底能不能接上 | 需要 |

必须配密钥才能跑完的只有 `test:e2e` 一道。它跑真实提供方 API，`AGENTS.md` 里那句注释写的是 `real-API tests; self-skip without DEEPSEEK_API_KEY`。缺密钥时整套不是失败，是自动跳过。这个选择值得多想一秒：CI 不会红，贡献者不会卡住，但它也意味着「这一层今天没跑」这件事得靠别的手段记住。文档里补了一句限定，自动跳过让无密钥 CI 不受阻塞，它不是成本信号。

分层的价值不在层数多。`docs/testing.zh.md` 说得很直白：包级、e2e、仅 mock 和 PR 理由证据，都不能取代组装后的 transcript。单元测试管边界情况和错误路径，进程级 expected 管 CLI 打出来的字节，snapshot 管组装起来的产品。三层问的是不同的问题，任何一层替不了另一层。

![图 1：七道闸门各回答一个问题，只有 e2e 那道要密钥](images/03-testing-gates/fig-1.png)

*图 1：七道闸门里唯一必须配密钥的是 e2e，其余六道在干净机器上都能跑完。*

## 按文件 100%：这条门禁在要求什么

覆盖率门禁常见写法是「整体不低于 90%」。这里不是一个数字，是一个条件：`packages/*/*/src` 下每一个文件，四项指标全 100。

`vitest.config.ts` 里那段配置就是全部：

```ts
      // 100% or it doesn't merge (docs/testing.md: excessive tests are welcome).
      // Per-file so a well-covered big file can't subsidize a bare one.
      thresholds: coveragePartitionMode
        ? undefined
        : {
            perFile: true,
            statements: 100,
            branches: 100,
            functions: 100,
            lines: 100,
          },
```

`perFile: true` 是那个关键开关。没有它，一个写得再烂的大文件都能被隔壁一个测得很足的文件补贴过去；有了它，每个文件单独结算，谁也别想搭便车。注释里那句 `100% or it doesn't merge` 不是修辞。DeepSeek Harness 用这条线回答一个很具体的问题：一个包凭什么算可以合并。

这条门禁最容易被误读成「逼所有人补测试」。文档给的读法相反：未覆盖的行往往是门禁正确标记出的死代码，应该删，而不是补一个测试把它喂饱。一个分支如果没有任何输入能走到，那多半是防御性代码写进了不该写的地方。

限度也写在文档里，而且写得很老实。行覆盖率是必要条件，永远不是充分条件：它证明行被执行过，不证明功能按交付预期工作。这句话放在别处是免责声明，放在这里是一个设计约束，它解释了为什么有了 100% 覆盖率还要有后面那五道闸门。

代价是一份豁免清单。`vitest.config.ts` 里那串 exclude 长得能翻页，理由分门别类：类型文件没有运行时代码；`bin.ts`、`worker.ts` 这种自执行入口不能在测试进程里导入；浏览器 UI 的剩余分支需要 jsdom 覆盖不到的 harness。写得最讲究的一条是 PowerShell 那个：`pwsh-local` 的执行器套件缺 `pwsh` 时自动跳过，配置就顺手豁免那个文件，让没装 pwsh 的主机保持绿；CI runner 自带 pwsh，门禁在那里按完整标准执行。

豁免不是写死的，是探测出来的。配置里先跑一次 `resolvePwshPath()` 探针，探针失败才把那个文件加进排除名单。这样豁免生效的时刻恰好等于套件跳过的时刻，不会出现「套件其实在跑，门禁却把它当不存在」这种无声漏洞。豁免清单在一份门禁里就是账本，账本要能被审计，这是它最像工程的一处。

## 一个场景目录里有什么

`snapshots/session/` 下现在是 239 个场景目录，488 个 `session*.jsonl`。文件名有语法：主体是 `session[.vN].jsonl`，子会话是 `session.<ordinal>[.vN].jsonl`，`v0` 省略版本后缀，正版本用小写。每条文件名还要和它自己 header 里写的版本一致，不一致就是格式错误。

`bash-tool-turn` 这个目录可以直接看：

```yaml
version: 1
scenario: bash-tool-turn
profile: headless
composition: default
recording: authored
header:
  class: default
```

旁边躺着 `session.v2.jsonl`、`session.v3.jsonl`、`session.v4.jsonl` 三个代际。回放、录制、刷新三个动作都会选数值最高的那一代。仓库里 120 个目录都保留了一代以上，`v0` 到 `v4` 五种代际摊在这些文件里。

换代的方式是加文件，不是改文件。文档和 `snapshots/AGENTS.md` 都写了同一条：record 与 refresh 不重命名、不删除已提交的代际。这条规则让「同一个场景的历史长什么样」本身成了证据，迁移到底改了什么，翻代际就能看出来。

打开 `snapshots/session/bash-tool-turn/session.v4.jsonl`，一共 24 行，header 在第一行：

```json
{"type":"session","version":4,"id":"{{session:1}}","createdAt":1783352050748,"cwd":"{{cwd}}","isSeeded":false,"delegationDepth":0}
```

header 之后是这次运行的完整事件序列：`turn/start`、`step/start`、`system/message`、`user/message`、`request/header`、两轮 `assistant/message`，中间夹着一次工具调用。

```json
{"type":"tool/call","data":{"turn":1,"step":1,"callId":"call_00_fkbBRJsUrGKd1pWVc4Gn8233","name":"bash","arguments":"{\"command\": \"echo TERMINAL_OK\", \"description\": \"Echo TERMINAL_OK to verify terminal access\", \"justification\": \" \\t\\n \"}"}}
{"type":"tool/result","data":{"turn":1,"step":1,"message":{"role":"tool","source":{"kind":"tool","callId":"call_00_fkbBRJsUrGKd1pWVc4Gn8233"},"toolCallId":"call_00_fkbBRJsUrGKd1pWVc4Gn8233","content":[{"type":"text","text":"TERMINAL_OK\n"}],"isError":false,"id":"{{message:5}}"},"meta":{"cwd":"{{cwd}}"},"sourceEventSeqs":[14],"surfaceOp":"append"}}
```

注意那些双花括号。会话 id、工作目录、系统提示、工具 schema 都被换成了 `{{session:1}}`、`{{cwd}}`、`{{system}}`、`{{tools}}` 这类 token。规范化器只动易变和体积大的东西，用户写的任务描述、模型的推理文本、工具的真实输出都原样留着。`sourceEventSeqs` 和 `surfaceOp` 这种字段也留着，原因很实际：把顺序和来源抹掉，回归就看不见了。

![图 2：一个场景目录、三代会话文件，回放总是取数值最高的那一代](images/03-testing-gates/fig-2.png)

*图 2：换代只加不改。旧的一代留着，本身变成迁移证据。*

## 回放：把模型那一层换掉

`packages/test-support/llm-replay` 这个包做的事，一句话说完：从已记录的 Session JSONL 里回放模型流，让快照测试无需 API 密钥就能跑真实 agent。它挂在真实适配器的位置上，自己不录也不写，只按首次调用顺序把每次模型调用对到录制里的下一条。

关键在于那份录制同时是两样东西。它既是模型的台词，也是用户的输入。一个场景不需要额外的 `input.json`，任务文本就躺在第一条 `agent/inbox/spliced` 事件里，回放时当成用户说的话再喂一遍。

这条路能成立，靠的不是这套测试代码写得多巧，是 harness 的一条架构纪律：模型看得见的，必须被记下来。日志是 append-only 的 `SessionEvent` 序列，模型的消息历史从日志推导，不单独存。

反过来读这条纪律就有意思了。任何一个模型看得见的东西，只要没进日志，回放就重建不出来。所以「这个场景能回放」本身，就是「日志是完整的」的一次证明。两件看起来无关的事在这里合成一件：能重放不是额外做的功能，是那条纪律的副产品。日志不完整的产品做不出无密钥回放。

`DSH_SNAPSHOT=replay` 这个环境变量做的事比名字小。它不去改测试逻辑，只在启动时把配置文件名换掉：

```ts
export function resolveConfigPath(
  configPath: string, snapshotMode: string | undefined, cwd: string = process.cwd(),
): string {
  const absolute = resolve(cwd, configPath)
  if (snapshotMode !== 'replay') return absolute
  const dir = dirname(absolute)
  const replayName = basename(absolute).replace(/cordis\.ya?ml$/, 'cordis.snapshot.yml')
  return resolve(dir, replayName)
}
```

`packages/boot/app-boot/src/index.ts` 里这不到十行干完了全部替换。平时加载 `cordis.yml`，回放时加载同目录下的 `cordis.snapshot.yml`。仓库里现在有 141 份这样的文件，`snapshots/session/` 底下占了 120 份。

以 `snapshots/sdk/text-turn/cordis.snapshot.yml` 为例，它通篇只干两件事：把 `llm-deepseek` 那一行 `disabled: true`，再 insert 一个 `llm-replay`，后者带着一份只用于回放的提供方与模型目录。整个文件 15 行，就是「省掉一次 API 密钥」的全部成本。剩下的树一行没动，profile、bundle、patch 照旧叠。

这个设计的后果是回放测的东西特别宽。被替掉的只有网络那一段，`dsh` 的进程启动、配置层叠、工具注册、审批流水线、持久化、事件顺序全是真的。测试挂掉的概率也就跟着变高：改一行配置装配顺序，回放可能就红了，而单元测试根本看不见这件事。

回放会把 token 还原、把省略掉的 `seq` 和 `time` 补齐、校验文件名与 header 一致、拒绝格式错误的产物。写入磁盘的仍然是一份完整日志，所以比对是拿「这次跑出来的完整日志」对「仓库里那份规范化过的投影」。

![图 3：回放链路，被换掉的只有模型那一段](images/03-testing-gates/fig-3.png)

*图 3：只有第二段是假的。启动、注册、执行、落盘、比较，全是真的。*

## record 与 refresh：一个要密钥，一个不要

这两个命令名字像，作用差得远。

| 动作 | 命令 | 要密钥 | 写什么 |
| --- | --- | --- | --- |
| 回放 | `pnpm run test:snapshot` | 不要 | 不碰仓库里的 fixture |
| 重录 | `pnpm run test:snapshot:record` | 要 | 调用在线模型，写出当前代际 |
| 刷新 | `pnpm run test:snapshot:refresh` | 不要 | 跑选定的回放输入，重写可比较的输出 |

判断标准在文档里有一句话可以直接用：模型 transcript 变了，用 record；回放输入还有效，用 refresh。

举个例子。你把系统提示词里一句话改了，模型的回复措辞跟着变，这是 transcript 变了，得 record，得花真金白银调一次模型。你把工具结果的渲染格式改了，模型的行为没变，回放输入照样能用，refresh 就能把预期输出重算一遍，一分钱不花。后者便宜到可以在本地反复跑，前者贵到必须想清楚再跑。

两条命令共享一条硬规矩：都不改写 `workspace.expected/`。改动了工作区的场景会在旁边提交一份完整的结果目录，那是一个独立的 oracle。文档那句原话是「record 与 refresh 绝不改写该目录」，理由跟前面那条一样：写期望值和生成实际值的如果可以是同一段代码，这个断言就失去意义了。模型自己说「我做完了」也不构成证据，得去磁盘上读那个文件。

## 浏览器那一层：Chromium 全量，WebKit 只挑一类场景

`pnpm run test:web` 先构建插件 CSS，再用 Chromium 比两批东西：`snapshots/web/` 下的会话驱动输出，和 `apps/web/tests/expected/` 下的纯 UI 输出。模型与推理强度选择那类场景还要在 WebKit 里再跑一遍。

源码里这种写法随处可见，比如 `apps/web/tests/context-meter.e2e.ts`：

```ts
describe.skipIf(webSnapshotMode() === 'record').each([
  { name: 'Chromium', engine: chromium },
  { name: 'WebKit', engine: webkit },
])('web e2e: context details placement ($name)', ({ engine }) => {
```

一个引擎跑全量和两个引擎跑全量，差的不是两倍时间，是两倍的易碎面。挑一类场景补 WebKit，是在这两头之间切的一刀：模型与推理强度选择那块涉及原生下拉和输入法相关的行为，Safari 内核的表现确实不一样。顺带说，`skipIf` 那句也值得抄：录制模式下浏览器比对整组跳过，录制该做的是产出新的会话 fixture，不是跟旧的 UI 预期对表。

`snapshots/web/` 下 83 个场景目录，装着的东西不统一。83 个都有一份 `snapshot.yml`；40 个带 `ui.expected.md`，那是一份可访问性树的 markdown 大纲；10 个带 `workspace.expected/`，都是改动过工作区的场景；会话驱动的那些还带会话 jsonl，一共 102 个。`approval-composer` 这个场景的 `ui.expected.md` 有内容的是四行：

```text
- text: Waiting for approval
- group "Approval details": "Allow this operation ..."
- button "Reject"
- button "Allow once"
```

那段被省略的引号里原本有 220 个 `tok...` 开头的 token。易变的文案不进 golden，这是同一套思路在浏览器层的复用。

CI 这条车道的环境变量是写死在闸门定义里的，`scripts/run-gates.ts` 的 `webSnapshotGate()` 传的是 `env: { DSH_SNAPSHOT: 'replay' }`，`displayCommand` 也照实打成 `DSH_SNAPSHOT=replay pnpm run test:web:built`。录制和刷新只能在本地做，CI 只读。这条限定很要紧：任何一处 golden diff 都得有人看过才能进仓库，机器不能自己给自己改答案。

规模也确实上去了。`.github/workflows/ci.yml` 里这条车道叫 `node 24 / web snapshots ${{ matrix.shard }}/2`，两个 shard，靠 `DSH_WEB_SNAPSHOT_SHARD` 切，`scripts/run-web-snapshots.ts` 负责先跑几个会重写共享构建产物的串行文件，再并行跑其余。

## 文档也在闸门里

`pnpm run doc-sync` 是 `scripts/run-gates.ts` 的一个模式，摊开四十多道独立检查。这个数字不是修辞，`docSyncLeafGates()` 那个函数体里就是四十来个 `pnpmScript(...)`。

这些检查分两类。一类是纯校验：链接、表格换行、中英配对、术语、tsconfig 路径。

另一类是生成式的，这一类才算有意思。`verify-config-catalog` 的真身是 `tsx scripts/gen-config-catalog.ts --check`，配置目录是算出来的，不是写出来的。`verify-tool-catalog` 同理。`docs/event-producer-consumer.md` 那张生产者消费者表由 `scripts/gen-doc-graphs.ts` 从整个 TypeScript Program 里解析事件声明和派发者算出来，`verify-doc-graphs` 是这个脚本加 `--check`。

这个脚本还会主动报错：声明了事件却找不到派发者，生成直接失败，报错文案是 `event-producer-consumer matrix: no dispatcher found for declared event`。

于是文档在这种仓库里不是描述，是投影。它没有「忘了更新」这个失效模式，只有「源码里少了东西」这个失效模式。代价是写文档的人不能自由发挥，收益是随便哪天打开那篇文档，它都是当天源码的形状。DeepSeek Harness 有 74 篇子系统文档，这套生成加校验的做法是它敢维持这个数量级的原因之一。

## 这套闸门对一个开源项目意味着什么

最直接的收益是贡献门槛。一个没配密钥的人，clone 下来 `pnpm install`，就能跑完整条产品级回归。别人提的 PR 会不会弄坏你没见过的那条路径，机器能回答。

代价有三样，都不便宜。

录制需要人看。`snapshots/AGENTS.md` 结尾要求，由此产生的每一处 JSONL、提示词、schema、协议、UI 与 workspace diff 都要在提交前评审。这是一份工作量的承诺。

仓库会变大。488 个会话文件、83 个 web 场景、五个代际并存，这些体积换的是迁移的可追溯性。

豁免清单要维护。平台专属的代码在覆盖率门禁下天然不合格，每一条豁免都是一次「我知道这块没测到」的书面确认。

## 普通项目能抄的三条

不需要四百个包，也不需要录几百个场景。

第一条，把模型、网络、时钟这三样做成可替换的接缝。回放需要一个插口，插口只能在设计阶段留。事后想补，等于把那三样从代码里一个个拔出来。

第二条，断言外部世界，别断言自我报告。`docs/testing.zh.md` 有一节专门讲这个：e2e 断言应该重新运行命令或从外部重新读取文件，对 agent 自身输出做关键词探测会让作弊的 agent 通过。同一节还写着，未修改的文件要断言逐字节一致。

第三条，把最便宜的那条回归做到人人愿意跑。缺密钥自动跳过而不是失败，expected 输出和单元测试放在一起，一个命令就能跑完。回归测试的成本要低到没人有理由跳过它，这条比覆盖率难得多。

![图 4：三条能照搬的做法，各自对应一种常见的天真替代](images/03-testing-gates/fig-4.png)

*图 4：三条都不需要密钥，第三条需要一点克制。*

## 收尾

这套东西和 harness 的架构是同一件事的三面。日志是真相，所以能录也能回放。接缝可换，所以模型那一层能被整段替掉。注册是可逆副作用，所以每个注册表都有一个热重载安全测试，往它里面塞完东西再 dispose，断言清理干净。

一个产品级回归套件能跑到不要密钥，不是因为测试写得多，是因为被测的东西本来就把边界划在了可替换的位置上。测试只是把这份设计的红利取出来用。

到这里，DeepSeek Harness 的机制部分算讲完了。剩下那个最实际的问题：它到底该被改成什么样。下一篇[《收尾：把 DeepSeek Harness 改成你自己的 harness》](04-build-your-own.md)，按「只想换模型」「做垂直 agent 产品」「长期维护 fork」三条路，讲清分别动哪一层、花多少代价、上游更新会不会冲掉。
