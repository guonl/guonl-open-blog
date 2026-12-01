# 从 npx 到源码：DeepSeek Harness 跑起来只要三步

![两条跑通 DeepSeek Harness 的路径，以及一份仓库目录地图](images/02-run-dsh/cover.png)

*2026-11-30 · DeepSeek Harness 入门*

## 先把东西跑起来

上一篇[《DeepSeek Harness 是什么》](01-what-is-dsh.md)讲了它是什么：一个把「一切皆插件」做到底的 Agent 外壳，跑起来是一棵在启动时被拼装出来的插件树。

道理听懂了，接下来最容易发生的场景是这样。clone 下来，`ls` 一下，看见 `packages/` 里五十多个目录，鼠标滚半圈，关掉了终端。

劝退的位置很固定：一上手就想读源码。五十多个目录、四百多个包，没有落点，翻三分钟就变成瞎翻。

这篇的顺序刻意反过来，三步：先让一个能对话的界面在 3080 上跑起来，再用一条命令把整棵插件树打印出来看，然后才低头认目录。跑通了，代码才有落点。

下面所有命令、端口、目录名，都基于 DeepSeek Harness 仓库当前的 developer preview 版本。这个阶段接口和目录都会变，遇到对不上的地方，以仓库里的 `AGENTS.md` 和你手上的版本为准。

## 两条跑法

### 一、npx，两分钟

装了 Node 就能跑：

```sh
npx @deepseek-ai/dsh web
```

它会起一个浏览器界面，默认地址 `http://127.0.0.1:3080`，同时自动打开默认浏览器。不想让它抢浏览器，加 `--no-open`：

```sh
npx @deepseek-ai/dsh web --no-open
```

用 SSH 连远程机器跑的时候，它只打印地址，不去开浏览器。本地那个转发地址归你的 SSH 客户端或者编辑器管，它没法替你打开。

界面起来还不能直接对话。先点 Choose workspace，把启动 `dsh` 时所在的那个目录选进来；再到 Settings → Models 里填一个 DeepSeek API key，保存后模型立刻可用，不用重启服务。默认工作区就是启动目录，但 Web 界面不会替你选。

### 二、源码，一条链

要看代码，就得从源码跑：

```sh
git clone https://github.com/deepseek-ai/deepseek-harness.git
cd deepseek-harness
pnpm install
pnpm run build
pnpm dsh web
```

四步，各有各的前置条件。

Node 的版本要求写在 `package.json` 的 `engines` 里：`^24.22.3 || >=26.13.1`。也就是 24 这一支至少到 24.22.3，或者直接上 26.13.1 以上。低于这条线就别折腾了，CI 也只跑 24.22.3、最新的 24 和 26 这三档。

仓库用 Node 自带的 TypeScript 类型剥离来加载 `tsdown.config.ts`。如果你的 `NODE_OPTIONS` 里带了 `--no-experimental-strip-types`，构建会在开头失败，并明确告诉你是这个原因。

pnpm 走 Corepack，`package.json` 里钉的是 `pnpm@11.28.5`。`pnpm --version` 解不出来就先 `corepack enable`。Git 要 2.26 以上，`pnpm install` 会顺手装 worktree 级的 lefthook 钩子。

`pnpm run build` 和 `pnpm dsh web` 是两件事：build 只负责准备产物，`pnpm dsh web` 直接消费已经准备好的产物，不会替你重新构建。改了源码忘了重跑 build，界面上的行为和源码对不上，这个坑一年能踩十次。

急着看效果又不想手动构建，用 `pnpm run dev:web`。它先 build 再启动，并且在源码改动后重建前端 bundle。习惯 make 的话，`make web`、`make dev-web` 是同一批命令的别名，`ARGS='--no-open'` 把参数透传进去。

![npx 与源码两条跑法](images/02-run-dsh/fig-1.png)

*图 1：npx 走发布好的包，源码走本地产物，两边汇到同一个 `dsh` 启动器。*

## 先看一眼自己要跑的是什么

服务起来之后，多数人会直奔 `packages/`。先别。

有个命令能在不启动服务的前提下，把你机器上这棵插件树完整打印出来：

```sh
dsh --profile web --dump-config
```

源码跑的话换前缀，`pnpm dsh --profile web --dump-config`。

它打出来是一份可加载的 YAML 条目清单。每一行是一个插件条目，有 `id`、有包名 `name`、有 `config`。文件里夹着注释，标明这一行最初来自哪个文件，以及之后被哪几层改过。`!!js` 表达式原样保留，不求值。patch 里写了却匹配不上一行的目标，会在 stderr 上单独报出来。

