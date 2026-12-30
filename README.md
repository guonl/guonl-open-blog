# guonl 的技术博客

一个紧跟技术热点的博客。挑当下最值得讲清楚的方向深入写，AI 也好，后端、性能、数据也好，都按同一套标准来写。原理要能讲透，代码要能跑通，**结论要能验证。**

不做新闻搬运。一个方向刚火的时候往往只有概念和口号，等它沉淀出可讲的原理和可用的实践，再动手写。所以这里更新不快，但每篇都尽量写到能当参考用的程度。

## 写作取向

- **跟热点，但更看重沉淀**：判断一个方向值不值得写，看它有没有稳定的原理和真实的工程实践。
- **讲原理**：不只给结论和用法，把"为什么会这样""换一种做法会付出什么代价"讲清楚。
- **能实战**：关键环节给可运行的代码，把踩过的坑、边界条件和取舍一并写出来。

## 目录

全文 5 个板块、37 个专题、98 篇文章。板块与小节都带编号，下面按编号顺序阅读即可；想找某一类内容，先看这张总览表再往下跳。

| 板块 | 专题数 | 文章数 |
| --- | --- | --- |
| 1. AI 工程 | 8 | 25 |
| 2. DeepSeek Harness 剖析 | 6 | 24 |
| 3. 嵌入式与边缘 AI | 7 | 14 |
| 4. 具身智能 | 14 | 25 |
| 5. 大模型前沿 | 2 | 10 |
| 合计 | 37 | 98 |

第 6 个板块「模型篇」是重点专题，30 篇，在独立目录里推进，所以没有计入上表。它的完整目录、阅读路线与进度单独成页：[模型篇目录](posts/model/README.md)。

同一板块内，专题按「入门 → 原理 → 动手」的顺序排，每个专题下的文章也按这个顺序编号。序号标成 `1.2` 这样的小节号，方便在 issue 或聊天里直接指代某一篇。

### 1. AI 工程

#### 1.1 AI Agent 入门与工程化（2 篇）

1. [从"对话"到"行动"：AI Agent 到底是什么](posts/ai-agent/01-from-chat-to-action.md)
   Agent 和聊天机器人差在哪，它由哪些零件组成，ReAct 循环是怎么转起来的。
2. [动手写一个最小 Agent：Function Calling 原理与代码](posts/ai-agent/02-build-minimal-agent.md)
   用一段可运行的 Python 代码讲透工具调用的数据流，从单次调用写到多轮循环。

#### 1.2 MCP 协议实战（2 篇）

1. [MCP 是什么：给大模型插上 USB-C](posts/mcp/01-mcp-intro.md)
   为什么每个工具都要重写一遍适配代码，MCP 想解决什么，它的三个核心概念。
2. [手把手写一个 MCP Server 与安全避坑](posts/mcp/02-build-mcp-server.md)
   基于官方 Python SDK 的完整示例，附提示注入、最小权限、路径穿越的防护清单。

#### 1.3 上下文工程与记忆（2 篇）

1. [提示词工程不够用了：Context Engineering 入门](posts/context-engineering/01-context-engineering-intro.md)
   从"怎么问"到"让它看到什么"，以及 Agent 场景下的四大上下文痛点。
2. [Agent 的记忆系统：短期记忆与长期记忆怎么设计](posts/context-engineering/02-agent-memory.md)
   记忆怎么存、怎么取、怎么忘，附一个零依赖的检索示例。

#### 1.4 Agentic Engineering 与 Eval（2 篇）

1. [从 Vibe Coding 到 Agentic Engineering](posts/agentic-engineering/01-vibe-coding-to-agentic-engineering.md)
   凭感觉写代码在生产环境会怎么翻车，以及怎么把 AI 编程变成可验收的工程。
2. [Eval：怎么知道你的 Agent 变好了](posts/agentic-engineering/02-agent-eval.md)
   没有评估的迭代就是瞎调，讲清评估的要素、方法学，附一个最小可运行的 Eval。

#### 1.5 Harness 与自进化 Agent（4 篇）

1. [养虾还是养马：两款开源 Agent 的分岔路](posts/harness-agent/01-openclaw-vs-hermes.md)
   从 OpenClaw 到 Hermes Agent，两条设计哲学的分岔，以及一套该不该跟风换工具的判断方法。
