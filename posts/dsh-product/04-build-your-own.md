# 收尾：把 DeepSeek Harness 改成你自己的 harness

![封面：一棵分层的树，三支箭头分别插进最外层、中间层和最底层](images/04-build-your-own/cover.png)

*2026-12-01 · 产品形态与工程*

## 真正卡住你的不是原理

假设你把前面那些机制都读完了，手上也有了一件真活儿：机房里有一批设备日志，每天几百兆，你想让 agent 先去查、先归类，把明显异常的挑出来推给人看。这时候问题换了。不再是「它是怎么工作的」，而是「我该在哪一层动手」。

第一反应大概是 fork 一份。理由听着还挺硬：改配置不牢靠，上游一更新就没了；自己改源码心里有底。

这个判断在这套代码上大概率是错的，而且错得很具体。

仓库里连官方那五个 profile 都不在。仓库里只有模板和一个叫 `PROFILE_TEMPLATES` 的常量，真正的 profile 长在你机器的 `$DSH_HOME/profiles/<name>` 下。官方自己的四种产品形态，也是在同一棵树上叠出来的，`sdk-minimal` 甚至是把「要少」这件事也做成了一个 bundle。

在这套架构里，「改配置」不是临时补丁，是它期望你用的扩展方式。DeepSeek Harness 的整个设计目标就是这个：让改动落在你自己的文件里，而不是落在它的源码里。

这一篇不讲原理，只做决策。三条路线，各自要动哪一层，大概花多少时间，上游更新会不会冲掉。以下内容基于仓库当前的 developer preview 版本（`dsh` 是它在仓库和命令里的缩写），接口和字段名都在动。

## 先认清你改的是一棵树

启动时那四层叠出来的树，前面已经拆过：profile 的有序 bundle 层、profile 自己的 `cordis.patch.yml`、Harness home 下的 `cordis.patch.yml`、命令行上的每个 `--patch`。DeepSeek Harness 把这四层当唯一的装配语言，没有第二份配置文件，也没有一个「正文」等着你去改。

这里只需要记住一个推论：改动落在哪一层，决定了它会不会被下一个版本带走。落在你自己的 patch 文件里，上游怎么叠都在你前面；落在一个插件包里，只要契约不变，上游换实现跟你无关；落在 `packages/` 里，你就是上游的一个分叉，每次升级都要自己合。

三条路线的区别，说白了就是这个。

## 三条路线分别适合谁

![图 1：三条路线的落点、工作量与升级代价](images/04-build-your-own/fig-1.png)

*图 1：三条路线不是能力递进，是三种不同的取舍。*

| | 路线一 | 路线二 | 路线三 |
| --- | --- | --- | --- |
| 你想要的 | 换个模型或端点 | 一个能卖的垂直 agent | 改动必须进核心 |
| 落点 | 一行 patch | 插件包 + preset + bundle | `packages/` |
| 工作量 | 半天 | 一到两周 | 每个月都在付 |
| 升级代价 | 低 | 中 | 高 |
| 会被冲掉吗 | 不会 | 少数几处 | 会 |

判断标准只有一条：你要改的东西在不在接缝上。在，就走前两条；不在，才考虑第三条。仓库自己也是这么要求的，`AGENTS.md` 里那句 `Plugins, not loop changes` 写着，新行为应该挂到有文档的扩展点上，改 `agent-loop` 得同步改 `docs/architecture.md`。

## 路线一：只想换模型

最省的做法不是写代码，是改一行。

`packages/bundle/base/cordis.patch.yml` 里这一行是所有入口创建 agent 时的默认模型：

```yaml
    # The transport-independent default for Agents created by entry points.
    # Settings may supply a saved selection; consumers read it at creation time.
    - id: agent-default-model
      name: '@deepseek-ai/dsh-agent-default-model'
      config:
        provider: deepseek-official
        model: deepseek-flash
```

你要做的，是把这一段抄进自己 profile 的 `cordis.patch.yml`，`id` 不变，只改你想改的那个值。

这一脚很容易踩空：patch 替换的是整条 `config`，不做深合并。你只写 `model` 一行，`provider` 就没了。两个字段必须一起重述。前面讲四层 patch 时提过这条规则，这里是它最容易伤到人的地方。

