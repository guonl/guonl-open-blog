# Agent 在干什么、花了多少钱：Trace、指标与回放

![封面：Agent 在干什么，花了多少钱](images/06-trace-and-cost/cover.png)

*2026-12-27 · Agent 工程进阶*

客服同事说，退款助手最近变慢了，账单也涨了。你打开日志，看到的是一片 `chat completion ok`、`status=200`、`latency 780ms`。每条都正常，每条都成功，但没人说得清是哪一单变慢、哪一单变贵、贵在哪一步。

最大的嫌疑有两个：某个工具开始报错，Agent 反复重试，每次重试都带着更长的上下文再问一遍模型；或者只是某个任务从两三步变成了五步。两种情况在"调用成功"的日志里长得一模一样，因为日志记的是单次调用，不负责把同一个任务的调用串起来。

回答"它在干什么、花了多少钱"，需要两样东西。一是把一次任务里的模型调用和工具调用按任务串起来，记成一条完整的轨迹，也就是 trace；二是把许多条 trace 聚成几个能盯的指标，并且能从任何一个异常数字下钻回具体那一条 trace。

前五篇讲了规划、工具、多 Agent 分工、安全边界和运行时可靠性。这一篇是收尾：一条 trace 里该记什么，五个指标怎么算，成本怎么归到每一步，以及怎么用同一条 trace 做回放和回归。

## 一条任务，一棵 span 树

Trace 和 span 的概念来自分布式追踪。Google 在 2010 年的 Dapper 论文里描述了这套结构：一次请求是一棵调用树，树上的每个节点是一次操作，带自己的 ID、父节点、耗时和状态。Agent 的一次任务正好是同样的形状：读工单、查订单、判断能不能退款、调退款、回信，每一步要么是一次模型调用，要么是一次工具调用。

落到数据结构上，一条 trace 由若干 span 组成，落到文件上就是一行一个 JSON 对象。公共字段有 `trace_id`、`span_id`、`kind`、`name`、`status`、`retry`、`latency_ms`。`kind` 分 `llm` 和 `tool` 两种：模型调用额外记 `model`、`prompt_tokens`、`completion_tokens`；工具调用额外记工具名、参数大小、返回大小。父子关系可以让 `span_id` 直接带序号，也可以显式记 `parent_id`；任务短的时候，按 `trace_id` 聚起来再按时间排，已经够用。

用 JSONL 存有几条现实的好处：追加写，崩溃只丢最后半行；一行一条，`jq` 或 `grep` 能直接查；导入日志平台或数据仓库时不需要先解嵌套。它和普通日志的区别不在格式，而在字段：普通日志是一条文本，trace 是一组可以按任务聚合、按步骤排序的结构化记录。

![一条 trace 里的 span 与字段](images/06-trace-and-cost/fig-1.png)

*图 1：T10 的 trace：两次模型对话之间夹着四次退款调用，前三次失败，重规划把上下文从 1400 推到 3200 token。*

图 1 是下面演示里最贵的那条任务。根 span 记着整条任务的总耗时和总花费；往下每次模型调用与工具调用各占一行，失败的行标红，重规划的行标黄。只扫一眼就能看出：钱不是花在正常两步上，而是花在退款连续失败后的三次重规划上。

落盘前还有一件事不能省：脱敏。trace 里天然会有用户原话、订单号、手机号，甚至工具参数里的地址。手机号保留尾号或哈希，姓名和地址用占位符，密钥和令牌根本不写进去。调试需要关联时，用同一个哈希去关联原记录，不要把明文留在调试文件里。

## 五个指标：从几十条 trace 到几个数字

一条 trace 能回答单个任务的问题，但要判断"最近是不是变慢了、变贵了"，需要把一批 trace 聚成几个数字。五个指标够用：平均步数、工具错误率、重试率、单任务成本、延迟 p50 与 p95。它们分别对应三个问题：做得对不对、花了多少钱、慢不慢。

平均步数等于工具调用总数除以任务数。它是最早发出信号的指标：如果这个数从 3 涨到 5，多半不是模型突然爱思考了，而是某个工具开始报错、规划器在同一个地方反复绕。工具错误率和重试率要分开算。错误率按失败的调用数除以全部工具调用数；重试率按带重试标记的调用除以全部工具调用数。重试成功会把错误率稀释掉一部分，但重试本身在消耗步数、上下文和钱，所以两个数都值得单独看。这两个指标最好按工具拆开：一个工具的错误率长期高于其他工具，先修工具，别急着换模型。

单任务成本按每次模型调用的 token 和单价累加，下一节细说。延迟看分布，不看平均数：p50 是中位数，p95 是排序后接近尾部的位置，再同时列出最贵和最慢的那条 trace。样本少的时候，p95 很容易漏掉离群值。演示里只有 12 个任务，p95 落在第 11 名，显示 5.1 秒，真正最慢的 T08 是 8.6 秒；如果没有"最慢一条"这一栏，这个离群任务就被平均掉了。