2. [Harness：决定 Agent 好不好用的，是模型外面那一圈](posts/harness-agent/02-agent-harness.md)
   模型能力趋同之后，工具编排、上下文、记忆、反思、护栏怎么组装成胜负手。
3. [Agent 怎么从经验里长出技能：自进化的原理与代价](posts/harness-agent/03-self-evolving-skills.md)
   技能沉淀与离线优化怎么工作，以及「经验污染」这个绕不开的反噬。
4. [动手：给 Agent 加一个自进化技能库](posts/harness-agent/04-hands-on-skill-library.md)
   零依赖跑通提炼、检索、复用、门禁与回滚，并演示经验污染怎么被拦住。

#### 1.6 AGI 与通用智能（2 篇）

1. [AGI 到底是什么：一个没有公认定义的目标](posts/agi/01-what-is-agi.md)
   几类定义各自的毛病、能力分级，以及围绕它的三场争论。
2. [自进化的 Agent 是通往 AGI 的路吗](posts/agi/02-is-self-evolving-agent-agi.md)
   外挂成长与权重级学习的本质区别，以及怎么衡量一个 Agent 有没有真的变好。

#### 1.7 Agent 工程进阶：从能跑到能交付（8 篇）

1. [Agent 总在第 3 步跑偏：规划、分解与重规划](posts/agent-advanced/01-planning-and-replanning.md)
   三种推进方式的差别，可执行步骤写到什么程度，以及什么时候该重规划，附 15 张工单的对照实验。
2. [工具说明写不好，模型就会乱调：给 Agent 设计工具接口](posts/agent-advanced/02-tool-design.md)
   用四个问题检查工具描述，把错误信息写成下一步指令，写操作要幂等，只读与写分开授权。
3. [单 Agent 还是多 Agent：拆开算一笔账](posts/agent-advanced/03-single-vs-multi-agent.md)
   四种常见拓扑，拆开以后多付的 token 与延迟，以及交接物该写什么。
4. [Agent 的安全边界：一句网页注释就能让它越权](posts/agent-advanced/04-safety-boundary.md)
   间接提示注入的链路，为什么提示词挡不住，模型外的三层防线与审批分级。
5. [从演示到上线：断点、重试、超时与预算](posts/agent-advanced/05-production-reliability.md)
   检查点续跑、三类错误分开处理、四个上限，以及一个可跑的崩溃恢复示例。
6. [Agent 在干什么、花了多少钱：Trace、指标与回放](posts/agent-advanced/06-trace-and-cost.md)
   一条 trace 记什么、五个指标怎么算、成本怎么归因，以及用同一条 trace 做回放与回归。
7. [网页不给你 JSON：浏览器 Agent 的观察、动作与验收](posts/agent-advanced/07-browser-agent.md)
   网页的位置、时机、状态三处不稳定，用观察、动作、验收的循环替代固定坐标脚本。
8. [Agent 要值夜班：长期后台运行的触发、状态与边界](posts/agent-advanced/08-long-running-agent.md)
   事件去重、跨天状态、预算节流、熔断与转人工，让值守 Agent 跑几个月不失控。

#### 1.8 AI 编程工具底层原理（已写 3 篇，[完整专题目录](posts/coding-agent/README.md)）

1. [当你让 AI 改一行代码时，Coding Agent 做了什么？](posts/coding-agent/01-one-line-fix.md)
   两份运费函数一模一样，改哪一份才管用？用一个离线脚本重放定位、修改、测试和撤销的过程。
2. [百万行代码放不进上下文，Coding Agent 先读什么？](posts/coding-agent/02-reading-budget.md)
   只给 32 行阅读预算，比较直接读源码、先看路径和先看函数清单。改个文件名，哪条路线会先失效？
3. [搜代码该用 grep、抽象语法树还是向量检索？](posts/coding-agent/03-code-search.md)
   用六个文件测四道题，看看别名导入、同名函数和中文投诉分别难在哪里。

### 2. DeepSeek Harness 剖析

#### 2.1 DeepSeek Harness 入门（3 篇）

