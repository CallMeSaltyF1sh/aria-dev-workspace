# Qwen3.8-27B 穿衣阶段识别：50 条测试录像的人工复核报告

## 1. 对比数据

本报告分析 Test 集中 P04、P06、P07、P08、P10 五位参与者的 **50 条录像**，其中可视条件（V）和仅触觉条件（NV）各 25 条。模型结果为 `Qwen/Qwen3.8-27B` 使用 Prompt `v4`、`coarse_p1` 流程生成的 `pred_qwen38_27b_v4_p1_test100`；人工参考为 `Annotation JSON File` 中相应录像的阶段时间轴。所有录像均按视频内容哈希匹配。

两套时间轴形成 **389 个阶段差异区间**，总计 **702.1 秒**。每段均有人工复核判定，且复核记录与当前时间轴一致。

| 人工复核判定 | 区间数 | 差异时长 |
| --- | ---: | ---: |
| VLM 标注更合理 | 91 | 244.5 s |
| 人工标注更合理 | 76 | 247.2 s |
| 可忽略 | 213 | 183.9 s |
| 不确定 | 7 | 18.9 s |
| 双方均有问题 | 2 | 7.6 s |
| **合计** | **389** | **702.1 s** |

## 2. 计分口径与指标

采用 **100 ms 时间网格**。平均准确率、Macro-F1、Cohen's κ、Edit score、F1@50 和边界平均绝对误差均先按录像计算，再对 50 条录像等权平均。Pooled accuracy 对全部有效时间点汇总。原始人工标注中的 `unclear` 和未标注时间不参与计分。

- **原始参考**：以原人工标注作为参考。
- **复核纠正**：在人工作出“VLM 更合理”判定的区间，以 VLM 标签作为该区间的参考；其他区间维持原人工标签。
- **可判定时间**：在复核纠正基础上，排除被判为“可忽略”或“不确定”的区间；“双方均有问题”的 2 段暂维持原人工标签。

| 指标 | 原始参考 | 复核纠正 | 可判定时间 |
| --- | ---: | ---: | ---: |
| **平均准确率** | **81.5%** | **88.6%** | **93.0%** |
| Pooled accuracy | 82.3% | 88.7% | 93.0% |
| **平均 Macro-F1** | **68.6%** | **81.7%** | **89.2%** |
| 平均 Cohen's κ | 0.725 | 0.831 | 0.896 |
| 平均 Edit score | 79.5% | 89.9% | 91.8% |
| 平均 F1@50 | 64.1% | 81.4% | 85.3% |
| 平均边界绝对误差 | 1.36 s | 0.86 s | 0.72 s |
| 有效 100 ms 时间点 | 38,214 | 38,230 | 36,439 |

| 条件 | 录像数 | 原始准确率 | 复核纠正准确率 | 可判定时间准确率 |
| --- | ---: | ---: | ---: | ---: |
| V | 25 | 79.2% | 87.4% | 91.7% |
| NV | 25 | 83.8% | 89.8% | 94.3% |

复核纠正和可判定时间两列是**基于人工事后判定重新计算的条件性指标**，并非模型重新运行的结果。可判定时间列还排除了部分时段，其计分分母与前两列不同。

## 3. 差异分布

| 复核分类 | 区间数 | 差异时长 | 其中人工标注更合理 |
| --- | ---: | ---: | ---: |
| 阶段边界时间差 | 237 | 186.7 s | 29 段，49.1 s |
| 阶段混淆 | 68 | 258.9 s | 27 段，119.7 s |
| 标注问题 | 62 | 176.7 s | 20 段，78.4 s |
| 视觉证据不足 | 12 | 57.1 s | 0 |
| 额外动作 | 1 | 21.8 s | 0 |
| 其他 | 9 | 0.9 s | 0 |
| **合计** | **389** | **702.1 s** | **76 段，247.2 s** |

在“人工标注更合理”的 76 段中，主要阶段差异如下。箭头表示**人工阶段 → VLM 阶段**。

