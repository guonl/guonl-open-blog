# 表示为什么会坍塌：JEPA 的四条防坍塌路线

![封面：所有图片输出同一个向量](images/02-collapse/cover.png)

*2026-12-25 · JEPA 专题*

做过自监督实验的人大多见过这个场景。

你搭了一个双塔结构，同一张图做两次增强，分别送进两个编码器，损失函数是两边输出向量的均方误差。训练跑了十几个 epoch，loss 曲线漂亮地降到 0.001 以下，你准备去看下游指标。

一测，kNN 准确率 25%。四分类，和瞎猜一样。再看特征，所有图片的输出向量都挤在同一个方向上，两两余弦相似度 0.999 以上。

模型把损失降到了零，因为它学会了一个最省事的答案：不管输入是什么，都输出同一个常数。

这不是模型偷懒，是这个目标函数本身允许的退化解。这篇讲表示坍塌是什么、为什么会发生、四种拦住它的办法，以及 JEPA 在这件事上到底做了什么。

## 坍塌长什么样

坍塌（collapse）有两种常见形态，容易被混为一谈。

一种是方差坍塌。所有样本的表示都挤到一个点附近，每个维度的标准差接近 0。上面那个双塔实验就是这一类。损失确实很小，因为两边的输出都一样，表示里没有区分任何输入的信息。

另一种是维度坍塌。方差还在，每个维度都有一点波动，但样本实际上落在很低维的子空间里。比如 64 维向量，看单个维度标准差都正常，做主成分分析却发现 99% 的方差集中在前两个方向。这种情况下 kNN 可能还没完全失效，但对特征做线性探测、检索或聚类时，可用的信息量远少于维度名义上允诺的。

两种坍塌的共同点是：特征矩阵的「有效维度」下降了。方差坍塌掉的是整体尺度，维度坍塌掉的是方向数量。检测方法也要分开，后文会用一个可跑的例子说明。

![坍塌的三种状态](images/02-collapse/fig-1.png)

*图 1：健康表示、维度坍塌与方差坍塌。前两种看有效秩，第三种看每维标准差，只测一个指标会漏。*

## 为什么会坍塌：一个能写出式子的退化解

把损失写出来就清楚了。设两个编码器为 f 和 g，损失是

```
L = E[ || f(x_1) - g(x_2) ||² ]
```

其中 x_1 和 x_2 来自同一个样本的两个视图。取 f(x) = g(x) = c，c 是一个常向量，代入得 L = 0。这是全局最优解，而且不需要任何技巧就能达到。

问题在于目标函数只奖励「同一张图的两个视图靠拢」，没有要求「不同图片要分开」。只要所有输出都相同，靠拢就自动满足。对比学习用负样本补上了后一项要求，JEPA、BYOL、VICReg 这些不用负样本的方法，就必须用别的机制阻止模型滑向那个退化解。

这类方法统称联合嵌入学习（joint-embedding learning）。它们避碰的思路可以归成四条路线，分别作用在损失的不同位置上。

![四条防坍塌路线](images/02-collapse/fig-2.png)

*图 2：四条防坍塌路线的机制与代价。负样本把不同样本推开，非对称让两端不同步，统计约束直接正则化特征分布，分布约束调节教师输出的形状。*

## 路线一：负样本把不同样本推开

最直接的办法：既然同一样本的两个视图要靠近，那就同时要求不同样本的视图要远离。

SimCLR 的做法是拿同一个 batch 里的其他图片当负样本，用 NT-Xent 损失，正样本对的相似度做分子，所有负样本对的相似度做分母。MoCo 换了个思路，把过去 batch 的样本表示存进一个队列，队列里的旧向量充当负样本，另外用一个动量编码器更新队列里的表示。

这条路线的优点是效果确定，梯度直接告诉模型「什么该远」。代价也很直接。

第一是显存和计算。负样本要成规模才有用，SimCLR 依赖很大的 batch，MoCo 用一个队列把 batch 的需求摊到时间上，但每次前向要额外和队列里的成千上万个向量算相似度。

第二是假负样本。一个 batch 里如果有两只猫，它们会被当成负样本推开。模型学到的可能是「这两张不同的猫图不能太像」，这和我们要的语义空间有冲突。

第三是分布敏感。负样本采得太容易，模型很快就学会区分，收敛变慢；采得太难，又会把特征拉向局部结构。

## 路线二：非对称、慢目标和窄预测器

不用负样本的第一条路，是把两边结构做得不一样。

BYOL 的结构是：在线网络（online）包含编码器和预测器，目标网络（target）只包含编码器和投影头，没有预测器。目标网络的权重是在线网络权重的指数移动平均（EMA），不是通过梯度更新的。损失只回传到在线网络这一边。

这样一来，退化解 c 仍然存在，但模型很难走到那里。原因有三层：两边不同步，预测器只在线的一侧，梯度不回传给目标；EMA 让目标端动得慢，在线端追的是一个缓慢漂移的目标；预测器让在线端的输出空间和目标端的输出空间不必相同。