1. [DeepSeek Harness 是什么：一个把「一切皆插件」做到底的 Agent 外壳](posts/dsh-intro/01-what-is-dsh.md)
   连 agent 循环本身都是一个可替换的插件，那这个产品还剩什么不变量。
2. [从 npx 到源码：DeepSeek Harness 跑起来只要三步](posts/dsh-intro/02-run-dsh.md)
   clone 完先别关终端：三条命令跑起来，再用 `--dump-config` 把 56 个包组的插件树打印出来。
3. [一句「你好」在 DeepSeek Harness 里走了多远：turn、step 与三层事件](posts/dsh-intro/03-turn-and-step.md)
   敲下一句话，看它在内部经过认领、装配、请求、工具，最后落成几行只能追加的日志。

#### 2.2 Cordis 与插件化内核（4 篇）

1. [DeepSeek Harness 的插件内核：Cordis 的五件事](posts/dsh-cordis/01-cordis-in-five-ideas.md)
   几百个包，每个 `index.ts` 只有二十行，凭什么撑起一个 Agent。
2. [五种事件派发：DeepSeek Harness 怎么决定「谁能改道」](posts/dsh-cordis/02-cordis-dispatch-modes.md)
   一个忘了调 `next()` 的监听者能让整条链路静默失效，五种派发就是五份「谁能改道」的约定。
3. [一个二进制四种产品：DeepSeek Harness 的 profile、bundle 与 patch](posts/dsh-cordis/03-profiles-bundles-patches.md)
   同一个可执行文件怎么长出 web、headless、sdk、acp 四种形态，四层 patch 叠出来的。
4. [动手：给 DeepSeek Harness 写第一个插件](posts/dsh-cordis/04-hands-on-first-plugin.md)
   从 `apply(ctx)` 三行写起，七步做一个能挂进真实 profile、能被循环看见的插件。

#### 2.3 Harness 脊梁：会话与工具（5 篇）

1. [模型看得见的，必须被记下来：DeepSeek Harness 的第一条铁律](posts/dsh-core/01-session-is-the-truth.md)
   配置能改、插件能换、提示词能重排，只有这一条不让步，理由比纪律本身更有意思。
2. [会话怎么存：DeepSeek Harness 的代际、迁移链与崩溃自愈](posts/dsh-core/02-session-persistence.md)
   三个月前的会话，今天还能打开吗，代际文件加一步一包的迁移链是答案。
3. [系统提示词不是一段字符串：DeepSeek Harness 的一次装配](posts/dsh-core/03-system-prompt-assembly.md)
   十几个插件、两个子代理、按 scope 收窄的工具集，静态字符串撑不住之后发生了什么。
4. [一个工具调用要过九道关：DeepSeek Harness 的受控执行流水线](posts/dsh-core/04-tool-execution-pipeline.md)
   模型说一句「读文件」，背后是快照、身份、策略瀑布、审批、意图门与结果投影。
5. [动手：给 DeepSeek Harness 加一个自己的工具](posts/dsh-core/05-hands-on-add-a-tool.md)
   加一个工具要付三份代价：schema、可见范围、界面呈现，缺一件只能在演示里跑。

#### 2.4 能力接缝与安全（4 篇）

1. [换一个提供者，为什么能换掉整个产品：DeepSeek Harness 的能力接缝](posts/dsh-seams/01-capability-seams.md)
   四个产品共用一个执行世界，接缝的威力在这里，坑也在这里。
2. [沙箱与审批：DeepSeek Harness 怎么做到默认拒绝、fail-closed](posts/dsh-seams/02-sandbox-and-approval.md)
   bash 的参数就是一个字符串，模型写什么就执行什么，边界只能靠三个后端和一套审批划。
3. [上下文压缩：DeepSeek Harness 什么时候压、压什么、怎么接着跑](posts/dsh-seams/03-context-compaction.md)
   撞墙有两种撞法，提前估出来和被服务端拒绝，应对方式并不一样。
4. [子代理与 Agent 团队：DeepSeek Harness 的委托、任务 DAG 与谱系](posts/dsh-seams/04-subagent-and-teams.md)
   开子代理之前先答一个问题：它和主代理的能力边界到底差在哪。

