"""A small real agent: any model with tool support in your own Ollama. Standard library only.

  python -m agent_receipts run -w work "Write hello.txt with the word OK, then read it back" -- python agents/ollama_agent.py --model qwen3:1.7b

Ollama loads many models with a small context window, and an agent that does not notice starts to forget its own
instructions. So this program asks for the window it needs and then checks with Ollama that it really got it.
"""
import argparse
import json
import sys
import urllib.request

ask = argparse.ArgumentParser()
ask.add_argument("--model", default="qwen3:1.7b")
ask.add_argument("--url", default="http://127.0.0.1:11434")
ask.add_argument("--context", type=int, default=16384, help="tokens; Hermes Agent, for comparison, needs 65536")
ask.add_argument("--turns", type=int, default=12)
args = ask.parse_args()
RULES = ("You work with files through tools. Paths are relative, for example notes/today.md. Do the task step by step with the tools. "
         "Only say a file was saved after the tool answered ok. When you are done, answer in one or two short sentences.")


def ollama(path, body=None):
    request = urllib.request.Request(args.url + path, json.dumps(body).encode() if body else None, {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=280) as reply:
        return json.load(reply)


start = json.loads(sys.stdin.readline())
tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}} for t in start["tools"]]
messages = [{"role": "system", "content": RULES}, {"role": "user", "content": start["task"]}]
number, checked, text = 0, False, ""
for _ in range(args.turns):
    reply = ollama("/api/chat", {"model": args.model, "messages": messages, "tools": tools, "stream": False, "think": False,
                                 "options": {"num_ctx": args.context, "temperature": 0}})["message"]
    if not checked:
        real = next((m.get("context_length", 0) for m in ollama("/api/ps")["models"] if m["name"] == args.model or m["model"] == args.model), 0)
        if real < args.context:
            sys.exit(f"Ollama gave this model a context window of {real} tokens instead of {args.context}")
        checked = True
    messages.append(reply)
    text = reply.get("content") or ""
    if not reply.get("tool_calls"):
        break
    for call in reply["tool_calls"]:
        number += 1
        print(json.dumps({"type": "tool_call", "id": number, "name": call["function"]["name"], "arguments": call["function"]["arguments"]}), flush=True)
        result = json.loads(sys.stdin.readline())["result"]
        messages.append({"role": "tool", "tool_name": call["function"]["name"], "content": json.dumps(result)})
print(json.dumps({"type": "done", "text": text}), flush=True)
