# 单 Agent 还是多 Agent：拆开算一笔账

![封面：单 Agent 还是多 Agent，拆开算一笔账](images/03-single-vs-multi-agent/cover.png)

*2026-12-27 · Agent 工程进阶*

假设你把一张客服工单交给四个 Agent：一个主管负责拆任务，一个查订单，一个处理退款，一个写回信。演示的时候效果很好，每个 Agent 干的事都很清楚，日志也漂亮。

上线以后，主管把"已退款"的信息传给回信 Agent 时漏了订单号，回信里出现了另一张单；原本一个模型四轮能做完的事，现在要走七轮；每次请求的账单涨了一半，延迟从六秒变成七秒。更麻烦的是，你很难说清是哪一步变差了，因为每个 Agent 单独看都做对了自己那部分。

这不是说多 Agent 不好，而是说拆分不是免费的。每拆一个 Agent，就多一份系统提示、多一次模型调用、多一个交接点，也多一个出错的地方。拆之前值得把账算清楚：省下来的是什么，多付的又是什么。

前两篇分别讲了[规划与重规划](01-planning-and-replanning.md)和[工具接口设计](02-tool-design.md)。这一篇讨论组织方式：什么时候一个 Agent 就够，什么时候值得拆，拆了之后交接怎么做，账怎么算。

## 什么时候值得拆

拆 Agent 不是为了架构好看，它应该由三个具体条件之一触发。

上下文装不下。一个任务需要同时读三份长文档、十页日志和一个大代码库，这些内容全塞进一个上下文窗口，要么超限，要么把关键信息挤到中段被忽略。把三份材料的阅读分给三个子代理，每个只带自己的那部分上下文，返回一份摘要和引用，主代理的窗口就干净得多。

权限不一样。同一个模型既要读公开的 FAQ，又要操作退款和用户资料，工具清单只能全给它。拆开以后，读 FAQ 的 Agent 没有任何写权限，退款 Agent 拿不到用户完整资料，最小权限才落得下来。

可以并行且互不依赖。查订单和查物流可以同时进行，查政策也可以顺带跑；如果子任务之间没有先后依赖，拆出去并行能省下墙钟时间。反过来，需要上一步结果才能决定下一步的链条，拆了也并行不了，只会多几次交接。

三个条件一个都不满足时，默认答案是单 Agent。一个 Agent 加一份清晰的工具表，比四个互相传话的 Agent 更容易调、更容易测，也更便宜。

## 四种常见拓扑

真拆的时候，结构大致有四种，区别在于谁持有上下文、谁做最终决策。

主管-工人：一个主管把任务分给几个工人，工人各自干活，把结果交回主管，主管汇总或决定下一步。主管持有全局目标，工人只看自己那一块。适合可以并行的子任务。

交接：前一个 Agent 判断下一步该交给谁，把控制权和一份交接包一起递过去，自己退出。适合分诊、转专家一类的流程，比如一线客服判断是退款问题就交给退款 Agent，是物流问题就交给物流 Agent。

执行-评审：一个 Agent 产出方案或修改，另一个 Agent 专门挑错，不满意就退回重做。适合代码审查、文案校对、答案核验这类有明确评审标准的任务。评审方最好拿不到执行方的思路，只看结果和标准，避免被带偏。

流水线：固定顺序经过几个 Agent，每个处理一段并把结果传给下一个。它最像工作流，也最稳定，代价是中间任何一环出错都会沿链条传下去。步骤真的固定时，用 workflow 而不是自由规划，第一篇已经说过。

这四种结构可以混用。比如客服场景里，主管先把工单分诊给退款或物流 Agent（交接），退款 Agent 内部再查订单、查政策（流水线），涉及金额超过阈值的单子交给评审 Agent 看一眼（执行-评审）。混用的代价是链路变长，排查时要把整条调用链串起来看，否则只能看到每个 Agent 各自的日志，拼不出一次任务的完整经过。

![四种多 Agent 拓扑](images/03-single-vs-multi-agent/fig-1.png)

*图 1：四种常见拓扑。区别在于谁持有全局上下文、谁做最终决策，以及出错时错误往哪里传。*

## 拆开以后，多付的是什么

最直观的是 token。每个 Agent 都有自己的一份系统提示和工具表，这些内容在单 Agent 里只需要放一次，拆成四个 Agent 就各放一遍。行业里公开谈多 Agent 成本的团队也提过，多 Agent 系统因为每个子代理都要独立跑完整上下文，token 消耗会是单 Agent 对话的数倍。这个倍数跟拆法有关，不一定是固定数字，但方向是一致的：并行分工省的是时间，不是 token。