#### 2.5 外延能力：MCP、模型与扩展（4 篇）

1. [DeepSeek Harness 怎么接 MCP：外部服务器怎样变成模型手里的工具](posts/dsh-extend/01-mcp-in-dsh.md)
   一台服务器配置进去就多一组普通工具，取消、权限、结果记录走的还是同一条流水线。
2. [DeepSeek Harness 的模型接入层：Message、StreamChunk 与适配器契约](posts/dsh-extend/02-llm-layer.md)
   换模型到底要动哪几个文件，哪些是契约、哪些是实现，流式分片又怎么拼回一条消息。
3. [让 agent 自己写插件：DeepSeek Harness 的运行期扩展](posts/dsh-extend/03-extensions.md)
   带版本的插件包、host 与浏览器两半，写代码之前先查获准公开的运行时元数据。
4. [DeepSeek Harness 的 Skills：技能是可选指令，不是会话事件](posts/dsh-extend/04-skills.md)
   技能长在文件里，按作用域分层合并，用完即弃，不进模型历史也不破坏重放。

#### 2.6 产品形态与工程（4 篇）

1. [DeepSeek Harness 的界面是怎么拼出来的：client-modules、slots 与 api-gateway](posts/dsh-product/01-web-client.md)
   浏览器里那套界面本身也是 Cordis 应用，插件图在宿主现算，Slot 到页面上才填内容。
2. [后台任务与定时：DeepSeek Harness 怎么让 agent 不在场也能干活](posts/dsh-product/02-jobs-schedule.md)
   任务要扛住进程退出，定时要跨重启，两者对持久化的要求完全不是一回事。
3. [没有密钥也能测：DeepSeek Harness 的快照回放与质量闸门](posts/dsh-product/03-testing-gates.md)
   录下真实 transcript 当预期，没有密钥也能跑完整回归；覆盖率是底线，不是目标。
4. [收尾：把 DeepSeek Harness 改成你自己的 harness](posts/dsh-product/04-build-your-own.md)
   换模型、做垂直产品、长期维护 fork，三条路分别动哪一层，升级时代价多大。

### 3. 嵌入式与边缘 AI

#### 3.1 边缘 AI 入门（2 篇）

1. [边缘 AI 是什么：AI 为什么正在从云端搬到设备端](posts/edge-ai/01-edge-ai-intro.md)
   为什么要下沉到端侧，云边端怎么分工，端侧的能力边界在哪。
2. [一个任务该放云端还是端侧：云边端分工的取舍](posts/edge-ai/02-cloud-or-edge.md)
   给一套可操作的判断方法，以及端侧过滤、边聚合、云端深处理的分层架构。

#### 3.2 模型部署与量化（2 篇）

1. [模型量化入门：为什么 INT8 又快又省](posts/edge-ai/03-quantization-intro.md)
   浮点与定点、对称与非对称、per-tensor 与 per-channel，量化省在哪、代价是什么。
2. [动手：把 PyTorch 模型部署到端侧](posts/edge-ai/04-deploy-model-on-edge.md)
   从导出 ONNX 到动态/静态量化，跑通链路并对比精度、延迟与体积。

#### 3.3 端侧大模型（2 篇）

1. [在设备上跑大模型为什么难：内存墙与带宽瓶颈](posts/edge-ai/05-on-device-llm.md)
   端侧 LLM 卡的不是算力而是内存带宽，讲清 KV cache 与 decode 的内存账。
2. [动手：用 llama.cpp 在本地跑一个量化小模型](posts/edge-ai/06-llama-cpp-hands-on.md)
   本地跑通一个 GGUF 量化模型，观察内存占用与生成速度。

#### 3.4 MCU 与 TinyML（2 篇）

1. [TinyML 入门：KB 级内存里怎么跑神经网络](posts/edge-ai/07-tinyml-intro.md)
   几百 KB 内存下的取舍：定点运算、算子精简、小网络结构。
2. [动手：在 ESP32 上跑一个关键词唤醒](posts/edge-ai/08-esp32-keyword-spotting.md)
   从训练到量化到部署，在几十块钱的开发板上跑通离线唤醒。

