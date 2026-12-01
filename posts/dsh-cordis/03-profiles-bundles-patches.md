# 一个二进制四种产品：DeepSeek Harness 的 profile、bundle 与 patch

![深色背景上，一份空条目清单被四层 patch 依次叠成完整的插件树](images/03-profiles-bundles-patches/cover.png)

*2026-11-30 · Cordis 与插件化内核*

## 一个二进制，四种产品

装好 DeepSeek Harness（`dsh` 是它在仓库和命令里的缩写）之后，一个可执行文件就有四种面孔：`dsh web` 给你一个浏览器里的聊天界面，`dsh headless "跑一下测试"` 在命令行里干完一件事就退，`dsh sdk` 对着 stdin 和 stdout 说 JSON-RPC，`dsh acp` 说另一套 ACP 协议。

四个东西的模型连接是同一个，工具集是同一套，会话格式和审批策略也一样。差别只在最外面那层。

先看反面。如果按常规做法，这里大概会有一个巨大的 `if`：走进哪个入口就装配哪些模块。四份装配分散在四个入口，改一条默认审批策略要改四处，加一个工具要记得加四次，漏一次就有一个形态的行为和别人不一样，而且没有测试会告诉你漏了。

dsh 没这么做。仓库里找不到四套装配代码，只有五个很薄的应用层 bundle。同一份安装，启动时把插件树按不同叠法拼出来，换 profile 就是换叠法。

架构文档第一句写得很干脆：一个运行中的 dsh，是启动时由有序的各层组合出来的一棵插件树。

## profile 是一份具名组合

profile 不是代码，是一个目录，位置在 Harness home 下：`$DSH_HOME/profiles/<name>`。里面有 `package.json`，记着这个 profile 要叠哪些 bundle，顺序有意义；还有一个 `cordis.patch.yml`，是你自己的那一层。你额外装的插件也落在这儿，跟 dsh 安装自带的包分开。

这个目录里还有第三个文件，容易被忽略。它就是 `cordis.yml`，内容是：

```yaml
# dsh profile root — an empty entry list. The tree is composed as patches:
# each bundle in package.json's dsh.profile.bundles, then cordis.patch.yml, then any
# --patch overlays. Edit cordis.patch.yml, not this file.
[]
```

一个空数组。这是 Loader 的根条目清单，永远空着，所有行都是叠出来的。文件头那句「改 cordis.patch.yml，别改这个文件」不是客气话：树没有一个「正文」，只有层。

五个模板随发行版交付，第一次用某个名字时会自动初始化到 home 里。各自叠什么，写在 `packages/util/official-bundles/src/bundles.ts` 的 `PROFILE_TEMPLATES`：

| profile | 叠的 bundle | 长成什么 |
| --- | --- | --- |
| `web` | `dsh-base`、`dsh-web-app` | 浏览器界面，起 HTTP 服务 |
| `headless` | `dsh-base`、`dsh-headless` | 一次性任务，不开端口 |
| `sdk` | `dsh-base`、`dsh-sdk-app` | SDK 的 JSON-RPC 服务端 |
| `acp` | `dsh-base`、`dsh-acp-app` | 只给自动化用的 ACP 服务端 |
| `sdk-minimal` | `dsh-sdk-minimal` | 一棵完整的、独立的树 |

前四行长得像 `1 + 1`。不太像巧合，更像规则。

## bundle 是一种分发格式

bundle 是什么，DeepSeek Harness 文档里那句话值得逐字读：它是 Cordis 配置行及其所挂代码的分发格式，因此它插入的内容始终可被其上各层 patch。

拆开看是三层。前两层回答「装什么」，第三层回答「谁能改」，后者才决定这套机制能不能长期用下去。

它是配置行，不是代码逻辑。一个 bundle 的主体是一份 YAML patch 文件，里面是一行行 `id`、`name`、`config`。`dsh-base` 的 patch 有 570 行，全是配置行。

它带着这些行要挂的代码。那些 `name` 指向的插件包声明在 bundle 的 `dependencies` 里，装一个 bundle 就等于把这一批插件一起装上。一个 profile 要几十上百行，逐个装包不现实，bundle 是那个「一次装一批」的单位。

最关键的是后半句：**它插入的内容仍然能被上层 patch**。bundle 插完就走，不接管自己的配置，后面任何一层都能按 `id` 改掉它插的任意一行。这一个性质决定了整套东西能不能用。

拿 `dsh-web-app` 举例。它的 `dsh.bundle.patch` 不是一个文件，是五个，按顺序生效：主 patch 加四个 agent preset 的声明。所以「一个 bundle」和「一个 patch 文件」不是一回事。

bundle 还能声明平台。`dsh.bundle.platforms` 写成 `["darwin"]` 这种形式，这个 bundle 在别的 Host 上整层被跳过，选择保留，原因通过 `skippedBundles` 报出来。这是给带原生依赖的 bundle 留的口子。