| 阶段差异 | 区间数 | 时长 | 复核备注反映的主要情况 |
| --- | ---: | ---: | --- |
| **P5 调整 → P4 放置** | **16** | **79.7 s** | 衣服已经放到模型上，正在下拉、拉平或整理衣领；模型仍判为放置。 |
| **P5 调整 → P6 固定** | **13** | **65.8 s** | 已结束固定动作，或正在一般性整理衣服；模型仍判为处理闭合件。 |
| **P6 固定 → P5 调整** | **12** | **28.4 s** | 正在寻找、对齐或操作拉链、扣子、系带；模型判为调整。 |
| P2 获取 → P3 确认朝向 | 7 | 22.9 s | 刚取得衣服，尚未明显开始展开或辨认方向。 |
| P4 放置 → P3 确认朝向 | 9 | 16.3 s | 已开始将衣服放到模型上，模型仍判为整理朝向。 |
| P1 寻找模型 → P3 确认朝向 | 5 | 9.0 s | 在整理衣服期间短暂寻找模型位置。 |
| P1 寻找模型 → P4 放置 | 2 | 7.3 s | 先伸手确认模型位置，再开始放置衣服。 |

前三类 P4／P5／P6 相邻阶段差异合计 **41 段、173.9 秒**，占所有“人工标注更合理”差异时长的 **70.3%**。

## 4. Prompt 进一步优化建议

复核差异集中于相邻阶段的**起点和动作目的**。以下建议保留 `v4` 的核心边界：**P4 直到衣服在正确方向上完全覆盖双肩才结束**；仅在此之后，位置或衣领整理才进入 P5。新增规则用于明确进入 P4 的准备动作，以及固定动作中的辅助调整。

| 边界 | 对应复核结果 | 建议写入新 Prompt 的判定规则 | 排除情形 |
| --- | --- | --- | --- |
| **P3 → P4** | 人工 P4、模型 P3：9 段，16.3 s | 衣服方向已确定，穿戴者**拿着已定向的衣服朝模型走去，明显准备将它放到模型上**时进入 P4；不必等衣服接触模型。 | 仍在翻转、展开或辨认方向时属于 P3；仅有走动、没有可见的放置准备时不推断 P4。若是在主动摸索模型整体位置，则属于 P1。 |
| **P4 → P5** | 人工 P5、模型 P4：16 段，79.7 s | **保留原边界：衣服在正确方向上完全覆盖模型的双肩，P4 才结束。此后调整衣服位置或衣领属于 P5**，即使整体穿戴效果还在完善。 | 只覆盖一侧肩膀、仍在将衣服／袖子引向另一侧肩膀或手臂时仍属 P4；此时拉动或调整布料不提前算 P5。 |
| **P5 ↔ P6** | 人工 P5、模型 P6：13 段，65.8 s；人工 P6、模型 P5：12 段，28.4 s | 寻找、对齐或操作扣子、拉链、系带时进入 P6。**固定过程中，为完成当前或紧接着的闭合动作而进行的辅助调整仍属 P6**，如拉拢衣襟、调整插销、对齐扣眼或握住系带。 | 固定已完成或暂停，转而进行与闭合件无关的衣领、衣摆、袖子或整体位置整理，才进入 P5；不能仅因两次闭合动作之间有拉动就切成 P5。 |
| P2 → P3 | 人工 P2、模型 P3：7 段，22.9 s | 刚拿起并控制衣服仍属 P2；开始展开、翻转或摸索开口以确定方向时才进入 P3。`v4` 已基本包含此规则，建议在核验中重点检查。 | 不能仅凭衣服离开桌面就提前进入 P3。 |
| 短暂 P1 | 人工 P1、模型 P3/P4：7 段，16.3 s | 主动伸手寻找模型整体位置属于 P1；寻找完成并开始将衣服引向模型时才进入 P4。`v4` 已有定义，优先检查第二阶段搜索范围。 | 当前 `coarse_p1` 只在第一次放置前及其后约 2 秒搜索 P1，且不能覆盖草稿 P4；这类遗漏不能保证只靠 Prompt 解决。 |

对于 P2 的起点，仍需先统一人工规则：现有 `v4` 把主动寻找和伸手够衣服列为 P2，不要求接触；因此“未接触衣服”不能单独作为 P0 的依据。边界时间差共 237 段，其中 187 段被评为可忽略；粗分段通常至少间隔约 1 秒采一帧，细小边界误差不能期待仅靠修改文字消除。

