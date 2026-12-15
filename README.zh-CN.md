# Advisor Auto Skill

[English](README.md)

在 Antigravity 中完成从研究规格、工程实现到独立同行评审的全过程。如果希望先确认设计再动手，可以要求只拟定计划。

## 工作流程

1. `research-advisor` 技能将研究目标转成验收标准，并调用原生 `planner` 子代理。
2. Planner 编写 `.research/SPEC.md`，待设计确定后委派实现并运行验证。已跟踪文件的差异保存到 `.research/latest.patch`，关键结果写入 `.research/metrics.log`，详细命令日志放在 `.research/logs/`。交接时会列出与任务相关的新建未跟踪文件，新的 Planner 可根据 `.research/STATE.md` 接续工作。
3. 每个里程碑的首个候选版本都由 Carbon 和 Astra 分别开启新的只读会话，独立评审。研究顾问将议定的修改交回 Planner。每次修改后，所有非 GPT 评审员都要开新会话复审。

研究顾问会甄别并驳回 GPT 因过度工程化、过度防御、吹毛求疵而提出的不合理要求。默认的 Astra 和任何改用 `gpt-*` 模型的评审员都遵循同一规则。每个里程碑内，修复后原则上不二次审核，确有必要可二次审核，严禁第三次审核。两位评审员共用这两次额度。如果两位都用 GPT，首轮双审就会用完额度。

跳过 GPT 复审或达到上限时，只要所有非 GPT 评审员都通过当前版本，且顾问已根据证据核实所有确认的阻塞问题均已解决，即可签核。若两位都用 GPT，顾问依据验证结果和用户的验收标准裁决，无需等待 GPT 再次批准。

原生 Planner 可以继续工作，但首次实现和每批修复都要开启新的 Codex 写入会话。只读审查的发现通过简报交接，不恢复或派生原会话。同一批次内，只有在验证失败且需立即做小范围修复时，才可恢复一次写入会话；修复后必须重新验证。

在 Phase 3，每位非 GPT 评审员（默认是 Carbon）对每个版本最多讨论 2 轮。对 GPT 原则上不追问，只有确需澄清关键问题时才可追问，每个版本最多 1 轮。仅当候选版本未变、会话闲置不足 30 分钟且需要立即澄清评审意见时，才可恢复评审会话。无论是写入还是评审，只要报告的 `context.last_input_tokens` 达到或超过 150,000，下次调用就必须新开会话。

插件还提供论文图表规则，涵盖无障碍配色、非颜色编码、图注和矢量输出。

## 前置条件

- Antigravity 和 Python 3.8 或更新版本。不使用 Bash 时，可直接运行 `python3 install.py`。
- 启用 [`agy-codex-worker` MCP 插件](https://github.com/LaymanBrian/agy-codex-worker)，并为其 Antigravity 和 Codex 后端配置评审模型的访问权限。双评审依赖 `start_codex_task` 和 `wait_codex_task`。独立的 `codex-worker` 技能可作为 Planner 委派实现时的备选方案，但无法运行 Carbon。

## 每个工作区只选一种安装模式

在本仓库目录中执行下列命令。只在一个项目使用时，选工作区模式；希望 Antigravity 全局加载时，选插件模式。请勿在同一工作区同时使用两种模式，以免重复加载。

### 工作区模式：单个项目

```sh
./install.sh --mode workspace --target /path/to/project
./install.sh --mode workspace --target /path/to/project --uninstall
```

Planner、研究顾问技能、评审准则及 `paper-figures.md` 规则会安装到目标项目的 `.agents/`。省略 `--target` 时，目标为当前目录。建议在目标项目的 `.gitignore` 中添加 `/.research/`，避免提交评审会话、补丁及本地指标。

### 插件模式：Antigravity 全局加载

```sh
./install.sh                       # 复制到 ~/.gemini/config/plugins/
./install.sh --uninstall
```

默认使用 `--copy`；改用 `--link` 可逐项链接到本仓库，使用期间请保留仓库路径。`--plugins-dir /alternate/plugins` 只指定备用安装目录，不会更改 Antigravity 的搜索路径。卸载时请指定同一目录。

全局插件模式会让论文图表规则适用于所有对话。如不希望全局启用，可在 Antigravity 的 **Customizations** 界面切换该规则。

两种模式均支持 `--dry-run` 预览操作。安装项未被本地修改时，可以直接重装。若安装或卸载时出现冲突，请先检查提示中的路径，再使用 `--force` 覆盖或移除对应内容。

## 评审模型设置

| 评审员 | 后端 | 模型 | 推理力度 |
| --- | --- | --- | --- |
| Carbon | `agy` | `Gemini 4 Carbon (Medium)` | 不传 `effort`；模型名称已包含 Medium。 |
| Astra | `codex` | `gpt-6.3-astra` | `high` |

可在请求中为任一评审员指定后端或模型。只有 Astra 支持覆盖 `effort`。若要保存项目默认值，可将 `overrides` 对象合并到 `.research/review_sessions.json`，保留已有的其他字段：

```json
{
  "overrides": {
    "astra": {"effort": "medium"}
  }
}
```

请求中的设置优先。顾问为每位评审员记录 `milestone`、`candidate` 和 `last_activity_at`。缺少任一字段、研究任务变更或评审设置变化时，相应会话失效。签核后，两个会话均失效，项目的 `overrides` 设置保留。共用的 `gpt_review_count` 仅在进入新里程碑时重置。
