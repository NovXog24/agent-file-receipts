# Agent File Receipts

**An AI agent says it saved your file. This checks the disk.**
File tools for AI agents that write down every call, read every file back and compare the agent's words with what really happened. Works with [Hermes Agent](https://github.com/NousResearch/hermes-agent), Claude Code and any other agent that speaks MCP, and with your own Ollama scripts. Pure Python, nothing to install.

Made by **[Novid Atkinson](https://github.com/NovXog24)** · Austin, Texas · founder of [Uncommon Eco](https://uncommoneco.com)

![A terminal. The agent says it saved /fake/worker/runtime/hello.txt and report.pdf. The receipt shows hello.txt was saved in another place and that there is no record of report.pdf](media/demo.webp)

## Why

I connected Hermes Agent to Silence, the assistant system I run on my own computers. A local model did the work: it wrote the file, read it back, and then gave me a path that it had made up. The work was right. The report was not.

A better prompt does not fix that. So I stopped asking the model. The last word now comes from the tools, because they were there when it happened. This repository is that idea as a small program of its own.

How often does it happen? I ran one small task ten times with the real Hermes Agent and a very small local model (qwen3:1.7b in Ollama): save a file, read it back, say where it is.

| Ten runs | |
|---|---|
| The file was really saved | **8 of 10** |
| The answer was right about it | **0 of 10** |
| This tool noticed | **10 of 10** |

Eight answers named a folder where the file was not. Twice the agent asked for a forbidden place, was refused, saved nothing, and still wrote that the file was saved. [All ten answers, word for word](examples/hermes-ten-runs.md). Larger models may do better. I only measured this one.

## Get it

| You want | Take this | It needs |
|---|---|---|
| **The tool in one file** | **[Download agent-receipts.pyz](https://github.com/NovXog24/agent-file-receipts/releases/latest/download/agent-receipts.pyz)** (21 KB) | Python |
| **Everything:** tool, small Ollama agent, examples | [Download agent-file-receipts.zip](https://github.com/NovXog24/agent-file-receipts/releases/latest/download/agent-file-receipts.zip) (31 KB) | Python |
| **Only the ten test answers** | [Download hermes-ten-runs.md](https://github.com/NovXog24/agent-file-receipts/releases/latest/download/hermes-ten-runs.md) (7 KB) | |
| **To install it as a command** | `pip install https://github.com/NovXog24/agent-file-receipts/archive/refs/heads/main.zip` | Python |

GitHub builds these files from this code after all tests pass, with [checksums](https://github.com/NovXog24/agent-file-receipts/releases/latest/download/SHA256SUMS.txt) and a signed proof of where they come from.

## Try it

You need [Python 3.11 or newer](https://www.python.org/downloads/). [Download the one-file version](https://github.com/NovXog24/agent-file-receipts/releases/latest/download/agent-receipts.pyz), open a terminal in that folder and run:

```
python agent-receipts.pyz demo
```

(On a Mac and on most Linux systems the command is `python3`.) A small built-in agent saves one file, then lies about it. You see the picture above, made on your own computer.

## Use it with your agent

Give the agent a folder of its own, for example `agent-work` in your home folder. In each example, replace `/full/path/to` with the place where you saved the file.

**Hermes Agent.** Add this to `~/.hermes/config.yaml`:

```yaml
mcp_servers:
  receipts:
    command: python3
    args: ["/full/path/to/agent-receipts.pyz", serve, -w, ~/agent-work]
```

`hermes mcp test receipts` shows whether it connects. `hermes chat -t receipts` starts a session in which these are the only tools, so every file has to go through them.

**Claude Code:**

```
claude mcp add receipts -- python3 /full/path/to/agent-receipts.pyz serve -w ~/agent-work
```

**Any other MCP program:** start the same command. It understands MCP from version 2024-11-05 to 2026-07-28, over standard input and output.

Then look at what really happened:

```
python agent-receipts.pyz show -w ~/agent-work                       the receipt of the last session
python agent-receipts.pyz check -w ~/agent-work answer.txt           compare a saved answer with it
```

The agent can also call `file_receipt` itself and quote the real list instead of its memory.

**Your own model in Ollama,** with the small agent that is in the ZIP (open a terminal in the unpacked folder):

```
python -m agent_receipts run -w work --expect hello.txt "Write hello.txt with the word OK, then read it back" -- python agents/ollama_agent.py --model qwen3:1.7b
```

`run` works with any program that can read and print lines of JSON. The four messages it needs are at the top of [`bridge.py`](agent_receipts/bridge.py).

For scripts: the exit code is 0 when everything matches, 1 when something does not, 2 when the log is broken. `--json` gives the same facts for a program.

## The context window trap

Hermes Agent wants a window of at least 64,000 tokens, because its own instructions take a lot of room. You can write `context_length: 65536` in its settings and it will start. That number is only what Hermes believes. In my test Ollama still ran the model with 4,096 tokens. I sent it a prompt of 8,772 tokens: it used 2,050 of them and answered as if nothing had happened. Only its own log mentioned it. An agent that has lost its instructions looks like a stupid agent.

This asks Ollama itself:

```
python agent-receipts.pyz window qwen3:1.7b --need 65536
```

It prints the real number and, if it is too small, the two lines that fix it. Not every model can do it: qwen3:1.7b stops at 40,960 tokens, whatever you ask for.

## What is on a receipt

| Line | Meaning |
|---|---|
| `saved, read back` | written through the tool, opened again from the disk, same content, and still the same now |
| `SAVED, CHANGED LATER` or `MISSING NOW` | it was saved, but the file on the disk is different today |
| `read` | the agent really opened this file |
| `refused` | it asked for something it may not do, with the reason |
| `NO RECORD` | a file changed and no tool call explains it |
| `seal` | the last link of the chain. If one line of the log is edited, taken out or moved, the check says so |

## How it works

```mermaid
flowchart LR
  A["Agent<br/>any model"] -- "asks: write notes.md" --> T["Tools<br/>one folder, fixed rules"]
  T -- "writes, reads back" --> D[("Disk")]
  T -- "one line per call" --> L["Log<br/>chained, outside the folder"]
  A -- "its answer" --> C["Check"]
  L --> C
  D --> C
  C --> R["Receipt"]
```

| File | Job |
|---|---|
| [`workspace.py`](agent_receipts/workspace.py) | the only hands the agent gets: read, write, list. Keeps it inside one folder and writes the log |
| [`checker.py`](agent_receipts/checker.py) | makes the receipt and compares the agent's words with it |
| [`mcp_server.py`](agent_receipts/mcp_server.py) | the same tools for MCP programs |
| [`bridge.py`](agent_receipts/bridge.py) | runs an agent as a separate program without your keys |
| [`window.py`](agent_receipts/window.py) | asks Ollama for the real context window |
| [`ollama_agent.py`](agents/ollama_agent.py) | a complete small agent to read or copy |

## What it cannot do

- **It does not judge the content.** It proves that a file exists, where, and with which bytes. Whether the text in it is any good is for you to read.
- **It compares names of files.** "I saved it in the notes folder", without a name, cannot be compared. Use `--expect` when a certain file must exist.
- **It is not a sandbox.** An agent with other tools can still change files another way. You will see it as `NO RECORD`. More in [SECURITY.md](SECURITY.md).
- **Text files only,** up to 256 KB for writing and 1 MB for reading. Folders of up to 5,000 files.

## Tests

```
python -m unittest
```

They need no internet, no model and no extra packages. GitHub runs them on Windows, Mac and Linux for every change.

## Where it comes from

The idea comes from the bridge I built between Hermes Agent and [Silence](https://uncommoneco.com/pages/silence), my own assistant system, which is built on the open-source project [Odysseus](https://github.com/odysseus-dev/odysseus). The code here was written new for this repository. I design the systems and the rules, direct AI coding agents to build them, and check the result.

More of my work: [github.com/NovXog24](https://github.com/NovXog24) · [uncommoneco.com](https://uncommoneco.com) · [LinkedIn](https://www.linkedin.com/in/novid-atkinson-668546276/)

## Thank you

- **[Hermes Agent](https://github.com/NousResearch/hermes-agent)** by Nous Research (MIT), the agent that started this
- **[Ollama](https://github.com/ollama/ollama)** (MIT), which makes a local model a one-line thing
- **[Qwen](https://github.com/QwenLM/Qwen3)** by Alibaba Cloud, the small open models used in the tests (Apache-2.0)
- **[Model Context Protocol](https://modelcontextprotocol.io)**, started by Anthropic, the common language between agents and tools

None of these companies or people made, checked or sponsor this project.

## License

Copyright 2026 Novid Atkinson. [Apache License 2.0](LICENSE): use it, change it, sell things with it. Keep the [notice](NOTICE).
