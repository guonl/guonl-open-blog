# DeepSeek Harness 的 Skills：技能是可选指令，不是会话事件

![左边是一份 SKILL.md 文件，中间是注册表合并出的目录，右边是模型上下文里的一行摘要](images/04-skills/cover.png)

*2026-12-01 · 外延能力：MCP、模型与扩展*

## 一份会变的 Markdown，凭什么不破坏重放

假设你在一个仓库里新建 `.agents/skills/release-notes/SKILL.md`，写了十来行：写发布说明之前先读最近三个 tag 的 diff，标题用产品名不用版本号，破坏性变更单独列一段。

下一次开会话，这几行没有出现在系统提示词里，而是变成目录里的一行摘要。模型判断这次任务对得上，主动调一次 `skill`，才把正文读进来。你觉得后面那句「破坏性变更单独列一段」不够强，改成「单独列一节，并在开头加一句影响范围」。再下一次调用，模型读到的就是新版的。

整件事在日志里留下了两条普通记录：一条用户角色的目录消息，一条 `skill` 工具的结果。没有第三条名叫「技能加载」的会话事件，也没有哪一步需要重放时重新去磁盘上找文件。

这就是 DeepSeek Harness（仓库和命令里的缩写是 `dsh`）对技能的定义：技能是可选的指令，不是会话事件。这句话不是修辞，它写在 `docs/subsystems/skills.zh.md` 开头，并且决定了词汇表放在哪一份文档里。会话事件的词汇表归 `core.md`，每一种事件都得能重放、能压缩、能迁移、能被子代理继承；技能不背这个包袱，它只需要保证两件具体的事：模型看到的目录落在一条普通消息里，模型读到的正文落在一次普通工具调用里。

这篇拆技能的四个包和一条链路，讲清注册表怎么合并、rank 怎么裁决重名、目录消息怎么产生和替换，也讲清它和博客早先那两篇「自进化技能库」到底差在哪。基于仓库当前的 developer preview 版本，接口会变。

## 三个角色，四个包

技能这套东西之所以读起来散，是因为它被拆成了三个角色，摊在四个包里。

提供方负责「技能从哪来」，消费方负责「技能怎么给模型看」，注册表夹在中间，只做合并与裁决。`packages/skill` 这组包的分工是：`skill` 提供 `ctx.skills`，`skill-filesystem` 从项目、自定义、用户目录发现并监视变更，`skill-office` 随包提供一个 `office` 技能，`tool-skill` 负责目录和 `skill` 工具。

| 角色 | 包 | 做什么 |
| --- | --- | --- |
| 注册表 | `skill` | 合并任意提供方的目录，按名字裁决胜出者，按需加载正文 |
| 提供方 | `skill-filesystem` | 扫六个 rank 的根目录，解析 frontmatter，监视变更 |
| 提供方 | `skill-office` | 目录里只有一个 `office`，正文按需加载，把渲染、转换、重算交给 `document_render`、`document_convert`、`document_recalculate` |
| 消费方 | `tool-skill` | 每步发布会话目录，提供 `skill` 加载工具，接管 `/name` 手势 |

`skill-office` 是这个分层最好的例子：它的 `SKILL.md` 不在你的仓库里，在包自己的 `assets/` 目录下，`assetRoot` 默认就指向那里。目录里只有一行 `office`，正文按需从包里取。同一套注册表既不关心技能是不是你自己的文件，也不关心它在本地还是远端。`SkillProvider` 的契约只有两个方法：`list()` 报候选，`get()` 按候选取正文，远程初始化、鉴权、发现全都该塞在 `list()` 里 await。

![提供方在左，注册表在中间做合并与裁决，消费方在右把结果变成目录和工具](images/04-skills/fig-1.png)

*图 1：三个角色各是一个包，注册表只做合并与裁决，不生产技能。*

## 分层的注册表：最近的一层赢

`ctx.skills` 用的形态和工具注册表一样：宿主层加各 scope 层。注册会落进调用方 context 所在的那一层，宿主行和 repository 插件落进全局层，由某个 agent preset 常驻组合挂载的插件落进那个 preset 的层。读的时候把全局层和观察 scope 的链合并，同一层里有重名，靠 rank 裁决；不同层里有重名，近的那层直接赢，rank 不参与。

