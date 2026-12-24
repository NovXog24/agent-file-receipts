"""Does the model really have the context window you think it has? Asks Ollama itself.

An agent can be told "65536" in its own settings while Ollama runs the model with 4096. Nothing fails. The start of the
conversation, with the rules and the tools, is quietly cut off. Hermes Agent refuses to start below 64,000 tokens, but it
can only check the number it was told.
"""
from __future__ import annotations

import json
import urllib.request

FIX = """  Make a copy of the model with a bigger window, and use that name in your agent:
    printf 'FROM {model}\\nPARAMETER num_ctx {need}\\n' > Modelfile
    ollama create {short}-{size}k -f Modelfile"""


def ollama(url, path, body=None):
    request = urllib.request.Request(url.rstrip("/") + path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=280) as reply:
        return json.load(reply)


def real_window(url, model):
    """Tokens the loaded model really has. Loads it the way an agent does, without asking for a size."""
    full = model if ":" in model else model + ":latest"
    ollama(url, "/v1/chat/completions", {"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "hi"}]})
    return next((m.get("context_length") or 0 for m in ollama(url, "/api/ps")["models"] if full in (m["name"], m["model"])), 0)


def report(url, model, need) -> tuple[bool, str]:
    real = real_window(url, model)
    if real >= need:
        return True, f"{model} really runs with {real:,} tokens. You asked for {need:,}."
    return False, (f"{model} runs with {real:,} tokens, not {need:,}.\n"
                   + FIX.format(model=model, need=need, short=model.split("/")[-1].replace(":", "-"), size=need // 1024))
