<h1 align="center">Apply Harness · 校招网申辅助框架</h1>
<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a></p>
<p align="center">
  <img src="docs/assets/python.svg" alt="Python 3.9+">
  <a href="scripts/privacy_audit.py"><img src="docs/assets/privacy.svg" alt="Zero-PII Verified"></a>
  <a href="LICENSE"><img src="docs/assets/license.svg" alt="MIT License"></a>
  <br>
  Zero-PII 仅表示本版公开源码通过仓内规则扫描，详见<a href="scripts/privacy_audit.py">隐私审计脚本</a>。
</p>

![网申有变，回执为准。模型适应表单，提交决定留给本人。](docs/assets/hero-banner.svg)

企业官网调整了字段顺序，脚本还会填对吗？点击提交瞬间断线，这一岗还能再试一次吗？

Apply Harness 把「易变的界面交互」与「不可逆的提交安全」彻底拆开：**表单字段映射可交由模型提议，岗位身份、并发上限、逐岗授权与回执证据全部由本地确定性规则把关。** v0.1 为零第三方运行时依赖的离线模拟版本，用于完整验证策略、台账、意图落盘与回执核验闭环，不连接真实招聘网站。

**[打开四故障离线交互沙盒](docs/showcase/index.html)** · [架构与状态机设计](docs/ARCHITECTURE.md) · [合规与使用边界](docs/ETHICS_AND_COMPLIANCE.md) · [贡献与发布审计](CONTRIBUTING.md)

> 本地双击 `docs/showcase/index.html` 即可打开零外链单页交互沙盒（含四种高频故障双轨推演与脱敏运行看板）；在代码托管页直接点击该链接将显示源码。

---

## 一、产品边界与人机协作（AI 产品视角）

全自动“无人值守海投”在真实校招场景中存在三类不可接受的产品风险：同一企业多入口导致的志愿位误占、表单改版引发的错填错投、以及绕过登录/滑块触发的账号风控。
Apply Harness 明确采用 **Human-in-the-Loop（人机共驾）** 产品定位，遵循**「两头严管，中间放手」**：

| 真实招聘场景变化 | 传统固定脚本的典型故障 | Apply Harness 的产品与状态机处置 | 关键体验保障 |
| --- | --- | --- | --- |
| **同岗多入口 / 跟踪参数** | 换个链接再次投递，挤占志愿额度 | 规范化官网源并构建别名连通图，冲突时降级为仅预览（`preview` / `locked`） | 同岗零重复占用 |
| **表单改版 / 新增必填项** | 按固定位置写错字段并直接提交 | 模型仅提议允许字段的本地引用，未知控件停在 `stalled` 等待本人核对 | 杜绝错填错投 |
| **提交前登录墙 / 滑块验证** | 盲目重试、丢失已填内容或触发风控 | 保存最小字段清单进入 `handoff` 交还本人，绝不绕过验证；恢复前重新查重 | 合规零风控越界 |
| **提交动作后网络断线** | 超时自动重试，酿成高危双投事故 | 意图先落盘，断线立即锁定 `unconfirmed`，仅允许只读查证回执，严禁重投 | 断线零重复提交 |

### 为什么坚持「逐岗确认 + 并发为 1」？

- **责任归属清晰**：模型只承担“字段适配顾问”，看不到提交端口，也无权签发任何提交许可。
- **验证时点决定可否续跑**：动作前遇到验证可安全保存草稿并交接；一旦跨过不可逆动作边界，只能切换到只读回执核验，绝不凭“未收到响应”推断“未提交”。

---

## 二、合规审计、权限隔离与治理基线（科技部 / 金融级审计视角）

面向强合规与可审计场景，框架将安全约束直接固化在代码与发布门禁中，而非口头约定：

