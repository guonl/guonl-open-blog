# 工具说明写不好，模型就会乱调：给 Agent 设计工具接口

![封面：工具说明写不好，模型就会乱调](images/02-tool-design/cover.png)

*2026-12-27 · Agent 工程进阶*

同一个退款接口，配两份工具说明，接上同一个模型，跑出来的结果能差出一条街。

第一份说明写着："refund：处理退款，参数 order_id、amount、reason。"模型拿到一张"杯子碎了想退款"的工单，把用户的原话塞进 reason，订单号抄成了工单里的物流单号，金额凭感觉填了 100。接口返回一个 500，它原样又调了两次，第三次放弃，回复用户"系统繁忙，请稍后再试"。

第二份说明写着："refund_order：对已签收且未退款的订单发起全额退款。只在用户明确要求退款、订单已签收时调用；查订单请用 get_order。order_id 是 A 加 4 位数字的订单号；amount 必须等于订单实付金额；同一次退款重试要复用同一个 idempotency_key。"模型先查订单，拿到 129，填对参数，一次成功。

模型没变，接口没变，变的只是递给模型的那张"说明书"。

上一篇 [《Agent 总在第 3 步跑偏：规划、分解与重规划》](01-planning-and-replanning.md) 讲了计划怎么拆、怎么验。这一篇把镜头拉近到单个动作：模型凭什么知道该调哪个工具、参数怎么填、报错之后下一步做什么。这些问题的答案，一大半藏在工具接口的设计里。

## 工具描述是给模型看的说明书

写工具描述的时候，容易把它当成写给同事看的文档：函数名、参数类型、一句话用途，齐了。但模型拿到的是另一回事。它没有代码可以读，没有接口文档可以翻，也没有同事可以问。它唯一能依据的，就是工具清单里的名字、描述、参数说明，以及上一次调用返回的那段文字。

所以工具描述至少要回答四个问题。

什么时候该用这个工具。以及同样重要的，什么时候不该用。退款工具和查订单工具如果都只写"处理订单相关操作"，模型就分不清该调哪个；把"查订单请用 get_order，不要用 refund_order 试探"写进描述，选错的概率会明显下降。

每个参数是什么、从哪来、什么格式。order_id 是订单号还是物流单号，是纯数字还是带字母前缀，金额单位是元还是分，这些都要写死。能枚举的参数就别留自由文本，状态、类型、渠道这类字段，直接把允许值列出来。

返回什么。成功时返回哪些字段，失败时返回什么结构。模型要靠返回判断下一步，返回结构不稳定，它就只能猜。

出错时怎么办。这一条最容易被忽略，也最值钱，后面单独说。

![坏工具说明与好工具说明的对比](images/02-tool-design/fig-1.png)

*图 1：同一段用途，坏说明只写了"处理退款"，好说明写清了何时用、何时别用、参数格式和重试规则。*

把这四个问题落到纸面上，工具说明的样子大概是这样的：

```
name: refund_order
when: 用户明确要求退款，且订单已签收、未退款；查订单请用 get_order
params:
  order_id:   string, 订单号，格式 A 加 4 位数字
  amount:     number, 必须等于订单实付金额，单位元
  idempotency_key: string, 同一次退款重试复用同一个值
returns: {ok, refund_id} 或 {ok: false, error, hint, retryable}
```

多个工具的说明放在一起时，还要注意彼此之间的边界。每个工具都要写一句"什么时候别用它，改用哪个"，这一句能挡掉大量选错工具的情况。

![工具描述要回答的四个问题](images/02-tool-design/fig-2.png)

*图 2：工具描述要回答的四个问题：何时用与何时别用、参数与格式、返回结构、错误与下一步。*

## 参数宁少勿多

每多一个参数，模型就多一个填错的机会。很多工具的参数表里，有一半根本不需要模型来填。

用户是谁、当前工单是哪张、请求从哪个渠道进来，这些信息宿主系统本来就知道，直接由代码注入，不要让模型复述一遍。模型转述一次，就多一次抄错的可能；更糟的是，这些字段一旦由模型填，提示注入就有了可乘之机，第五篇讲安全时会展开。

剩下的参数，能用枚举就不用自由文本，能合并就合并。一个 refund 工具收 order_id、amount、idempotency_key 三个参数，就比收 order_id、amount、reason、channel、operator、timestamp 六个参数稳得多。reason 可以不要，渠道和时间戳宿主自己记；operator 更不该让模型填。

可选参数也要克制。一个工具如果有五个可选参数，模型会倾向于把每个都填上，哪怕它并不知道该填什么。默认值能覆盖的场景，就让默认值覆盖；确实需要区分的场景，拆成两个工具，比一个工具塞一堆开关清楚。

