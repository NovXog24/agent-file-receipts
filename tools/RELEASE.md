An AI agent says it saved your file. This checks the disk.

| File | What it is | It needs |
|---|---|---|
| `agent-file-receipts.zip` | the whole tool: receipts, checks, MCP server, Ollama window check | [Python 3.11 or newer](https://www.python.org/downloads/), nothing else |
| `agent-receipts.pyz` | the same tool in one single file | Python 3.11 or newer |
| `hermes-ten-runs.md` | only the test: ten answers of a real agent, word for word | |
| `SHA256SUMS.txt` | checksums of these files | |

First try: `python agent-receipts.pyz demo`

These files were built by GitHub from the code in this repository, after all tests passed on Windows, Mac and Linux. Check it yourself: `gh attestation verify agent-file-receipts.zip --repo NovXog24/agent-file-receipts`
