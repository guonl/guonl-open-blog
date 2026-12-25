# 从 V-JEPA 到 V-JEPA 2：视频表示怎么变成机器人动作

![封面：看懂视频，还要能动手](images/05-from-video-to-action/cover.png)

*2026-12-25 · JEPA 专题*

一段 16 帧的视频，以 30 帧每秒的速度只播半秒。

半秒里，桌上杯子的位置几乎没变，但每个像素都换了样子：光线在动，摄像机的轻微抖动让整幅画面平移，反光在杯壁上滑动。如果让模型预测下一帧的每个像素，它会花很多力气在这些与「接下来会发生什么」无关的细节上。

V-JEPA 的做法是把预测搬到表示空间：遮住视频里的一部分时空块，让模型根据剩下的部分，预测被遮住位置的表示。I-JEPA 在图片上验证过这条路，2024 年的 V-JEPA 把它搬到视频，训练数据是 200 万个视频，输出是冻结特征：ViT-H/16 在 Kinetics-400 上 81.9，Something-Something-v2 上 72.2，ImageNet-1k 上 77.9。

2025 年的 V-JEPA 2 往前走了两步。预训练数据从 200 万个视频扩到超过 100 万小时互联网视频，模型从 3 亿参数扩到 10 亿以上；然后，他们冻结这个什么动作都没见过的视频编码器，只用一个不到 62 小时的机器人视频数据集训练一个动作条件预测器，最后把这个「世界模型」放到两台从没见过的机械臂上，让它自己规划抓取和放置。

这一篇讲这两代模型之间发生了什么：视频表示怎么学出来，数据账怎么算，表示怎么被接上动作，以及这套东西的边界在哪里。

## V-JEPA：把 I-JEPA 搬到视频

V-JEPA 的目标函数和 I-JEPA 是同一套：视频切成时空块，遮住一部分，上下文编码器看可见的块，预测器输出被遮住位置的表示，目标编码器给出目标表示，两边在表示空间比距离。目标编码器是上下文编码器的 EMA，梯度不往目标端回传。

它的自我约束写得很清楚：不用文本，不用负样本，不做像素重建，不用预训练的图片编码器。

视频相比图片多了一个时间维度。V-JEPA 把视频切成 tubelet，每个 tubelet 是 2 帧、16×16 像素的一小块；一帧 256×256 的图变成 16×16 个空间位置，两帧一组，一个 16 帧的片段就是 8 × 16 × 16 = 2048 个 token。掩码在时空上一起撒，被遮住的可能是同一时刻的一些区域，也可能是某些时刻的整块区域。模型要预测的，是这些被遮住 token 的表示。

评估时编码器冻结，把输出特征拿去做下游任务。论文报告的结果是：ViT-H/16 在 Kinetics-400 上 81.9、Something-Something-v2 上 72.2、ImageNet-1k 上 77.9。Something-Something-v2 是一个考动作顺序的数据集，同一组物体，动作做反了答案就变；这个数据集上 72.2 分说明视频表示学到了运动信息，而不只是把每帧当静态图片处理。

视频自监督有一个老难题：外观特征和运动特征常常顾此失彼。只看单帧的方法在 ImageNet 这类外观任务上很强，到 Something-Something-v2 这种靠动作顺序区分的任务上就掉下来；只关注光流或者帧间差分的方法反过来。V-JEPA 论文的卖点之一，就是同一套冻结特征在两类任务上同时拿得出手：ImageNet-1k 77.9，Kinetics-400 81.9，Something-Something-v2 72.2。不需要为运动任务单独设计输入，也不用微调编码器。

![V-JEPA 处理视频](images/05-from-video-to-action/fig-1.png)

*图 1：V-JEPA 把视频切成 2 帧、16×16 像素的 tubelet，遮住一部分，在表示空间对齐预测；冻结特征直接用来评测。*

## 视频的 token 账

拿这套配置算一笔账：16 帧、256×256、tubelet 2×16×16。

