# 20 U校园页面 Agent

U校园（`*.unipus.cn`）视听说课程页的自动化约定。本文只记「页面怎么被驱动」，题型识别见
`packages/src/ucampus/web/page-agent.js` 与 `13-unipus-merge.md`。

## 1. 页面形态

| 页面 | 判定 | 说明 |
| --- | --- | --- |
| 课程目录 | `isCourseDetailPage()` | 有任务卡（`[class*='taskItemContainer']`），点开始会扫描未完成任务再进入 |
| 学习页 | 其余 | SPA，`#/course-v2:.../courseware/<id>/<id>/<id>` 路由，切板块**只改 hash** |
| 门户页 | `ucloud.unipus.cn` | Agent 直接 return，不参与自动化；后端选标签页时要跳过它 |

侧边目录是 `.pc-slider-menu-micro` 列表，**全课程一次渲染完**（12 个单元 × 9 节 ≈ 108 个节点），
当前节点带 `.pc-menu-activity`。节点文字在同名条目上会重复（每个单元都有 `Warming up`、
`Interview`），所以：

- 绝不能用「按文字找第几个」定位当前节点，同名条目会命中第 1 单元的旧节点，于是「下一节」
  跳回前面的单元；
- 命中判定优先用 `.pc-menu-activity`（只看节点自身或内部，不用 `closest`，否则整个单元
  的每一项都算 active）；
- 只有目录没有高亮时才退回面包屑，并且只在**滚动容器可视范围内**选同名条目。

## 2. 点击：不要相信坐标

`nativeClick()` 早期直接拿 `document.elementFromPoint(中心点)` 派发 mousedown/mouseup/click。
侧边目录的下半部分正好被悬浮面板压住（面板 `position:fixed` 在右下角、`z-index` 最大），
命中点落在 `.foc-hint` 这类面板节点上，事件派发给面板自己——目标页当然不会跳转，
而函数还返回 `true`，把 `element.click()` 兜底整个跳过。

现在的规则：

1. 只有命中点确实是目标元素或其后代时才按坐标派发；
2. 否则把同一套鼠标事件派发到**元素本身**（照样冒泡到 React 挂在父节点上的 `onClick`）；
3. 统一入口 `clickTarget()`：React 回调 → 元素级完整鼠标事件 → `element.click()`。

判据：点完之后 `currentStepKey()` 或 hash 必须变化，否则算“没进去”。

## 3. 进不去就跳过，不停止

一次运行只有两种正常结束：所有可进入的板块都做完，或用户点停止。

- 认不出的题型 / 提不出题干的页：日志记一行（`已跳过`），继续找下一节；
- 点不动的板块：记进本轮 `skippedElements`，用 `advanceSkipped()` 按目录顺序往后找下一个
  没被跳过的板块；连续 6 个都进不去才收尾；
- 设置项 `stop_on_unknown`（默认 **false**）打开时才退回“停下来等人看”。

## 4. 「开始」只有一种含义

点开始 = **从点按钮的这个标签页开始跑**：

- 目录页开始 → 先扫描未完成任务再进入；
- 学习页开始 → 从当前这一页往下做；
- 面板不再有第二个按钮形态（旧的“接管本页”已删除）；别的标签页在跑时，主界面的开始会
  停掉它们（`ModuleHost.start()` → `_halt_other_instances`），保证同一时刻只有一条流程。

后端向页面下发的 `start` 指令带 `run_id`，页面据此区分“新的一次开始”和“上一次停止后
残留的指令”——否则手动停止后的 5 分钟内，主界面点开始会被当成自动启动忽略。
