# Agent 总在第 3 步跑偏：规划、分解与重规划

![封面：为什么总在第 3 步跑偏，规划、分解与重规划](images/01-planning-and-replanning/cover.png)

*2026-12-27 · Agent 工程进阶*

同一张客服工单，同一个模型，三种跑法。

工单写着："订单 A1008 收到的杯子碎了，想退款。"第一个 Agent 读完直接调退款接口，没查订单状态，也没看金额，结果这张单三天前已经退过一次。第二个 Agent 谨慎一些，先列了一份八步计划：查订单、读政策、判断资格、发起退款、回复用户、写记录、复核、归档。执行到第三步，它看到订单已经退款，但它认为计划写好了就该走完，于是照样发起退款，只是在回复里加了一句"如果重复请忽略"。第三个 Agent 查完订单，发现已退款，跳过退款那一步，回了一封解释信，结束。

模型是同一个，工具是同一套，差别落在三个问题上：下一步由谁决定，做完一步怎么判断成没成，判断不成立时计划能不能改。

这一篇是"Agent 工程进阶"的第一篇。前面的[《从"对话"到"行动"：AI Agent 到底是什么》](../ai-agent/01-from-chat-to-action.md)讲过 Agent 的四个零件和 ReAct 循环，[《动手写一个最小 Agent》](../ai-agent/02-build-minimal-agent.md)写过工具调用的数据流。这里往前走一步：一个能跑通的循环，为什么一碰到真实任务就开始绕圈、提前收工或者做错事，以及规划该怎么拆、怎么验、什么时候重来。

## 三种推进方式，下一步由谁决定

把常见的推进方式摆在一起，区别没有名字听起来那么大，无非是"下一步"这个决定在什么时候做、依据什么做。

ReAct 是边想边做。模型每轮先写一段思考，选一个动作，拿到观察结果，再写下一段思考。下一步完全由当下的观察决定，灵活，适合路径不确定、工具反馈快的任务，比如在陌生代码库里定位一个报错。代价是每一步都要过一次模型，步数一多就会绕圈，同一份信息来回查。它还有一个隐蔽的毛病：循环里没有显式的"完成"判定，模型觉得差不多了就收手，觉得不够就再查一次，同样的问题跑两遍可能给出不同步数。

Plan-and-Execute 是先想清楚再动手。模型一次性列出完整步骤，之后按部就班执行，中途一般不再问"计划还成立吗"。它的好处是把规划成本和执行成本分开，计划可以给人审、可以并行、可以缓存，适合步骤稳定、环境变化慢的任务，比如每晚固定的对账流程。坏处也很直接：计划的前提变了，它不会回头。

步进验收加重新规划，把计划当草稿。执行一步，对照这一步的验收条件看结果，通过了走下一步，不通过就改计划。它比前两种多了一层判断，但正是这层判断，把"前提不成立"拦在了副作用发生之前。

![三种推进方式对比](images/01-planning-and-replanning/fig-1.png)

*图 1：三种推进方式。ReAct 每一步都问模型，Plan-and-Execute 只问一次，步进验收在两者之间加了一道检查。*

## 一个步骤写到什么程度才算可执行

很多人写的计划失败，不是方向错了，而是步骤根本不是步骤。

"处理退款"这四个字，模型看到会犯难：处理是查资格，还是直接退钱，还是先回信？没有一个动作名，没有一个参数来源，也没有一句话能判断它做完之后算不算成功。执行器拿到这种步骤，只能靠猜；猜错了，也没有办法发现。

一个能交给执行器的步骤，至少写清四样东西。

动作：调用哪个工具，或者产出什么文本。参数：每个参数从哪来，来自工单原文、上一步的结果，还是由代码注入。验收条件：执行完之后，用什么判断这一步成功了，比如"返回的订单号与输入一致""状态字段是 refunded"。失败分支：验收不通过时怎么办，是停止、重试、换工具，还是回到规划器。

拿那张工单举例。坏的写法是"处理退款"；好的写法是"调用 get_order 查 A1008，验收：返回订单号等于 A1008 且状态字段存在；若已退款，不调用 refund，转入回信；若金额超过 200，转人工审核"。

这里的关键不是写得长，而是每一步都有一个可以判定的条件。判断可以由代码做，也可以由模型做，但不能没有。没有验收条件，就没有"偏离计划"这个概念，后面的重规划也就无从谈起。

![一个可执行步骤的四要素](images/01-planning-and-replanning/fig-2.png)

*图 2：一个步骤要写清动作、参数、验收条件、失败分支。写不出验收条件，说明它还没到能交给执行器的程度。*

## 什么时候该重规划

重规划听起来像失败后的补救，实际应该被当成正常的分支。下面四种情况一出现，继续照原计划走就只会把错误带得更远。

工具报错，而且不是稍等再试就能解决的那种。参数格式错、对象不存在、权限不够，这类错误重试一百次也一样，应该回到规划器换一条路。

返回结果不满足验收条件。查到的订单状态和计划假设不一致，拿到的文档里没有需要的字段，都应该停下来重想，而不是把不符合假设的结果硬塞进下一步。