#### 3.5 嵌入式 AI 的硬件与加速（2 篇）

1. [NPU、DSP、GPU：端侧推理到底靠什么加速](posts/edge-ai/09-npu-dsp-gpu.md)
   异构计算怎么分工，TOPS 该怎么看，算子支持为什么关键。
2. [选板指南：Jetson / RK3588 / ESP32-S3 怎么选](posts/edge-ai/10-choose-edge-board.md)
   按任务、约束和预算选板，附对比表与常见误区。

#### 3.6 实时性与算控一体（2 篇）

1. [RTOS 与实时性：为什么 AI 和实时控制会打架](posts/edge-ai/11-rtos-realtime.md)
   实时性是确定性延迟，不是快；大模型推理为什么进不了控制环。
2. [算控一体：在同一颗芯片上同时跑 AI 和控制](posts/edge-ai/12-compute-control-unified.md)
   CPU 跑控制、NPU 跑感知，实时域怎么隔离，数据通路怎么走。

#### 3.7 边缘工程化与安全（2 篇）

1. [边缘设备的 OTA 与模型热更新](posts/edge-ai/13-edge-ota.md)
   分发、校验、A/B 分区与回滚，模型热更新和固件更新有什么不同。
2. [边缘安全：安全启动、固件签名与最小权限](posts/edge-ai/14-edge-security.md)
   安全启动链、固件验签、设备身份与最小权限的一份可落地清单。

### 4. 具身智能

#### 4.1 具身智能入门（2 篇）

1. [具身智能入门：机器人是怎么学会干活的](posts/embodied-ai/01-embodied-ai-intro.md)
   感知、决策、控制怎么闭环，它和数字世界的 Agent 是什么关系。
2. [具身智能技术栈全景：五条线、一张图与一份术语表](posts/embodied-ai/15-embodied-stack-map.md)
   感知、决策、控制、数据、评测五条线怎么咬合，附三十条术语与阅读路线。

#### 4.2 VLA 与三大技术路线（1 篇）

1. [VLA 与三大技术路线：视觉-语言-动作模型、世界模型、本能驱动](posts/embodied-ai/02-vla-world-model.md)
   三条路线的原理、取舍与融合趋势。

#### 4.3 数据与仿真闭环（1 篇）

1. [数据与仿真闭环：具身智能为什么卡在数据上](posts/embodied-ai/03-data-simulation-loop.md)
   仿真与真机数据的取舍，数据闭环是怎么回事。

#### 4.4 具身学习（3 篇）

1. [模仿学习：机器人怎么从示教里学会动作](posts/embodied-ai/04-imitation-learning.md)
   行为克隆为什么十分钟讲得完却很难用好：分布偏移、多模态动作分布与对策。
2. [强化学习在机器人上为什么这么难](posts/embodied-ai/05-rl-for-robots.md)
   样本效率、奖励设计、真机试错的代价，以及模仿打底、强化精修的组合。
3. [动手：从示教数据训练一个抓取策略](posts/embodied-ai/06-hands-on-imitation-policy.md)
   合成示教数据训练一个小策略，用开环与闭环对照看复合误差。

#### 4.5 身体与操作（2 篇）

1. [机器人的动作空间与运动规划](posts/embodied-ai/07-action-space-motion-planning.md)
   关节空间与笛卡尔空间、逆运动学，以及路径与轨迹规划的区别。
2. [抓取与灵巧操作：手怎么把东西拿稳](posts/embodied-ai/08-grasping-dexterous-manipulation.md)
   形封闭与力封闭、抓取检测，以及灵巧手和触觉为什么绕不过去。

#### 4.6 仿真到真机（2 篇）

1. [Sim2Real：仿真里练好的技能，为什么到了真机就废](posts/embodied-ai/09-sim2real.md)
   落差从哪来，域随机化、系统辨识与真机微调各自解决什么。
2. [动手：用 MuJoCo 搭一个仿真训练闭环](posts/embodied-ai/10-mujoco-training-loop.md)
   零依赖跑通环境、采样、训练、评估的闭环，再看怎么换成 MuJoCo。

#### 4.7 端侧实时控制（1 篇）

