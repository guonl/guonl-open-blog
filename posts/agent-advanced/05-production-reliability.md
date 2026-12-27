# 从演示到上线：断点、重试、超时与预算

![封面：从演示到上线，断点、重试、超时与预算](images/05-production-reliability/cover.png)

*2026-12-27 · Agent 工程进阶*

演示的时候，Agent 总是很顺：网络不超时，模型不说废话，每一步都恰好返回想要的东西。

上线以后就是另一回事。一个跑了八步的任务，在第七步遇到发布重启，进程被杀掉；运维把它重新拉起来，从头再跑一遍，于是前面已经发过的退款又发了一次，已经发出去的回信又发了一封。账单上多出一笔二十块的模型调用费，客服那边多出一笔要人工冲正的退款。

还有一个更隐蔽的情况：调用退款接口时网络超时。你的代码不知道这笔退款到底成没成，重试可能造成重复退款，不重试可能漏掉一张单。这类"结果不明"的调用，是分布式系统里的老问题，Agent 只是把它放大了，因为每一步的决定都来自模型，重跑一遍的路径还可能和上次不一样。

前四篇讲了规划、工具、分工和安全。这一篇讲运行时的可靠性：怎么让一次 Agent 运行在崩溃、超时、超预算之后还能安全地接着跑，而不是从头再赌一次。

## 把一次运行当成工作流

最朴素的做法是把 Agent 的每次任务当成一个长函数：调用模型、调工具、再调用模型，直到结束。这个结构在进程活着的时候没问题，进程一死，内存里的中间状态全没了。

可恢复的做法是把它当成状态机，每一步结束写一次检查点。检查点里至少放四样东西：当前走到第几步、已经确认的状态、已经产生的副作用和它们的幂等键、已经花掉的钱。下次启动先读检查点，已完成的步骤直接跳过，从第一个未完成的步骤继续。

写检查点有两个细节容易出错。一是"每步结束再写"还不够，如果副作用发生在写检查点之前，恰好在这个窗口崩溃，重启后会再执行一次这个副作用。所以顺序应该是：先写下这一步要做的动作和幂等键，再执行动作，成功后把结果补进检查点。二是写入要原子化，先写临时文件再重命名，避免崩溃时留下半截 JSON。

这两个细节合起来，就是常说的"至少一次加幂等等于恰好一次"：动作可能被执行两次，但幂等键让第二次没有新效果。Agent 里的写操作多的系统，这个组合比追求"绝对不重复执行"现实得多。

恢复时还有一个容易忽略的点：已经完成的步骤不要再让模型重新决定一遍。模型每次生成都有随机性，重新决定可能选一条不同的路，和已经发生的副作用对不上。检查点里存的是结果，不只是步骤号；续跑时直接拿结果往下走，只在未完成的步骤上调用模型。检查点本身也要带版本号，代码升级后旧格式可能读不懂，要么写迁移，要么让它安全地失败并转人工，不能静默按新逻辑解释旧数据。

![断点续跑的时间线](images/05-production-reliability/fig-1.png)

*图 1：第一次运行完成前两步后在第三步崩溃，检查点已经落盘；第二次运行跳过前两步，从第三步继续，账本上仍然只有一笔退款。*

## 先分清三种错误

不是所有错误都该重试。把错误分成三类，处理方式完全不同。

瞬时错误：网络抖动、请求超时、限流、服务端 5xx。这类错误等一会儿再试大概率能过，用指数退避加一点随机抖动重试，设一个最大次数，别在几百毫秒里连打十次。抖动是必须的，否则一批任务同时重试会把下游再打挂一次。

永久错误：参数格式错、对象不存在、权限不够、业务规则不允许。这类错误重试多少次结果都一样，应该立刻停下，回到规划器换路，或者直接告诉用户为什么不行。接口如果返回的是 400 加一句 `INVALID_ORDER_ID` 的提示，把它转成可操作的信息交给模型，比再试三次有用。

结果不明：写操作超时、连接在响应前断开。你无法判断副作用发没发生。这时不能简单重试，先拿同一个幂等键查一次状态，或者调一次退款查询接口确认结果；确认没发生再重试，确认发生了就当成功继续。结果不明是三类里最容易出事故的，因为它看起来像瞬时错误。

重试还要有全局节制。单个步骤最多重试几次、整个任务最多重试几次、同一个下游连续失败多少次就熔断，这些都要设上限。下游已经挂了，你的任务还在退避重试，只会把恢复时间拖得更长。熔断后的动作和预算耗尽一样：保存状态，明确告诉用户或运维现在处理不了，等下游恢复再继续，而不是让任务卡在那里一直等。

