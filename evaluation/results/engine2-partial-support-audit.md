# Seven partially supported claims from the frozen final run

Each section reproduces the saved verifier output and its attached source text. Review is limited to the attached quotes.

## 5. Early-Exit Graph Neural Networks

The supplied passages establish no single principal result with a stated comparator, metric, and magnitude; they characterize EEGNNs as achieving competitive results and favorable accuracy–efficiency trade-offs, without quantifying the magnitude.

**Uncovered.** Page 1 supports competitive results and the favorable trade-off. That single quote does not establish that the entire input lacked a quantified comparator.

**Page 1**

> smoothing, over-squashing or more generally van-
> ishing gradients prevent these model to properly
> learn, remains largely unexplored. To address this,
> we introduce Symmetric-Anti-Symmetric GNNs
> (SAS-GNN), whose symmetry-based inductive bi-
> ases yield stable intermediate representations that
> support safe early exits. Building on this back-
> bone, we propose Early-Exit GNNs (EEGNNs),
> which attach confidence-aware exit neural heads
> which are trainable end-to-end based on the task
> objective, enabling on-the-fly termination at node
> or graph level. Experiments show that EEGNNs
> learn task-driven exit strategies, while achieving
> competitive results on heterophilic graphs and
> long-range tasks. Even when not outperform-
> ing the strongest baselines, EEGNNs consistently
> deliver favorable accuracy–efficiency trade-offs
> thanks to their adaptive and parameter-efficient
> design. We plan to release the code to reproduce
> our experiments.

## 7. QuickNets: Saving Training and Preventing Overconfidence in Early-Exit Neural Architectures

Compared with standard end-to-end networks trained using backpropagation, QuickNets reduced inference cost by 1.11× on MNIST and 1.14× on Fashion-MNIST, and training cost by 1.4× and 1.55×, respectively; on CIFAR-10, inference speed increased by more than 2× and training cost by 1.58×, but accuracy was reduced. Slightly improved performance was reported on MNIST and Fashion-MNIST.

**Uncovered.** Page 6 calls 1.11x and 1.14x inference speedups. The claim recasts them as inference-cost reductions. The source also says training cost was reduced 1.58x on CIFAR-10, while the exact verified wording leaves the direction of that cost change ambiguous.

**Page 6**

> We compare the performance of QuickNets to standard end-to-end networks trained using backpropagation. We also
> measure the average cost of inference and training for each network. The results are summarized in 1. Using QuickNets,
> we are able to speed up inference for MNIST and Fashion-MNIST by 1.11x and 1.14x. In addition the cost of training is
> reduced by 1.4x and 1.55x respectively. We note that on MNIST and FASHION-MNIST the performance of QuickNet
> is improved sightly. We hypothesize that this might be due to the reduction in over-thinking Kaya et al. (2019).

**Page 6**

> For CIFAR-10, the speed-up during training and testing is more apparent. We are able to increase the inference speed
> by more than 2x and the training cost by 1.58x. However, due to the block-wise training approach, QuickNet have a
> reduced accuracy.

## 9. AEBNAS: Strengthening Exit Branches in Early-Exit Networks through Hardware-Aware Neural Architecture Search

On CIFAR-10, at a similar average MAC level, AEBNAS achieved 74.64% accuracy with 2.47 million MACs—6.86 percentage points higher than EDANAS and 1.99 points higher than NACHOS; at 16.7 million MACs it reached 84.42% accuracy. (The paper also reports higher accuracy with the same or lower average MACs than state-of-the-art approaches across CIFAR-10, CIFAR-100, and SVHN.)

**Uncovered.** The quote reports 6.86% and 1.99% higher accuracy. It does not establish the exact interpretation as percentage-point gains.

**Page 5**

> For CIFAR-10 dataset, we report results targeting two
> average MACs budgets: 2 million and 17 million. AEBNAS de-
> signed early-exit models with 2.47 million MACs achieving
> 74.64% accuracy. Compared to EDANAS and NACHOS at
> a similar MACs level, AEBNAS achieved significantly higher
> accuracy —6.86% higher than EDANAS and 1.99% higher
> than NACHOS. When compared to manually designed archi-
> tectures, AEBNAS substantially reduced average number of
> MACs while achieving superior or comparable accuracy. At
> the higher target MACs, AEBNAS further improved accuracy,
> reaching 84.42% with only 16.7 million MACs.

**Page 1**

> Abstract—Early-exit networks are effective solutions for reduc-
> ing the overall energy consumption and latency of deep learning
> models by adjusting computation based on the complexity of
> input data. By incorporating intermediate exit branches into the
> architecture, they provide less computation for simpler samples,
> which is particularly beneficial for resource-constrained devices
> where energy consumption is crucial. However, designing early-
> exit networks is a challenging and time-consuming process due
> to the need to balance efficiency and performance. Recent works
> have utilized Neural Architecture Search (NAS) to design more ef-
> ficient early-exit networks, aiming to reduce average latency while
> improving model accuracy by determining the best positions and
> number of exit branches in the architecture. Another important
> factor affecting the efficiency and accuracy of early-exit networks
> is the depth and types of layers in the exit branches. In this
> paper, we use hardware-aware NAS to strengthen exit branches,
> considering both accuracy and efficiency during optimization.
> Our performance evaluation on the CIFAR-10, CIFAR-100, and
> SVHN datasets demonstrates that our proposed framework,
> which considers varying depths and layers for exit branches along
> with adaptive threshold tuning, designs early-exit networks that
> achieve higher accuracy with the same or lower average number
> of MACs compared to the state-of-the-art approaches.

## 15. ExitLUT: Boolean Early Exits for Efficient FPGA-Based Neural Network Inference