## 两个声明，同一个 `dsh` 字段

profile 和 bundle 都靠自己的 `package.json` 说话，都写在 `dsh` 字段下面，只是键不同：`dsh.profile` 的 `bundles` 列出这个 profile 叠哪些 bundle，`dsh.bundle` 的 `patch` 指向这个 bundle 的 patch 文件。

类型定义在 `packages/util/package-manifest/src/types.ts`，一个包可以同时声明这两个角色。

一个最小可用的自定义 profile，`package.json` 长这样（出自 `packages/bundle/base/README.md`）：

```json
{
  "name": "my-profile",
  "private": true,
  "dsh": {
    "profile": {
      "bundles": ["@deepseek-ai/dsh-base"]
    }
  }
}
```

`dsh --profile my-profile` 起来就是一个能用的 agent，模型、工具、持久化、默认权限策略全都有。往这个数组里再加一个 `dsh-web-app`，就多了一个浏览器界面；换成 `dsh-headless`，就变成一次性任务。产品形态是一个数组决定的。

要加树外的插件，走 `dsh plugin --profile <name> add <package>`，这条命令把参数原样转给 pnpm，工作目录就是这个 profile 目录。

有个位置上的事实要说清：五个 profile 都不在仓库里。仓库里只有模板（`PROFILE_TEMPLATES`）和 bundle 本身，profile 是你机器上的东西。「DeepSeek Harness 有哪些形态」是仓库的问题，「我这台机器上的 web 挂了什么」是 home 里的问题，两个答案可能不一样。

![profile 是最外一层容器，装着有序的 bundle 层、树外插件和自己的 patch 文件；bundle 里是配置行，配置行挂着插件](images/03-profiles-bundles-patches/fig-1.png)

*图 1：profile、bundle、插件三者的包含关系。越往里越是「真正干活的代码」，越往外越是「谁在什么顺序上被装进来」。*

## dsh-base 是那条共同的底

`dsh-base` 是 `web`、`headless`、`sdk`、`acp` 的第一层，也是它们唯一共享的一层。这一层装的是产品的能力：模型适配器、工具、持久化、沙箱与审批策略、设置、凭据、遥测。

七个词看着平淡，摊开就是几百行。工具里有文件编辑、shell、搜索、抓取、子代理、任务跟踪；持久化里有 JSONL 会话日志、附件、SQLite 查询、投影缓存；策略里有工作目录范围与动手前的审批；再往下是凭据、账号、插件管理器、配置编辑器、遥测。

这么厚的一层，图什么？图的是换形态不换能力。你在浏览器里让 agent 读某个文件、跑某条命令、开一个子代理，换成 headless 跑同一件事，行为应该一致。如果每种形态各自装一份工具，这种一致性得靠人盯。

代价也很实在：这一层里任何一行你想改，都得按 `id` 定位、整行重述。570 行的文件，只为把 `interrupt` 一个字段从 `false` 改成 `true`，你得把整条 `tool-subagent-control` 的 config 抄一遍。

各 app bundle 就在这层上面加自己的东西。`dsh-web-app` 加浏览器应用与 Web 传输，`dsh-headless` 加一个不带服务器的一次性运行器，`dsh-sdk-app` 加 SDK 的 JSON-RPC 服务端，`dsh-acp-app` 加只给自动化用的 ACP 服务端。它们都短：headless 的 patch 只有 50 行，acp 只有 23 行。

![四个 profile 各自在 dsh-base 上加一层自己的 app bundle；sdk-minimal 例外，它自成一棵完整的树](images/03-profiles-bundles-patches/fig-2.png)

*图 2：五个模板与 dsh-base 的叠放关系。前四个是「共用底 + 各自的顶」，sdk-minimal 一个 bundle 从底到顶全包。*

## sdk-minimal 是故意留的例外

`sdk-minimal` 不叠 `dsh-base`。一个 bundle 自己带一棵完整的树。

这个例外值得停下来想，它看上去像是破坏了刚建立的规则。为什么不干脆做一个 `dsh-base-minimal`，然后 `1 + 1`？

因为那棵树要的恰恰是「少」。SDK 客户端要的是一个能读得完、算得清的运行时：一个 persistent shell，一个 `read_image`，未压缩的 JSONL 落盘，一个从 SDK 初始化请求里选模型的适配器，自动上下文压缩，一个会话工作目录工具。默认的模型可见工具就三个 schema 加一段用户上下文。

而 base 里有它明确不要的东西：Web、设置、托管凭据、遥测、文本文件工具、workspace 指令、skills、jobs、subagents。这些在 base 里是一行行的，理论上可以逐行 `disabled: true` 去掉。但那意味着先继承 570 行，再用一张很长的禁用清单把不要的划掉。那张清单会比从零写一遍还长，也更难读。