```python
frames, t_patch, size, p = 16, 2, 256, 16
tokens_per_clip = (frames // t_patch) * (size // p) ** 2
print("一个 16 帧片段的 token 数", tokens_per_clip)
clips_per_hour = 30 * 3600 / frames
tokens_per_hour = clips_per_hour * tokens_per_clip
print("每小时 token 数", round(tokens_per_hour / 1e6, 1), "M")
print("100 万小时", round(tokens_per_hour * 1e6 / 1e12, 1), "T")
print("62 小时", round(tokens_per_hour * 62 / 1e9, 2), "B")
print("占比", round(62 / 1e6 * 100, 4), "%")
```

输出：

```
一个 16 帧片段的 token 数 2048
每小时 token 数 13.8 M
100 万小时 13.8 T
62 小时 0.86 B
占比 0.0062 %
```

按 30 帧每秒连续取样，一小时 13.8M 个 token，100 万小时是 13.8 万亿个 token，和语言模型说的「万亿 token 级」是同一个量级。62 小时的机器人视频只有 0.86B 个 token，占预训练量的 0.0062%。

这个估算有几处简化。V-JEPA 2 实际训练用了最长 64 帧的片段和 384 的输入分辨率，token 数会比我按 16 帧、256 算的高；而且训练数据里不是每一帧都等间隔采样，实际 token 数取决于采样策略。但它给出的比例是对的：机器人数据在预训练数据里只占万分之一不到，这个比例是后面「少量交互数据就够」的关键。

![数据账](images/05-from-video-to-action/fig-2.png)

*图 2：视频的 token 账。按 16 帧、256×256、2×16×16 的 tubelet 估算，100 万小时约 13.8 万亿 token，62 小时机器人视频约 0.86B，占 0.0062%。*

## V-JEPA 2：四个变量一起放大

V-JEPA 2 的预训练和 V-JEPA 是同一个目标，变化在规模。论文把这次扩展拆成四个变量。

数据：从 200 万个视频扩到 2200 万个视频，总时长超过 100 万小时。数据来源包括 SSv2、Kinetics、Howto100M、YT-Temporal-1B 和 ImageNet 图片，并对 YT1B 做了检索式筛选，去掉卡通、剪贴画一类的低质内容。

模型：编码器从 3 亿参数的 ViT-L 换成 10 亿以上参数的 ViT-g/16。

训练：从 9 万次迭代拉到 25.2 万次迭代，学习率调度换成了预热、恒定、衰减三段。

输入：从 16 帧、256 输入，扩展到最长 64 帧、384 输入，并且在训练后段采用渐进分辨率，先在低分辨率训大部分步数，再提分辨率收尾。

这四个变量各自的贡献，论文给的是：数据从 200 万到 2200 万加 1.0 分，模型从 3 亿到 10 亿加 1.5 分，训练从 90K 到 252K 步加 0.8 分，输入从 256 提到 384 并把帧数从 16 提到 64 再加 0.7 分，累计比基线高 4.0 分。这组消融在 6 项分类任务的平均准确率上算，ViT-g 在 384 输入下平均 88.2。

评测协议值得单独说：冻结编码器，在它的表示上训练一个 4 层的注意力探针（attentive probe），再输出类别。和 I-JEPA 用平均池化加线性层不同，视频任务需要知道「哪个时空位置发生了什么」，注意力探针能在特征上做位置和时间的加权，比平均池化更合适。

结果上，V-JEPA 2 在 Something-Something-v2 上 77.3 top-1，比 V-JEPA 的 72.2 高了 5.1 分。Epic-Kitchens-100 上的动作预告任务拿到 39.7 recall-at-5，比之前最强的任务专用模型高 44%（相对提升）；论文还提了一句，300M 参数的 V-JEPA 2 在这个任务上就已经超过了当时 8B 参数的 PlausiVL。换个说法：不是参数量堆出来的优势，而是「先在视频上学表示，再做动作预告」这个顺序本身带来的。

![V-JEPA 2 的数字](images/05-from-video-to-action/fig-3.png)

*图 3：V-JEPA 2 的关键结果。冻结编码器加 4 层注意力探针；与语言模型对齐后做视频问答，8B 规模下 PerceptionTest 84.0、TempCompass 76.9。*