1. [端侧实时控制：为什么大模型进不了控制环](posts/embodied-ai/11-on-device-realtime-control.md)
   控制环只有几毫秒，分层架构怎么把慢规划与快控制分开。

#### 4.8 具身系统工程（2 篇）

1. [机器人的软件栈：ROS 2、实时中间件与数据流](posts/embodied-ai/12-robot-software-stack.md)
   话题、服务、动作怎么选，QoS 与实时域怎么共存。
2. [安全与人机协作：机器人怎么保证不伤人](posts/embodied-ai/13-safety-human-robot.md)
   五层安全设计、三种协作模式，以及为什么安全逻辑不能交给大模型。

#### 4.9 具身评测（1 篇）

1. [具身评测：怎么衡量一个机器人模型的好坏](posts/embodied-ai/14-embodied-eval.md)
   评测难在哪，几类基准，以及怎么设计自己的评测。

#### 4.10 感知与定位（2 篇）

1. [机器人怎么知道自己在哪：SLAM、定位与建图入门](posts/embodied-ai/16-slam-and-localization.md)
   里程计为什么会漂，前端配准、后端优化与回环检测各干什么，玻璃和长走廊怎么坑人。
2. [手眼标定：为什么仿真里对准了，真机上差两厘米](posts/embodied-ai/17-hand-eye-calibration.md)
   eye-in-hand 与 eye-to-hand 两种构型，AX=XB 在解什么，误差怎么一路传到抓取。

#### 4.11 腿足与全身控制（2 篇）

1. [双足机器人为什么难：步态、MPC 与全身控制](posts/embodied-ai/18-bipedal-locomotion.md)
   欠驱动、接触切换、ZMP 与捕获点，MPC 和全身控制怎么把一堆任务合成一个优化。
2. [四足机器人：从步态规划到地形感知](posts/embodied-ai/19-quadruped-locomotion.md)
   trot、bound、pace、gallop 的相位差别，落脚点怎么选，四足为什么比双足先落地。

#### 4.12 模型与数据前沿（3 篇）

1. [VLA 模型细读：RT-2、OpenVLA 与 π0 的架构差异](posts/embodied-ai/20-vla-model-anatomy.md)
   动作当文本 token 还是当连续轨迹，精度损失与推理频率差在哪。
2. [Diffusion Policy 与流匹配：动作为什么要用生成式建模](posts/embodied-ai/21-diffusion-policy.md)
   多模态动作分布、回归取平均的问题，以及动作分块怎么换来实时性。
3. [具身数据集实战：Open X-Embodiment、DROID 与自采数据怎么配比](posts/embodied-ai/22-embodied-datasets.md)
   公开数据集的规模与坑，自采数据的最小可用规模，以及一份数据审核清单。

#### 4.13 工具链与合规（2 篇）

1. [ROS 2 进阶：Nav2、MoveIt 2 与实时域怎么配合](posts/embodied-ai/23-ros2-nav2-moveit.md)
   代价地图、行为树、规划管线与 DDS QoS，三条节奏怎么共用一条时间轴。
2. [人机协作的合规底线：ISO 10218 与 TS 15066 落到设计里](posts/embodied-ai/24-iso-safety-standards.md)
   标准各管什么，功率与力限制怎么算，为什么安全逻辑不能交给大模型。

#### 4.14 产业与复盘（1 篇）

1. [为什么 demo 惊艳、产线翻车：六个失效模式的工程复盘](posts/embodied-ai/25-demo-to-production.md)
   分布差、标定漂移、长尾物体、时延抖动、评测虚高与硬编码假设，逐条对应回方法。

### 5. 大模型前沿

跟得最紧的一个板块：模型一发布就拆，拆的是能力边界、账单结构和工程影响，不做通稿搬运。每代旗舰一个专题，遇到需要连续几篇才讲得清的方向（比如 JEPA），就单开一个系列专题。

#### 5.1 GPT-6.3 Astra 解析（4 篇）

1. [GPT-6.3 Astra 发布拆解：基准表里那一列成本才是重点](posts/llm-frontier/01-astra-release-breakdown.md)
   九项基准与每任务成本、五档推理强度、长上下文的定价悬崖，以及怎么自己复算。