所以这里走了另一条路：把这棵树显式写出来，一行不多。patch 文件头写着，这个 bundle 不叠在 dsh-base 上，这一条 insert 就是完整的 Cordis 树。

代价照例存在，而且写在明面上：选了它就没有设置界面、没有托管凭据、没有策略预设、没有遥测，key 得从 `DEEPSEEK_API_KEY` 给；默认策略是 danger-full-access，shell 能改进程能碰到的任何路径，只能配一个隔离的 workspace 用。

这个例外证明的事情是：层叠不是硬编码的规则，是一个可以选择加入的约定。

## 四层，顺序是精确的

树是四层叠出来的，作用于那个空的条目清单之上：

1. profile 的有序 bundle 层，按 `dsh.profile.bundles` 的顺序；
2. 该 profile 自己的 `cordis.patch.yml`；
3. Harness home 下的 `$DSH_HOME/cordis.patch.yml`，跨 profile 共享的本机偏好，所以它压在第二层之上；
4. 命令行上每个 `--patch` 覆盖文件，按参数顺序，可以给多个。

顺序记不住就记一句：越靠后的层越晚生效。麻烦的地方也在这里，它决定你写的那一行算不算数，写在靠前的层里，随时可能被后面的层盖掉。

这个顺序在 `apps/cli/src/dump-config.ts` 里有一句注释直接写死了：bundle、profile、home、argv。后面一层命中前面某一行的 `id` 就改，没命中就报个 stderr 警告。

patch 能干的事只有两类。按 `id` 定位一行改它，`config`、`disabled`、`inject` 都可以；或者 `insert` 一段新行。如果 `id` 指向的是一个 group，`insert` 就塞进那个 group 的子列表。

这里有个细节，理解不了它就会踩坑：patch 改的是它写出来的字段，而 `config` 是其中一个字段。所以「整行替换」说的是 `config` 这个值被整个换掉，不做深合并。你想改一个键，得把整条 config 里其他键一起重述。

还有一层 `name` 校验：patch 里写了 `name` 且和目标的 `name` 不一致，这一条会被跳过并警告。这是防止 `id` 撞车时改错东西。

看两段真东西。下面是 `packages/bundle/base/cordis.patch.yml` 的开头，一条 `insert` 把整棵基础树插进空清单：

```yaml
- insert:
    - id: tool-plugin-manager
      name: '@deepseek-ai/dsh-plugin-manager/tools'
      disabled: true

    - id: plugin-manager
      name: '@deepseek-ai/dsh-plugin-manager'
      disabled: !!js "!ctx.get('profileContext')"

    - id: timer
      name: '@deepseek-ai/cordis-plugin-timer'

    # Profile configuration reloads by default; module roots are opt-in.
    - id: hmr
      name: '@deepseek-ai/dsh-hmr'
      disabled: !!js "!ctx.get('profileContext')"
      config:
        root: []
```

再下面是 `packages/bundle/acp-app/cordis.patch.yml` 全文的一部分。它要改 base 插的那行 `system-prompt`，做法是重述整条 config；要关掉 `session-title-llm`，只写 `disabled`；然后 insert 自己那两行，再把 HMR 关掉：

```yaml
- id: system-prompt
  config:
    personaPrefix: >-
      You are a coding agent powered by the {{model}} model.

- id: session-title-llm
  disabled: true

- insert:
    - id: acp-app-startup
      name: '@deepseek-ai/dsh-acp-app'

    - id: acp
      name: '@deepseek-ai/dsh-acp'
      inject: [acpAppStartup]
      config:
        provider: deepseek-official
        model: deepseek-v4-flash

- id: hmr
  disabled: true
```

两个文件放一起看，这套语言的全貌就出来了：`insert` 造行，`id` 找行，`config` 换整块，`disabled` 开关。23 行就够把基础树改成另一个产品。

还有一处别漏。Cordis 树里有一类行是 agent preset 的声明，子行列在它自己的 `config.plugins` 里，standard、ptc、minimal、cordis 四个预设就是这么来的。对这种声明做 patch，操作落在 `config.plugins` 里面，层级优先级跟普通行一样。不过 `applyEntryPatches` 能触达的是已加载的条目或某个 group 的子项，所以改预设里的某一行，通常意味着把整段 `config.plugins` 重述一遍，Web 编辑器保存预设编辑就是这么做的。

![四层从上到下依次生效，最上面一层把某一行整条 config 换掉，而不是往里合并](images/03-profiles-bundles-patches/fig-3.png)

*图 3：四层的顺序与 patch 的整行替换。被覆盖的那一行不是被改了一个键，是整个 config 换成了新的。*

## HMR 也写在 YAML 里