| 审计维度 | 工程落地机制 | 对应源码与核验入口 |
| --- | --- | --- |
| **最小权限与职责分离** | 模型输入仅含固定协议前缀与允许字段键名，不发送原始简历、附件或会话状态；提交许可 `OneUseGrant` 为纯内存、进程绑定、不可复制/反序列化且仅消耗一次 | [prompt_builder.py](apply_harness/prompt_builder.py) · [intent.py](apply_harness/intent.py) |
| **本地强一致台账与恢复** | 单写者文件锁、目录 `0700` / 文件 `0600` 权限校验、临时文件 `fsync` + 原子重命名、单日上限与冷静期；在执行动作前发布不可变 `submit_intent.json`，启动优先恢复孤儿意图 | [ledger.py](apply_harness/ledger.py) · [policy.py](apply_harness/policy.py) |
| **独立回执七元验真** | 仅采信经受信任边界读取的机读观察对象，严格校验来源域、类型、状态、岗位键、尝试号、动作摘要、900 秒时间窗及原始字节 SHA-256；缺证永不视同未提交 | [evidence.py](apply_harness/evidence.py) |
| **零外依与离线隐私发布** | 核心运行时 100% Python 3.9+ 标准库零第三方依赖；提供确定性 USTAR 归档校验与自动化隐私扫描，CI 覆盖 Python 3.9、3.11、3.14 及 `umask 022` / `077` 双权限矩阵 | [privacy_audit.py](scripts/privacy_audit.py) · [ci.yml](.github/workflows/ci.yml) |

---

## 三、系统架构与工程不变量（资深工程 / 架构视角）

### 入口查重，出口验收

![规则层核验官网域与台账，执行层填表，出口复核授权并机读留档](docs/assets/architecture.svg)

- **无锁纯函数规划 + 锁内二次校验**：[policy.py](apply_harness/policy.py) 在锁外计算候选队列与输入摘要，[ledger.py](apply_harness/ledger.py) 在单写锁内重新比对版本与资格后原子落盘预约与计数。
- **页面指纹绑定与失效机制**：[intent.py](apply_harness/intent.py) 的 `PreSubmitCheck` 将待提交页面内容指纹、岗位身份与动作绑定；在授权与执行之间若页面发生任何编辑或跳转，授权立即失效并回退。

### 验证出现在哪一步，决定能否续跑

![动作前保存草稿并交接，动作后只读核验](docs/assets/lifecycle-state.svg)

- 完整 14 态生命周期定义与边界说明见 [ARCHITECTURE.md](docs/ARCHITECTURE.md)。
- 本地锁可以可靠拦截重复尝试，但从分布式一致性角度无法替代远端服务的精确一次语义；因此动作后断线必须依赖只读回执核验收敛。

### 模型、浏览器与提交端口解耦

![字段提议、浏览器执行、视觉复核和提交端口各自的权限](docs/assets/adapter-matrix.svg)

| 模块路径 | 核心职责 | 工程不变量 |
| --- | --- | --- |
| [types.py](apply_harness/types.py) | 强类型输入校验、URL 规范化、严格 JSON 解析 | 拒收重复键、非有限浮点数、未授权域与开放跳转参数 |
| [policy.py](apply_harness/policy.py) | 别名连通图、配额核算、冷却窗口与纯函数规划 | 冲突仅预览，无紧急跳过开关 |
| [ledger.py](apply_harness/ledger.py) | POSIX 私有目录、文件锁、原子落盘与孤儿恢复 | 拒绝不安全权限、未知模式版本与损坏校验和 |
| [intent.py](apply_harness/intent.py) | 预提交复核、不可变意图发布与一次性内存许可 | 磁盘不可伪造授权；模拟许可不可转换为真实站点权限 |
| [evidence.py](apply_harness/evidence.py) | 独立回执与缺失记录验真 | 原始字节与摘要分离校验，严守 900 秒窗口 |
| [scheduler.py](apply_harness/scheduler.py) | 单轮调度编排与安全枚举通知 | 仅注册经审计的模拟工厂，真实适配桩显式返回 `unsupported` |

---