**评估要求：**以下是候选阶段定义，尚未运行。应同步修订人工标注手册，对受影响时间轴建立新版本，再将 Prompt 另存为新版本；逐项在 Dev 数据上检查 P3/P4、P4/P5、P5/P6 混淆及总体指标。当前指标仍按原始 `v4` 预测与现有人工标注计算，不代表新规则已提升模型准确率。建议源于已查看的 Test50 差异，独立验证需使用新测试数据。

## 5. 建议更新的完整 Stage 1 阶段定义 Prompt

以下以 `v4` 的 `context`、`phases`、`guidance` 和 `render_coarse` 输出结构为底稿。**加粗处为相对于 `v4` 的新增或改写文字；加粗标记仅供审阅，实际调用前应删除。** `{garment}`、`{duration_s}`、`{n}`、`{step}` 是运行时变量。本节是候选版本，不覆盖历史 `v4`。

You are analysing an egocentric (first-person) video recording.
The camera wearer is dressing a mannequin with a {garment}. The wearer may have vision or may be blindfolded (no vision), so actions can be slow, exploratory, or require retries.
The full recording ({duration_s} s total) is shown as {n} frames in chronological order, sampled every {step} s. Each frame is preceded by its timestamp.

Dressing phases:

P0 No Task Action: no identifiable dressing-related action; pausing, waiting, or remaining inactive (e.g., before starting or after finishing). Brief pauses within an ongoing action do not create a P0 segment. P0 normally occurs only before the first dressing action or after the wearer has finished and withdrawn the hands; once dressing has started, the hands briefly dropping below the bottom of the view (e.g., while working on lower buttons, a zipper base, a hem or a belt) is not P0.
P1 Locate Mannequin: actively searching by hand for the mannequin's overall location (reaching out, feeling around, or first touching the mannequin to find where it is). P1 may occur at the start or mid-task (e.g., after picking up or orienting the garment, before placing it). P1 can be brief (2-3 s): reaching out with an empty hand, or while holding the garment, and touching the mannequin's torso, shoulders or neck to find where it stands before the garment is placed is P1. Simply looking toward the mannequin is not P1; feeling for a specific body part such as a shoulder while placing the garment is P4.
P2 Acquire Garment: searching for, reaching for, picking up, or initially grasping the garment from its resting place. P2 ends as soon as the garment is lifted and controlled in hand and the wearer begins unfolding, turning, shaking out, or tracing edges/openings (which is P3). Simply changing grip during another phase does not return to P2.
P3 Orient Garment: unfolding, turning, examining, shaking out, or reorienting the garment to identify its front, back, inside/outside, neckline, or sleeve openings before placing it onto the mannequin. Also includes taking the garment off or lifting it away from the mannequin to re-check or fix its orientation after a failed or backwards placement.
P4 Position Garment: locating specific placement areas on the mannequin (such as the shoulders or arms) and lifting, guiding, or pulling the garment onto the mannequin. **P4 also begins before contact when the garment is already oriented and the wearer carries it toward the mannequin with a clear, visible preparation to place it; walking alone is insufficient.** P4 continues while the garment covers only one shoulder or is still being fitted onto the second shoulder/arm, and ends only when the garment first **fully and** correctly covers both shoulders in the correct orientation.
P5 Adjust Garment: pulling down, smoothing wrinkles, straightening the collar/sleeves/hem, or repositioning the garment on the torso after both shoulders are already **fully and** correctly covered (e.g., pulling a T-shirt downward or smoothing a jacket or coat). **Once both shoulders are fully and correctly covered, further adjustment of the garment position or collar is P5, even if the wearer is still refining the fit.** Excludes locating or aligning closures to fasten them (which is P6). May be skipped or recur multiple times, including between fastening actions.
P6 Fasten Garment: securing garment closures—buttoning a shirt, zipping a jacket, tying a cardigan, or buckling/tying a coat belt. Includes searching by touch for and aligning the closure parts (zipper pin and box, button and buttonhole, tie strings, belt ends) in order to fasten them. **Adjustments that directly enable an ongoing fastening action, such as bringing the front panels together, positioning a zipper pin, aligning a button with its buttonhole, or holding a tie under tension, remain P6.** Garments without closures (such as a T-shirt) do not have P6.
unclear: the action cannot be reliably identified because the hands and garment are occluded or out of view, and the surrounding frames do not show which phase is ongoing.