为什么值得先看这一眼？因为它是理解「组合」最快的入口。整棵树是在一个空条目表上按顺序叠出来的：

1. profile 清单里 `dsh.profile.bundles` 列出的每个 bundle，按顺序各叠一层；
2. profile 自己的 `cordis.patch.yml`；
3. Harness home 下的 `$DSH_HOME/cordis.patch.yml`，这是跨 profile 共享的本机偏好，所以它压在上面那层之上；
4. 命令行上每个 `--patch` 覆盖文件，按参数顺序。

后面的层按 `id` 命中前面的行，**替换整条 `config`，不做深合并**，也可以 insert 新的行。所以架构文档里那句话写得很轻，分量很重：它打印出来的任何一行，都可以被你自己的一个 patch 换掉。

模型适配器、工具注册表、会话日志，连 agent loop 本身，都在这张清单里，都是普通行。没有需要打补丁的核心，要改什么就往上叠什么。

`--dump-default-config` 是只看 bundle 层的版本，不含你自己的 patch 和 `--patch`。`--dump-config-schema` 换一种输出：把每个插件的配置声明导成 JSON Schema，适合查某个字段到底叫什么。三个开关都只做组合，不启动服务，也不跑 app 自己的命令行解析。

顺手贴一段这种条目清单长什么样。这是 patch 文件的写法，也是 dump 输出的写法：

```yaml
- id: llm-deepseek
  name: '@deepseek-ai/dsh-llm-deepseek-api-key'
  config:
    thinking: enabled
    reasoningEffort: max

- id: session-persistence-jsonl
  name: '@deepseek-ai/dsh-session-persistence-jsonl'
  config:
    root: !!js dshHomePath('sessions')
```

于是「改一个插件的配置」这件事的具体操作是：`--dump-config` 找到那个 `id`，抄下它现在的 `config`，只改想改的字段，其余原样保留，写成自己的 patch 文件，`--patch` 挂上去。原样保留这一步不能省，因为它替换的是整条 config，不是某一个键。

还有一个副作用值得先知道：dump 会顺手把缺失的 profile 文件初始化出来。第一次在一台干净机器上跑这条命令，`$DSH_HOME/profiles/web` 就出现了，里面躺着空的 `cordis.patch.yml`。

![--dump-config 打出来的插件树与 patch 层](images/02-run-dsh/fig-2.png)

*图 2：dump 出来的是叠好的结果，注释记着每一层的来历；任一行都能被后加的 patch 按 id 替换。*

## 五个 profile，五种外壳

同一份安装，靠 profile 分出不同的产品形态。仓库随包提供五个模板：

| profile | 起什么 | 要不要 API key |
| --- | --- | --- |
| `web` | 浏览器界面，默认 3080 | 起服务不要，对话要 |
| `headless` | 跑一个任务，打印结果，退出 | 要 |
| `sdk` | stdio JSON-RPC，给 SDK 客户端用 | 视客户端而定 |
| `sdk-minimal` | 同上，但用一棵自带的最小插件树 | 视客户端而定 |
| `acp` | stdio 上的 Agent Client Protocol，给自动化客户端用 | 视客户端而定 |

切换方式两种：`dsh --profile <name>`，或者简写 `dsh <name>`。简写名必须紧跟在 `dsh` 后面，因为 `plugin` 这个词留给插件管理命令了，真要起一个叫 plugin 的 profile 得写 `dsh --profile plugin`。

五个 profile 第一次用会从模板自动初始化到 `$DSH_HOME/profiles/<name>`，里面是一个 `package.json`（记着要叠哪些 bundle）加一个 `cordis.patch.yml`（你自己的那层）。web 模板开着配置热更新，其余几个只在启动时应用 patch。换成天真做法，是从空配置一个个往里加插件，加到后来没人说得清哪几行是必要的；profile 就是把这份结论提前存了下来。

`headless` 是最好用的验证工具：

```sh
export DEEPSEEK_API_KEY=sk-...
pnpm dsh --profile headless "把 packages/boot 下的包列一下，说说各自负责什么"
```

没设 `DEEPSEEK_API_KEY` 就跑，它会直接失败。key 可以放环境变量，也可以写进仓库根的 `.env`，那个文件已经在 `.gitignore` 里。它不监听端口，没有浏览器那一套，跑完只把这一轮的最终回答打到 stdout 就退出，退出码 0 表示完成。

`sdk-minimal` 是个例外，它不叠 `dsh-base`，一棵完整的树由这一个 bundle 自己带。想看清一棵树最少需要哪些东西，从它开始读比从 `web` 开始读省力。