还有一处要提前知道。那两行注释说得很清楚：Settings 可能提供一个保存过的选择，消费者在创建 agent 时读它。所以在 Web 里手动选过模型的机器上，你改这一行不一定看出来效果，得先把那次选择清掉。这类「我的改动为什么没生效」的问题，`dsh --profile web --dump-config` 是唯一可靠的起点。

如果你的目标端点连协议都不一样，比如是公司内网自建的一台，或者一个非 OpenAI 兼容的网关，那就得往上走一层：写一个 `LlmAdapter`，至少实现 `stream()`，在插件里调 `ctx.llm.registerAdapter(providers, adapter)`。这时候你已经从路线一跨到了路线二。

成本算下来，换模型是半天，写一个适配器是一天到两天。上游会不会冲掉？不会。你的 patch 文件在自己机器上，bundle 更新只改它自己那一层。要盯的只有一件事：那一行的字段名有没有变。`docs/upgrade-guide/` 下现在有 19 个按版本分的目录，每次升级的破坏性变更都记在里面。

## 路线二：做一个垂直 agent 产品

这条路最长，但真正要写代码的地方比想象中少。

一个垂直产品要的东西，摊开是六件：领域工具、领域人设、领域知识、外部系统、权限边界、子代理后端。六件里只有一件半必须写代码。

| 要什么 | 挂在哪 | 写代码吗 |
| --- | --- | --- |
| 领域工具 | 插件包里 `ctx.tools.register(defineTool(...))` | 是 |
| 领域人设 | `ctx.systemPrompt` 分段，或 patch `system-prompt` 行的 `personaPrefix` | 看情况 |
| 领域知识 | 目录里的 `SKILL.md`，远端知识库写一个 `SkillProvider` | 通常不用 |
| 外部系统 | 配置里一行 MCP 服务器 | 不用 |
| 权限边界 | `ApprovalPolicy` 加沙箱模式，落在 preset 或 patch | 不用 |
| 子代理后端 | 改 `config.provider` 一个字段 | 不用 |

「通常不用」那一格值得展开，因为它是这条路线里最省力的一块。领域知识是那种天天变的东西：设备型号的判读规则、故障码对照表、值班手册。把它写进系统提示词，它就变成了每次请求头的一部分，改一次等于改一次模型看到的东西；写成一个 `SKILL.md`，目录进上下文、正文按需加载，不进模型历史，也不破坏回放。

如果知识在远端，比如一个内部知识库，那就写一个提供方。契约只有三个成员，`packages/skill/skill/src/index.ts` 里：

```ts
export interface SkillProvider {
  /** Unique provider name in the `ctx.skills` registry. */
  readonly name: string
  readonly list: (options: SkillLookupOptions) => Promise<readonly SkillCandidate[] | SkillProviderObservation>
  readonly get: (candidate: SkillCandidate, options: SkillLookupOptions) => Promise<SkillDefinition | undefined>
}
```

（节选，JSDoc 省略了。）三个成员的意思很直白：报候选、按候选取正文。远端初始化、鉴权、分页全塞在 `list()` 里 await，注册表不关心你的知识库长什么样。

子代理那一格更省。`packages/bundle/base/cordis.patch.yml` 里有这么两行：

```yaml
    - id: tool-subagent
      name: '@deepseek-ai/dsh-tool-subagent'
      config:
        provider: spawn
        toolName: subagent
```

`provider` 换个值就换了后端：`spawn` 在进程内新起一个干净的子代理，`fork` 让它带上父级日志的一段前缀，接上别的提供方就变成委托给外部产品。工具名、参数、模型看到的东西都不变。这也是接缝设计对了才有的回报。

权限那一格最好一开始就定下来，别等出事再收。默认拒绝意味着新工具默认动不了，要动得有人明确开；反过来先宽后紧，你会花很多时间解释为什么昨天能做的事今天不能做。

六件凑齐之后打包。做一个 bundle，再做一个 profile，用户一条命令起来。仓库里那五个模板的数据结构就是一张对照表，`packages/util/official-bundles/src/bundles.ts` 里：

