# OCP

[English](README.md)

Claude Code 和 OpenCode 各在自己的原生终端工作，可以直接找队友，也可以认领同一张任务板上的工作。没有固定队长。

## 让 Agent 帮你配置

在你要工作的项目里，把这句话发给 **Claude Code 或 OpenCode**：

> 请按 https://github.com/Peter00796/OCP 的 README 为当前项目配置 OCP：把仓库克隆到临时目录，从那里运行 `python3 scripts/install-skills.py "目标项目的绝对路径"`，再按对应 skill 安装缺少的依赖、初始化任务板。先不要启动团队。

直接在 OCP 仓库里使用时无需复制。配置后，[Claude Code](.claude/skills/ocp-team/SKILL.md) 输入 `/ocp-team`，[OpenCode](.opencode/skills/ocp-team/SKILL.md) 输入 `@ocp-team`，例如「帮我开一个队友，独立审查当前分支」。

## 安装（macOS）

先确认 `claude` 和 `opencode` 都能独立对话（实测 Claude Code 2.1.336、OpenCode 2.4.4），然后安装：

```bash
brew install tmux beads dolt uv
uv tool install 'hcom==0.7.31'
uv tool install git+https://github.com/Peter00796/OCP.git
```

## 启动和查看

```bash
cd /path/to/your/project
ocp task init             # 每个项目一次，使用本机 Beads 任务库
ocp start                 # claude-1 + opencode-1，各自一个 tmux 会话
ocp status                # 看终端是否存在，以及成员是否已在 hcom 上线
ocp open claude-1          # 打开 Claude 的窗口
ocp open opencode-1        # 在另一个终端打开 OpenCode 的窗口
```

首次启动时，在各自界面处理信任、登录或工具权限提示。`Ctrl-b d` 离开窗口，成员继续运行；`ocp open` 回到同一个会话。要结束成员，在它的原生界面正常退出。

等两端都上线后，在**任意一侧**交代目标即可，例如：「请另一位队友独立检查测试入口，把发现直接发回给你；不要改文件。」也可以在项目终端发送：

```bash
ocp send opencode-1 '请检查测试入口，直接告诉 claude-1 怎么运行。'
ocp messages --follow      # 查看团队来往消息和给你的回复，Ctrl-C 退出
```

## 把已经开着的会话 attach 进来

OCP 也能管理你用普通方式开的 Claude Code 和 OpenCode 会话，不用重启它们。在项目终端里：

```bash
ocp sessions                     # 列出正在运行的 Claude Code 会话和最近的 OpenCode 会话
ocp attach research-7b           # 按名字、ID 或唯一的 ID 前缀 attach
ocp attach ses_da7f6a66
ocp status                       # attach 进来的会话显示为 claude-g1、opencode-g1
ocp send opencode-g1 '请 claude-g1 审查解析器，把结论发给我。'
ocp detach claude-g1             # 移出团队
```

attach 进来的会话保留自己的窗口和历史，OCP 在原窗口里唤醒它。它用同样的 `ocp` 命令联系队友，并以自己的名字认领任务。

- **Claude Code 会先问你一次。** 第一次 attach 后，Claude 会在自己的窗口里问是否和团队协作，你在那里回答即可。Claude 不会把其他会话发来的消息当作你的同意，所以这一句必须由你本人回答。Haiku 这类小模型可能每次回复前仍会再问你。
- **也可以在会话里自己加入：** 在该会话里说「运行 `ocp join` 加入 OCP 团队」。因为是你直接要求的，它不会再问。
- **也可以让它直接开队友：** 对已有的会话说，例如「用 ocp 开一个 OpenCode 队友，模型用 `anthropic/claude-sonnet-5-5`，让它审查我的分支」。它会运行 `ocp start --claude 0 --opencode 1 --model opencode-1=...`，自己加入团队，队友回复时在原窗口被唤醒。
- Claude Code 需要跨会话消息功能（2.1.224 及以上，默认开启）。如果会话跳过了权限确认，Claude 会让你逐条批准收到的消息。恢复后的 Claude 会话只要在运行，OCP 会自动重新找到它。
- OpenCode 会话需要运行在默认的后台服务上，不能用 `--standalone`。窗口关了也能工作，用 `opencode --session ID` 重新打开就能看到。
- `ocp attach claude-1` 仍可打开 OCP 自己启动的成员窗口。

## 共享任务与扩容

```bash
build=$(ocp task add '实现数据导入')
ocp task add '审查并测试数据导入' --after "$build"
ocp task ready            # 未分配、前置任务已完成的工作
ocp task list             # 包含已认领和已完成的任务
```

成员在自己的会话里运行 `ocp task claim ID`，完成后运行 `ocp task done ID --reason '提交号或验证结果'`。创建或完成任务会通知在线队友；离线时任务仍保存在项目中，重新启动后检查任务板。

要给成员指定模型，在它启动时加 `--model 成员=模型`（可重复）。OpenCode 用 `opencode models` 列出的 ID，可加 `#variant`；Claude Code 可用 `opus`、`sonnet` 等名字：

```bash
ocp start --opencode 2 --model opencode-1=openai/gpt-6.1-sol#high --model opencode-2=anthropic/claude-sonnet-5-5
```

OCP 会在启动前检查 OpenCode 模型 ID。重启同一成员时沿用它的模型；用 `成员=default` 恢复默认。已在运行的成员，在它的会话里用 `/models`（OpenCode）或 `/model`（Claude Code）切换。

并行写代码可从第一次启动就用 `ocp start --claude 2 --opencode 2 --worktrees`：每位成员有独立 Git 分支和工作树，共享任务板。需要仓库已有提交；未提交改动不会复制到新工作树。再次 `start` 只补缺少的成员，不会搬动现有会话。进程退出后再 `start` 是新对话，不是恢复聊天历史。

## 两位队友怎样协作

```mermaid
flowchart TB
    U([你]) -->|ocp attach claude-1| C[Claude Code 原生会话]
    U -->|ocp attach opencode-1| O[OpenCode 原生会话]
    C <-->|hcom：直接提问、唤醒和回复| O
    C -->|认领任务、提交结果| B[(Beads 共享任务板)]
    O -->|认领任务、提交结果| B
    B -->|前置任务完成| R[后续任务可认领]
```

例如：你让 Claude 实现导入功能，再请 OpenCode 审查。实现过程中双方可以直接提问；Claude 记录提交号并完成任务后，OpenCode 就可以认领审查任务并回传结果。