新信息推翻前提。计划开头假设"这是一张待退款订单"，查到一半发现"已经退过款"或者"金额 599 超过自动退款上限"，前提变了，后面所有步骤的合法性都要重新判断。

连续两步没有进展。同一步反复失败，或者两个动作在互相恢复上一步的状态，说明计划陷入了循环。这时候该做的不是再试一次，而是承认计划走不通。

反过来，有两种情况不该重规划。一次网络超时，换一个节点再试就好的，那是重试，不是重规划；计划本身合理只是执行得慢，也不该推倒重来。把重试和重规划混在一起，会让系统变得又慢又贵，而且很难排查。

决定重规划之后，交给规划器的不该只有一句"失败了"。至少要把三样东西带回去：已经确认的状态，比如查到的订单状态和已经发生的副作用；失败的那一步和它拿到的返回；不能违反的约束，比如金额上限和退款期限。少了这些，规划器只能从零开始猜，很容易把已经做过的事再做一遍。已经发生副作用的步骤，还要把幂等键一起带过去，这一层在第五篇会展开。

![执行、验收与重规划的循环](images/01-planning-and-replanning/fig-3.png)

*图 3：执行、验收、重规划的循环。验收不通过就回到规划器；重试只处理偶发失败，不算重规划。*

## 什么时候不该让模型自由规划

规划不是越多越好，它每多一次判断，就多一次延迟和一次出错机会。有三类任务应该用固定流程而不是自由规划：步骤固定且重复的，比如每张工单都按同一顺序查订单、验资格、退款、回信；合规要求每一步都要留痕、可审计的；对延迟敏感的，比如用户在前台等回复。

这类任务的形状更像工作流：模型只负责填参数和判断分支，不负责选下一步做什么。判断标准可以简单一点：如果同一类任务做过二十次，步骤和顺序几乎都一样，就把它固化成 workflow；只有那些每次路径都可能不同的任务，才值得把规划权交给模型。

Anthropic 在那篇讲 agent 设计的文章里把两者分得很清楚：workflow 是预先写好路径的系统，agent 是运行时自己决定路径的系统。很多团队一上来就做 agent，结果发现自己的任务用 workflow 更稳、更便宜，也没少解决任何问题。

## 一个可跑的对照：15 张工单

光说道理不够直观，下面用一个小脚本比一比两种控制流。

场景是 15 张客服工单，每类三张：正常退款、已经退过款、金额超过 200 需要人工审核、签收超过 7 天不能退、以及工单里没写订单号。订单数据放在一个模拟对象里，退款接口故意写成不带幂等、也不做业务校验的样子，好让"计划错的后果"真的发生。模型决策用规则代替，这样可以不接 API 就复现两种控制流的差别；真实模型做的事一样，只是判断换成了模型输出。

```python
CASES = []
ORDERS = {}
for i in range(3):
    oid = f"A100{i}"
    CASES.append({"id": f"T0{i+1}", "order": oid, "kind": "refund"})
    ORDERS[oid] = {"status": "delivered", "amount": 129, "days": 3, "refunded": False}
for i in range(3):
    oid = f"A200{i}"
    CASES.append({"id": f"T1{i+1}", "order": oid, "kind": "already"})
    ORDERS[oid] = {"status": "delivered", "amount": 89, "days": 2, "refunded": True}
for i in range(3):
    oid = f"A300{i}"
    CASES.append({"id": f"T2{i+1}", "order": oid, "kind": "over_limit"})
    ORDERS[oid] = {"status": "delivered", "amount": 599, "days": 1, "refunded": False}
for i in range(3):
    oid = f"A400{i}"
    CASES.append({"id": f"T3{i+1}", "order": oid, "kind": "late"})
    ORDERS[oid] = {"status": "delivered", "amount": 59, "days": 12, "refunded": False}
for i in range(3):
    CASES.append({"id": f"T4{i+1}", "order": None, "kind": "missing_order"})


def refund(order_id, amount):
    ORDERS[order_id]["refunded"] = True
    return {"ok": True, "amount": amount}


def plan_once(case):
    if case["order"] is None:
        return {"steps": 1, "ok": True, "wrong": 0}
    order = ORDERS[case["order"]]
    refund(case["order"], order["amount"])
    wrong = 0 if case["kind"] == "refund" else 1
    return {"steps": 2, "ok": wrong == 0, "wrong": wrong}


def step_by_step(case):
    if case["order"] is None:
        return {"steps": 1, "ok": True, "wrong": 0, "reply": "请提供订单号"}
    order = ORDERS[case["order"]]
    if order["refunded"]:
        return {"steps": 2, "ok": True, "wrong": 0, "reply": "已退款，无需重复申请"}
    if order["days"] > 7:
        return {"steps": 2, "ok": True, "wrong": 0, "reply": "已超过 7 天退款期"}
    if order["amount"] > 200:
        return {"steps": 2, "ok": True, "wrong": 0, "reply": "已转人工审核"}
    refund(case["order"], order["amount"])
    return {"steps": 3, "ok": True, "wrong": 0, "reply": "已退款"}


def run(mode):
    ok = wrong = steps = 0
    for c in CASES:
        base = {k: dict(v) for k, v in ORDERS.items()}
        r = mode(c)
        for k in ORDERS:
            ORDERS[k] = base[k]
        ok += int(r["ok"])
        wrong += r["wrong"]
        steps += r["steps"]
    return ok, wrong, round(steps / len(CASES), 1)


if __name__ == "__main__":
    for name, mode in [("一次列计划", plan_once), ("步进验收重规划", step_by_step)]:
        ok, wrong, avg = run(mode)
        print(f"{name}  成功 {ok}/15  错误副作用 {wrong}  平均步数 {avg}")
```