## 装插件不用改仓库

跑通之后你大概会想装个第三方插件。这件事不在仓库里做：

```sh
dsh plugin --profile web add <package>
```

这条命令把后面的参数原样转发给 pnpm，工作目录是那个 profile 目录。装进来的包落在 profile 自己的 `node_modules` 里，跟 dsh 安装自带的包分开。`add`、`remove`、`why`、`list` 全是 pnpm 的原话，这里只是换了个工作目录。

所以整个边界很清楚：仓库提供启动器和出厂 bundle，你自己的 profile 目录存着额外装的那部分，安装、升级、卸载都在那边完成，不会动仓库这份安装。`--dump-config` 打印的树里，两种来源的行混在一起，靠注释里的来源文件名区分。反过来做的代价是包装进了仓库根，下次升级要跟锁文件打架，还得记着哪几个是后加的。

## 一张目录地图

仓库根下这些东西，按「先看」到「以后再说」排一下。DeepSeek Harness 的目录划分本身就在讲架构：

```
vendor/      vendored 的 Cordis 源码（cordis、loader、include、group、hmr、schemastery 等）
packages/    56 个组，419 个 @deepseek-ai/dsh-* 包，按能力家族分组
apps/        cli（dsh 启动器）、web（前端）、desktop（Electron 壳）
python/      Python SDK 与 runtime
native/      node-addon-system 的源码
docs/        文档站源文件
scripts/     各类检查与生成脚本
benchmarks/  性能门槛
website/     VitePress 站点
snapshots/   录制好的会话回放用例
patches/     第三方依赖的 pnpm 补丁
.agents/     Agent 工作流与笔记
```

`packages/` 是最大的一块，也最容易劝退。别按字母顺序读，按这几组入手：

| 组 | 负责什么 | 为什么先看 |
| --- | --- | --- |
| `core/` | 会话、系统提示词、工具注册表、agent 与 agent loop | 产品 API 的脊梁，后面所有文章都绕着它转 |
| `session/` | 会话持久化、格式代际、迁移链、查询 | 「模型看得见的必须被记下来」那条规矩落在这里 |
| `bundle/` | base、web-app、headless、sdk-app、sdk-minimal、acp-app | profile 叠的就是它们，看配置从哪来 |
| `boot/` | app-boot、cmdline、hmr、plugin-manager、config-editor | 启动、拼装、热更新都在这一组 |
| `llm/` | 抽象服务加各家 provider | 换模型就是换这一层 |
| `shell/` `fs/` | 命令执行与文件访问，各自是完整的能力接缝 | 工具最常碰的两个面 |
| `interaction/` | 审批、权限预设、问用户 | 「默认拒绝」怎么落地 |
| `sandbox/` | 进程隔离，bwrap / Landlock / Seatbelt 后端 | 安全边界 |
| `subagent/` `team/` | 委托出去的代理与共享任务板 | 多代理那条线 |
| `host/` `client/` | Web GUI 的宿主半边与浏览器半边 | 做界面时再看 |

暂时可以不看的：`experimental/` 是「评估中、没有产品承诺」的能力，接口最不稳；`util/` 里全是零依赖小工具，用到哪个查哪个；`connector/`、`document/`、`computer-use/`、`browser-use/`、`shared-texture/`、`test-support/` 都属于碰到再说。

`apps/` 只有三个值得记：`apps/cli` 是 `dsh` 这个命令本身，profile 启动、`dsh plugin` 转发、三个 dump 开关都在这里；`apps/web` 是浏览器端；`apps/desktop` 是 Electron 壳，把同一套 Web 应用装进一个签名好的包。`vendor/` 放的是 Cordis 的固定副本，上游 SHA 记在 `vendor/README.md`。它不是 dsh 自己写的代码，但你要理解插件模型就绕不开它。

`docs/` 里先看四篇就够开工：`architecture.md` 讲组合与启动，里面那句「任何一行都能被 patch 换掉」就是从这儿来的；`cordis-primer.md` 讲 Loader 与 `!!js` 表达式；`development.md` 讲构建顺序和工程约定；`cli-help.md` 是全部命令帮助，脚本自动生成，别手改。再往深处走，`docs/subsystems/` 是逐个子系统的参考，等你要动某一块再去翻对应那篇。

![仓库目录地图](images/02-run-dsh/fig-3.png)

*图 3：从启动器往下找落点，先看打勾的几组，其余等用得上再翻。*

## 命令表

`AGENTS.md` 里那张命令清单是权威的。抄一遍，补上「要不要 key」和大概耗时：

