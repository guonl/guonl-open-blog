# 系统提示词不是一段字符串：DeepSeek Harness 的一次装配

![四份来源汇进一张卡片，卡片被封成一份快照](images/03-system-prompt-assembly/cover.png)

*2026-11-30 · Harness 脊梁：会话与工具*

## 文案活与工程活

假设你想给模型加一句「改文件之前先看 git status」。多数人的第一反应是打开那个叫 prompt 的文件，找到合适的行，敲进去，保存，然后跑一遍试试。谁改了什么看 diff，好不好靠试。

这个做法在只有一个提示词文件的项目里成立。等到一个 agent 挂了十几个插件，底下跑着两个子代理，工具集还要按 scope 收窄，每次请求都得带上当前目录和沙箱口径，一段写在文件里的静态字符串就撑不住了。

撑不住的原因不是长，是没地方放条件。这句话只对某个子代理生效，那个 scope 卸载之后它该跟着消失，文件里一个字段都表达不了这些。DeepSeek Harness 的做法是把这件事拆开：没有人手里握着「完整提示词」，每个插件只登记自己负责的那几行，顺带声明它排在哪、在哪个 scope 生效、卸载时怎么收场。dsh 是它在仓库和命令里的缩写，这里拆的是 `packages/core/system-prompt` 和它在 `agent-loop` 里的调用点。

系统在每次模型请求之前跑一遍装配，把散落各处的贡献拼成这一次要发出去的东西。

装配结果属于某一步，不属于配置项。配置是长期的，装配是一次性的。

这篇基于仓库当前的 developer preview 版本，接口会变。代码片段标了文件路径，以你手上的版本为准。

## 装配插在一步的前面

`docs/architecture.md` 的 turn flow 里有一行：

```text
snapshot model selection; capture ToolStep; assemble sections + ToolStep schemas
```

三个动作挤在一行，顺序不能换。装配要用的两样东西都在前面备好了，它自己不回头去问注册表「现在有什么」。

顺序值得较真的原因很实际：装配产出的就是这次请求的系统头和工具表，它必须拿着一份固定的工具集去写。如果一边写一边还有插件往里加东西，模型被告知的能力和它真正调得动的能力，会在同一秒里错开。

代码在 `packages/core/agent-loop/src/agent.ts` 的 `preStep()`：

```ts
// packages/core/agent-loop/src/agent.ts（节选，略去注释与后续的 pre-step 派发）
const selection = this.model.current()
const toolStep = ToolStep.capture(this.loopCtx.tools, this)
const assembly = await this.loopCtx.systemPrompt.assemble({ ...assembleContextFor(this, signal), modelSelection: selection, toolStep })
```

`assembleContextFor()` 给出 agent、Session、scope 和 signal，`modelSelection` 与 `toolStep` 是额外塞进去的两项。装配和 agent、会话、这一步的可调用工具绑在一起，不是一个能随处调用的全局函数。

## 捕获：活的值，和它们的生死

一次装配要做的事，一句话说清：把活的东西求成死的东西。

活的来源有四种。分段 `PromptSection` 的 `text` 可以是字符串，也可以是 `(context: AssembleContext) => string`，后者每次装配调用一次。动态上下文 `PromptContext` 同样如此。变量走 `ctx.systemPrompt.variable(name, provider)`，也在装配时求值。工具 schema 由 provider 函数给出。

生命周期一并被记下来。`assemble()` 里的一句注释，把意图说得直白：

```ts
// packages/core/system-prompt/src/index.ts
// Committed names and provider values are captured before the waterfall can yield.
```

它盯着的是后面那个 `system-prompt/assemble` 瀑布。瀑布是给插件留的展示层改写点，可以 `await`，可以做异步的事。一旦允许等待，来源就可能在等待期间变掉：某个插件卸载了，某个配置被热改了，某个 tool provider 又注册了一个。捕获放在瀑布之前，等于给整次装配划一条时间线，之前是来源的当下，之后只有呈现。

