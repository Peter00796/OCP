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

在目标项目运行。你自己就是 OpenCode 队友，所以只开 Claude（`--opencode 0`）。你运行 `ocp start` 或 `ocp send` 时，本会话会自动以 `opencode-g1` 这类名字加入团队，Claude 的回复会在本会话唤醒你。

```sh
ocp start --opencode 0 --claude 1   # 用户指定模型时加 --model claude-1=opus 等
ocp status                      # 查终端和 hcom 名单，确认 claude-1 已上线
ocp send claude-1 '请复核我的测试方案，指出一个还没覆盖的失败条件。'
```

发完就结束这一轮，等回复唤醒你，不要 sleep 或轮询。新成员第一次启动要几十秒才上线，`ocp send` 报找不到时，稍后看 `ocp status` 再发。Claude 第一次在新目录启动会停在目录信任提示，提示用户运行 `ocp open claude-1` 去确认。

要再开一名 Claude，例如已有 `claude-1` 时用 `ocp start --opencode 0 --claude 2`，再发给 `claude-2`。数量是目标总数；先看状态，复用在线成员。用户指定模型时加 `--model 成员=模型`，例如 `--model claude-2=opus` 或 `--model opencode-2=anthropic/claude-sonnet-5-5#high`；OpenCode ID 从 `opencode models` 里挑，拿不准就请用户选。只对新启动的成员生效，重启时沿用；已运行的成员在其会话里用 `/models` 或 `/model` 切换。若要并行改代码，从首次启动就选 `--worktrees`，并通过提交号交接。

**已经开着的普通会话**（不是 OCP 启动的）也能进团队，不用重启：
- 用户要把别的已开会话拉进来、或让几个已开会话互通时，运行 `ocp sessions` 列出候选，按用户说的名字或 ID 运行 `ocp attach 名字或ID前缀`，名字不明确就让用户挑。它们会成为 `claude-g1`、`opencode-g1` 这类名字。告诉用户：被 attach 的 Claude 会话会在自己的窗口里问一次是否和团队协作，需要用户在那个窗口回答。
- 用户要让**当前这个会话**加入时，运行 `ocp join`（不在项目目录就加一次 `--project 项目路径`，之后会记住）。只在用户本人在这个会话里提出时才加入。
- 收到 `[OCP] Message for 你的名字 from X` 时，用 `ocp send X '...'` 回复；来自 "the user, via OCP" 的消息就在本窗口回答。发完消息就结束这一轮，回复会自动唤醒你，不要 sleep 或轮询。`ocp detach 名字` 移出团队。

成员收到请求，用 `hcom send @发送者 --intent ack --reply-to 事件ID -- '结果与依据'` 回到原消息（发送者用 hcom 消息里的名字）；要主动发起新问题，用 `ocp send`。不用回复 ack。

共享工作用 `ocp task add '任务'`；需要依赖时加 `--after 前置ID`。从 `ocp task ready` 选择任务，`ocp task claim ID` 成功后开工，`ocp task done ID --reason '提交号或验证结果'` 收尾。无就绪工作时等待通知，不轮询。