这个顺序值得记一下，因为它和大多数人的直觉相反。直觉是「按优先级排一个全局榜」，源码的做法是「先分层，层内再排」。区别在出问题时：全局榜里一个高优先级的用户目录会压掉项目里同名的那份，你想在某个 preset 里临时换一份实现，只能动全局配置；分层之后，在 preset 的那一层挂一个提供方就够了，别的层不受影响。

发现缓存的键也顺着这条线设计。`packages/skill/skill/src/index.ts` 里：

```ts
const revision = this.revision
// The chain is part of the key rather than assumed stable: a blank-session
// recompose re-parents an existing scope without touching this registry,
// and only a chain-bearing key makes the next read see the new preset.
const key = this.collectCacheKey(options.cwd, scopeChainOf(options.scope), revision)
```

`collectCacheKey` 拼的是 cwd、scope 链上每个 key 的稳定 id，加上注册表的 revision。把链放进键里，是因为「空会话重组」会改变一个已存在 scope 的父级，而注册表一件东西都没动；如果键里只有 cwd 和 revision，下一次读就会拿到上一次的缓存，看见旧 preset 的技能。加上链之后，重父级本身就会换一个键。

顺带说清 rank 只在层内裁决。`skill-filesystem` 的六个根目录各有 rank：`project-dsh` 100、`project-agents` 200、`custom` 300、`user-dsh` 400、`user-agents` 500、`bundled` 600。数字小的赢。项目根是包含 `.git` 的最近祖先，找不到时用 cwd；`ctx.fs` 可用时这个向上查找走文件系统服务，所以远程或沙箱工作区不会退回到宿主文件系统的边界。

![全局层与 scope 链叠起来，近的层赢得重名，层内再按 rank 排](images/04-skills/fig-2.png)

*图 2：先生效的是层，再往下才是 rank；层内 rank 只在同一层里裁决重名。*

## 名字、摘要和两种调用面

技能名是 kebab-case，正则写在源码里，`^[a-z0-9]+(?:-[a-z0-9]+)*$`。本地提供方认两种形态：目录包 `<name>/SKILL.md`，或者平铺的 `<name>.md`。嵌套的 `**/SKILL.md` 刻意不支持，因为「同名技能在哪个深度」这件事一旦放开，rank 就没法解释。

注册表对外只发摘要，不发正文。`SkillSummary` 里没有 `content` 字段，只有 `name`、`description`、可选的 `whenToUse`、来源、提供方、调用策略和资源根。这么切是为了让「发现」这一步便宜：目录只需要名字和一句描述，正文等真要用了再读。

调用策略是摘要里的一个内嵌结构：

```ts
/** Invocation controls shared by skill discovery consumers. */
interface SkillInvocationPolicy {
  /** Whether model-facing catalogs and loaders include this skill. */
  readonly modelInvocable: boolean
  /** Whether human-facing command catalogs and loaders include this skill. */
  readonly userInvocable: boolean
}
```

四种组合都保留。只给模型用的写 `{ modelInvocable: true, userInvocable: false }`，只给人的写反过来，两个都是 `false` 的只能由受信的 `ctx.skills.get()` 调用方拿到。落到文件上就是两个 frontmatter 键：`disable-model-invocation` 和 `user-invocable`，省略即默认允许。仓库的 snapshot 夹具里正好有对照：`model-only-skill/SKILL.md` 写 `user-invocable: false`，`user-only-skill/SKILL.md` 写 `disable-model-invocation: true`。

两个面各自有入口。模型面是目录加 `skill` 工具；人面是 `/name`。`tool-skill` 里那个正则只扫 `source.kind === 'user'` 的消息块，所以外部文本伪造不了这个手势，而 `disable-model-invocation` 的技能唯一的入口就是它。

这个双面设计解决的是一个真实矛盾：有些技能你希望模型自己判断要不要用，有些技能你只希望自己被问到时才展开，还有些是团队内部的排查手册，不想让模型在目录里看见名字。一个布尔值省不掉，两个布尔值刚好。

## 目录怎么进上下文

目录不是系统提示词的一部分，是一条用户角色的消息。

`packages/skill/tool-skill/src/index.ts` 在每次 `agent/pre-step` 里取一次 `ctx.skills.snapshot()`，筛掉模型不可调用和被 `excludedSkills` 排除的，把剩下的渲染成 `<available_skills>` 块。首次发布和后续更新渲染的文本不同，前者告诉模型「用之前先调工具加载，别照摘要猜」，后者明确说这份新目录替换此前所有目录列表。