捕获还得连带把「谁还在」记下来。同名分段可能被 dispose 过好几次，装配逐层扫一遍可见的注册，只要还有一份活着，这个来源就算活着；一份都不剩，才走退役（retire）那条路，而且只对之前真正提交过这个名字的会话发通知。

## 冻结：为了重试那次请求

装配的返回值叫 `PromptAssembly`。它不只是「这一堆分段」，还带一个方法 `systemUpdates(retry)` 和一个 `tools` 数组。

`systemUpdates()` 不是纯计算，它把捕获的分段和会话已提交的状态做比较，算出要写几条 `system/message`。没绑定 Session 时它返回空数组。

关键在于那个 `retry` 参数：

```ts
// packages/core/system-prompt/src/index.ts
private systemUpdates(session: Session, sections: readonly RenderedSection[], retry: boolean): SystemUpdate[] {
  const state = this.admission.stateOf(session)
  // System changes that another writer logs between attempts wait for the next assembly.
  if (retry && !state.needsRebuild) return []
```

第一次尝试正常追加增量。重试的时候，除非中途压过上下文需要重建，否则一条都不写。

为什么非要这么抠。设想重试时重新装配一遍：用户在等待期间改了一条工作区指令，第二次请求就会拿到一套新的系统提示词，而这一步的历史消息是按旧的那套产生的。模型上一轮被告知用 pnpm，这一轮被告知用 npm，中间没有任何一条消息解释为什么变了。这类不一致最难查，它不报错，只是让模型的行为飘一下。

同一个理由还牵出 KV cache。系统提示词在请求最前面，前缀一改，后面全部失效。重试本来最该省一次 cache，重新求值反而炸掉它。

文档把这条写成一句话：重试复用装配，不重新求值分段的回调。装配之后来源再怎么变，都等下一次装配。

![装配的四个阶段：捕获、排序、拼接工具、冻结](images/03-system-prompt-assembly/fig-1.png)

*图 1：装配把活的来源求成一份快照，在瀑布 yield 出去之前就抓在手里。*

## 工具 schema 也在这一份里

多数框架把「系统提示词」和「工具定义」当两件事，理由是传输层面确实是两个字段。DeepSeek Harness 的包 README 直接给了判断：工具 schema 是装配的一部分，因为「模型被告知它能做什么」在语义上是一件完整的事。

所以工具集在这一步被 `ToolStep.capture()` 切成快照：

```ts
// packages/core/tools/src/step.ts（节选，略去注释）
static capture(tools: Pick<ToolRegistry, 'getAll'>, agent: Agent): ToolStep {
  return new ToolStep(agent, resolveToolList(tools.getAll(agent)))
}
```

装配时，可见的 tool provider 各返回一份 `ToolProviderResult`，里面的 `schemas` 就是模型这一步能看到的集合；`parameters` 被 `structuredClone` 一份，之后注册表原地改 schema 影响不到这次请求。再按 `toolOrder` 配置显式排序，没列出来的由 `'<unlisted-tools>'` 这个保留标记接住，按名字排进去。

`ToolProviderResult` 还带一个 `knownNames`，是限制之前的全名集合。它存在的意义是分清两种失败：配置里写错了工具名，和配置里写的是一个已知、但在当前 scope 里被故意藏起来的工具。前者要报错，后者只该安静地缺席。

于是有结论可以直接说：工具变了就等于提示词变了。多一个工具、少一个、改一条描述、换一下顺序，都是同一次装配的不同结果，跟着这一份快照一起交给模型，也都让 cache 从第一个变化的 token 起失效。

## 分段：秩序是编号给的

分段有 `name` 和 `order`。排序先看 `order`，相同再看名字的码元序。名字比较用的是直接的字符串比较，不走 `localeCompare`，这样同一份代码在不同机器上排出来的顺序一样。

仓库里的第一方分段不用自己编 order，从一张集中表里取：

