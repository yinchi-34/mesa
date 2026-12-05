# 架构图生成与维护规范

本文档定义 `workbench` 内所有架构图的统一工具、源文件结构、生成与验收命令以及四步检查流程。

## 1. 工具与版本锁定

- **统一工具**：所有架构图的创建、重绘与更新均遵循 `diagram-design`（https://github.com/cathrynlavery/diagram-design）对应图型规范（当前采用 `Architecture` 图型）。
- **版本固定**：上游工具仓库、版本号（`2.6.192`）、提交哈希（`8a6398c954b61fd98e0a7cfbd4f384ec10e1b7d6`）及本地预览模板 `docs/diagrams/template.html` 的 `SHA-256` 校验值统一锁定于 [style.toml](style.toml)。
- **零外部运行时依赖**：生成与静态检查脚本 [diagrams.py](../../scripts/diagrams.py) 仅使用 Python 3.11+ 标准库；字体源设为 `system` 并内置简体中文回退字体栈，确保离线环境、GitHub 文档渲染与 CI 表现一致。

## 2. 源文件与版本管理边界

下列源文件、生成脚本与最终 `SVG` 一并纳入 Git 版本管理：

| 路径 | 角色 | 说明 |
|------|------|------|
| `docs/diagrams/style.toml` | 样式与预算配置 | 锁定工具与模板版本，定义语义配色、中文字体栈、字号下限与 `4px` 栅格预算。 |
| `docs/diagrams/template.html` | 固定预览模板 | 自包含 `HTML` 预览壳模板，供本地浏览器预览与 `PNG` 光栅化验收使用。 |
| `docs/diagrams/<图名>.toml` | 组件与关系清单 | 机器可读的架构图唯一事实源，组件使用稳定 ID，关系显式记录源、目标与方向。 |
| `scripts/diagrams.py` | 生成与检查脚本 | 负责从清单生成 `SVG`、导出预览 `HTML` / 验收 `PNG`，并执行四步检查。 |
| `docs/diagrams/<图名>.svg` | 唯一入库图产物 | 由脚本确定性生成的独立 `SVG`，供 Markdown 文档引用，**严禁直接手改**。 |

`HTML` 预览文件与 `PNG` 验收截图仅输出至临时目录供审阅验收，不提交至仓库。

## 3. 生成、预览与验收命令

在仓库根目录执行：

```bash
# 1. 修改 .toml 源文件后重新生成全部 SVG
python scripts/diagrams.py build

# 2. 生成自包含 HTML 供浏览器预览
python scripts/diagrams.py preview --out-dir /tmp/workbench-diagrams

# 3. 通过 Playwright Chromium 导出 PNG 供目视验收（默认 2x 缩放）
python scripts/diagrams.py render --out-dir /tmp/workbench-diagrams --scale 2

# 4. 执行完整四步检查（CI 默认运行；加 --render always 强制要求浏览器实测）
python scripts/diagrams.py check
```

## 4. 四步检查流程与验收标准

`python scripts/diagrams.py check` 按固定顺序依次执行以下四项检查：

1. **清单与版本完整性检查**：校验工具提交哈希与模板 `SHA-256` 未漂移；校验区域、组件、关系的稳定 ID 唯一性；校验焦点数量（`focal <= 2`）与复杂度预算；校验每条关系的 `source`、`target`、`direction` 合法且无孤立组件；对绑定文档（`doc_ref`）核对组件集合与必经闭环链路。
2. **生成产物同步性检查**：在内存中重新编译 `SVG` 并与已提交的 `.svg` 逐字节比对，拦截手改 `SVG` 或漏跑构建的情况；同时确认文档已引用生成的 `.svg` 而非内联 `Mermaid` 代码块。
3. **几何布局与中文可读性检查**：
   - **栅格与边界**：`viewBox`、区域与节点对齐 `4px` 栅格，不超出画布安全边距，节点与区域互不重叠。
   - **文字裁切**：按逐字符宽度预算（中文全角 `1.0em`、无衬线西文 `0.60em`、等宽西文 `0.62em`）核验所有标题、副标题、角标与连线标签均容纳于各自容器内。
   - **标题穿线**：严格固定绘制层级（背景 → 区域与左栏标题 → 连线 → 白底标签遮罩 → 节点 → 底部图例），确保任何标题或标签遮罩均不跨越区域边框、节点边框或连线，且连线标签遮罩与自身连线保持 `6–12px` 间隙。
   - **连线交叉与箭头方向**：所有连线必须正交，禁止未声明的线段交叉、平行重叠或穿过非端点组件；同边多端口间距不小于 `12px`；逐条核验起点正交向外离开源节点、终点箭头正交向内指向目标节点。
   - **中文可读性**：所有含中文字符的文本字号不低于 `12px`，禁用等宽字体排中文，禁用过宽字距。
4. **实际渲染效果检查**：当环境具备 `Playwright` 与无头 `Chromium` 时，加载预览 `HTML` 调用浏览器 `SVG DOM getBBox()` 实测每个文本节点的真实渲染像素包围盒，验证无实际裁切或重叠；若运行环境（如精简 CI 容器）未安装浏览器，脚本明确输出 `[SKIP]` 说明该项未执行。

交付前须在具备浏览器的环境中导出 `PNG` 完成人工目视与架构语义验收，并在提交或 PR 说明中如实记录已执行与未执行的检查项。