去重的靠摘要，不是靠时间。每份目录消息都带一份结构化记录：

```ts
export interface SkillCatalogSource {
  readonly kind: 'skill-catalog'
  readonly form: 'catalog'
  /** Marks a replacement catalog rather than this session's first publication. */
  readonly update?: true
  /** Some discovery failed; entries contain only skills found in this observation. Absence means complete. */
  readonly incomplete?: true
  /** Exactly the entries this message published, in catalog order. */
  readonly entries: readonly { readonly name: string; readonly description: string }[]
}
```

这段结构是这套设计的关键一笔。目录消息既是给人看的简报，又是给程序读的记录，而且记录是权威的：任何要展示技能列表的消费方都该读 `entries`，不该去解析 `<available_skills>` 块，那段伪 XML 是给模型看的框架。摘要算出来一样，就不发新消息，只把已经发出的旧目录消息从这一步的消息里摘掉；算出来不一样，才发一条替换目录。

不完整的观测有自己的待遇。某个提供方失败了，或者提供方代次在发现过程中变了，快照的 `complete` 就是 false，这时目录照样发布已确认的部分，附一句「只有已确认的技能，被压住的同名技能可能在首选来源恢复后换人」，并且**这份结果不缓存**。发现过程本身最多重试一次，两次都不稳就返回最新候选并标为不完整。代价是模型可能看到一份短目录，收益是它不会看到一份被缓存住的、再也修不好的错目录。

压缩之后还要能重建。如果压缩把所有历史目录消息都藏起来了，下一次观测会重新建立当前目录；从没发布过目录、发现完整、又确实没有可调用技能时，什么都不发。

![一步 pre-step 里目录的三种结局：首次发布、摘要未变则不动、有变化则追加替换](images/04-skills/fig-3.png)

*图 3：目录消息靠摘要比较来决定发不发，重放读的是消息里记下的 `entries`。*

## 加载：正文不缓存，改了就生效

`skill` 工具的执行路径很短，但每一步都在防一件事：拿着旧的目录条目去读新的正文。

先按名字在 `ctx.skills.list()` 的结果里找摘要，找不到就报 `SKILL_NOT_FOUND`；找到就查 `isModelInvocable`，不许模型调用的报 `SKILL_NOT_MODEL_INVOCABLE`。然后 `ctx.skills.get(name, lookup)` 重新读一份完整定义，读完再查一次策略。两次策略检查不是啰嗦，因为 `get()` 走的是提供方的代码，中间可能变。

注册表这边对「变」的处理写得很具体。它不缓存完整定义，每次 `get()` 都把候选背后的 `locator` 交回给胜出的提供方，本地提供方于是重新读一遍当前文件。读完还要验名字：

```ts
if (definition.name !== match.candidate.name) {
  this.invalidateEntry(match)
  return undefined
}
```

名字对不上意味着这个 `locator` 已经指向别的东西了，本地提供方会因此被实例失效、重新发现。这就是「改技能正文」的正确语义：不产生目录消息，不改写已经发生的工具结果，只影响下一次调用，也不用给技能编号。仓库里那份 `dsh-prose-standard` 技能自己就写着「这是指引，不是脚本」，改它的正文不需要走任何发布流程。

变更通知走的是另一条路。提供方和运行时注册的变化发出 `skills/change`，这是个不带 diff 的失效广播，监听器失败会被吞掉，不能否决注册表的改动；消费方收到之后用自己的查找选项重新取 `snapshot()`。广播不带 payload 是有意的：每个消费方的 cwd 和 scope 都不一样，「变了什么」对它没有意义。

## 与工具、作用域、MCP 指令的分界

三样东西都让「模型多知道一点」，在 DeepSeek Harness 里它们的边界值得画一下。

工具进的是 `ToolSchema`，每个请求都要带，占的是请求前缀的固定位置。技能只把名字和一句描述放进目录，最多几百个 token，正文按需读。所以技能适合放「长、但只在特定任务里用」的流程文档，工具适合放「短、每次都可能用」的动作。

