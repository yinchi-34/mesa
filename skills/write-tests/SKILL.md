---
name: write-tests
description: 写测试时使用：给函数、模块或新功能补测试，修 bug 前写复现测试，把测试点变成表驱动测试。覆盖 Go（testing）、Python（pytest，含异步与 FastAPI）和前端（Vitest + Vue Test Utils）。
---

# 写测试（v2）

默认只覆盖本次改动涉及的代码；仓库根目录 AGENTS.md 里有测试约定时以它为准。测试点可以从 workbench 的 evals/checklists/ 里挑。

## 步骤

1. 读被测代码和已有测试，沿用仓库现有的测试风格和目录。
2. **先列测试点，再写代码**。按三类列出：
   - 正常：典型输入。
   - 边界：空、单元素、最大最小值、刚好在阈值上。
   - 异常：非法输入、错误返回、超时（涉及时）。
3. 把测试点写成表驱动测试，每个用例一个能看懂的名字。
4. 运行测试，确认通过；修 bug 时先确认新测试在修复前失败。
5. 报告：列出测试点、测试文件位置、运行命令和结果。

## Go

- 用标准库 `testing`，表驱动 + `t.Run`；不引入断言库，除非仓库已经在用。
- 测试文件与被测文件同目录，命名 `xxx_test.go`。
- 失败信息写清输入、期望、实际：`t.Errorf("f(%v) = %v, want %v", in, got, want)`。
- 需要时加 `t.Parallel()`；用 `t.TempDir()` 处理临时文件。

```go
func TestTwoSum(t *testing.T) {
	tests := []struct {
		name   string
		nums   []int
		target int
		want   []int
	}{
		{"基本", []int{2, 7, 11, 15}, 9, []int{0, 1}},
		{"负数", []int{-3, 4, 3, 90}, 0, []int{0, 2}},
		{"重复元素", []int{3, 3}, 6, []int{0, 1}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got := twoSum(tt.nums, tt.target)
			if !slices.Equal(got, tt.want) {
				t.Errorf("twoSum(%v, %d) = %v, want %v", tt.nums, tt.target, got, tt.want)
			}
		})
	}
}
```

## Python

- 用 pytest，`@pytest.mark.parametrize` 做表驱动，`ids=` 给用例命名。
- 异常用 `pytest.raises`；临时文件用 `tmp_path` fixture。
- 夹具放 conftest.py。conftest.py 与 tests/ 下的 fixtures 数据同样受测试保护，写好后执行者不能改，所以夹具里不要埋会随实现变化的细节。

### 异步与 FastAPI

- 异步测试用 pytest-asyncio（仓库在 pyproject.toml 设 `asyncio_mode = "auto"` 时可省略标记）；接口测试用 `httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")`，不起真实服务。仓库还没有这两个依赖时，在任务里列明，由用户同意后再加。
- 外部依赖（数据库会话、大模型客户端）用 `app.dependency_overrides` 替换，测试结束后清空，避免用例互相影响。
- 流式接口：用 `client.stream(...)` 加 `aiter_lines()` 读完整个响应，断言事件顺序与最终状态，不只断言第一块。
- 客户端断开：ASGITransport 难以模拟中途断开，直接测生成器：取一块后调用 `await agen.aclose()`，再断言上游 mock 收到了取消（或其关闭方法被调用），并对比前后的 `asyncio.all_tasks()`，确认没有残留任务。
- 超时：把超时阈值做成可注入的参数，测试里设成很小的值，不用 `asyncio.sleep` 硬等。

```python
@pytest.mark.parametrize(
    "payload, status",
    [({"name": "a"}, 201), ({"name": ""}, 422), ({}, 422)],
    ids=["正常", "名称为空", "缺少名称"],
)
async def test_create_prompt(client, payload, status):
    resp = await client.post("/prompts", json=payload)
    assert resp.status_code == status
```

## 前端（Vitest + Vue Test Utils）

- 测试文件与组件同目录，命名 `Xxx.spec.ts`；表驱动用 `it.each`，用例名写清场景。
- 组件用 `mount` 挂载，交互后 `await` 触发结果（`await wrapper.find("button").trigger("click")`，异步请求后加 `await flushPromises()`），断言渲染出的文本、发出的事件（`wrapper.emitted()`）或调用的接口，不断言内部变量。
- 网络请求用 `vi.stubGlobal("fetch", vi.fn())` 或模块 mock 替换；定时器用 `vi.useFakeTimers()`。每个用例结束恢复（`vi.restoreAllMocks()`、`vi.useRealTimers()`）。
- 不用快照作为唯一断言：快照文件受测试保护，写入后执行者无法更新，而快照往往随无关的样式改动失效。
- 流式解析：用 `new ReadableStream` 构造响应，故意把一个事件切在两个分块之间，验证解析器能拼接。
- jsdom 没有布局，元素位置、浮层定位、跨节点选区的真实效果写不成单元测试，列为端到端测试或手动验收项，并在报告中说明。

```ts
it.each([
  { input: "", error: "名称不能为空" },
  { input: "a".repeat(101), error: "名称最多 100 字" },
])("名称为 $input 时提示 $error", async ({ input, error }) => {
  const wrapper = mount(PromptForm);
  await wrapper.find("input").setValue(input);
  await wrapper.find("form").trigger("submit");
  expect(wrapper.text()).toContain(error);
});
```

## 输出格式

```
## 测试点
| 类别 | 用例 | 输入 | 期望 |

## 改动
- path/to/xxx_test.go：新增 N 个用例

## 运行结果
go test ./... 的实际输出（通过/失败）
```