| 命令 | 干什么 | 要 key | 耗时 |
| --- | --- | --- | --- |
| `pnpm install` | 装依赖，装钩子 | 否 | 几分钟，看网速 |
| `pnpm run build` | build:artifacts 加 build:check，产出全部产物 | 否 | 最久，十几分钟量级 |
| `pnpm run test` | 单元测试 | 否 | 分钟级 |
| `pnpm run test:coverage` | CI 的覆盖率门槛，按文件要求 100% | 否 | 比 test 久 |
| `pnpm run test:e2e` | 打真实 API 的端到端 | 有则跑，无则自跳过 | 看额度 |
| `pnpm run test:snapshot` | 回放录好的会话，走真实 profile | 否 | 分钟级 |
| `pnpm run typecheck` | 类型检查，不产 Web 与桌面产物 | 否 | 几分钟 |
| `pnpm run lint` | Oxlint | 否 | 快 |
| `pnpm run duplication` | 跨文件 TypeScript 克隆检测 | 否 | 中等 |
| `pnpm run doc-sync` | 文档门槛总闸 | 否 | 中等 |

耗时那一列是量级估计，机器差别很大，别当基准。真要说结论：除了 `test:e2e` 会去读 `DEEPSEEK_API_KEY`，上表没有一条需要 key。表外还有一个 `test:snapshot:record` 需要 key，它干的是重录会话期望输出，平时不用碰。

命令之间还有依赖。`test` 和 `test:coverage` 会先构建 native 的 host addon；`lint` 和 `doc-typecheck` 会先准备 Host 的声明文件；`build` 里两个编译器面的检查在各自的包编译结束后启动，和剩下的产物步骤重叠着跑。`DSH_GATE_CONCURRENCY` 限并发，`DSH_GATE_FAIL_FAST=1` 让它在第一个失败处停下。

![命令矩阵](images/02-run-dsh/fig-4.png)

*图 4：十条常用命令，按要不要 key 和大致耗时排开。*

## 几个一定会踩的坑

头一个，developer preview 这个词是有分量的。README 用全大写写了一句话：会有兼容性破坏的变更。DeepSeek Harness 的会话格式带版本号、迁移链和不可回退的约定，包的公开 API 全部标着 pre-stable。看到文章里的命令跑不通，先去看仓库当前的文档，不要反过来怀疑自己。

第二个，桌面端和 npm 装的 CLI 共享产品数据，但不共享可执行的东西。两者都往 `$DSH_HOME` 里写会话、设置、凭据，可是包、插件激活、锁文件、`node_modules` 各管各的。所以「我在桌面端里装的插件，命令行怎么没有」不是 bug，是设计。`desktop` 这个 profile 名被 Electron 占着，CLI 会明确拒绝启动它，只有桌面端自带的那个命令才能管它。

第三个，`pnpm run build` 和 `pnpm dsh web` 的关系前面说过，这里补一句为什么容易错：`pnpm dsh` 看起来像「跑源码」，实际是源码启动器加载已经构建好的产物。源码改动要生效，靠重新 build，或者用 `dev:web` 那种带 watcher 的方式。

第四个，`pnpm dsh`、`start:web`、`dev:web` 都带 `--heapsnapshot-near-heap-limit=1` 和 `--report-on-fatalerror`。堆快耗尽时会往仓库根写一个 `Heap.*.heapsnapshot`，崩溃时写一个 `report.*.json`。两个文件里都有进程内存，可能包含 `DEEPSEEK_API_KEY` 和会话内容。Git 忽略它们，但它们不该被贴进 issue 或者聊天窗口。

第五个，参数归属。启动器只解析自己那几个 flag，遇到第一个不认识的 token 就把后面所有东西交给 profile。所以 `dsh --profile web --port 8080` 里的 `--port` 是 web 应用的参数；`dsh --help` 打的是启动器的帮助，`dsh web --help` 打的是 web 应用的。要传一个字面的 `--` 给应用，得写 `-- --`。

## 手上该有三样东西

到这一步，手上应该有三样东西：一个在 3080 上跑着的界面，一份能随时打印出来的插件树，一张知道先看哪儿的目录地图。三样加起来，读源码的起点就从「五十个目录」缩到 `core`、`session`、`bundle`、`boot` 四组。

下一篇换个方向，从一个最小的动作往下挖：你在界面上打一句「你好」，到模型的回复出现在屏幕上，中间发生了什么。turn 是什么，step 是什么，三层事件各记在哪。下一篇[《一句「你好」在 DeepSeek Harness 里走了多远：turn、step 与三层事件》](03-turn-and-step.md)。