作用域管的是可见性。工具注册和技能注册都落层，都靠 `ScopeKey` 决定谁看得见。区别在消费侧：工具被收窄或遮蔽之后，schema 就不出现在那个作用域的请求里；技能那边，`tool-skill` 的目录监听器与工具共用同一个注册 scope，所以即使某个作用域限制或遮蔽了同名工具，它底下的 agent 照样会收到目录。理由很实际：模型可以知道有这么一份手册存在，只是手上没有加载它的工具。

MCP 服务器带来的指令走的是系统提示词那条路，一旦加入就被记录下来；技能走的是目录加按需加载，目录可以整份替换。前者是「这个服务器要求模型一直遵守的规矩」，后者是「这个任务可能需要翻的手册」。

## 和那个自进化技能库的差别

博客早先有两篇讲自进化技能：[《Agent 怎么从经验里长出技能》](../harness-agent/03-self-evolving-skills.md)讲原理与代价，[《动手：给 Agent 加一个自进化技能库》](../harness-agent/04-hands-on-skill-library.md)用代码搭了一条闭环。那套东西和这里的技能，共用一个名字，机制上几乎不重叠。

那两篇里的技能是 agent 自己产出的：任务结束复盘，把轨迹压成一份文档，写进库，下次检索注入。核心风险是经验污染、没有版本管理、粒度混乱、评估困难，对策是门禁、盲审、留档、回滚。它要回答的问题是「怎么让一个 agent 越干越熟」。

`dsh` 这套要回答的是另一个问题：技能已经存在了，怎么安全地送到模型面前。所以它只提供机械结构：发现、合并、裁决重名、监视变更、发布目录、按需加载、两种调用面。谁写技能、写得好不好，不在这层。

| 维度 | 自进化技能库 | dsh 的技能 |
| --- | --- | --- |
| 谁写 | agent 复盘后自己写 | 人或部署方写，仓库里 22 个技能就是手写的 |
| 何时进上下文 | 检索命中就注入 | 目录常驻一行摘要，正文由模型主动加载 |
| 怎么验证 | 对照跑分、盲审、门禁 | 不在这一层，靠仓库的评审与测试 |
| 怎么回滚 | 需要自建版本库 | 技能是磁盘上的文件，git 就是版本管理 |
| 同名冲突 | 靠检索排序 | 层内 rank、层间就近，规则写死 |

表里那行冲突规则值得多看一眼。自进化那套的同名冲突是个检索质量问题，得靠打分；这里的同名冲突是个确定性规则，`project-dsh` 永远压过 `user-agents`，不需要任何模型判断。这也是为什么 dsh 敢把整个技能系统做成四个包、两千多行：它把「技能好不好」推给了人和 git，自己只负责「技能在哪、谁看得见、什么时候加载」。

![两侧对照：自进化技能库由 agent 写、靠打分排序；dsh 的技能由人写、靠 rank 与层排序](images/04-skills/fig-4.png)

*图 4：同一件东西的两种做法，差别不在文件格式，在谁写、谁验证、谁排序。*

仓库自己的用法就是证据。`.agents/skills/` 下面躺着 22 个手写技能，从 `dsh-code-review` 到 `dsh-translate-docs`，每个都是一份 `SKILL.md`，其中七个还带一个 `references/` 目录，按 rank 200 的 `project-agents` 被发现。它们的更新方式是提 PR，不是自我迭代。

## 收束：小到可以随时改，才敢让模型随便读

技能这套设计的价值在「小」。它没有会话事件类型，所以重放不用管它；它不进系统提示词，所以改它不破坏前缀缓存；它不缓存正文，所以改文件立刻生效；它的目录消息自带结构化记录，所以消费方不必解析给模型看的文本。每一条都在把「可变的东西」挪到不影响日志的地方。这是 DeepSeek Harness 在技能这一块最省力的一次取舍：能让日志自己说清的事，就不新增事件类型。

代价也跟着来了。技能的正确性没有任何运行时保证，写错了就是模型照着错的做；同名冲突的裁决虽然确定，但跨层覆盖是静默的，你得知道 rank 表才能预测结果；发现不完整时模型会看到一份短目录，而它不会告诉你「今天少了三个技能」。

下一篇换个视角，从运行时走到界面：[《DeepSeek Harness 的界面是怎么拼出来的：client-modules、slots 与 api-gateway》](../dsh-product/01-web-client.md)，看浏览器那一半是怎么用同一套插件思路长出来的。