输出：

```
一次列计划  成功 6/15  错误副作用 9  平均步数 1.8
步进验收重规划  成功 15/15  错误副作用 0  平均步数 2.0
```

一次列计划的做法是：只要工单里有订单号，就直接查订单然后退款，不看查到的状态。正常退款的三张单做对了，没写订单号的三张也做对了，剩下九张全部产生了不该有的退款。步进验收的版本在查完订单之后加了一次判断，遇到已退款、超期、超额的工单改走别的分支，十五张全对。

代价是什么？平均步数从 1.8 变成 2.0，多出来的两步摊到每张工单上是 0.2 步。用 0.2 步换来九次错误副作用的消除，这笔账在哪个系统里都划算。

要说明的是，这是一段控制流的对照，不是模型能力的评测。真实系统里"查完订单后判断走哪条分支"这一步是模型做的，模型也会判断错；但那是另一层问题，不能成为跳过验收的理由。

把这段代码映射回真实系统，结构并不复杂。规划器输出一份结构化计划，每一步带工具名、参数来源和一句可判定的验收条件；执行器负责调工具、跑验收、把状态写下来；验收失败时，把状态、失败步骤和约束一起送回规划器重写计划。验收条件尽量交给代码判断，比如字段相等、状态在白名单里、金额不超限，模型只负责需要语义理解的部分，比如用户到底想退哪张单。

![15 张工单上的两种控制流结果](images/01-planning-and-replanning/fig-4.png)

*图 4：15 张工单的模拟结果。一次列计划的成功率 6/15，出现 9 次错误副作用；步进验收全部正确，平均只多 0.2 步。*

## 收尾

Agent 跑偏，多半不是模型不够聪明，而是计划被当成了承诺。一口气列出来的步骤，赌的是执行时的世界和列计划时想的一样；真实世界里，订单状态会变、接口会报错、用户会漏填信息，这个赌注经常输。

把计划当草稿，每一步写清动作、参数、验收条件、失败分支，结果不对就重规划，偶尔失败就重试，流程固定的任务干脆固化成工作流。这些都是控制流的设计，跟换一个更大的模型是两件事。

下一步把镜头拉近到单个动作上：模型凭什么知道该调哪个工具、参数怎么填、报错了怎么办。工具说明是模型唯一的说明书，下一篇 [《工具说明写不好，模型就会乱调：给 Agent 设计工具接口》](02-tool-design.md) 就讲这一层。

## 参考文献

1. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). *ReAct: Synergizing Reasoning and Acting in Language Models*. ICLR 2023. arXiv:2210.03629. https://arxiv.org/abs/2210.03629
2. Wang, L., Xu, W., Lan, Y., Hu, Z., Lan, Y., Lee, R. K.-W., & Lim, E.-P. (2023). *Plan-and-Solve Prompting: Improving Zero-Shot Chain-of-Thought Reasoning by Large Language Models*. ACL 2023. arXiv:2305.04091. https://arxiv.org/abs/2305.04091
3. Shinn, N., Cassano, F., Gopinath, A., Narasimhan, K., & Yao, S. (2023). *Reflexion: Language Agents with Verbal Reinforcement Learning*. NeurIPS 2023. arXiv:2303.11366. https://arxiv.org/abs/2303.11366
4. Yao, S., Yu, D., Zhao, J., Shafran, I., Griffiths, T. L., Cao, Y., & Narasimhan, K. (2023). *Tree of Thoughts: Deliberate Problem Solving with Large Language Models*. NeurIPS 2023. arXiv:2305.10601. https://arxiv.org/abs/2305.10601
5. Xu, B., Peng, Z., Lei, B., Mukherjee, S., Liu, Y., & Xu, D. (2023). *ReWOO: Decoupling Reasoning from Observations for Efficient Augmented Language Models*. arXiv:2305.18323. https://arxiv.org/abs/2305.18323
6. Wei, J., Wang, X., Schuurmans, D., Bosma, M., Ichter, B., Xia, F., Chi, E., Le, Q., & Zhou, D. (2022). *Chain-of-Thought Prompting Elicits Reasoning in Large Language Models*. NeurIPS 2022. arXiv:2201.11903. https://arxiv.org/abs/2201.11903
7. Anthropic (2024). *Building effective agents*. https://www.anthropic.com/engineering/building-effective-agents