工具的数量同样要克制。一次任务里同时摆出三十个工具，模型选错的概率会明显上升，其中大半还和当前任务无关。按任务裁剪工具清单，比把所有能力一次性倒给模型更稳；同一个动作也只保留一个名字，不要留一个旧版再加一个新版，模型分不清该用哪个。

返回体的大小也要控制。查订单返回整个订单对象的全部字段，查物流返回一长串轨迹和 HTML，这些内容会直接挤占上下文。只返回下一步决策需要的字段，列表截断到合理条数，大块内容落盘、返回一个文件引用和摘要，让模型按需再取，比一次性塞给它更可靠。

## 错误信息是给模型的下一步指令

接口报错时返回什么，决定了模型接下来是修好问题还是原地打转。

最糟的返回是"500 Internal Server Error"，或者一个空的 error 字段。模型不知道是参数错了、权限错了、还是服务挂了，只能原样重试，重试几次没变化就放弃，或者换一个更离谱的调用。

有用的错误返回至少带三样：一个稳定的错误码，一句人能看懂、模型也能照着改的提示，以及一个布尔值说明这次失败要不要重试。比如订单号格式不对，返回 INVALID_ORDER_ID，提示"订单号应为 A 加 4 位数字，例如 A1008"，不可重试；库存服务超时，返回 UPSTREAM_TIMEOUT，提示"稍后重试同一请求"，可重试。

区别在于，提示要把"下一步怎么改"写出来。模型不需要知道 500 背后的堆栈，它需要知道订单号应该是四位数字，或者这个订单已经退过款、应该改为给用户回信。报错文字本身也是提示词的一部分，写得含糊，模型只能瞎猜。

![错误信息如何影响模型的下一步](images/02-tool-design/fig-3.png)

*图 3：同样是一次参数错误，坏错误让模型原样重试到放弃，好错误给出可操作的提示，模型改对参数后成功。*

## 副作用工具必须幂等

模型可能会重试，网络可能会超时，工作流可能会从断点续跑。任何一次重试，都可能让"发退款""发邮件""删文件"这类副作用执行第二遍。

靠提示词写"不要重复调用"没有用。模型看不见上一次调用的完整历史，也不该为这个负责。正确的位置在工具层：每个有副作用的工具都接收一个幂等键，同一个键无论来多少次，只产生一次效果，后续调用返回第一次的结果。

幂等键怎么生成也有讲究。用"工单号 + 动作"拼一个稳定的键，比如 ticket-1:refund:A1008，重试、断点恢复、重规划都复用同一个键；每次调用现场随机生成一个新键，等于没有幂等。键要和请求一起持久化，进程重启后还能找回来。

幂等检查要放在工具最前面，先查键、再校验参数、再调下游。这样即使第一次请求已经成功、只是响应丢了，重试也会直接拿回原来的结果，不会多退一笔。

![幂等键与重复退款](images/02-tool-design/fig-4.png)

*图 4：同一个幂等键重试三次只产生一笔退款；每次换新键，三次调用就产生三笔。*

## 只读与写分开，权限跟着工具走

工具清单里最好把只读工具和写工具分开命名，也分开授权。查订单、查物流、查政策是只读的，可以随便调；退款、发信、改地址是写入的，需要更严的校验和审批。

这样做有两个好处。模型在规划时能清楚看到哪些动作会改变世界，哪些只是看看；宿主系统也能按角色给工具集做收窄，比如给"一线客服 Agent"只开放查询和小额退款，给"主管 Agent"开放超额审批，而不是一套工具全给所有人。

写工具还需要一个确认层。小额退款可以自动执行，金额超过阈值的退款应该要求人工确认，确认由代码拦截，不靠模型自觉。这一层的具体做法在第四篇讲安全时会展开。

## 一个可跑的对照

下面这段代码把上面两件事放进同一个退款工具里：错误提示是否可操作，以及幂等键是否生效。订单数据是模拟的，模型用几条规则代替，不需要 API Key。

