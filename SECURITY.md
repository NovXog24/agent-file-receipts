# Security

## What it protects

- **One folder.** The tools read, write and list inside the workspace and nowhere else. `..`, absolute paths, drive letters, links, `.git`, reserved Windows names and hidden characters are refused. On Linux and Mac each folder is opened step by step without following links, so a link that appears during a call does not help either.
- **Your files.** A file that was there before the agent started is not changed unless you add `--overwrite`.
- **The log.** It is a new file for every run, outside the workspace, readable by you only. Each line carries the hash of the line before it.
- **Your keys.** `run` gives the agent program an empty home folder and only a handful of harmless environment variables. You choose with `--share` what else it may see.
- **Your terminal.** File names and answers are printed without control characters.
- **No network port.** The MCP server talks over standard input and output only. The one command that opens a connection is `window`, and it talks to the Ollama address you give it.

## What it does not protect

- **It is not a sandbox.** An agent program you start still runs as you. If it has its own way to touch files, it can use it. The receipt then shows the change as `NO RECORD`, but does not stop it. Run programs you do not trust in a container or as another user.
- **The seal is not a signature.** Someone who can write to the log can also build a completely new one. Keep the last seal somewhere else if that matters to you.
- **On Windows** links are checked step by step instead of being impossible to follow. Another program that swaps a folder for a link in the same instant could win that race.

## What was checked

On 24 December 2026: 24 automatic tests, among them 26 bad paths, links made before and during a run, edited, cut and swapped logs, hostile file names and broken messages.

## Report a problem

Please use **Report a vulnerability** on the Security tab of this repository. That message is private. Do not open a public issue for a security problem.