For ATHEENA-style CNN accelerators, ExitLUT reduces exit-decision LUT usage by 2.58× versus ATHEENA’s softmax exit path and eliminates decision-path DSP usage; after design-space exploration, it improves throughput by up to 4.08× over static fpgaConvNet and 1.82× over ATHEENA, while preserving accuracy and exit behavior. For LUT-based NNs, it achieves 1.41–1.89× average time-to-decision speedup over static NeuraLUT-Assemble designs, with under 1% LUT overhead.

**Uncovered.** Page 1 attaches preserved accuracy and exit behavior to replacing the softmax path. The claim also attaches that qualifier to throughput after design-space exploration. The quote separates the two findings.

**Page 1**

> Abstract—Early exit neural networks reduce average inference
> cost by terminating once sufficient confidence is reached. On FP-
> GAs, conventional confidence-based exits add arithmetic control
> paths poorly matched to LUT fabrics, consuming resources that
> could otherwise support the main datapath. We present ExitLUT,
> which replaces softmax-style exit decisions with learned Boolean
> functions mapped directly into FPGA LUTs. In our CNN evalu-
> ation, fpgaConvNet is the static spatial-dataflow baseline, while
> ATHEENA is its softmax-based early exit extension. ExitLUT
> reduces ATHEENA’s exit-decision LUT usage by 2.58× over
> the softmax path and eliminates decision-path DSP usage, while
> preserving accuracy and exit behavior. Rerunning design-space
> exploration reinvests these savings into the datapath, improv-
> ing throughput by up to 4.08× over fpgaConvNet and 1.82×
> over ATHEENA. For LUT-based NNs, embedded ExitLUT exits
> achieve 1.41–1.89× average time-to-decision speedup over static
> NeuraLUT-Assemble designs with under 1% LUT overhead.

## 16. NACHOS: Neural Architecture Search for Hardware Constrained Early Exit Neural Networks

Compared with state-of-the-art EENNs, NACHOS finds networks with a similar computational demand to EDANAS and similar accuracy on CINIC-10, while improving accuracy on CIFAR-10, SVHN, and Imagenette; the passage reports no numerical magnitude. It is also competitive with expert-designed models on CIFAR-10, CINIC-10, and Imagenette, but performs worse on SVHN. [09d5d428da7056bf6a04a6a10f8a2e86b6d50580257a5765cfe6e9331b563219]

**Uncovered.** The p. 11 quote ends at "it performs worse on". It does not identify the dataset as SVHN. The verifier explanation explicitly acknowledges this missing support while returning a supported verdict.

**Page 11**

> Comparing NACHOS with the other state-of-the-art EENNs
> we show that NACHOS is effective in selecting a competitive
> network in terms of best trade-off between the two objectives
> of the search. In particular, NACHOS is able to find an
> EENN with similar computational demand to EDANAS with
> similar accuracy on CINIC-10 while improving the accuracy
> on CIFAR-10, SVHN, and Imagenette. Moreover, NACHOS
> is competitive with the expert-designed models on CIFAR-
> 10, CINIC-10, and Imagenette while it performs worse on

## 17. Early-Exit Neural Networks with Nested Prediction Sets

The paper’s principal result is that its AVCS-based procedure yields nested estimates of predictive uncertainty across the exits of EENNs; no numerical magnitude or direct comparator is established in the supplied passages.

**Uncovered.** Page 2 supports nested uncertainty across exits. This citation alone does not establish the absence of a direct comparator or magnitude throughout the supplied material. The prompt also included a separate comparison of confidence-interval methods.

**Page 2**

> et al., 2023]. Importantly, AVCSs are guaranteed to have
> a non-increasing interval width [Howard et al., 2021] and
> are therefore nested by definition. Our main insight is that
> AVCSs can be applied (with assumptions) when only one
> data point is observed, as is the case when constructing
> the prediction set for a single test point. To achieve this
> for EENNs, we consider the model parameters (e.g., the
> output weights) to be ‘streaming’ across exits. We detail
> the approximations necessary to make AVCSs applicable
> for the sequential prediction setting of EENNs and provide
> bounds on the errors introduced by our approximations. In
> our experiments across various classification and regres-
> sion tasks, we demonstrate that our AVCS-based procedure
> yields nested estimates of predictive uncertainty across the
> exits of EENNs.

## 23. Zero Time Waste: Recycling Predictions in Early Exit Neural Networks

ZTW achieves a significantly better accuracy-versus-inference-time trade-off than other recently proposed early-exit methods; the supplied passages do not establish a single quantitative magnitude for this principal result.

**Uncovered.** Page 1 supports the qualitative accuracy/inference-time trade-off. It cannot establish the absence of a quantitative result in the full prompt, which included a p. 9 context chunk giving an accuracy move and an error reduction without the full comparison in that chunk.

**Page 1**

> The problem of reducing processing time of large deep learning models is a fun-
> damental challenge in many real-world applications. Early exit methods strive
> towards this goal by attaching additional Internal Classiﬁers (ICs) to intermediate
> layers of a neural network. ICs can quickly return predictions for easy examples
> and, as a result, reduce the average inference time of the whole model. However,
> if a particular IC does not decide to return an answer early, its predictions are
> discarded, with its computations effectively being wasted. To solve this issue, we
> introduce Zero Time Waste (ZTW), a novel approach in which each IC reuses
> predictions returned by its predecessors by (1) adding direct connections between
> ICs and (2) combining previous outputs in an ensemble-like manner. We conduct
> extensive experiments across various datasets and architectures to demonstrate that
> ZTW achieves a signiﬁcantly better accuracy vs. inference time trade-off than
> other recently proposed early exit methods.