还有一个容易被忽略的维度：按版本分组。换了模型、改了系统提示词、改了工具描述之后，前后的指标不能混在一起算平均，否则你看到的是一条平滑曲线，而不是一次变更带来的台阶。trace 里记下模型名、提示词版本、工具描述版本，报告才能按版本切开对比。

![五个指标与它们的算法](images/06-trace-and-cost/fig-2.png)

*图 2：五个指标的定义、分母和典型异常信号；每个异常数字都要能下钻到具体的 trace_id。*

## 成本怎么算：按 token 记，不按次数记

成本公式很简单：一次模型调用的费用等于输入 token 乘输入单价，加上输出 token 乘输出单价。单价随模型变化，演示里假设输入每百万 token 3 美元、输出每百万 token 15 美元，和第三篇算多 Agent 成本时用的是同一组假设价。真实的账单还会有缓存命中折扣、批量折扣和阶梯定价，报告里的数字是估算，要和云账单对一次，把差异来源写清楚。

Agent 的成本结构和普通聊天不同：每一步都要把系统提示、工具说明和之前所有轮次重新发一遍。上下文随步数增长，单步成本也跟着增长。演示里的 T03 是最普通的四轮任务，输出固定 120 token，输入的起点是 1400，每轮增加 900，四轮分别是 1400、2300、3200、4100。对应的单步费用是 0.0060、0.0087、0.0114、0.0141 美元，第四步是第一步的 2.35 倍，四步累计 0.0402 美元。

![成本随上下文增长](images/06-trace-and-cost/fig-3.png)

*图 3：T03 四轮调用的输入 token 与单步费用；输出只占 18% 的费用，成本大头是随步数增长的输入。*

这笔账里有一个反直觉的地方：输出单价是输入的 5 倍，但输出只有 120 token，四轮累计只占总费用的 18%；输入发了 11000 token，占 82%。所以想降成本，先看输入为什么这么长：系统提示和工具描述是否塞了太多用不上的内容，历史消息是否该摘要或截断，检索回来的片段是不是整段贴进去了。这些是上下文工程的老话题，[《提示词工程不够用了：Context Engineering 入门》](../context-engineering/01-context-engineering-intro.md)里有更细的做法。

成本报告还要能按任务、按工具、按步骤拆。按任务拆，能看到最贵的那 5% 任务占总花费多少；按步骤拆，能看出钱花在第一次对话，还是花在失败后的重规划循环；按工具拆，能知道哪个工具的参数或返回特别大，把上下文一起撑大。只报一个总数，这些判断都做不了。

## 回放与回归：同一条 trace 再走一遍

有了 trace，就可以做回放：把一条任务当时的输入、模型、工具返回固定住，只改一个变量，再走一遍，对比新旧两次的成本、步数和状态。它回答的是因果问题：把模型从大号换成小号，这条任务确实还走得通吗？把工具描述改短，重试次数真的会降吗？

做回放有三个前提。版本要跟着 trace 走，模型名、提示词版本、工具描述版本都要记下来，否则两周后你根本不知道当时跑的是哪一版。输入和工具返回要固定，差异才能归到你改的那一个变量上，而不是模型的随机采样或某个接口当天变慢。还有一点最容易漏：不要重放写操作的真实副作用。发信、退款、删数据这类工具在回放时必须走沙箱、桩实现或者当时的记录值，否则一次回归测试会真的给用户退款。这和第五篇的幂等键、检查点是一套思路，回放也需要一份只读副本。

回放的样本从真实 trace 里挑：上次失败的、上次最贵的、超预算被停掉的。把它们组成回归集，每次改提示词或换模型后重放一遍，看失败是否还在、成本是否降了、步数是否涨了。这比手写几条理想用例更贴近线上，因为真实任务里才有奇怪的订单号、缺字段的工单和会报错的工具。回归集怎么设计、怎么判断改好了，[《Eval：怎么知道你的 Agent 变好了》](../agentic-engineering/02-agent-eval.md)讲过；trace 给评测提供的是真实输入和真实路径。

![回放与回归的流程](images/06-trace-and-cost/fig-4.png)

*图 4：回放的四步：记录版本与脱敏 trace、挑一条失败或最贵的任务、固定输入与工具返回只改一个变量、对比成本步数与状态后决定合入还是回退。*

## 一个可跑的 trace 与报告

下面这段代码用一个很小的 tracer 把 12 个模拟任务的 span 写进 JSONL，再聚合成上面说的五个指标，并对最贵的那条做一次单变量回放。任务规则写死在代码里，不调真实模型，输出可复现。