![三种错误与处理方式](images/05-production-reliability/fig-2.png)

*图 2：瞬时错误退避重试；永久错误立即停止并改路；结果不明先核对再决定是否重试。*

## 四个上限：步数、单次超时、总时限、花费

一个 Agent 如果没有边界，它可能在一个循环里跑到天亮，也可能为了一个查不到的信息把预算烧光。上线时至少要设四个上限。

最大步数：单次任务最多执行多少步，超过就停。这既防死循环，也防规划越来越发散。单次调用超时：每次模型调用、每次工具调用各设一个超时，超时按结果不明或瞬时错误处理。总时限：整个任务从开始到结束最多多久，哪怕每步都没超时，总计跑了两小时也不可接受。最大花费：按模型 token 单价和已消耗的 token 估算，超过上限就停。

上限触发后的动作也很重要。正确的做法是保存检查点、记一条清晰的停止原因、把任务交给人工或者通知用户，而不是静默失败，也不是假装完成。用户等了两分钟，总要拿到一个明确的说法：正在处理、需要补充信息、还是暂时处理不了。

花费上限的估算要按最坏情况来。Agent 每一步都会把之前的历史再发一遍，上下文随步数增长，所以每步的成本不是固定的。假设首步输入 1500 token、之后每步增加 1000，走到第 8 步时单步输入已经是 8500 token，前八步累计输入约 40000 token，是首步的二十六倍还多。用首步成本乘步数来估预算，会严重低估；更稳的做法是每步开始前按当前上下文长度算下一次调用的费用，加上预留的输出 token，超限就停。

![四个上限](images/05-production-reliability/fig-3.png)

*图 3：四个上限：最大步数、单次调用超时、总时限、最大花费。任何一个触发，都保存检查点并明确停止原因。*

## 一个可跑的断点续跑

下面这段代码用一个文件当检查点，模拟"跑到一半进程被杀，重启后接着跑"。退款接口按幂等键记账，第一次运行在发回复前抛异常，第二次运行从检查点继续。

```python
import json
import os

CKPT = "/tmp/agent_eng_ckpt.json"
LEDGER_FILE = "/tmp/agent_eng_refund_ledger.json"
TICKET = {"id": "T01", "order_id": "A1008", "text": "杯子碎了，想退款"}
SEQ = 0


def load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def refund_api(order_id, amount, idem_key):
    ledger = load(LEDGER_FILE, {})
    if idem_key in ledger:
        return {"ok": True, "refund_id": ledger[idem_key], "duplicate": True}
    rid = f"R{len(ledger) + 1:04d}"
    ledger[idem_key] = rid
    save(LEDGER_FILE, ledger)
    return {"ok": True, "refund_id": rid, "duplicate": False}


def run(crash_on_reply=False, fresh_key=False, start_over=False):
    global SEQ
    ckpt = {"step": 0, "state": {}} if start_over else load(CKPT, {"step": 0, "state": {}})
    if ckpt["step"]:
        print(f"第二次运行：从第 {ckpt['step'] + 1} 步继续，跳过已完成的步骤")
    while ckpt["step"] < 3:
        i = ckpt["step"]
        if i == 0:
            ckpt["state"]["order"] = {"id": TICKET["order_id"], "amount": 129}
            print("第 1 步：查订单", TICKET["order_id"])
        elif i == 1:
            key = ckpt["state"].get("idem_key")
            if not key or fresh_key:
                key = f"{TICKET['id']}:refund:{TICKET['order_id']}"
                if fresh_key:
                    SEQ += 1
                    key += f":attempt-{SEQ}"
                ckpt["state"]["idem_key"] = key
            r = refund_api(TICKET["order_id"], 129, key)
            ckpt["state"]["refund_id"] = r["refund_id"]
            print(f"第 2 步：退款 {r['refund_id']}，duplicate = {r['duplicate']}")
        elif i == 2:
            if crash_on_reply:
                save(CKPT, ckpt)
                raise RuntimeError("进程在发送回复前退出")
            print("第 3 步：发送回复")
        ckpt["step"] += 1
        save(CKPT, ckpt)
    return ckpt


if __name__ == "__main__":
    for p in (CKPT, LEDGER_FILE):
        if os.path.exists(p):
            os.remove(p)

    try:
        run(crash_on_reply=True)
    except RuntimeError as e:
        print("第一次运行崩溃：", e)
    run()
    print("退款账本：", len(load(LEDGER_FILE, {})), "笔")

    for p in (CKPT, LEDGER_FILE):
        if os.path.exists(p):
            os.remove(p)
    for _ in range(2):
        try:
            run(crash_on_reply=True, fresh_key=True, start_over=True)
        except RuntimeError:
            pass
    print("重跑且每次换新键：退款", len(load(LEDGER_FILE, {})), "笔")

    spent, max_cost, step_cost = 0.0, 0.05, 0.02
    for step in range(1, 6):
        if spent + step_cost > max_cost:
            print(f"预算上限 {max_cost} 美元：第 {step} 步前停止，已花 {spent:.2f}")
            break
        spent += step_cost
```