## 接上语言模型

V-JEPA 2 的预训练完全不用文本，但下游有需要文字输出的任务，比如视频问答。论文的做法是把 V-JEPA 2 的编码器和一个 8B 规模的语言模型对齐，训练时使用了 8850 万对图文、视频文本数据。

对齐之后，在几个需要物理世界理解和时间推理的基准上，8B 规模得到 PerceptionTest 84.0、TempCompass 76.9、MVP 44.5（配对准确率）、TemporalBench 36.7、TOMATO 40.3。论文的说法是，据其所知，这是第一次用「预训练时没有任何语言监督」的视频编码器去训练多模态大模型做视频问答，结果不输给用 CLIP、SigLIP 这类图文对齐编码器的方案。

这一步的意义在于证明表示本身带的信息够多。语言模型需要的不是视频的像素，而是「视频里有什么、在发生什么、随时间怎么变」的结构化信息；V-JEPA 2 在没有任何文本的情况下把这件事学到了可以对接语言模型的程度。

## 从表示到动作：V-JEPA 2-AC

前面几步都还是「看懂」：分类、动作预告、视频问答。真正让这个系列走到机器人上的是 V-JEPA 2-AC。

做法分两步。第一步，把 V-JEPA 2 的视频编码器冻结。第二步，在编码器输出之上训练一个新的动作条件预测器，输入是过去的表示和动作序列，输出是下一帧的表示。它是一个自回归的潜空间世界模型：给定一连串动作，它能在表示空间里「想象」这些动作会让画面变成什么样。

训练这个预测器只用了 Droid 数据集里不到 62 小时的无标签机器人视频。没有语言标注，没有任务标签，没有奖励，只有「第几帧、机械臂做了动作、下一帧长什么样」。

规划的做法是模型预测控制。给定一张目标图像作为目标，编码器把它编成目标表示；模型在表示空间里向前想象若干步，把想象出来的表示和目标表示之间的 L1 距离当作能量；用交叉熵方法（CEM）在动作序列上优化这个能量，采样、选优、再采样，选出这一段动作，执行，再重新规划。

论文报告，在单张 RTX 4090 上，V-JEPA 2-AC 每算一个动作约 16 秒，而作为对比的扩散式视频生成世界模型 Cosmos 每算一个动作要 4 分钟。速度的来源在于它只在表示空间预测，不生成像素。

这里的分工值得说清楚。动作条件预测器本身不直接输出动作，它回答的是「如果执行这串动作，未来的表示会变成什么」；动作是从优化里搜出来的：采样一批动作序列，用预测器想象每个序列的后果，挑出和目标表示最接近的，再在附近重新采样。策略网络（policy）是反过来的，直接从观测映射到动作，推理快，但需要大量带动作标签的示范，或者一个能反复试错的奖励环境。V-JEPA 2-AC 选了规划这条路，换来的是不需要奖励、不需要任务标注，代价是每个动作都要现场算一遍。

部署时，模型被放到两台位于不同实验室的 Franka 机械臂上，零样本执行抓取、把物体移到目标附近、以及抓取并放置。这里「零样本」的限定是：没有从这两台机械臂或者这两个实验室采集任何数据，没有针对任务训练，也没有奖励信号。任务有三张图引导：第一张是抓起来的姿态，第二张是物体接近目标位置，第三张是放好的位置，模型在时间上依次优化子目标。

![从表示到动作](images/05-from-video-to-action/fig-4.png)

*图 4：V-JEPA 2-AC 的流程与边界。冻结编码器加动作条件预测器，只用不到 62 小时无标签机器人视频训练；规划用 CEM 在表示空间搜动作序列，16 秒一个动作。*

## 边界在哪里

「世界模型」这个词容易被说大，这里需要把边界划清楚。

任务范围窄。抓取、移动、抓取放置，都是在桌面场景、机械臂、单目或单侧摄像头、已知抓取位附近的抓放技能。论文的对比里，不同物体、不同初始位姿、有杂物的环境都算难度提升，但它离「一条自然语言指令让机器人完成任何家务」还差很远。V-JEPA 2-AC 的目标目前是图像，不是语言；论文明确把「接上语言目标」列为后续工作。

