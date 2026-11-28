# 二、语言层：Python

## 错误处理

- [ ] 是否有裸 `except:` 或 `except Exception: pass` 吞掉错误，或仅记录日志而未向上抛出
- [ ] 重新抛出时是否用 `raise ... from e` 保留原始原因

## 并发

- [ ] async 函数中是否调用了阻塞操作（同步 HTTP 客户端、同步数据库驱动、`time.sleep`、大文件读写），导致事件循环卡住
- [ ] `asyncio.create_task` 创建的任务是否保存引用并在结束时等待或取消，是否存在泄漏
- [ ] 是否吞掉了 `asyncio.CancelledError`（例如被宽泛的 `except Exception` 捕获后继续执行），导致取消无法传播
- [ ] 并发任务组中一个失败时，其他任务是取消还是继续，是否与需求一致（`asyncio.TaskGroup` 会取消其余任务，`gather(return_exceptions=True)` 不会）
- [ ] 多协程共享的可变状态是否加 `asyncio.Lock`；多进程部署时，进程内的锁与缓存是否失效

## 常见陷阱

- [ ] 可变对象作为参数默认值（`def f(x=[])`）
- [ ] 时间是否统一使用带时区的 UTC（`datetime.now(timezone.utc)`），而非无时区的 `datetime.utcnow()`
- [ ] 浮点数用于金额或计费（应使用 `Decimal` 或整数分）
- [ ] 类型标注与实际返回值不一致，未经类型检查工具检查