| 名字 | order | 大概是谁 |
| --- | --- | --- |
| `HARNESS_IDENTITY` | -1000 | 固定开场那句 |
| `DEPLOYMENT_PERSONA_PREFIX` | 0 | 部署自定的 persona |
| `PLAN_POLICY` | 500 | 计划模式 |
| `TOOL_BASH` | 1000 | bash 工具的分段 |
| `HARNESS_SOURCE` | 10000 | 仓库路径这类说明 |
| `DEPLOYMENT_PERSONA_SUFFIX` | 10200 | 收尾的 persona |

这张表在 `packages/core/system-prompt/src/index.ts` 的 `SECTION_ORDERS` 里，插件通过 `ctx.systemPrompt.getSectionOrder('TOOL_BASH')` 取。

为什么要集中管。按注册顺序排，顺序就取决于插件加载顺序，而加载顺序取决于 profile、bundle、patch 的层叠。改一个无关配置，可能把两段提示词调个位置，缓存失效，行为跟着飘。编号把这层不确定性从运行时挪回源码，谁想插一段，先去表里挑个位置。

## 遮蔽：同一个名字，最具体的层赢

在 DeepSeek Harness 里，分段的名字跨更新、跨重载、跨恢复、跨分叉都不变。正因为稳定，它才能被覆盖。

规则很短：同名分段，最近的 scope 赢；同一个 scope 里，最新的活注册赢；兄弟 scope 之间互不影响。

`persona` 插件是现成的例子：

```ts
// packages/preset/persona/src/index.ts（节选）
ctx.systemPrompt.section({
  name: PERSONA_PREFIX_SECTION,
  order: ctx.systemPrompt.getSectionOrder('DEPLOYMENT_PERSONA_PREFIX'),
  text: config.prefix,
  complete: config.complete ?? false,
})
```

它没有发明新名字，占的就是部署默认的那个位置。挂到某个 agent 的 scope 上，这个 agent 的 persona 前缀就换了；卸载这个插件，继承的那份重新出现，走普通文本替换，不是退役。

这解释了日常里一个常见困惑：同一个模型，在某个 agent 预设里话多，在另一个里话少，翻「提示词文件」，两边一模一样。差异不在文件里，在 scope 链上。预设通过 agent 的 `ctx` 注册同名分段，把全局那份盖住了。

有一处例外要单独说。`complete: true` 的分段声明「我就是全部提示词」。装配照样跑完瀑布，让工具、上下文、变量都解析完，再把这一段还原成唯一的分段。瀑布改不动它。同时出现两个 complete 分段，装配直接失败。这个开关文档里明确劝退，只留给需要完全接管系统提示词的场景。

![同名分段在三层各注册一次，装配只取最里面那份](images/03-system-prompt-assembly/fig-2.png)

*图 2：遮蔽是名字级的，不是内容级的。被盖住的那份连回调都不执行。*

## 动态上下文：会变的东西不进缓存前缀

工作目录、沙箱口径、审批策略、仓库路径，每次都可能不一样。写成固定分段行不行？技术上可以，效果很糟。

放进系统分段，它们就成了请求前缀的一部分。目录一变，前缀从头失效，缓存的账要重算。源码里那组常量旁边留了一句注释，说的正是这件事：进程相关的路径与端点不进缓存的系统提示词。

所以它们走另一条路，`PromptContext`：

```ts
// packages/session/working-directory/src/index.ts（节选）
ctx.systemPrompt.context({
  name: 'working-directory:current',
  order: ctx.systemPrompt.getContextOrder('WORKING_DIRECTORY'),
  required: true,
  interpolate: false,
  text: context => context.agent === undefined ? '' : this.contextText(context.agent.session),
})
```

三个细节。`required: true` 表示即使部署关掉了可选运行时上下文，这一条也留着，缺了模型就不知道该在哪写文件。`interpolate: false` 表示文本里的 `{{…}}` 一律当字面量，因为目录名里真可能出现花括号。`getContextOrder()` 从另一张表取值，编号量级比分段表小得多。