对相机位置敏感。论文里专门分析了一件事：模型推断出的坐标轴会随相机位置变化，相机位置变化大时，下游任务的成功率会下降。这是单目、小数据训练出来的空间理解的典型短板。

规划代价仍然不低。「16 秒一个动作」比扩散模型快了一个数量级，但对实时控制来说还是慢。论文提出的加速方向是在世界模型里训练前馈策略，或者在 V-JEPA 2-AC 上做基于梯度的规划。

数据依赖的是「无标签视频」而不是「零数据」。62 小时仍然是从真实机器人上采集的交互数据，只是不需要人工标注和奖励。换一个机器人形态、换一个动作空间，这个预测器能不能迁移，论文没有回答。

## 收尾

从 I-JEPA 到 V-JEPA，再到 V-JEPA 2 和 V-JEPA 2-AC，这条线的主干只有一件事：在表示空间里预测下一步。

图片上，它省掉解码器；视频上，它把 2 帧 tubelet 的时空表示学出来，用冻结特征拿到 77.3 的 Something-Something-v2 和 39.7 的 Epic-Kitchens-100 recall-at-5；接上语言模型，8B 规模做到 PerceptionTest 84.0；接上动作，62 小时机器人视频让表示变成了可以规划的动作序列。

当然，这条线里每一步都有前提：目标编码器不能坍塌，评测要对齐协议，数据要够多，动作条件要和表示空间匹配。这些前提在别的路线里同样存在。

下一篇把三条路线放在一起：自回归、扩散、JEPA，各自在解决什么问题，代价是什么，以及在什么场景下应该选哪一条。

下一篇：[《自回归、扩散、JEPA：三条路线分别在解决什么问题》](06-three-routes.md)

## 参考文献

1. Bardes, A., Garrido, Q., Ponce, J., Chen, X., Rabbat, M., LeCun, Y., Assran, M., & Ballas, N. (2024). *Revisiting Feature Prediction for Learning Visual Representations from Video*. arXiv:2404.08471. https://arxiv.org/abs/2404.08471
2. Assran, M., Bardes, A., Fan, D., Garrido, Q., Howes, R., et al. (2025). *V-JEPA 2: Self-Supervised Video Models Enable Understanding, Prediction and Planning*. arXiv:2506.09985. https://arxiv.org/abs/2506.09985
3. Assran, M., Duval, Q., Misra, I., Bojanowski, P., Vincent, P., Rabbat, M., LeCun, Y., & Ballas, N. (2023). *Self-Supervised Learning from Images with a Joint-Embedding Predictive Architecture*. CVPR 2023. arXiv:2301.08243. https://arxiv.org/abs/2301.08243
4. LeCun, Y. (2022). *A Path Towards Autonomous Machine Intelligence*. OpenReview. https://openreview.net/forum?id=BZ5a1r-kVsf
5. Khazatsky, A., Pertsch, K., Nair, S., Balakrishna, A., Dasari, S., Karamcheti, S., et al. (2024). *DROID: A Large-Scale In-the-Wild Robot Manipulation Dataset*. arXiv:2403.12945. https://arxiv.org/abs/2403.12945
6. Goyal, R., Ebrahimi Kahou, S., Michalski, V., Materzynska, J., Westphal, S., Kim, H., et al. (2017). *The "Something Something" Video Database for Learning and Evaluating Visual Common Sense*. ICCV 2017. arXiv:1706.04261. https://arxiv.org/abs/1706.04261
7. Zellers, R., Lu, X., Hessel, J., Yu, Y., Park, J. S., Cao, J., et al. (2022). *MERLOT Reserve: Neural Script Knowledge through Vision and Language and Sound*. CVPR 2022. arXiv:2201.02639. https://arxiv.org/abs/2201.02639
8. Rubinstein, R. Y. (1997). *Simulation and the Monte Carlo Method* (2nd ed.). Wiley.