Labelling guidance:

Judge each action strictly from what is visible in the frames, using surrounding frames to track how the hands and the {garment} are moving.
Key boundary rules:
- P1 vs P4: P1 is finding the mannequin as a whole by hand (can happen before P2 or after P2/P3); P4 is locating specific parts (such as the shoulders) to place the {garment}.
- P0 inside the task: Do not insert P0 between two dressing phases just because the hands are temporarily out of view or the head is tilted down. If the same dressing phase is visible before and after the gap, keep that phase through the gap.
- P2 vs P3: End P2 once the {garment} is picked up and hands begin unfolding, turning, or inspecting it for orientation (P3). Do not let P2 absorb orientation work.
**- P3 vs P4: Start P4 when orientation work has ended and the wearer carries the oriented {garment} toward the mannequin with clear, visible preparation to place it, even before contact. Continue P3 while the wearer is still unfolding, turning, or identifying its orientation; do not infer P4 from walking alone.**
- P4 vs P5 vs P6: P4 ends only when the {garment} first **fully and** correctly covers both shoulders in the right orientation. Once both shoulders are **fully and correctly** covered, pulling the {garment} down over the torso, **repositioning it, adjusting the collar,** straightening its front edges **or** hem, or smoothing it is P5, even if brief. **If the second shoulder is not yet fully covered, continue P4 even when the wearer pulls or adjusts the fabric.** Go directly from P4 to P6 only when the hands move straight to the closures without such adjustment.
- P5 vs P6: Searching for, aligning, or fumbling with buttons, buttonholes, zipper pin/slider, tie strings, or belt ends to fasten the {garment} is P6, not P5. **Keep P6 through fabric or panel adjustments that directly support the current fastening action, including between closures when those movements prepare the next closure. Switch to P5 when fastening has finished or paused and the hands smooth, pull down, or straighten the {garment} for general fit rather than to enable a closure.**
- Non-monotonic sequences & retries: Phases may be skipped, repeated, or reversed. In blindfolded trials, wearers often place the {garment} incorrectly and return from P4 or P5 back to P3 (to re-orient) or P4 (to reposition), or alternate between P6 and P5. Do not force a monotonic P0->P6 template.
- Use unclear only when the action cannot be seen or identified reliably, not simply because it is slow or unusual.

(Segment the full timeline from 0.0 s to {duration_s} s into contiguous phases using the criteria above. Allow genuine phase reversals, retries, and skipped phases whenever the visible action changes; only ignore momentary micro-pauses or minor grip shifts within an ongoing action. Adjacent segments must have different labels and cover [0.0, {duration_s}] without gaps.)

Return only a JSON object in this format:

```json
{"segments": [
  {"label": "P0" | "P1" | "P2" | "P3" | "P4" | "P5" | "P6" | "unclear",
    "start_s": <number>,
    "end_s": <number>,
    "reason": "<one short sentence summarizing the visible action in this segment>"}
]}
```

## 6. 结论

1. 以原始人工标注为参考，这 50 条录像的平均准确率为 **81.5%**、Macro-F1 为 **68.6%**。接受人工复核中“VLM 更合理”的 91 个区间后，分别为 **88.6%** 和 **81.7%**。在进一步排除“可忽略”和“不确定”区间的可判定时间上，分别为 **93.0%** 和 **89.2%**。
2. 剩余经复核仍认为人工更合理的差异，按时长主要集中在 **P4 放置、P5 调整和 P6 固定**之间。最突出的方向是模型将 P5 判为 P4（79.7 秒）或 P6（65.8 秒）；模型也会将闭合件准备或操作阶段 P6 判为 P5（28.4 秒）。
3. 分类中边界时间差的区间数最多，但阶段混淆的总时长最长。评价阶段识别时应同时报告**区间数量、持续时间和阶段方向**，以免大量短边界差异掩盖持续较长的动作混淆。
4. 本报告只覆盖已人工复核的 Test50 子集。复核后的条件性指标用于解释原始分数及人工参考的不确定性，不能作为冻结 Test100 的独立模型成绩。
