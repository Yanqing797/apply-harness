# Apply Harness

[English](README.md) · [架构](docs/ARCHITECTURE.md) · [合规边界](docs/ETHICS_AND_COMPLIANCE.md)

一个离线演示，展示个人填表辅助、逐岗人工确认与防重复提交。使用 Python 3.9 或 3.14，
在支持文件锁的本地 POSIX 文件系统运行。体验只需标准库和虚构页面，无需账号、网络、浏览器或模型。

## 五分钟体验

进入解压后的源码目录，先试算，再运行模拟。下面依次给出命令和两次输出。

~~~sh
python -B -m apply_harness demo --dry-run
python -B -m apply_harness demo
~~~

~~~text
mode=mock planned=3 dry_run=1
~~~

~~~text
mode=mock confirmed=1 handoff=1 unconfirmed=1
mock_submit_calls=2 replay_submit_calls=0 external_calls=0
~~~

试算只读。模拟在临时私有目录运行，批准仅对内置假页面有效。第一岗收到可核验的回执，
第二岗在提交前遇到登录墙，第三岗执行动作后断线。重新打开同一账本再次调度时，提交次数为零。
正常退出后清理临时数据。回执丢失会保留待核实锁，只能先查历史记录。外部服务能否恰好执行一次，
本地程序无法保证。

~~~mermaid
flowchart LR
    Jobs --> Policy --> Scheduler
    Scheduler <--> Ledger
    Scheduler --> Runner --> Proposal
    Proposal --> FieldGuard --> Browser
    Browser --> Review --> Human --> Intent
    Intent --> SubmitPort --> Evidence --> Ledger
    Browser -->|wall before intent| Handoff
    Ledger --> SafeEvent --> Notifier
~~~

## 如何接入

1. 实现 `ModelRunner.propose`，只返回允许的字段和本地引用。
2. 分别实现 `observe`、`fill`、`read_receipt`，按步骤交付最小权限。
3. 跑完契约与中断恢复测试，审核来源限制和固定工厂，再单独审查提交端口与可信人工确认界面。

首版只启用模拟工厂，无真实投递或无人值守入口。浏览器和模型骨架均返回 `unsupported`。
运行资料保存在源码目录之外。授权不明或遇到人机验证应立即暂停，禁止商业代投、批量滥投和绕过站点规则。
另见[测试与发布检查](CONTRIBUTING.md)和[安全报告](SECURITY.md)。