输出：

```
第 1 步：查订单 A1008
第 2 步：退款 R0001，duplicate = False
第一次运行崩溃： 进程在发送回复前退出
第二次运行：从第 3 步继续，跳过已完成的步骤
第 3 步：发送回复
退款账本： 1 笔
第 1 步：查订单 A1008
第 2 步：退款 R0001，duplicate = False
第 1 步：查订单 A1008
第 2 步：退款 R0002，duplicate = False
重跑且每次换新键：退款 2 笔
预算上限 0.05 美元：第 3 步前停止，已花 0.04
```

第一次运行查完订单、退完款，在写检查点后崩溃。第二次读取检查点，已经从第 3 步开始，前两步没有重放，账本上只有一笔 R0001。

注意代码里抛异常之前的顺序：先把检查点写盘，再抛异常。真实进程被杀不会给你"先保存再死"的机会，所以每完成一步就立刻落盘，而不是攒到最后一起写。这里的崩溃窗口被压缩到了退款成功与保存检查点之间的那几毫秒；即便真在这个窗口崩溃，重跑时会用同一个幂等键再调一次退款接口，下游返回原来的 R0001，结果仍然只有一笔。

中间那段对照是"不读检查点、每次生成新幂等键，从头重跑"的结果：两次都走到退款，账本上出现 R0001 和 R0002 两笔。两次实验的模型、工具都一样，区别只在有没有恢复点、幂等键是不是稳定。

最后一行是预算演示：每步假设花 0.02 美元，上限 0.05 美元，走到第 3 步之前就停下，提示还剩的余额不够再走一步。预算检查放在每步开始之前，不要等花完了再检查。

![重跑与续跑的对照](images/05-production-reliability/fig-4.png)

*图 4：重跑且换新键会产生两笔退款；从检查点续跑并复用稳定幂等键，账本上只有一笔。*

## 上线前检查清单

把上面的内容压缩成一份能对照的清单。

每个任务有唯一 run_id，每个步骤有步骤号，检查点原子落盘。有副作用的步骤带幂等键，键由任务和动作稳定生成，随检查点和请求一起持久化。每种外部调用都有超时，瞬时错误退避重试并设最大次数，永久错误直接失败，结果不明先核对。任务有步数、单次超时、总时限、花费四个上限，触发后保存状态并明确停止。上线前做一次真实演练：在副作用执行后的窗口里杀掉进程，确认重启后不重复退款、能接着跑；再演练一次预算耗尽，确认返回的是明确的停止原因。

清单还可以再加一条：恢复路径本身要有测试。注入一次"副作用已成功、检查点尚未写入"的失败，确认重启后用同一个幂等键把结果拿回来，而不是靠人盯着日志去对账。

## 收尾

演示和上线的差别，不是模型突然变笨了，而是真实环境会崩、会慢、会超时、会按分钟计费。把这些当成默认会发生的事，提前设计检查点、错误分类、幂等和上限，Agent 才是可运营的系统，而不是一个碰运气的脚本。

下一篇讲最后一件事：这些运行时数据怎么记下来、怎么读。用户说"变慢了、还贵了三倍"，你需要的不只是一行"调用成功"，而是一条能回放的完整轨迹。[《Agent 在干什么、花了多少钱：Trace、指标与回放》](06-trace-and-cost.md)。

## 参考文献

1. Kleppmann, M. (2017). *Designing Data-Intensive Applications: The Big Ideas Behind Reliable, Scalable, and Maintainable Systems*. O'Reilly Media.
2. Dean, J., & Barroso, L. A. (2013). *The Tail at Scale*. Communications of the ACM, 56(2), 74–80. https://doi.org/10.1145/2408776.2408794
3. Amazon Web Services (2015). *Exponential Backoff And Jitter*. AWS Architecture Blog. https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/
4. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). *ReAct: Synergizing Reasoning and Acting in Language Models*. ICLR 2023. arXiv:2210.03629. https://arxiv.org/abs/2210.03629
5. Anthropic (2024). *Building effective agents*. https://www.anthropic.com/engineering/building-effective-agents