```ts
export const PROFILE_TEMPLATES: Record<string, ProfileTemplate> = {
  acp: {
    bundles: ['@deepseek-ai/dsh-base', '@deepseek-ai/dsh-acp-app'],
  },
  web: {
    bundles: ['@deepseek-ai/dsh-base', '@deepseek-ai/dsh-web-app'],
  },
  headless: {
    bundles: ['@deepseek-ai/dsh-base', '@deepseek-ai/dsh-headless'],
  },
  sdk: {
    bundles: ['@deepseek-ai/dsh-base', '@deepseek-ai/dsh-sdk-app'],
  },
  'sdk-minimal': {
    bundles: ['@deepseek-ai/dsh-sdk-minimal'],
  },
}
```

你的垂直产品大概率是 `web` 那一行的形状：`dsh-base` 加一个你自己的 app bundle。名字不在模板里时，`dsh plugin` 初始化用的默认清单是 `DEFAULT_PROFILE_BUNDLES`，内容就一项：`['@deepseek-ai/dsh-base']`。也就是说从一个能用的 agent 起手，成本是一条命令。

这里还有一条能省掉半周工的路：先看看 `OPTIONAL_BUNDLES` 里有没有现成的。那个清单里躺着 cua、office 预览、timeline、会话搜索、语音输入、朗读这些已经打包好的能力，随发行版装着，在插件管理器里默认关着，列出来供你打开。垂直产品经常需要的「截图看一眼」「读一份 Excel」就在里面，能开就别写。

成本估一到两周，时间不在代码上，在工具的语义上：描述怎么写模型才懂、参数 schema 怎么画、出错怎么返回、结果怎么渲染。这几件事没有捷径，只能一遍遍看真实会话。

上游会不会冲掉？插件包和 bundle 不会，它们在树外。会动的是两处：你 patch 的字段名，以及 preset 里那段 `config.plugins`。后者最脆，改预设里任何一行，通常意味着整段重述。这是路线二真正需要长期跟的成本。

![图 2：一个垂直产品要的六件事，只有一件半必须写代码](images/04-build-your-own/fig-2.png)

*图 2：六件事里只有工具必须写代码，其余都能靠配置、Markdown 和现成 bundle 解决。*

## 路线三：长期维护一个 fork

什么时候该走这条？答案很窄：你要改的东西不在接缝上。

具体是哪些：agent 循环本身的分步方式、会话事件的形状、`SessionEventMap` 里那些成员、消息投影的算法。这些是契约，`AGENTS.md` 的规矩是新行为挂到有文档的扩展点上，改循环要连带更新架构文档。

一旦进去，接手的是一整套门槛，不是一次性的改动。

按文件 100% 覆盖率那条门禁还在。模型看得见的必须被记下来那条纪律还在，任何新的模型可见输入都要有对应的会话事件，否则回放和投影都会漏。注册是副作用那条也在，每个贡献都要走 `ctx.effect()` 或 `ctx.on()`，`register()` 返回 disposer。文档那四十多道检查也在。

还有一层：Cordis 不是从 npm 装的依赖，是 vendored 源码。`vendor/README.md` 里有一张 manifest 表，记着每个包的上游版本和 commit，还有一个本地修改日志。同步上游的流程写在那份文件里，步骤是照流程走一遍、重新应用或退役那些本地修改、再跑 `pnpm run test && pnpm run build`。

上游会不会冲掉？会，而且是设计上就会。内部 API 是 pre-stable，README 写得明明白白，`AGENTS.md` 第一条要求在破坏性变更时更新每一个消费者。19 个版本的升级指南目录，就是这个节奏的证据。

这些都不是理论成本。DeepSeek Harness 自己的 PR 门禁就是按这个标准在跑的，你 fork 之后得替它跑：改完那批录制会话要重录，重录要密钥、还要人看每一处 diff，这部分代价上一篇算过。

说句直的：fork 不是「省得学它的扩展点」，是把它的门槛搬到你的机器上，还得自己维护。只有在扩展点真的挡不住的时候才划算。

![图 3：改动项与它在树里的落点，越往里代价越高](images/04-build-your-own/fig-3.png)

*图 3：落在第 1、2 层的改动升级后还在，落在第 4 层的每次都要重做。*

## 一张表串起来

把前面散着的判断压成一张。

