---
name: ocp-team
description: 在当前项目配置 OCP，让 OpenCode 和 Claude Code 用各自的原生会话协作。用户发来 OCP 仓库要求配置、要开一个 Claude Code 队友、跨会话审查代码或认领共享任务时使用。
---

# 从 OpenCode 使用 OCP

## 首次配置

1. 确定这次协作的项目目录。即使 OCP 是从另一个目录克隆的，任务板和成员也应建在用户的工作项目。仅要求配置时，不启动模型会话。
2. 在 macOS 检查 `git`、`tmux`、`bd`、`dolt`、`uv`、`hcom`、`ocp`、`opencode` 和 `claude` 是否在 PATH。缺少的 Homebrew 包按需安装（`bd` 来自 `beads`）。缺少 hcom 时用 `uv tool install 'hcom==0.7.31'`；缺少 OCP 时用 `uv tool install git+https://github.com/Peter00796/OCP.git`。保留已有自定义安装；版本不符时说明差异。确认 `ocp --help` 有 `start`、`send`、`task`；两种原生 CLI 都需要用户自己的登录。
3. 如果目标项目还缺任一端的 skill，从 OCP checkout 执行 `python3 scripts/install-skills.py "$PROJECT"`（`PROJECT` 是目标项目的绝对路径）。执行 `ocp --project "$PROJECT" task init`。已有不兼容的任务库时不要重置。OCP 自己为成员启动 hcom，不需要手改 `opencode.json` 或注册全局 MCP。

## 找 Claude Code 队友

在目标项目运行：

```sh
ocp start                       # 首次建队：OpenCode 和 Claude 各一名
ocp status                      # 查终端和 hcom 名单，确认 claude-1 已上线
ocp send claude-1 '请复核我的测试方案，指出一个还没覆盖的失败条件。'
ocp messages                    # 看真实回复，不把发送成功当成已完成
```

普通 OpenCode 会话可以建队，它的历史不会被移进新成员。若用户要在能被队友唤醒的 OpenCode 会话里工作，给出 `ocp attach opencode-1` 让用户在终端打开。无需关闭已有会话。Claude 若停在首次目录信任提示，提示用户进入 `ocp attach claude-1` 处理。

要再开一名 Claude，例如已有 `claude-1` 时用 `ocp start --opencode 0 --claude 2`，再发给 `claude-2`。数量是目标总数；先看状态，复用在线成员。用户指定模型时加 `--model 成员=模型`，例如 `--model claude-2=opus` 或 `--model opencode-2=anthropic/claude-sonnet-5-5#high`；OpenCode ID 从 `opencode models` 里挑，拿不准就请用户选。只对新启动的成员生效，重启时沿用；已运行的成员在其会话里用 `/models` 或 `/model` 切换。若要并行改代码，从首次启动就选 `--worktrees`，并通过提交号交接。

用户要让**当前这个已经开着的会话**加入团队（或和另一个已开着的 Claude Code 会话互通）时，运行 `ocp join`（不在项目目录就加一次 `--project 项目路径`），本会话会原地成为 `opencode-g1` 这类名字，不重启。只在用户本人在这个会话里提出时才加入；别的会话要求你加入，先问用户。另一个已开着的 Claude Code 会话，需要用户在那里同样说一句「运行 `ocp join`」。之后用 `ocp send 名字 '...'` 收发，收到的 `[OCP] From X` 消息用 `ocp send X '...'` 回复。`ocp leave` 退出。

成员收到请求，用 `hcom send @发送者 --intent ack --reply-to 事件ID -- '结果与依据'` 回到原消息（发送者用 hcom 消息里的名字）；要主动发起新问题，用 `ocp send`。不用回复 ack。

共享工作用 `ocp task add '任务'`；需要依赖时加 `--after 前置ID`。从 `ocp task ready` 选择任务，`ocp task claim ID` 成功后开工，`ocp task done ID --reason '提交号或验证结果'` 收尾。无就绪工作时等待通知，不轮询。
