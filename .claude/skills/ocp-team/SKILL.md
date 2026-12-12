---
name: ocp-team
description: 在当前项目配置 OCP，让 Claude Code 和 OpenCode 用各自的原生会话协作。用户发来 OCP 仓库要求配置、要开一个 OpenCode 队友、跨会话审查代码或认领共享任务时使用。
---

# 从 Claude Code 使用 OCP

## 首次配置

1. 确定用户要工作的项目目录。OCP 仓库只是安装来源，除非用户要开发 OCP 本身。若用户只要求配置，不启动收费的模型会话。
2. 在 macOS 检查 `git`、`tmux`、`bd`、`dolt`、`uv`、`hcom`、`ocp`、`claude` 和 `opencode` 是否在 PATH。Homebrew 包名是 `beads`（命令是 `bd`）；缺什么装什么。用 `uv tool install 'hcom==0.7.31'` 安装已验证的通信版本，用 `uv tool install git+https://github.com/Peter00796/OCP.git` 安装 OCP。若已装了其他版本的 hcom，不静默替换。检查 `ocp --help` 有 `start`、`send`、`task`；若 CLI 未登录，让用户在原生界面登录。
3. 如果目标项目还缺任一端的 skill，从 OCP checkout 执行 `python3 scripts/install-skills.py "$PROJECT"`（`PROJECT` 是目标项目的绝对路径）。在目标项目执行 `ocp --project "$PROJECT" task init`；已有不兼容的 Beads 库时保留它，报告错误。不要写全局 MCP 或放宽权限。

## 找 OpenCode 队友

在目标项目执行下面的命令。你自己就是 Claude 队友，所以只开 OpenCode（`--claude 0`）。你运行 `ocp start` 或 `ocp send` 时，本会话会自动以 `claude-g1` 这类名字加入团队，OpenCode 的回复会在本窗口唤醒你。

```sh
ocp start --claude 0 --opencode 1   # 用户指定模型时加 --model opencode-1=模型ID
ocp status                      # 查终端和 hcom 名单；只有终端不代表已上线
ocp send opencode-1 '请独立审查当前改动，把最值得修的一处和依据发回来。'
```

发完就结束这一轮，等回复唤醒你，不要 sleep 或轮询。新成员第一次启动要几十秒才上线，`ocp send` 报找不到时，稍后看 `ocp status` 再发。用户想看 OpenCode 的窗口，告诉他在终端运行 `ocp open opencode-1`。

只在用户要开新队友时扩容。例如已有 `opencode-1`，再开一名用 `ocp start --claude 0 --opencode 2`；数字是目标数量，重跑不会再开第三名。用户指定模型时加 `--model 成员=模型`，例如 `ocp start --claude 0 --opencode 2 --model opencode-2=openai/gpt-6.1-sol`。OpenCode 模型 ID 从 `opencode models` 里挑，不确定就列出候选让用户选，不要猜；Claude 成员可用 `opus`、`sonnet`。只对新启动的成员生效，重启时沿用；已运行的成员让用户在其会话里用 `/models` 或 `/model` 切换。若双方要并行改代码，首次启动时加 `--worktrees`（需要已有 Git 提交）。彼此通过提交号共享变更，未提交文件不会出现在对方工作树。

**已经开着的普通会话**（不是 OCP 启动的）也能进团队，不用重启：
- 用户要把别的已开会话拉进来、或让几个已开会话互通时，运行 `ocp sessions` 列出候选，按用户说的名字或 ID 运行 `ocp attach 名字或ID前缀`，名字不明确就让用户挑。它们会成为 `claude-g1`、`opencode-g1` 这类名字。告诉用户：被 attach 的 Claude 会话会在自己的窗口里问一次是否和团队协作，需要用户在那个窗口回答。
- 用户要让**当前这个会话**加入时，运行 `ocp join`（不在项目目录就加一次 `--project 项目路径`，之后会记住）。只在用户本人在这个会话里提出时才加入。
- 收到 `[OCP] Message for 你的名字 from X` 时，用 `ocp send X '...'` 回复；来自 "the user, via OCP" 的消息就在本窗口回答。发完消息就结束这一轮，回复会自动唤醒你，不要 sleep 或轮询。`ocp detach 名字` 移出团队。

收到队友的请求，用 hcom 按原消息的发送者和事件 ID 回复：`hcom send @发送者 --intent ack --reply-to 事件ID -- '结果与依据'`。这里用消息中的 hcom 名字；新请求则用 `ocp send` 加成员名。不要对 ack 再回 ack。

需要跟踪的工作用 `ocp task add '任务'` 创建，后续任务用 `--after 前置ID`。成员从 `ocp task ready` 选单，`ocp task claim ID` 成功后再做，最后 `ocp task done ID --reason '提交号或验证结果'`。没有就绪任务就等待；遇到信任或权限提示，让用户在对应会话处理。
