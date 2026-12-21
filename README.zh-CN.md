# Delivery Harness Framework（DHF）

DHF 是一套规则和参考代码，用在由 AI 编程 agent 完成的交付工作上。七个功能让 agent 留在 owner 设定的边界里，并留下新会话可以接着用的记录。规则不依赖某一个宿主（运行 agent 的程序）；每个宿主由一个适配器接入。

English: [README.md](README.md)

公开指南：[deliveryharness.com](https://deliveryharness.com)。其中的[架构状态页](https://deliveryharness.com/dhf-architecture-status-cn.html)写明参考环境里哪些已经实现、哪些在运行、哪些没有验证。

## 现状

- 当前的发布版本是 `v0.8.0`，第一个是 `v0.1.0`。每个发布版本有一个 tag，和一份所有文件的 sha256 清单（`scripts/build_release_manifest.py`）。改动见 `CHANGELOG.md`。
- 本仓库有：规范、宿主一致性表、不依赖宿主的 Guard 核心、Codex 适配器、Claude Code 适配器和它的安装脚本、agy（Antigravity 命令行）适配器和它的安装脚本、packet 与证据的 schema、检查这些内容的工具，以及三个 skill 和它们用到的工作区脚本。
- 一致性表里 Codex 格子的 `mechanism` 路径（`codex/hooks/...`、`codex/bin/...`、`scripts/sync_codex_home.sh`）是来源仓库里的路径。在本仓库，适配器在 `dhf/adapters/codex/` 下；`scripts/sync_codex_home.sh` 这个脚本不在本仓库。
- 规范 `docs/dhf-spec.md` 用中文写。`docs/dhf-spec.en.md` 是它的英文译本，逐行对应。中文文本是权威来源。

## DHF 不变的六条

这六条的出处是 `docs/dhf-spec.md`。

1. **七个功能全部保留。** Position、Restrict、Observe、Thread、Empower、Contain、Transact（PROTECT）。功能不变。每个功能的接线可以按宿主不同。
2. **落点分三档。** 宿主外：CI、分支保护、凭据范围。宿主内：hook。文字：规范、`AGENTS.md`、`CLAUDE.md`、skill。没有 hook 的宿主也能用 DHF，靠宿主外的落点和文字。
3. **核心出错时默认拦截。** 核心出错时，写和删被拦截，原因写明是核心故障。其他调用放行，并留下记录。
4. **档位只由 owner 设定。** 档位有 light、standard、governed。owner 按工作区明确声明。agent 不得设定档位，prompt 里的词也不能改变档位。
5. **每个 hook 都可以由 owner 单独打开或关闭。** owner 关闭的 hook，DHF 如实报告为已关闭。DHF 不把它报告为故障，也不自动重新打开。
6. **「源码已实现」不等于「运行时已生效」。** 一致性表的格子，只有在宿主探针通过、回执入表之后，才写 `enforced_verified`。一条回执只对它写明的宿主版本和机器有效。

## 证据覆盖到哪里

`docs/dhf-conformance.json` 记录每个功能在每个宿主上的格子、探针和回执。用下面的命令读：

```
python3 scripts/dhf_conformance.py doctor --host claude-code-local --host-version 2.1.340
```

证据的边界：

- Codex CLI 的回执来自来源仓库的参考环境：一台 Mac，Codex CLI 0.172.0。其中多数写的是守卫较早的版本。2026-12-02 的两条回执取自 `v0.3.0` 的构建（经来源仓库安装到那台机器）：owner 命令规则，和会话开始时的档位一行。见 `docs/adapters/codex.md`。
- Claude Code 本地的回执是 2026-12-09 在用本仓库做的安装上取的：Claude Code 2.1.340，一台 Mac，私有的探测仓库 `bryanzk/dhf-host-probe`，装的是 `main@135bb33` 的适配器（还没有打标签），会话用 `claude -p` 启动。七个功能在那里都有回执，18 条本地探测全部通过。探测由执行任务的 agent 会话运行，不是 owner 运行；需要 owner 命令的步骤由 Claude 按 owner 当次授权代跑，不是 owner 本人在终端运行。见 `docs/adapters/claude-code.md`。
- agy 的回执是 2026-12-08 在 owner 的 Mac 上取的：全局安装本仓库 `v0.8.0` 的适配器，agy 1.5.26，用 codex-bridge 的参数启动无界面会话。Restrict、Observe、Transact 有回执，另外四个功能在 agy 上没有接入。启动器本身起不来时，agy 放行所有调用，`doctor --host agy-cli` 检查这一点。见 `docs/adapters/agy.md`。
- 发布版本 `v0.4.0` 改了两个适配器（worktree 的续接笔记、owner 事实、会话开始时每一行的来源和时间）。Claude Code 本地的 15 条探测于 2026-12-03 在 `v0.4.4` 的构建上跑过。Codex 上，`v0.4.0` 以来的构建跑过两条：会话开始时的档位一行（`v0.4.1`），和笔记从一个会话到下一个会话（`v0.4.4`）。
- Codex 上，用 `workspace-write` 沙箱启动的会话里，agent 要写笔记，owner 必须先把笔记目录设为沙箱的可写目录。从 `v0.4.4` 起，写一条笔记只动这一个目录。见 `docs/adapters/codex.md`。2026-12-03 有一条宿主探测在参考机器上覆盖了它，那台机器的 owner 做了这项设置。
- 发布版本 `v0.5.0` 改了两个适配器的 governed 规则：一次写入还按目标所在的工作区判断；governed 会话在不许写的阶段，不能运行文字上看得出写文件的 shell 命令。两个适配器都有这些规则的测试。它们的宿主探测登记在一致性表里，哪些已有回执见 `CHANGELOG.md`。发布版本 `v0.5.1` 让会话开始时的文字和 `status` 写明 owner 的 governed 记录已经到期。
- Claude Code 上的 Position、Empower、Contain 只留审计痕迹，不是硬边界。
- 单仓库的云端会话有 Restrict、Observe、Thread 的回执（2026-12-06，Claude Code 2.1.337，`v0.6.0` 的适配器，由执行任务的 agent 会话启动的一次云端定时任务运行）。Position、Empower、Contain 在那里没有接入。claude.ai Project 里的云端线程不执行仓库的 hook。
- Claude Code 的回执写明了当时探测的适配器版本。别的版本的回执不算本版本的（`scripts/dhf_conformance.py require-receipt`）。
- 回执超过 30 天，或宿主版本变化后，证据过期。
- 规范的「规范与现状的差距」一节，列出规范已经规定、代码还没有做到的地方。

## 内容

| 路径 | 内容 |
| --- | --- |
| `docs/dhf-spec.md` | 规范（中文，权威来源） |
| `docs/dhf-spec.en.md` | 规范的英文译本 |
| `docs/dhf-conformance.json` | 宿主一致性表：格子、探针、回执 |
| `docs/adapters/codex.md` | Codex 适配器：有哪些文件，怎么安装，不覆盖什么（英文） |
| `docs/adapters/claude-code.md` | Claude Code 适配器：覆盖什么，不覆盖什么（英文） |
| `docs/adapters/agy.md` | agy（Antigravity 命令行）适配器：覆盖什么，怎么安装，不覆盖什么（英文） |
| `dhf/core/` | 不依赖宿主的 Guard 核心、governed 档的 shell 规则、owner 声明的记录、取证记录，和会话续接 |
| `dhf/adapters/codex/` | Codex 适配器：hook、`codex-task`、运行时文件和 hook 登记 |
| `dhf/adapters/claude_code/` | Claude Code 适配器和它的 hook 登记 |
| `dhf/adapters/agy/` | agy 适配器：外层启动器、Guard、观察器和 hook 登记 |
| `schemas/` | DHF packet 和证据记录的 JSON schema |
| `skills/delivery-harness-framework/` | 生命周期 skill：各阶段的门、模板、skill 对照表（`references/skill-map.md`） |
| `skills/committee-review-loop/` | 按校准过的目标分数评审和修改一份输出的 skill |
| `skills/project-unknowns-triage/` | 按已知/未知四象限找出一个项目的未知项，并按项目优先级排出接下来的 P0 和 P1 的 skill |
| `scripts/harness_*.py` | 生命周期 skill 用到的七个工作区脚本：续接、检查点、需求、多 agent 分工、报告 |
| `scripts/dhf_conformance.py` | 检查和读取一致性表；记录回执 |
| `scripts/codex_host_probes.py` | 在已安装的 Codex 上运行 Codex 适配器的宿主探测 |
| `scripts/agy_host_probes.py` | 在已安装的 agy 上运行 agy 适配器的宿主探测 |
| `scripts/build_guard_bundle.py` | 检查每个适配器带的是不是当前的核心 |
| `scripts/install_claude_code_guard.py` | 把 Claude Code 适配器装进一个仓库 |
| `scripts/install_agy_guard.py` | 把 agy 适配器装到这台机器上 |
| `scripts/hook_registration.py` | 检查 Codex 的 `config.toml` 里的 hook 登记 |
| `scripts/validate_dhf_packet.py` | 校验 DHF packet |
| `scripts/build_release_manifest.py` | 生成和核对发布版本的 sha256 清单 |
| `site/` | 公开网站 deliveryharness.com 的源码（框架页；案例页留在 MyCodexEnv） |
| `site-src/pages/` | 网站较新页面的源文件；`scripts/build_site.py` 生成到 `site/`，并从一致性表生成状态日期和宿主表 |
| `scripts/build_site.py`、`scripts/site_status.py`、`scripts/check_site.py`、`scripts/import_site.py` | 生成网站页面；检查网站链接；从 MyCodexEnv 导入（一次性） |
| `tests/` | 测试 |

## 使用

需要 Python 3.9 或更高版本。只用标准库。

```
python3 -m unittest discover -s tests                      # 全部测试
python3 scripts/dhf_conformance.py check                   # 一致性表自洽
python3 scripts/build_guard_bundle.py --check              # 适配器带的是当前核心
python3 scripts/install_claude_code_guard.py --repo <path> # 只报告；--write 要带 --digest
python3 scripts/install_agy_guard.py                       # 只报告；--write 要带 --digest
python3 scripts/validate_dhf_packet.py <packet.json>       # 校验一个 packet
python3 scripts/build_release_manifest.py build            # 每个受 Git 跟踪的文件的 sha256
```

仓库的 `.claude/settings.json` 是控制文件。只有那个仓库的 owner 授权后，才能带 `--write` 运行安装脚本。

agy 适配器装在 `~/.gemini/` 里，对这台机器上每个 agy 会话生效。`~/.gemini/` 是控制面：只有这台机器的 owner 带 `--write` 运行安装脚本，卸载也是（`docs/adapters/agy.md` 的 "Install" 一节）。

Codex 适配器没有安装脚本。`docs/adapters/codex.md` 写了安装步骤和检查安装结果的命令。`~/.codex` 是控制面：只有这台机器的 owner 往里安装。

## Skill 和工作区脚本

生命周期 skill 规定交付工作每个阶段的门。它不指定用哪个 skill 完成工作；`references/skill-map.md` 按宿主列出可选的 skill 和它们的来源。这三个 skill 有 CI 测试；宿主是否加载它们，在哪个宿主、哪天核对过，写在 `CHANGELOG.md`。

安装：

1. 把 `skills/delivery-harness-framework/`、`skills/committee-review-loop/` 和 `skills/project-unknowns-triage/` 拷到 `~/.codex/skills/`（Codex），或 `~/.claude/skills/`、仓库的 `.claude/skills/`（Claude Code）。
2. 把七个 `scripts/harness_*.py` 一起拷到工作区的 `scripts/` 目录。它们互相导入。有了它们，两个适配器在会话开始时的文字里会有来自 `scripts/harness_recover.py` 的 `helper` 行。
3. 把 `skills/delivery-harness-framework/templates/harness-state.md` 拷到工作区的 `docs/harness-state.md`。

Claude Code 适配器的安装脚本不安装这三个 skill 和这些脚本。

## 文件从哪里来

本仓库是 [`bryanzk/MyCodexEnv`](https://github.com/bryanzk/MyCodexEnv) 在提交 `05deed7` 的一份干净拷贝，不带 Git 历史。

这一节说的是 `v0.1.0`。之后的改动见 `CHANGELOG.md`：下面的文件里有几个在那之后改过。

在 `v0.1.0` 逐字拷贝（当时 sha256 与来源一致）：

- `dhf/core/guard_core.py`、`dhf/core/command_rule.py`
- `dhf/adapters/claude_code/dhf_guard.py`、`dhf/adapters/claude_code/settings.fragment.json`
- `scripts/install_claude_code_guard.py`
- `schemas/` 下的四个文件。它们在来源仓库的 `codex/runtime/` 下。
- `dhf/adapters/codex/` 下（来源是 `codex/`）：`bin/codex-task`，`hooks/` 里除 `registration_check.py` 之外的全部文件，以及 `runtime/tool-policy.json` 和 `runtime/harness-scope.json`。
- `tests/fixtures/guard_light_profile_decisions.json`

有改动：

- `docs/dhf-conformance.json`，只有两处改动。回执一条没有改。
  1. `supporting` 里的 `source` 路径。会放进本仓库的文件，写它在本仓库的路径。留在来源仓库的文件，写成 `bryanzk/MyCodexEnv@ef3ab56:<路径>`。
  2. 一条格子备注，`cells.claude-code-project.restrict.note`：原文「a thread of the … Project」写了一个内部项目的名字，现在是「a thread of a claude.ai Project」。
- `docs/dhf-spec.md`：第 1 到 10 节没有改。文件头里讲公开站页面的那一行改了。「规范与现状的差距」去掉了票号，更新了一处路径。「已确认」一节删掉了：它唯一的一条指向公开站的页面。
- `docs/dhf-spec.en.md` 不在来源仓库里。它是在本仓库里按 `docs/dhf-spec.md` 翻译的，有一个测试让两份文件逐行对应。
- `docs/adapters/claude-code.md`（来源是 `docs/dhf-claude-code-adapter.md`）：状态按一致性表重写。
- `scripts/dhf_conformance.py`：Codex Guard 的源路径改成本仓库里的路径。以 `Z` 结尾的时间戳在 Python 3.9 和 3.10 上也能读。Codex 的版本号取自 `codex --version`：来源仓库里查找 Codex 程序的那个脚本不在本仓库。
- `scripts/build_guard_bundle.py`：Codex 适配器的路径改成本仓库里的路径。
- `dhf/adapters/codex/config.hooks.toml`：hook 登记，从来源的 `codex/config.template.toml` 里取出。来源的两个 hook 没有登记，因为它们不在本仓库：会话命名规则，和在提问前加入文字的 hook。
- `dhf/adapters/codex/runtime/hook-registration.json`：由 `config.hooks.toml` 生成。
- `dhf/adapters/codex/hooks/registration_check.py` 和 `scripts/hook_registration.py`：路径和报告的文字改成指向本仓库。逻辑没有改。
- `dhf/adapters/codex/runtime/action-registry.json`：是一份示例。来源的登记表描述的是来源仓库。
- `dhf/adapters/codex/runtime/harness-guard-targets.json`：列出适配器的全部文件。来源的那份只列一次推广写入的七个文件。
- `scripts/validate_dhf_packet.py`：默认的 schema 是 `schemas/dhf-packet.schema.json`。

拷贝来的文件和一致性表里，留有来源仓库任务系统的编号（例如 `SHI-627`）。保留它们，是因为回执记录了这些文件的 sha256。

## 许可证

Apache-2.0。见 `LICENSE` 和 `NOTICE`。