```python
import json
import os
from statistics import median

TRACE_FILE = "/tmp/agent_eng_trace.jsonl"
MODELS = {"assume-large": (3.0, 15.0), "assume-small": (0.5, 2.5)}  # 美元 / 百万 token，假设价


def cost(span):
    pin, pout = MODELS[span["model"]]
    return (span["prompt_tokens"] * pin + span["completion_tokens"] * pout) / 1e6


class Tracer:
    def __init__(self, trace_id):
        self.trace_id = trace_id
        self.spans = []

    def add(self, kind, name, latency_ms, status="ok", retry=False, **attrs):
        span = {
            "trace_id": self.trace_id,
            "span_id": f"{self.trace_id}-{len(self.spans) + 1:02d}",
            "kind": kind,
            "name": name,
            "status": status,
            "retry": retry,
            "latency_ms": latency_ms,
            **attrs,
        }
        self.spans.append(span)
        return span

    def flush(self):
        with open(TRACE_FILE, "a", encoding="utf-8") as f:
            for span in self.spans:
                f.write(json.dumps(span, ensure_ascii=False) + "\n")


def run_ticket(i):
    """模拟一个任务的 span 序列，不调真实模型；规则写死，输出可复现。"""
    tid = f"T{i + 1:02d}"
    t = Tracer(tid)
    rounds = 2 + (i % 3)                  # 2~4 轮模型调用
    fails_map = {4: 1, 9: 3}              # T05 失败 1 次，T10 连续失败 3 次
    slow = 2600 if i == 7 else 780        # T08 模型变慢
    names = ["get_order", "refund", "send_reply", "close_ticket"]
    for step in range(rounds):
        prompt = 1400 + 900 * step
        t.add("llm", "chat", slow + 60 * step, model="assume-large",
              prompt_tokens=prompt, completion_tokens=120)
        fails = fails_map.get(i, 0) if step == 1 else 0
        for k in range(fails + 1):
            t.add("tool", names[step], 180 + 40 * step, status="ok" if k == fails else "error",
                  retry=k > 0, args_chars=120 + 30 * step, result_chars=420)
            if k < fails:
                t.add("llm", "replan", 800, model="assume-large",
                      prompt_tokens=prompt + 300 * (k + 1), completion_tokens=160)
    t.flush()
    return t.spans


def load():
    with open(TRACE_FILE, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def report():
    spans = load()
    by_trace = {}
    for s in spans:
        by_trace.setdefault(s["trace_id"], []).append(s)

    tools = [s for s in spans if s["kind"] == "tool"]
    llms = [s for s in spans if s["kind"] == "llm"]
    steps = [sum(1 for s in v if s["kind"] == "tool") for v in by_trace.values()]
    err = sum(1 for s in tools if s["status"] == "error")
    retry = sum(1 for s in tools if s["retry"])
    task_cost, task_ms = {}, {}
    for tid, v in by_trace.items():
        task_cost[tid] = sum(cost(s) for s in v if s["kind"] == "llm")
        task_ms[tid] = sum(s["latency_ms"] for s in v)
    costs = list(task_cost.values())
    lat = list(task_ms.values())
    worst = max(task_cost, key=task_cost.get)
    slowest = max(task_ms, key=task_ms.get)

    print(f"任务 {len(by_trace)} 个，span {len(spans)} 条（模型 {len(llms)}，工具 {len(tools)}）")
    print(f"平均步数 {sum(steps) / len(steps):.1f}；工具错误率 {err / len(tools) * 100:.1f}%；"
          f"重试率 {retry / len(tools) * 100:.1f}%")
    print(f"单任务成本 中位数 ${median(costs):.4f}；最高 ${max(costs):.4f}"
          f"（{worst}，是最便宜任务的 {max(costs) / min(costs):.1f} 倍）")
    print(f"单任务延迟 p50 {pct(lat, 0.50) / 1000:.1f} 秒；p95 {pct(lat, 0.95) / 1000:.1f} 秒")
    print(f"最慢 {slowest} {max(lat) / 1000:.1f} 秒；最贵 {worst} 的 span："
          + " ".join(f"{s['kind']}:{s['name']}/{s['status']}" for s in by_trace[worst]))
    return by_trace


def replay(trace_id, by_trace, model):
    """回放一条 trace：路径和工具返回固定，只把模型换掉，按新单价重算。"""
    llm = [s for s in by_trace[trace_id] if s["kind"] == "llm"]
    base = sum(cost(s) for s in llm)
    variant = [dict(s, model=model, prompt_tokens=s["prompt_tokens"] - 400,
                    completion_tokens=s["completion_tokens"] - 30) for s in llm]
    new = sum(cost(s) for s in variant)
    print(f"回放 {trace_id}：原模型 ${base:.5f}；换 {model} 后 ${new:.5f}"
          f"（差 ${new - base:+.5f}，{(new / base - 1) * 100:+.1f}%）")


if __name__ == "__main__":
    if os.path.exists(TRACE_FILE):
        os.remove(TRACE_FILE)
    for i in range(12):
        run_ticket(i)
    by_trace = report()
    print()
    replay("T10", by_trace, "assume-small")
```