热更新不是一个全局开关，它是树里的一个插件 `dsh-hmr`，由 YAML 决定它开不开。

base 把它打开，配置是 `root: []`。这个空数组的意思是只重载配置，不监听模块根，注释写着「profile 配置默认重载，模块根要显式打开」。

`headless`、`sdk`、`acp` 三个都写一条 `- id: hmr` 加 `disabled: true`。`sdk-minimal` 干脆没有这一行。

为什么这么分？`headless` 是一次性任务，跑完就退，重载窗口没有意义。`sdk` 和 `acp` 的 stdout 归协议所有，热重载时打出来的任何一行普通文本都可能破坏帧。`sdk-minimal` 连这个插件都不装，它要的是能算清的最小集合。

profile 的 patch 能覆盖这些默认值。你觉得某个 sdk 场景就该热更新，一行 `- id: hmr` 加 `disabled: false` 就够。默认值是某一层写的，不是刻在代码里的。

## 读自己机器上的那棵树

机制讲完，落到动手。三个开关，分工清楚：

```sh
dsh --profile web --dump-config              # 本机启动的完整树
dsh --profile web --dump-default-config      # 只看 bundle 层
dsh --profile web --dump-config-schema       # 每个插件的配置声明
```

`--dump-default-config` 只打印 bundle 层，不读 profile patch、home patch 和 `--patch`。`--dump-config` 在上面加上 profile 的 `cordis.patch.yml`、`$DSH_HOME/cordis.patch.yml`、以及每个 `--patch` 文件，也就是你真正会启动的那棵树。`--dump-config-schema` 换一种输出，给的是 JSON Schema 2020-12，用来查某个字段到底叫什么、默认值是多少。

输出是一份可加载的 YAML，行与行之间夹着 `# ==` 注释，标明这一段来自哪个文件、之后被哪些层改过。被改过的行长这样：

```yaml
# == @deepseek-ai/dsh-base, patched by /Users/you/.dsh/profiles/web/cordis.patch.yml
```

于是「读这棵树」有了一条固定的路径。先用 `--dump-config` 打全量，看目标行现在归哪个文件；顺着那段注释往上找，看它被哪几层动过；用 `--dump-config-schema` 查这一行能写哪些字段；把它当前的 `config` 整段抄下来，只改你要改的，写成自己的 patch 文件，`--patch` 挂上去试。

抄整段这一步不能省：替换的是整条 config，不是某一个键。

两个副作用提前知道。dump 会顺手把缺失的 profile 文件建出来，第一次在干净机器上跑，`$DSH_HOME/profiles/web` 就出现了。dump 不跑 app 自己的命令行解析，所以你看到的是任何 app 参数生效之前的那棵树，也别指望它能帮你验证 `--port`。

还有一条对日常改动很有用：想只重置一个字段，办法是把整个 config 覆盖删掉。删掉之后这一行重新继承后续 bundle 的变化；留着覆盖，bundle 对这些字段的改动就永远到不了你这里。

![一次 dump-config 的阅读路径：从 profile 名字到具体的某一行，再回到自己的 patch 文件](images/03-profiles-bundles-patches/fig-4.png)

*图 4：从 profile 到具体一行的阅读路径。终点不是「读懂了」，是「抄下这一行，写成自己的 patch」。*

## 这笔账

这套设计的收益很好说：任何一层都能被覆盖，而不用 fork 代码。上游 bundle 发新版，你的 patch 还在；要改的如果只是某个值，改动量是一个文件。

代价也好说，只是不那么好听：「启动时的树」变成了一个需要理解的东西。以前你读一份配置文件就知道装了什么，现在你要知道层级、知道优先级、知道 `id` 怎么定位、知道 `config` 不做合并。新手刚装完 DeepSeek Harness 的第一反应通常是「我改了但没生效」，八成是被更靠后的层盖掉了，或者漏抄了一个字段。

还有一类更隐蔽的问题。层与层之间没有语义检查，只有 `name` 一致性和必填校验。你在 base 之外再挂一个提供 `ctx.fs` 的插件，profile 会直接加载失败，而不是悄悄出现两个写入路径。这个失败算好事，但它说明你得知道「谁提供了什么」。

划不划算，取决于你要改的是什么。改一个值、换一个实现、加一个工具，patch 赢得很轻松。想让整棵树换一种组织方式，那还是写一个新 bundle 更快，`sdk-minimal` 就是这么来的。

补一句限定：这些机制基于仓库当前的 developer preview 版本，`dsh.profile` 的字段、bundle patch 的写法、三个 dump 开关的语义都在动，读之前先对一下你手上的那份。

概念和机制都齐了，接下来该自己写一个插件放进这棵树里。下一篇[《动手：给 DeepSeek Harness 写第一个插件》](04-hands-on-first-plugin.md)。