第二份成本是延迟。并行能把工人的时间叠在一起，但主管的规划、汇总和每个子任务的工具调用还在关键路径上。哪怕工人完全并行，总延迟通常也比单 Agent 略长，而不是更短。

第三份成本最容易被忽略：可靠性。把一次任务拆成 N 个需要模型做对判断的步骤，如果每一步的正确率是 p，整条链路的成功率大约是 p 的 N 次方。每一步 95% 听起来不错，四步串起来是 81.5%，七步就掉到 69.8%。交接本身还会额外丢信息：摘要把关键字段漏掉、格式没对齐、指代不清，都会变成新的失败点。

用数字说话。同样是处理一张工单，单 Agent 四轮完成：查订单、判断资格、发起退款、写回信。多 Agent 版是主管两轮、查单两轮、退款两轮、回信一轮，一共七轮，每个角色各自带一份系统提示和工具表。假设输入每百万 token 三美元、输出每百万 token 十五美元，每次模型调用延迟一点二秒、每次工具调用零点三秒，账如下。

```python
PRICE_IN, PRICE_OUT = 3.0, 15.0   # 美元 / 百万 token，假设口径
LLM_LAT, TOOL_LAT = 1.2, 0.3      # 秒


def calc(base, turns):
    ctx = base
    tin = tout = 0
    for o, brought in turns:
        tin += ctx
        tout += o
        ctx += o + brought
    return tin, tout


s_in, s_out = calc(1650, [(60, 80), (50, 60), (55, 40), (80, 0)])

sup_in, sup_out = calc(1150, [(80, 240), (70, 0)])
ord_in, ord_out = calc(1850, [(60, 80), (50, 0)])
ref_in, ref_out = calc(1850, [(55, 40), (60, 0)])
rep_in, rep_out = calc(1350, [(90, 0)])
m_in = sup_in + ord_in + ref_in + rep_in
m_out = sup_out + ord_out + ref_out + rep_out

s_cost = s_in * PRICE_IN / 1e6 + s_out * PRICE_OUT / 1e6
m_cost = m_in * PRICE_IN / 1e6 + m_out * PRICE_OUT / 1e6


def latency(llm_turns, tool_calls):
    return round(llm_turns * LLM_LAT + tool_calls * TOOL_LAT, 1)


print(f"单 Agent：输入 {s_in} token，输出 {s_out} token，合计 {s_in + s_out}")
print(f"多 Agent：输入 {m_in} token，输出 {m_out} token，合计 {m_in + m_out}")
print(f"输入 token 倍数 {m_in / s_in:.2f}；成本 ${s_cost:.4f} -> ${m_cost:.4f}（{m_cost / s_cost:.2f} 倍）")
print(f"延迟：单 Agent {latency(4, 3)} 秒；多 Agent 并行 {latency(2 + 2 + 1, 3)} 秒，串行 {latency(7, 3)} 秒")
print(f"每步 95%：单 Agent 4 步 {0.95 ** 4 * 100:.1f}%；多 Agent 7 步 {0.95 ** 7 * 100:.1f}%")
```

输出：

```
单 Agent：输入 7335 token，输出 245 token，合计 7580
多 Agent：输入 11605 token，输出 465 token，合计 12070
输入 token 倍数 1.58；成本 $0.0257 -> $0.0418（1.63 倍）
延迟：单 Agent 5.7 秒；多 Agent 并行 6.9 秒，串行 9.3 秒
每步 95%：单 Agent 4 步 81.5%；多 Agent 7 步 69.8%
```

这组数字建立在几个写明的假设上：每个角色的系统提示与工具表大小、每轮输出长度、模型单价和延迟。换成别的假设，绝对数会变，但两个结论不变：输入 token 至少多出一截，成本跟着涨；并行能压一点延迟，压不到比单 Agent 更短。

那为什么还要拆？因为上面只算了成本，没算收益。如果拆开之后，每个子任务上下文更干净、工具更少、提示更聚焦，单步正确率从 95% 升到 98%，七步的成功率是 86.8%，反而高于单 Agent 四步的 81.5%。拆分的理由必须是这种质量或权限上的实打实收益，而不是"多 Agent 看起来更先进"。

![Token 账：单 Agent 与多 Agent](images/03-single-vs-multi-agent/fig-2.png)

*图 2：同样一张工单，单 Agent 输入 7335 token；四个 Agent 输入合计 11605 token，是单 Agent 的 1.58 倍。*

![成功率随步骤数衰减](images/03-single-vs-multi-agent/fig-3.png)

*图 3：每一步 95% 正确时，4 步串起来 81.5%，7 步掉到 69.8%。交接本身也会丢信息，多一个交接点就多一个失败点。*

## 交接物怎么写，决定多 Agent 能不能用