| 你想改的 | 落在哪一层 | 升级时的代价 |
| --- | --- | --- |
| 模型与端点 | profile patch 的一行 | 低，字段改名时重述整行 |
| 自建协议端点 | 一个 `LlmAdapter` 插件包 | 中，契约在 `packages/llm/llm/src` |
| 加一个工具 | 插件包，注册进 `ctx.tools` | 中，执行流水线契约变了要跟 |
| 领域知识 | 项目或用户目录里的 `SKILL.md` | 极低，不进模型历史 |
| 远端知识库 | 一个 `SkillProvider` 插件包 | 低，三个成员的契约 |
| 外部系统 | 配置里一行 MCP 服务器 | 低，字段是 `serverName` 与 `transport` |
| 人设 | patch `system-prompt` 行的 `personaPrefix` | 低，整行重述 |
| 权限收紧 | preset 或 patch 里的审批与沙箱行 | 低 |
| 子代理后端 | patch 里 `config.provider` 一个值 | 低 |
| 压缩阈值 | patch 里 `thresholdChars` 这类字段 | 低，整行重述 |
| Web 界面 | 浏览器侧的 client 插件与 slots | 中到高，UI 契约动得勤 |
| agent 循环 | fork，`packages/core/agent-loop` | 高 |
| 会话事件形状 | fork，`SessionEventMap` 加迁移链 | 最高，还要重录快照 |

这张表可以反着读：越往下的行，越该先问一句「有没有别的办法」。真要动会话事件的形状，那不叫改造，那叫分叉出一个新产品，得准备好自己维护迁移链、两套 SDK 的投影、以及全部快照的重录。

表里「Web 界面」那一行单独展开过一遍，见[《DeepSeek Harness 的界面是怎么拼出来的：client-modules、slots 与 api-gateway》](01-web-client.md)；垂直产品要是跑在没人盯着的机器上，还可以顺手看一眼[《后台任务与定时》](02-jobs-schedule.md)。

## 最小清单

不需要一次想清楚全部。五步，一步比一步深。前三步都在别人写好的东西里转，第四步你开始有自己的包，第五步把它变成一件产品。

第一步，本地跑通。`npx @deepseek-ai/dsh web` 或者从源码 `pnpm dsh web`，看到浏览器里那个界面，先跟自己手上的模型端点对上。

第二步，加一个工具。在自己的插件里用 `defineTool` 写一个最小工具，注册进 `ctx.tools`，看它出现在模型的工具表里，能被调通。这一步是理解整套东西最快的方式，因为它把 schema、权限、渲染、落盘一次串完。

第三步，接一台 MCP 服务器。配置里写一个 `serverName` 和一条启动命令，重启，看工具表里多出 `mcp__<serverName>__<name>` 那一批。这一步的意义是让你确认：外部系统不用为它写适配层。

第四步，写一个插件。这是分界线。前三级你装的是别人的东西，从这一级开始你给自己造一个。写什么不重要，重要的是走通「包、`apply()`、注册、dispose」这一圈。

第五步，做一个自己的 profile。把前面几步装进去，一个名字，一条命令起来。到这一步，「我的 harness」这件事才算真的存在，因为它已经不在你的记忆里，在一个目录里。

![图 4：五级台阶，第四级是分界线](images/04-build-your-own/fig-4.png)

*图 4：前三步只是装，第四步开始才算改造，第五步把它固定下来。*

## 收尾

整个系列到这里走完。回头看这一条主线：一个把所有部分都做成插件的外壳，靠接缝把「换实现」和「换产品」压成同一个动作，靠一份只追加的日志让模型看见的每一样东西都能重建，于是能回放、能压缩、能委托、能测。这些机制凑起来的实际效果，是改造它的成本分布得很不均匀：换模型半天，做一个垂直产品两周，改核心则要长期付账。

这份不均匀是好事。它意味着大多数需求落在便宜的那一端，而你必须付贵的那一份时，也能清楚地知道自己在为什么付。

读完之后最该做的一件事不是继续读，是把第五步走完。真要回到起点重新看一遍全局，[《DeepSeek Harness 是什么：一个把「一切皆插件」做到底的 Agent 外壳》](../dsh-intro/01-what-is-dsh.md)那张骨架图现在应该能一眼读懂了。