2. [原生音视频理解：GPT-6.3 Astra 把声音当 Token 之后](posts/llm-frontier/02-native-audio-video.md)
   音频直入、视频联合编码与按需回看，以及为什么评测要换到音频层面。
3. [持续模式：GPT-6.3 Astra 连续跑 24 小时，Agent 工程要改什么](posts/llm-frontier/03-persistent-reasoning.md)
   时间预算怎么换成分数，检查点、成本护栏与权限分层怎么设计。
4. [通用模型收口：GPT-6.3 Astra 背后的路线转向与安全阈值](posts/llm-frontier/04-general-purpose-shift.md)
   从专用模型回到通用模型的三笔账，Critical 与 High 阈值对开发者意味着什么。

#### 5.2 JEPA 系列（6 篇）

1. [JEPA 是什么：在表示空间里预测，不还原像素](posts/jepa/01-what-is-jepa.md)
   三条自监督路线对比、四个零件、I-JEPA 的掩码配方，以及一个 ViT-H/14 上的算力账。
2. [表示为什么会坍塌：JEPA 的四条防坍塌路线](posts/jepa/02-collapse.md)
   坍塌长什么样、为什么会发生，负样本、非对称、统计量约束与分布调节各在防什么。
3. [LLM 猜下一个词，JEPA 预测向量：解码器到底值多少钱](posts/jepa/03-decoder-debate.md)
   把 7B 输出头、预测粒度与损失里的地板算清楚，哪些结论有证据、哪些还是主张。
4. [怎么给 JEPA 打分：线性探测、kNN 与有效秩](posts/jepa/04-how-to-evaluate.md)
   为什么 loss 不能直接比、I-JEPA 的探针协议怎么设、三种读法各能测出什么。
5. [从 V-JEPA 到 V-JEPA 2：视频表示怎么变成机器人动作](posts/jepa/05-from-video-to-action.md)
   视频的 token 账、四个变量一起放大、接上语言模型，以及 62 小时机器人视频怎么变成规划能力。
6. [自回归、扩散、JEPA：三条路线分别在解决什么问题](posts/jepa/06-three-routes.md)
   三种预测目标的步数与算力账、各自适合的场景，以及看到一个「突破」时该查的六条。

### 6. 模型篇（30 篇，在建）

重点专题，目录单独成页，点击直达：[模型篇：从 Token 到权重，再回到一次前向](posts/model/README.md)

它讲的是机制而不是发布：一句话怎么被切成 token，权重怎么在预训练、后训练、微调三个阶段被填上数字，一次推理的显存和账单又是怎么算出来的。全篇分六章：模型是怎么工作的、预训练、后训练与对齐、微调、多模态，外加两个从主线里分出来的独立专题候选（推理与部署、多模态生成）。标题按读者视角写，看得出是讲大模型的，内容由浅入深，篇幅不设硬上限，复杂的话题该写多长写多长。每篇都要求落到一个能代入自己数据算一遍的量，比如 128k 词表配 4096 维的嵌入层有多大、8k 上下文要占多少 KV cache、65B 模型在四位底座上微调够不够装进 48 GB。

### 接下来打算写

[六个专题的选题路线图](ROADMAP.md)列出了每篇打算回答的问题。其他关注方向包括以下几类。

- 后端与系统设计：分布式、高并发、一致性、消息队列。
- 性能与稳定性：性能剖析、压测、可观测性、SRE 实践。
- 数据与存储：向量数据库、湖仓一体、流处理。
- AI 基础设施：推理服务、GPU 调度、推理成本优化，已列为模型篇的独立专题候选。

有想看的题目也欢迎开 issue 说。

## 仓库结构

```
posts/
  <专题>/
    <文章>.md
    images/<文章>/      该文的封面与插图（相对路径引用）
```

图片和文章放在同一专题目录下，用相对路径引用，在 GitHub 网页上可以直接正常显示。目录里的板块分类（如 AI 工程）只是阅读时的归类，仓库按专题平铺。

## 说明

文章内容基于写作时的技术现状整理，代码示例以 Python 为主；涉及外部服务的部分用 mock 实现，本地无需 API Key 即可跑通。技术变化快，读到过时的内容欢迎提 issue 指正。