装配时这些 context 被拼成一段文本，以用户角色消息整体进入历史，开头带一句「这份快照取代此前所有快照」。内容变了就重发一整份，位置放在保留的模型历史之后。系统前缀一个字没动，缓存还在。

`suppressRuntimeContext()` 给 scope 一个开关，关掉可选的运行时上下文而不影响拥有这些事实的服务，标了 `required` 的照旧可见。分工挺清楚：事实归服务，呈现归装配。

![系统分段走增量，动态上下文走整体重发](images/03-system-prompt-assembly/fig-3.png)

*图 3：两本账。一个进缓存前缀，一个进用户角色快照。*

## 与压缩的接口

压缩是另一篇的事，这里只说对接。DeepSeek Harness 在这条缝上只做一件事：让系统提示词的投影知道会话刚被压过。

这一段看着像附录，实际是压缩之后最容易翻车的地方。压缩的逻辑在另一条路上，可模型下一次请求读到的第一段就是系统头；系统头要是旧的，前面压得再干净也白搭。

压缩完，会话里多了一条 `compaction/summary`。系统提示词这边的投影感知到它，把 `needsRebuild` 立起来。下一次模型尝试之前，`systemUpdates()` 不再走增量，改走重建：把保留区间里非空的系统节点逐个换成空消息，再整段换掉第一个系统节点。

顺序有讲究：头部放在末尾换。中途进程挂了，清理处于待完成状态，恢复时再走一遍。

重建出来的那份只包含仍然有效的分段。以前追加时写的「以下内容替换某某段的旧指令」这类替换通知、退役通知，一起消失。它们在历史里完成了使命，留着只是噪声。

代价是这一步的请求和前一步的缓存前缀对不上，压缩本来就要付这笔钱。换来的是压缩之后一份干净自洽的系统头，而不是几十条增量叠出来的考古现场。

![压缩后重建系统头的前后对比](images/03-system-prompt-assembly/fig-4.png)

*图 4：重建只保留有效分段，此前所有通知一并作废。*

## 装配换来了什么，代价是什么

把提示词做成装配，实实在在换到三样东西。

可组合。插件登记自己那几行，不必知道别人写了什么。工具自带的分段跟着工具走，工具被限制，分段跟着消失。

可测试。`packages/core/system-prompt/tests/` 下那几组用例测的就是行为：第一次提交写了什么，文本没变时写几条，覆盖层卸载后继承的那份怎么回来，全部注销后退役通知发给谁。都能在进程里跑，不调模型。

可按 scope 差异化。同一个部署，主代理、子代理、不同预设各拿各的一份，共用一套注册表。

代价也很实在，只有一条：最终那份提示词，不在任何一个文件里。

要回答「模型这次到底收到了什么」，答案是装配现场加会话日志。想当场看，用 `renderPrompt(assembly)` 把这份 presentation 渲染出来检视。想事后查，去读日志里所有还存活的 `system/message` 事件，注意后面的消息只有增量，不是完整提示词，压缩还可能把中间的合并掉。

这条代价常被低估。新人最容易做的，是全局搜一段文字，找它在哪。装配式提示词下，它可能是拼出来的，可能是插值后的，可能来自某个 scope 上覆盖的那一份。搜索给出的是碎片，装配才是全貌。

所以调试提示词的正确姿势是抓一次装配，别读源码猜。

## 收尾

一段字符串，改起来靠手感，看起来靠 diff，出了事只能猜。一次装配，改起来要挑位置、要挑 scope、要写清退役怎么说，看起来得抓现场，出了事有日志。

后者麻烦得多。换来的是：提示词可以拆给十几个人维护，还保证每个 scope 拿到的是一份确定、可复现、可解释的东西。

装配出来的那一段，最终要交给模型去调工具。而工具一被调用，事情就进入另一条更长的链路：权限、审批、沙箱、并发、结果回写。下一篇《[一个工具调用要过九道关：DeepSeek Harness 的受控执行流水线](04-tool-execution-pipeline.md)》，跟着一次 bash 调用，把这条链从头走到尾。