## 四、3 分钟离线复现与沙盒体验

在源码根目录运行，仅需 Python 3.9+ 与支持文件锁的本地 POSIX 文件系统（零外部依赖、无需账号、浏览器或网络）：

~~~sh
python3 -B -m apply_harness demo --dry-run
python3 -B -m apply_harness demo
~~~

~~~text
mode=mock planned=3 dry_run=1
mode=mock confirmed=1 handoff=1 unconfirmed=1
mock_submit_calls=2 replay_submit_calls=0 external_calls=0
~~~

第一条命令仅做无写入试算；第二条在独立临时台账中运行三岗基准：A 收到有效回执（`confirmed`），B 在动作前遇登录验证交接（`handoff`），C 在动作后断线锁死（`unconfirmed`）。重开同一台账再次调度，新增提交严格为 `0`。

导出脱敏运行日志并拖入[四故障离线交互沙盒](docs/showcase/index.html)的运行看板（单文件上限 2 MiB，完全在页面内存中解析）：

~~~sh
run_dir="$(mktemp -d)" &&
  python3 -B -m apply_harness demo --json > "$run_dir/run.json" &&
  printf '%s\n' "$run_dir/run.json"
~~~

自定义脱敏日志须符合[运行日志格式](docs/showcase/run.schema.json)（最多 5000 条，必填 `id` 与 `state`，可选虚构 `platform`；空数组清空看板，任何格式错误或多余字段整批拒绝）。请勿导入原始台账。

---

## 五、扩展自己的队列、平台与模型

**1. 调整岗位队列与优先级。** 保留[三岗基准样例](config/jobs.example.json)，在内存副本中增删条目或提升优先级并试算（以下示例去掉末岗、提高首岗优先级，再恢复末岗，输出 `2` 和 `3`）：

~~~python
import json
from pathlib import Path
from apply_harness.types import load_jobs
from apply_harness.policy import plan

data = json.loads(Path("config/jobs.example.json").read_bytes())
last = data["jobs"].pop()
data["jobs"][0]["priority"] = 10
for batch in (data["jobs"], data["jobs"] + [last]):
    jobs, rejected = load_jobs(json.dumps({"jobs": batch}))
    assert not rejected
    print(len(plan(dict(version=0, attempts={}, cooldowns={}), jobs, 1).choices))
~~~

**2. 接入自定义平台观察器。** 参照[浏览器适配器协议](apply_harness/adapters/browser.py)与[模拟适配器](apply_harness/adapters/mock.py)，在合成页面上验证标签别名与人工交接点。未知域名一律拒绝，未知控件停下复核，配置文件严禁加载可执行代码。

**3. 替换字段提议模型。** 实现 [ModelRunner](apply_harness/adapters/runner.py) 的 `ModelRunner.propose` 接口，按固定前缀与最小上下文对接本地模型或兼容服务，仅返回 `field` 与 `source` 由[本地校验器](apply_harness/prompt_builder.py)解析，再注入 [Scheduler](apply_harness/scheduler.py) 完成合成测试。真实浏览器与通用命令行集成桩（[playwright_cdp.py](apply_harness/adapters/playwright_cdp.py)、[generic_cli.py](apply_harness/adapters/generic_cli.py)）在 v0.1 保持禁用并返回 `unsupported`。

---

## 六、合规声明与隐私边界

本框架仅用于辅助本人如实填表、逐岗确认并严格遵守目标站点条款、访问限制与频率要求。**严禁绕过验证码、滑块、登录墙或反爬机制**；禁止商业代投、批量滥投及无人值守自动提交；模拟授权绝不可用于真实页面。

Zero-PII Verified 表示本版公开文件与虚构样例通过仓内自动化规则扫描，但自动扫描不能替代人工复核。个人资料、原始回执与任何凭据必须保存在仓库之外。完整测试、发布快照审计与安全报告流程详见[贡献指南](CONTRIBUTING.md)和[安全说明](SECURITY.md)。
