# workbench 总架构

本文档定义 `workbench` 的系统定位、核心原则、总体架构与各组件职责边界。

## 定位与核心原则

- **定位**：跨项目 AI 编程规则源与经验闭环中枢，使不同业务仓库与不同 AI 助手遵守一致标准，并将反复出现的工程经验经筛选后沉淀回规则源。
- **边界**：跨仓库复用的规则、技能与检查沉淀于 `workbench`；仅属于单个项目的上下文留在该项目本地。
- **工具优先**：凡能由 linter、钩子或 CI 自动检查的约束，优先交由工具执行，不写入提示词。
- **人工把关**：所有进入 `main` 的规则变更均保留人工审核与合并闸门（HITL），防止未经筛选的经验污染规则源。

## 总架构图

闭环中流转的核心对象为**规则**（自上而下分发）与**经验**（自下而上沉淀）：

```mermaid
%%{init: {"theme": "base", "themeVariables": {"primaryColor": "#ffffff", "primaryBorderColor": "#111111", "primaryTextColor": "#111111", "lineColor": "#111111", "clusterBkg": "#ffffff", "clusterBorder": "#111111", "edgeLabelBackground": "#ffffff", "fontFamily": "Helvetica, Arial, sans-serif"}}}%%
flowchart TB
    subgraph Top["规则源与准入层"]
        direction LR
        Mesa["Mesa<br/>AGENTS.md 四层规则<br/>skills/ · CI workflows"]
        PR["GitHub PR<br/>CI + AI 预审<br/>人工合并"]
        PR --> Mesa
    end

    subgraph Mid["分发与孵化引擎层"]
        direction LR
        Sweetwater["Sweetwater<br/>规则下发<br/>纯 Python 标准库"]
        Cradle[("Cradle<br/>来源 · 指纹 · 层级<br/>云端数据库")]
        Forge["Forge<br/>引用计数 · 分代<br/>LFU 衰减 · 阈值 3"]
        Cradle <--> Forge
    end

    subgraph Bottom["业务仓库运行层"]
        direction LR
        Host["Host<br/>AGENTS.md<br/>skills · CI workflows<br/>版本记录 · 本地改动"]
        Pearl["Pearl<br/>Stop hook + Actions<br/>纠正 · CI 失败<br/>review · 自检"]
        Maze["Maze<br/>给信号定层<br/>定本地改动去向"]
        Host --> Pearl --> Maze
    end

    Mesa --> Sweetwater --> Host
    Maze --> Cradle
    Forge --> PR

    classDef default fill:#ffffff,stroke:#111111,stroke-width:1.2px,color:#111111
    style Top fill:#ffffff,stroke:#999999,stroke-width:1.2px,stroke-dasharray: 5 5
    style Mid fill:#ffffff,stroke:#999999,stroke-width:1.2px,stroke-dasharray: 5 5
    style Bottom fill:#ffffff,stroke:#999999,stroke-width:1.2px,stroke-dasharray: 5 5
```

- **规则下行（`Mesa → Sweetwater → Host`）**：由 `Mesa` 维护分层规则、通用技能与可复用 CI，经 `Sweetwater` 下发并持续升级至各业务仓库，同时保留版本记录与本地改动。
- **经验上行（`Host → Pearl → Maze → Cradle ↔ Forge → GitHub PR → Mesa`）**：由 `Pearl` 采集纠偏、CI 失败、评审与自检信号，`Maze` 定层、判定本地改动去向并归一化指纹后汇入云端 `Cradle`；`Forge` 依据引用计数、分代与 LFU 衰减筛选出达到阈值 3 的高频经验，发起 `GitHub PR`，经 CI、AI 预审与人工合并回流 `Mesa`。

## 组件职责

| 组件 | 所属层级 | 职责边界 |
|------|----------|----------|
| `Mesa` | 规则源与准入层 | 规则、技能与可复用 CI 的单一事实来源，维护四层 `AGENTS.md`（预留 `L4` 扩展口）。 |
| `Sweetwater` | 分发与孵化引擎层 | 规则下发与升级引擎，维护业务仓库版本记录，处理合并与本地偏离检测。 |
| `Host` | 业务仓库运行层 | 具体业务仓库，承载下发的规则、技能、CI、版本记录及项目本地改动。 |
| `Pearl` | 业务仓库运行层 | 多源信号采集器，通过 `Stop` hook 与 GitHub Actions 采集并脱敏四类信号。 |
| `Maze` | 业务仓库运行层 | 信号定层与本地改动去向路由器，负责归一化指纹，阻止单项目特例与偶发噪声入池。 |
| `Cradle` | 分发与孵化引擎层 | 候选经验云端数据库，记录来源、指纹与层级，隔离私有业务原始数据。 |
| `Forge` | 分发与孵化引擎层 | 淘汰与晋升引擎，执行去重引用计数、分代与 LFU 衰减，达到阈值 3 时自动发起 PR。 |
| `GitHub PR` | 规则源与准入层 | 规则准入闸门，依次执行确定性 CI、AI 预审与人工合并。 |