SimSiam 把这件事做得更极端：它连 EMA 目标网络都不要，同一个编码器加一个预测器，对两个视图的输出做 stop-gradient，然后算余弦相似度。它的结论是，stop-gradient 和预测器是防坍塌的关键，大的 batch 和动量编码器不是必需的。

I-JEPA 用的是同一类机制，但多了一个约束。

目标编码器是上下文编码器的 EMA，动量 tau 从 0.996 线性升到 1.0。tau = 0.996 时，按 ln2 / (1 - tau) 算，目标权重走完一半距离约 173 步；tau = 0.999 时约 693 步。也就是说，训练以前者速度更新，越往后越慢，最后目标编码器几乎冻结。

预测器是宽度 384、深度 6 的小型 ViT，而主干是宽度 1280、深度 32 的 ViT-H/14。窄预测器限制了「从上下文到目标」这条映射的容量。它逼模型把被遮住区域的信息编码进可见区域的表示里，而不是让预测器自己拟合一个恒等映射。

遮住大部分区域这一点也在起作用。上下文和目标是图像的两个不同部分，模型没法把「复制输入」当成正确答案。如果输入和输出是同一块像素，恒等映射可能就是最优解；遮住之后，预测器必须真的从上下文推断目标位置的表示。

![JEPA 的四根防坍塌杠杆](images/02-collapse/fig-3.png)

*图 3：JEPA 的防坍塌机制。EMA 慢目标、stop-gradient、窄预测器、掩码，四个杠杆一起把退化解挤出去。*

## 路线三：给特征统计量加约束

第三条路线不去改动结构，而是直接在损失里加上对特征分布的约束。

VICReg 把损失分成三项。不变性项让同一张图的两个视图表示靠近，用均方误差。方差项要求每个维度的标准差达到一个阈值 gamma，低于阈值就罚，通常取 gamma = 1。协方差项要求不同维度之间的协方差接近 0，用非对角元素的平方和。三项用系数加权，VICReg 默认的设置是 lambda = 25 对应方差项，mu = 25 对应协方差项，nu = 1 对应不变性项。

方差项从根上堵死了方差坍塌：标准差为 0 要被罚，而系数 25 让这个惩罚比不变性项大得多。协方差项堵的是维度坍塌里更隐蔽的一种：某些维度彼此复制。但它不管「8 维子空间」这种维度之间的关系——只要每个维度自己的方差够、两两相关性低，8 个维度里装 64 维的信息它也允许。所以 VICReg 解决的是方差坍塌与冗余，不保证有效秩等于维度数。

Barlow Twins 走的是同一条思路的另一侧。它计算两个视图特征之间的互相关矩阵，希望它接近单位矩阵：对角线元素拉到 1，对应每个维度有方差且视图一致；非对角元素拉到 0，对应不同维度不冗余。名字里的 redundancy reduction 就是这个意思。

这条路线的代价是统计估计。协方差矩阵或互相关矩阵有 d(d+1)/2 个独立元素，d = 2048 时约 210 万个。要用一个 batch 估出这些数，样本数不能太少，否则协方差项只是在拟合噪声。另外它多了一项超参数：方差阈值、协方差系数、两个视图的权重，都要调。

## 路线四：调节教师输出的分布

DINO 的做法又不一样。它是学生-教师结构，教师是学生的 EMA，损失是学生输出分布和教师输出分布在温度参数下的交叉熵。

它防坍塌靠两个操作。居中（centering）给教师的输出减去一个滑动平均，防止某个维度一直占主导。锐化（sharpening）用一个较低的温度，让教师输出变尖，防止输出均匀分布。居中防「一起塌到同一个维度」，锐化防「输出都是均匀分布」，两者互相牵制。

DINOv2 在这个基础上加了掩码图像建模的目标 iBOT，又加了 KoLeo 正则项，把特征空间的局部密度摊平。这条路线的代价是对温度、中心滑动平均的系数很敏感，参数一偏，要么塌、要么学不动。

## 一个可算的检测例子

说一个表示有没有坍塌，最直接的是同时量两个数：每个维度的平均标准差，和特征矩阵的有效秩。

有效秩的定义是把奇异值的平方归一化成概率 p_i，再算 exp(-Σ p_i log p_i)。它衡量的是「方差的能量分散在多少个方向上」。如果能量均匀分在 d 个方向上，有效秩约等于 d；如果能量集中在 1 个方向上，有效秩约等于 1。

下面这段代码构造三种特征，各 4096 个样本、64 维：

```python
import numpy as np

def effective_rank(f):
    s = np.linalg.svd(f - f.mean(0), compute_uv=False)
    p = s ** 2 / (s ** 2).sum()
    return float(np.exp(-(p * np.log(p + 1e-12)).sum()))

rng = np.random.default_rng(0)
n, d = 4096, 64
healthy = rng.normal(size=(n, d))
subspace = rng.normal(size=(n, 8)) @ rng.normal(size=(8, d))
subspace = subspace / subspace.std(0).mean()
collapsed = np.ones((n, d)) + 0.01 * rng.normal(size=(n, d))

for name, f in [("健康", healthy), ("维度坍塌", subspace), ("方差坍塌", collapsed)]:
    print(name, "mean_std", round(float(f.std(0).mean()), 3),
          "erank", round(effective_rank(f), 1))
```

