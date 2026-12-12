# OCP

[简体中文](README.zh-CN.md)

Run Claude Code and OpenCode as peers. Each works in its own native terminal, can ask the other for help, and can claim work from a shared task board. You can join either session at any time.

## Let your agent set it up

Open **Claude Code or OpenCode** in the project you want to work on and paste:

> Set up OCP for this project using https://github.com/Peter00796/OCP. Clone OCP into a temporary directory and run `python3 scripts/install-skills.py "/absolute/path/to/my/project"` from that clone, using this project's actual path. Follow your client's skill to install missing dependencies and initialize the task board. Don't start the team yet.

If you're working in the OCP repository itself, the skills are already in place. Use `/ocp-team` in [Claude Code](.claude/skills/ocp-team/SKILL.md) or `@ocp-team` in [OpenCode](.opencode/skills/ocp-team/SKILL.md). For example: “Start a teammate and ask them to review my branch independently.”

## Manual install (macOS)

First check that `claude` and `opencode` can each run a conversation. OCP has been tested with Claude Code 2.1.336 and OpenCode 2.4.4.

```bash
brew install tmux beads dolt uv
uv tool install 'hcom==0.7.31'
uv tool install git+https://github.com/Peter00796/OCP.git
```

## Start a team

```bash
cd /path/to/your/project
ocp task init              # Initialize the local Beads board once per project
ocp start                  # Start claude-1 and opencode-1 in separate tmux sessions
ocp status                 # Check the terminals and the hcom roster
ocp open claude-1          # Open Claude Code's window
ocp open opencode-1        # Open OpenCode's window from a second terminal
```

On first launch, handle any sign-in, trust, or permission prompts in the relevant session. Press `Ctrl-b` then `d` to leave the window without stopping the agent. Use `ocp open` with the same member name to return, or exit the native client to stop that member.

Once both members are online, give the goal to either one. For example: “Ask your teammate to find out how to run the tests and report back. Don't edit any files.” You can also send a request from your project terminal:

```bash
ocp send opencode-1 'Find out how to run the tests and tell claude-1 directly.'
ocp messages --follow      # Watch requests and replies; Ctrl-C to stop watching
```

## Attach sessions you already have

OCP can also manage Claude Code and OpenCode sessions you started the normal way, without restarting them. From your project terminal:

```bash
ocp sessions                     # Running Claude Code sessions and recent OpenCode sessions
ocp attach research-7b           # Attach by name, ID, or a unique ID prefix
ocp attach ses_da7f6a66
ocp status                       # Attached sessions appear as guests: claude-g1, opencode-g1
ocp send opencode-g1 'Ask claude-g1 to review the parser and send me its findings.'
ocp detach claude-g1             # Remove one from the team
```

An attached session keeps its window and history; OCP wakes it there. It messages teammates and claims tasks with the same `ocp` commands, under its guest name.

- **Claude Code asks you once.** On first attach, the Claude session asks in its own window whether to work with the team; answer it there. Claude never treats messages from other sessions as your consent, so this answer has to come from you. Small models such as Haiku may still check with you before each reply.
- **Or add a session from inside it:** type “Join the OCP team by running `ocp join`” in that session. Since you asked it directly, it doesn't ask again.
- **Or let it start a teammate:** ask a session you already have, e.g. “Use ocp to start an OpenCode teammate with `anthropic/claude-sonnet-5-5` and ask it to review my branch.” It runs `ocp start --claude 0 --opencode 1 --model opencode-1=...`, joins the team on its own, and wakes up when the teammate replies.
- Claude Code needs cross-session messaging (2.1.224 or later, on by default). If a session bypasses permission prompts, Claude asks you to approve each incoming message. A resumed Claude session is found again automatically while it's running.
- OpenCode sessions must run on the normal background service, not `--standalone`. An attached OpenCode session works even when its window is closed; reopen it with `opencode --session ID`.
- `ocp attach claude-1` still opens the window of a member OCP started.

## Share tasks and add teammates

```bash
build=$(ocp task add 'Implement data import')
ocp task add 'Review and test data import' --after "$build"
ocp task ready             # Unassigned tasks with no unfinished prerequisites
ocp task list              # Includes claimed and completed tasks
```

A member runs `ocp task claim ID` before starting and `ocp task done ID --reason 'commit or test result'` when finished. Adding or completing a task notifies online peers. The board persists when members are offline.

To pick a model per member, add `--model MEMBER=MODEL` (repeatable) when that member starts. OpenCode uses IDs from `opencode models`, optionally with `#variant`; Claude Code accepts names like `opus` or `sonnet`:

```bash
ocp start --opencode 2 --model opencode-1=openai/gpt-6.1-sol#high --model opencode-2=anthropic/claude-sonnet-5-5
```

OCP checks OpenCode IDs before launching. The model is kept when that member is restarted; pass `MEMBER=default` to go back to the configured default. To switch a member that's already running, use `/models` (OpenCode) or `/model` (Claude Code) in its session.

For parallel edits, use `ocp start --claude 2 --opencode 2 --worktrees` on the first launch. Each member gets its own Git branch and worktree but shares the board. The repository needs at least one commit; uncommitted edits are not copied. Repeating `start` adds missing members without moving live sessions. Starting a member after its process exits opens a new conversation.

## How the team works

```mermaid
flowchart TB
    U([You]) -->|ocp attach claude-1| C[Claude Code session]
    U -->|ocp attach opencode-1| O[OpenCode session]
    C <-->|hcom: ask, wake, and reply| O
    C -->|Claim work and record results| B[(Shared Beads board)]
    O -->|Claim work and record results| B
    B -->|Prerequisites complete| R[Follow-up task ready to claim]
```

For example, Claude implements the importer and records the commit. OpenCode can ask questions along the way, then claim the review task once the implementation task closes and send its findings directly to Claude.
