# 安装与卸载

这篇讲怎么安装 `rem`、接到 agent 上、装完自检，以及怎么卸掉。第一次安装的人看这篇。

不想自己动手的话，可以让 agent 替你装：把[给 agent 的安装说明](agent-install.md)的链接交给它。下面是手动的做法。

程序只用 Python 标准库，需要 Python 3.10 以上。从仓库直接用的命令前面加 `./`，用 pip 或 pipx 装好后用 `rem`。除“从仓库直接用”一节外，下文都写成 `rem`。

## 从仓库直接用

不需要先安装程序。

```bash
git clone https://github.com/Aimang2002/remembrance.git
```

```bash
cd remembrance
```

`rem` 用的是 PATH 上的 `python3`；从仓库直接用的 `./rem` 是启动脚本。版本低于 3.10 时每次运行都会提示一句。要指定解释器，运行：

```bash
python3.12 ./rem index
```

或者调整 PATH，让 `python3` 指向 3.10 以上。

先看 `setup` 会写什么，这一步不动任何文件：

```bash
./rem setup --print
```

确认后接入 Claude Code：

```bash
./rem setup
```

`setup` 会做这些事：

- 在 `~/.claude/skills/remembrance/SKILL.md` 写一份 Skill。
- 在 `~/.claude/CLAUDE.md` 里加一段带标记的指令。只替换自己上次加的那一段，文件里别的内容不动。
- 需要时在 `~/.local/bin` 建一个指向仓库 `rem` 的链接。该目录要在 PATH 里，且还没有别的 `rem`。输出里会写明 agent 用哪个命令。
- 创建数据目录。
- 加了 `--hook` 时安装启动钩子，见下文。

`~/.local/bin` 不在 PATH 里时不建链接；写给 agent 的指令会用启动脚本的绝对路径，一样能用。

新开的会话才生效。

## 用 pip 或 pipx 安装

用 pipx 装在一个独立环境里：

```bash
pipx install git+https://github.com/Aimang2002/remembrance.git
```

也可以用 pip：

```bash
python3 -m pip install --user git+https://github.com/Aimang2002/remembrance.git
```

装完运行：

```bash
rem setup
```

如果终端找不到 `rem`，按 pipx 或 pip 的提示把可执行目录加进 PATH，再运行 `setup`。其他接入方式和从仓库直接用时相同。

## 读 AGENTS.md 的 agent

让 `rem` 把指令写进那个 agent 每次都会读的指令文件（例如它的 `AGENTS.md`），把 `<路径>` 换成那个文件：

```bash
rem setup --agent generic --file <路径>
```

它只加一段带起止标记的指令，文件里别的内容不动；文件不存在时会新建。加 `--print` 只预览。写过的位置会登记在数据目录的 `agents` 文件里，之后 `rem doctor` 检查这一段过没过期，`rem uninstall` 把它撤掉。

不加 `--file` 时只打印这段指令，不改任何文件，也不登记：

```bash
rem setup --agent generic
```

## 可选的启动钩子

Claude Code 可以在每次开新会话时自动运行 `rem index`：

```bash
rem setup --hook
```

它在 Claude Code 的 `settings.json`（默认 `~/.claude/settings.json`）里加一个 SessionStart 钩子。这是可选项；不需要可以不加。`rem uninstall` 会把它删掉，别的设置不动。`rem doctor` 也会检查它装没装。

加 `--print` 可以只预览钩子内容，不改文件：

```bash
rem setup --print --hook
```

## 装完自检

运行：

```bash
rem doctor
```

它逐项检查并打印：

- 程序和 Python 版本。
- 数据目录和条目数。
- 另一台机器连不连得上，本机副本和暂存写入的状态。没有配置另一台机器时，这一项显示一行 `– 没有配置另一台机器，数据在本机`。
- `rem` 命令在不在 PATH 上。
- Claude Code 的 Skill 和指令是否装了、是否过期。
- 用 `--agent generic --file` 登记过的指令文件还在不在、那一段是否过期。
- 可选的启动钩子是否装了。

每项前面是 `✓`（正常）、`✗`（有问题，下一行给修法）或 `–`（可选项没装或不适用）。有 `✗` 时退出码是 1。升级程序后重新运行 `rem setup`，让 Skill 和指令跟上。

## 确认 agent 用上了

新开一个会话，对 agent 说“以后汇报先说结论”。它应该当场回一句记了什么。然后在终端运行：

```bash
rem recent
```

能看到这条。看不到时，先确认会话是新开的，再运行 `rem doctor` 检查。

## 数据目录

数据默认在 `~/.remembrance`。查当前路径：

```bash
rem where
```

用环境变量可以换目录：

```bash
REM_HOME=/home/ops/rem-data rem index
```

所有命令都要用同一个 `REM_HOME`。设了它，`remote` 文件、`rules.local.md` 也在那个目录里。较早版本用过 `~/.work-profile` 的机器，如果 `~/.remembrance` 还不存在，会继续用旧目录。

数据目录里有 `profile.sqlite` 和它的文本备份 `export/`。不要直接改它们，读写都走 `rem`。写入时会自动更新文本备份。数据只放在数据目录里，不会因为安装或卸载被删除。多台机器共用一份数据时，数据在存数据的那台机器上，见[多台机器共用一份数据](multi-machine.md)。

## 卸载

撤掉 `setup` 装的内容：

```bash
rem uninstall
```

它会删掉 Skill、`CLAUDE.md` 里的那一段、`~/.local/bin/rem` 链接和启动钩子。`CLAUDE.md` 的其他内容不动。`settings.json` 里只有这个钩子时，整个文件会被删；别的设置不动。

卸载后：

- 链接删掉后，从仓库直接用的，在仓库目录里用 `./rem` 看数据。
- 数据目录原样保留。彻底不要数据时，自己删掉数据目录。
- `~/.claude/skills` 可能留下空目录。

要连程序一起卸掉，先运行 `rem uninstall`，再按安装方式处理：

从仓库直接用的，删掉克隆的目录。用 pipx 装的：

```bash
pipx uninstall remembrance
```

用 pip 装的：

```bash
python3 -m pip uninstall remembrance
```

`rem uninstall` 不删数据目录。

## 没有建成 `rem` 这个短命令时

`rem setup` 只在两个条件都满足时才在 `~/.local/bin` 里建链接：这个目录在 PATH 里，而且 PATH 上还没有别的 `rem`。没建成时，`setup` 的输出里会有一行说明原因。

这种情况下一样能用：写给 agent 的指令里用的是启动脚本的完整路径。你自己在终端里，把本文档里的 `rem` 都换成代码仓库目录下的 `./rem`：

```bash
./rem doctor
```

卸载时，如果 `CLAUDE.md` 里只有 `rem` 加的那一段，整个文件会被删掉；有别的内容就只去掉那一段。用 `--agent generic --file` 登记过的指令文件按同样的办法处理。