输出的三行是：

```
健康      mean_std 1.001  erank 63.5
维度坍塌  mean_std 1.0    erank 7.4
方差坍塌  mean_std 0.01   erank 63.5
```

第三行值得多看一会儿。所有样本挤在常数 1 附近，方差只剩 0.01，本该是最严重的坍塌，有效秩却还是 63.5，因为残差噪声在各个方向上均匀分布，能量分布没有偏向任何方向。有效秩只看方向分布，不看整体幅度，只测它会漏掉方差坍塌。

反过来只测标准差也会漏掉维度坍塌：第二行的标准差是 1.0，看起来和健康特征一样，但有效秩只有 7.4，说明 64 维里真正在变的只有七八个方向。

所以检测坍塌至少要看两个数，标准差和有效秩，最好再加一项下游指标，比如 kNN 或线性探测的准确率。

![有效秩与标准差](images/02-collapse/fig-4.png)

*图 4：同一个演示的两项指标。有效秩抓住了维度坍塌，却漏掉了方差坍塌；两项一起看，三种状态才分得开。*

## JEPA 用的是哪条

回到 JEPA。它没有负样本，没有方差项、协方差项，也没有 DINO 那种居中和锐化，用的是路线二：非对称、慢目标、窄预测器，再加上掩码。

这四件事的分工可以这样看。EMA 和 stop-gradient 让两端的更新不同步，切断「把所有输出拉到同一个常数」的捷径。窄预测器限制在线一侧的表达能力，防止预测器自己学会任何映射。掩码让输入和输出变成图像的两个部分，恒等映射不再管用。

至于这套组合是否足够稳定，I-JEPA 论文的表述是训练中没有观察到表示坍塌，也没有使用额外的正则化。这是一个经验结论，不能推出「任何数据、任何超参数都不会塌」。tau 设得太小，目标端跟得太快，或者预测器改得很宽，防坍塌的约束都会变弱。

下一件事更有争议：JEPA 没有解码器，不还原像素，也不预测 token，它到底学到了什么？语言模型用整个输出层去预测下一个词的分布，这笔参数和算力花得值不值，下一笔账怎么算，下一篇接着算。

下一篇：[《LLM 猜下一个词，JEPA 预测向量：解码器到底值多少钱》](03-decoder-debate.md)

## 参考文献

1. LeCun, Y. (2022). *A Path Towards Autonomous Machine Intelligence*. OpenReview. https://openreview.net/forum?id=BZ5a1r-kVsf
2. Assran, M., Duval, Q., Misra, I., Bojanowski, P., Vincent, P., Rabbat, M., LeCun, Y., & Ballas, N. (2023). *Self-Supervised Learning from Images with a Joint-Embedding Predictive Architecture*. CVPR 2023. arXiv:2301.08243. https://arxiv.org/abs/2301.08243
3. Grill, J.-B., Strub, F., Altché, F., Tallec, C., Richemond, P. H., Buchatskaya, E., et al. (2020). *Bootstrap your own latent: A new approach to self-supervised learning*. NeurIPS 2020. arXiv:2006.07733. https://arxiv.org/abs/2006.07733
4. Chen, X., & He, K. (2021). *Exploring Simple Siamese Representation Learning*. CVPR 2021. arXiv:2011.10566. https://arxiv.org/abs/2011.10566
5. Bardes, A., Ponce, J., & LeCun, Y. (2022). *VICReg: Variance-Invariance-Covariance Regularization for Self-Supervised Learning*. ICLR 2022. arXiv:2105.04906. https://arxiv.org/abs/2105.04906
6. Zbontar, J., Jing, L., Misra, I., LeCun, Y., & Deny, S. (2021). *Barlow Twins: Self-Supervised Learning via Redundancy Reduction*. ICML 2021. arXiv:2103.03230. https://arxiv.org/abs/2103.03230
7. Caron, M., Touvron, H., Misra, I., Jégou, H., Mairal, J., Bojanowski, P., & Joulin, A. (2021). *Emerging Properties in Self-Supervised Vision Transformers*. ICCV 2021. arXiv:2104.14294. https://arxiv.org/abs/2104.14294
8. Chen, T., Kornblith, S., Norouzi, M., & Hinton, G. (2020). *A Simple Framework for Contrastive Learning of Visual Representations*. ICML 2020. arXiv:2002.05709. https://arxiv.org/abs/2002.05709
9. He, K., Fan, H., Wu, Y., Xie, S., & Girshick, R. (2020). *Momentum Contrast for Unsupervised Visual Representation Learning*. CVPR 2020. arXiv:1911.05722. https://arxiv.org/abs/1911.05722
10. Oquab, M., Darcet, T., Moutakanni, T., Vo, H., Szafraniec, M., Khalidov, V., et al. (2023). *DINOv2: Learning Robust Visual Features without Supervision*. arXiv:2304.07193. https://arxiv.org/abs/2304.07193
