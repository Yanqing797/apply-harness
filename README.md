<h1 align="center">Apply Harness · 校招网申辅助框架</h1>
<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a></p>
<p align="center">
  <img src="docs/assets/python.svg" alt="Python 3.9+">
  <a href="scripts/privacy_audit.py"><img src="docs/assets/privacy.svg" alt="Zero-PII Verified"></a>
  <a href="LICENSE"><img src="docs/assets/license.svg" alt="MIT License"></a>
  <br>
  Zero-PII 仅表示公开文件通过自动规则扫描，详见<a href="scripts/privacy_audit.py">隐私审计脚本</a>。
</p>

![网申有变，回执为准。模型适应表单，提交决定留给本人。](docs/assets/hero-banner.svg)

企业官网换了字段顺序，脚本还能填对吗？点完提交就断线，这一岗还能再投吗？

Apply Harness 把这两件事分开处理。
**表单变化可以交给模型判断，岗位身份、提交授权和回执证据由程序把关。** v0.1 只在本地模拟三种结果，不连接真实招聘网站。

**[打开交互演示](docs/showcase/index.html)** · [架构细节](docs/ARCHITECTURE.md) · [使用边界](docs/ETHICS_AND_COMPLIANCE.md)

在本地双击 HTML 即可体验。
GitHub 上的链接显示源码。

## 为什么要「两头严管，中间放手」

| 官网发生的变化 | 写死步骤的脚本容易怎样出错 | 框架如何处理 |
| --- | --- | --- |
| 同一岗位出现多个入口 | 换个链接又投一次 | 核对来源、岗位别名和台账，身份冲突时只预览 |
| 新增必填项或调整顺序 | 按位置写错字段 | 模型只建议已批准的字段引用，未知映射停下复核 |
| 提交前出现登录或滑块 | 重复点击，丢失上下文 | 尝试保存字段清单，交给本人处理，恢复前重新核查 |
| 动作后断线 | 超时后自动重试 | 保留待核锁，只读查证，匹配岗位回执才确认 |

### 入口查重，出口验收

![规则层核验官网域与台账，执行层填表，出口复核授权并机读留档](docs/assets/architecture.svg)

模型看不到提交端口。
页面变化会使旧复核失效。
模拟器检查页面可见性和内容摘要，真实页面的视觉核图需另接模块。

### 验证出现在哪一步，决定能否续跑

![动作前保存草稿并交接，动作后只读核验](docs/assets/lifecycle-state.svg)

草稿只保留允许的字段标识，保存失败会明确记录。
本地锁可以拦住重复尝试，无法保证外部服务恰好执行一次。

### 模型与浏览器各自可换

![字段提议、浏览器执行、视觉复核和提交端口各自的权限](docs/assets/adapter-matrix.svg)

## 3 分钟跑通本地 Mock

在源码根目录运行。
建议使用 Python 3.9+ 和支持文件锁的本地 POSIX 文件系统。
演示只用标准库，无需账号、浏览器、网络或模型。

~~~sh
python3 -B -m apply_harness demo --dry-run
python3 -B -m apply_harness demo
~~~

~~~text
mode=mock planned=3 dry_run=1
mode=mock confirmed=1 handoff=1 unconfirmed=1
mock_submit_calls=2 replay_submit_calls=0 external_calls=0
~~~

第一条命令只做试算。
第二条在临时台账中运行，A 收到有效回执，B 遇到登录验证，C 在动作后断线。
重开同一台账再调度，新增提交为零。
正常退出会清理临时数据。

~~~sh
run_dir="$(mktemp -d)" &&
  python3 -B -m apply_harness demo --json > "$run_dir/run.json" &&
  printf '%s\n' "$run_dir/run.json"
~~~

命令会新建临时目录并打印文件路径。把该文件拖入展示页，文件大小上限为 2 MiB。
导出仅含模拟编号和状态。
自备日志须符合[运行日志格式](docs/showcase/run.schema.json)，每条代表一次结果，可附虚构平台标签。
空数组清空看板，损坏或多出字段会整批拒绝。
请勿导入原始台账。

## 扩展自己的场景

**增删岗位。** 保留[三岗基准样例](config/jobs.example.json)。
在内存副本里增删条目或改优先级，再用规划器试算。
这个示例去掉末岗、提高首岗优先级，再放回末岗。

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

**积累平台经验。** 在[浏览器适配器](apply_harness/adapters/browser.py)旁用合成页面测试标签别名、控件变化和人工接力点。
将已审核的别名映射到允许字段。
未知域名拒绝，未知控件停下，配置不得加载可执行代码。

**更换模型。** 实现 [ModelRunner](apply_harness/adapters/runner.py) 的 `propose` 方法，按固定前缀与最小上下文调用本地模型或 OpenAI 兼容服务。
只返回 `field` 和 `source`，由[本地校验器](apply_harness/prompt_builder.py)解析引用。
可向 [Scheduler](apply_harness/scheduler.py) 注入 `runner` 做合成测试。
多模态核图只能提示差异，无权批准。
现有真实集成骨架返回 `unsupported`。

## 合规与隐私

仅辅助本人如实填表，逐岗确认，遵守站点条款、访问限制和频率要求。
**绝不绕过验证码、滑块、登录或反爬机制。** 无授权就停止。
禁止商业代投、批量滥投和无人值守提交。
模拟批准不能用于真实页面。

Zero-PII Verified 表示本版公开源码通过仓内规则扫描，样例均为虚构。
扫描不能替代人工复核。
个人资料、原始回执及密钥请留在仓库之外。
详见[贡献与发布检查](CONTRIBUTING.md)和[安全报告](SECURITY.md)。