```python
import re

ORDERS = {"A1008": {"amount": 129, "status": "delivered"}}
LEDGER = []
SEEN = {}


def reset():
    ORDERS["A1008"] = {"amount": 129, "status": "delivered"}
    LEDGER.clear()
    SEEN.clear()


def refund_order(order_id, amount, idempotency_key, style="good"):
    # 幂等检查放在最前面：同一请求重试多少次都只产生一笔
    if idempotency_key in SEEN:
        return {"ok": True, "refund_id": SEEN[idempotency_key], "duplicate": True}
    if not re.fullmatch(r"A\d{4}", order_id):
        if style == "bad":
            return {"ok": False, "error": "500 Internal Server Error"}
        return {"ok": False, "error": "INVALID_ORDER_ID",
                "hint": "订单号应为 A 加 4 位数字，例如 A1008", "retryable": False}
    order = ORDERS.get(order_id)
    if order is None:
        return {"ok": False, "error": "ORDER_NOT_FOUND",
                "hint": "确认订单号是否存在", "retryable": False}
    if amount != order["amount"]:
        return {"ok": False, "error": "AMOUNT_MISMATCH",
                "hint": f"amount 必须等于订单实付金额 {order['amount']}", "retryable": False}
    rid = f"R{len(LEDGER) + 1:04d}"
    SEEN[idempotency_key] = rid
    LEDGER.append({"order_id": order_id, "amount": amount, "key": idempotency_key})
    return {"ok": True, "refund_id": rid}


def fake_model_call(style):
    args = {"order_id": "A10O8", "amount": 129, "idempotency_key": "ticket-1"}
    last = None
    for attempt in range(1, 4):
        last = refund_order(**args, style=style)
        if last["ok"]:
            return attempt, last
        if "4 位数字" in last.get("hint", ""):
            args["order_id"] = "A1008"
    return 3, last


if __name__ == "__main__":
    reset()
    _, r = fake_model_call("bad")
    print(f"坏错误：重试 3 次后放弃，最后返回 {r['error']}")

    reset()
    n, r = fake_model_call("good")
    print(f"好错误：第 {n} 次调用修正参数，退款成功 {r['refund_id']}")

    reset()
    for _ in range(3):
        refund_order("A1008", 129, "ticket-1")
    print(f"同一幂等键重试 3 次：退款 {len(LEDGER)} 笔")

    reset()
    for i in range(3):
        refund_order("A1008", 129, f"ticket-{i + 1}")
    print(f"每次换新键重试 3 次：退款 {len(LEDGER)} 笔")
```

输出：

```
坏错误：重试 3 次后放弃，最后返回 500 Internal Server Error
好错误：第 2 次调用修正参数，退款成功 R0001
同一幂等键重试 3 次：退款 1 笔
每次换新键重试 3 次：退款 3 笔
```

坏错误的版本里，模型把订单号抄成了 A10O8（字母 O 代替数字 0），拿到的只有一个 500，于是原样重试到放弃。好错误的版本把"订单号应为 A 加 4 位数字"直接写进了提示，模型第二次调用就改对了。

幂等的对照更直白。同一把键 ticket-1 调三次，账本上只有一笔；每次都换一把新键，账本上就躺了三笔。模型在两种情况下做的事情一模一样，区别只在工具接口有没有替它兜底。

要说明的是，这段代码里的"模型"是规则模拟的。真实模型看到提示后也不保证一定改对，但把提示写清楚，能让它少猜一次；而幂等键不依赖模型是否聪明，它是工具层必须保证的。

## 收尾

工具接口是模型和真实世界之间唯一的那道门。模型看不到代码，也看不到数据库，它只能看到你递过去的那段描述和每次调用返回的那段文字。

描述里写清何时用、何时别用、参数从哪来、返回什么；报错时给出能照着改的下一步；有副作用的工具用幂等键兜底；只读和写分开授权。这些工作听起来像 API 设计的基本功，只是在 Agent 这里，接口的读者从程序员换成了模型，写清楚的价值被放大了很多。

下一篇换个问题：当一个任务复杂到单个 Agent 的上下文装不下，或者需要几种不同权限时，要不要拆成多个 Agent，拆了又要多付什么账。[《单 Agent 还是多 Agent：拆开算一笔账》](03-single-vs-multi-agent.md)。

## 参考文献

1. Schick, T., Dwivedi-Yu, J., Dessì, R., Raileanu, R., Lomeli, M., Zettlemoyer, L., Cancedda, N., & Scialom, T. (2023). *Toolformer: Language Models Can Teach Themselves to Use Tools*. NeurIPS 2023. arXiv:2302.04761. https://arxiv.org/abs/2302.04761
2. Patil, S. G., Zhang, T., Wang, X., & Gonzalez, J. E. (2023). *Gorilla: Large Language Model Connected with Massive APIs*. arXiv:2305.15334. https://arxiv.org/abs/2305.15334
3. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). *ReAct: Synergizing Reasoning and Acting in Language Models*. ICLR 2023. arXiv:2210.03629. https://arxiv.org/abs/2210.03629
4. Qin, Y., Liang, S., Ye, Y., Zhu, K., Yan, L., Lu, Y., et al. (2023). *ToolLLM: Facilitating Large Language Models to Master 16000+ Real-world APIs*. arXiv:2307.16789. https://arxiv.org/abs/2307.16789
5. Yao, S., Shinn, N., Razavi, P., & Narasimhan, K. (2024). *τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains*. arXiv:2406.12045. https://arxiv.org/abs/2406.12045
6. Anthropic (2024). *Building effective agents*. https://www.anthropic.com/engineering/building-effective-agents