很多多 Agent 系统失败，不是分工错了，而是交接物太随意：把上一段对话原样丢给下一个 Agent，或者只写一句"订单查到了，你处理一下"。

交接应该是一份结构化的包，至少包含五样东西。目标：要这个子代理完成什么，一句话说清。输入：它需要的字段和值，从哪来，必要的话带证据引用而不是整段原文。完成标准：什么样算做完，是一条可判定的条件。约束：哪些事情不能做，比如金额超过 200 必须停下。返回格式：它该交回什么结构，下一步靠哪些字段接着做。

这样做的好处不只是在"传得清楚"。子代理只拿到自己需要的输入，上下文隔离才真正成立；返回的字段固定，主管或下一个 Agent 才能用代码校验结果，而不是靠模型读一段自然语言再去猜。交接包里还可以带一个来源标记，标明哪些字段来自用户原话、哪些来自工具返回，后面讲安全时会用到。

交接的粒度也要控制。把一个 5 万字的文件整包丢给写回信的 Agent，等于没隔离；只给一句"已处理"，又丢了关键信息。通常的做法是：子代理返回一段短摘要加结构化字段加证据引用，需要细节时再按引用去取。

还有一个容易踩的坑：谁对最终结果负责。主管把任务交出去以后，不能把工人的输出原样转给用户；它应该按完成标准验收一遍，不合格就退回或重做。如果每个 Agent 都以为别人会检查，最后就没有人检查，错误会一路传到用户面前。责任要落在某一个具体的 Agent 或某一段代码上，而不是散在交接的缝隙里。

![交接包的五个字段](images/03-single-vs-multi-agent/fig-4.png)

*图 4：交接包的五个字段：目标、输入、完成标准、约束、返回格式。固定结构，才能用代码校验，而不是靠猜。*

## 一张判断清单

遇到"要不要拆"的问题，可以按下面的顺序判断。

先问单 Agent 能不能做：任务做过的次数够不够多、上下文放不放得下、工具和权限是不是同一组。放得下、权限一样、也不追求并行，就留在单 Agent。

再问拆的那部分是否满足三条件之一：上下文装不下、权限必须不同、子任务能并行。只满足"听起来更清晰"不算理由。

决定拆之后，先定拓扑再定交接包。主管-工人适合并行；交接适合分诊；执行-评审要注意评审方只看结果；流水线适合固定步骤。交接包按五个字段写，返回结构固定，能用代码验收。

最后用指标验证：成功率有没有实打实提高，成本涨了多少，p95 延迟涨了多少，交接处丢信息的比例有多高。如果拆了以后成功率不升反降，就该退回去。

## 收尾

多 Agent 不是更高级的单 Agent，它是另一套权衡：用更多的 token、更长的延迟、更多的交接点和更复杂的失败模式，去换上下文隔离、权限分离和并行能力。这笔账在任务真的需要时才划算；任务不需要时，它只是把一个问题拆成了四个。

下一篇讲拆分和写工具时都绕不开的一件事：当 Agent 读到的内容里藏着另一条指令，它该听谁的。[《Agent 的安全边界：一句网页注释就能让它越权》](04-safety-boundary.md)。

## 参考文献

1. Wu, Q., Bansal, G., Zhang, J., Wu, Y., Li, B., Zhu, E., et al. (2023). *AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation*. arXiv:2308.08155. https://arxiv.org/abs/2308.08155
2. Hong, S., Zhuge, M., Chen, J., Zheng, X., Cheng, Y., Zhang, C., et al. (2023). *MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework*. ICLR 2024. arXiv:2308.00352. https://arxiv.org/abs/2308.00352
3. Du, Y., Li, S., Torralba, A., Tenenbaum, J. B., & Mordatch, I. (2023). *Improving Factuality and Reasoning in Language Models through Multiagent Debate*. ICML 2024. arXiv:2305.14325. https://arxiv.org/abs/2305.14325
4. Guo, T., Chen, X., Wang, Y., Chang, R., Pei, S., Chawla, N. V., Wiest, O., & Zhang, X. (2024). *Large Language Model based Multi-Agents: A Survey of Progress and Challenges*. IJCAI 2024. arXiv:2402.01680. https://arxiv.org/abs/2402.01680
5. Cemri, M., Pan, M. Z., Yang, S., Agrawal, L. A., Chopra, B., Tiwari, R., et al. (2025). *Why Do Multi-Agent LLM Systems Fail?* arXiv:2503.13657. https://arxiv.org/abs/2503.13657
6. Anthropic (2024). *Building effective agents*. https://www.anthropic.com/engineering/building-effective-agents
7. Anthropic (2025). *How we built our multi-agent research system*. https://www.anthropic.com/engineering/multi-agent-research-system