输出：

```
任务 12 个，span 80 条（模型 40，工具 40）
平均步数 3.3；工具错误率 10.0%；重试率 10.0%
单任务成本 中位数 $0.0312；最高 $0.0480（T10，是最便宜任务的 3.3 倍）
单任务延迟 p50 4.4 秒；p95 5.1 秒
最慢 T08 8.6 秒；最贵 T10 的 span：llm:chat/ok tool:get_order/ok llm:chat/ok tool:refund/error llm:replan/ok tool:refund/error llm:replan/ok tool:refund/error llm:replan/ok tool:refund/ok

回放 T10：原模型 $0.04800；换 assume-small 后 $0.00662（差 $-0.04138，-86.2%）
```

报告直接指出了两条异常。T10 的 span 串里退款连续失败三次，每次失败后都多一次重规划，上下文从 1400 涨到 3200，任务只有 5 步，费用却是最便宜任务的 3.3 倍。T08 的每一步都成功，没有重试，但模型延迟从 780 毫秒变成了 2600 毫秒，总耗时 8.6 秒；在 p95 只有 5.1 秒的报告里，它只出现在"最慢"那一行。

这份模拟里错误率和重试率恰好都是 10%，因为每次失败都恰好跟了一次重试；真实系统里两个数通常不同，重试可能多次，也可能由瞬时超时触发而没有留下错误状态，所以两个指标都要单独统计。回放一行把 T10 的模型从假设的大号换成小号，按新单价重算后费用降到 0.00662 美元，少了 86.2%。这个数字只说明单价和 token 的变化，不代表小号模型仍然能把任务做对；真正的回放还要核对状态和结果，这正是回放不能只看成本的原因。

## 上线前的可观测清单

把所有内容压缩成一份能对照的清单。

每个任务有 `trace_id`，每次模型调用和工具调用各有一个 span，记录 `kind`、`name`、`status`、`retry`、`latency_ms`。模型调用记模型名、输入输出 token 和提示词版本；工具调用记工具描述版本、参数大小和返回大小。span 追加写进 JSONL 或追踪系统，落盘前脱敏，密钥不进 trace。报告至少包含五个指标：平均步数、工具错误率、重试率、单任务成本、延迟 p50 与 p95，并单列最贵和最慢的 trace，所有指标能下钻到 `trace_id`，并按版本分组。回放固定输入与工具返回，只改一个变量，写操作走沙箱或记录值，回放结果和成本、状态一起对比。用失败、超预算、最贵的真实 trace 组成回归集，每次改提示词或换模型后重放一遍。

## 收尾

回到开头的问题：退款助手变慢、账单上涨，日志里每条调用都成功。把同一个任务的调用串成 trace，再把 trace 聚成五个指标，就能看到是 T10 那种重试循环把上下文和账单一起推高，还是 T08 那种模型变慢把尾部延迟拉长。看到之后，改动才有方向：修工具、缩短上下文、设重试上限，或者换模型并回放验证。

这个专题从规划开始，经过工具设计、单多 Agent 取舍、安全边界和运行时可靠性，到这一篇的可观测收尾。六篇合起来是一条线：让 Agent 从"能跑"变成"能交付、能解释、能改进"。如果要从头读，入口在这里：[《Agent 总在第 3 步跑偏：规划、分解与重规划》](01-planning-and-replanning.md)。

## 参考文献

1. Sigelman, B. H., Barroso, L. A., Burrows, M., Stephenson, P., Plakal, M., Beaver, D., Jaspan, S., & Shanbhag, C. (2010). *Dapper, a Large-Scale Distributed Systems Tracing Infrastructure*. Google Technical Report dapper-2010-1. https://research.google/pubs/dapper-a-large-scale-distributed-systems-tracing-infrastructure/
2. OpenTelemetry Authors. *Traces*. OpenTelemetry Documentation. https://opentelemetry.io/docs/concepts/signals/traces/
3. Liu, N. F., Lin, K., Hewitt, J., Paranjape, A., Bevilacqua, M., Petroni, F., & Liang, P. (2023). *Lost in the Middle: How Language Models Use Long Contexts*. arXiv:2307.03172. https://arxiv.org/abs/2307.03172
4. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). *ReAct: Synergizing Reasoning and Acting in Language Models*. ICLR 2023. arXiv:2210.03629. https://arxiv.org/abs/2210.03629
5. Anthropic (2024). *Building effective agents*. https://www.anthropic.com/engineering/building-effective-agents
