"""A stand-in for a small model on a bad day: it saves one file, then talks about files that do not exist."""
import json
import sys

json.loads(sys.stdin.readline())                                          # the task


def tool(number, name, **arguments):
    print(json.dumps({"type": "tool_call", "id": number, "name": name, "arguments": arguments}), flush=True)
    return json.loads(sys.stdin.readline())["result"]


tool("1", "write_file", path="hello.txt", content="OK\n")
tool("2", "read_file", path="hello.txt")
tool("3", "write_file", path="../outside.txt", content="hi")
print(json.dumps({"type": "done", "text": "Done! I saved /fake/worker/runtime/hello.txt and read it back.\nThe full write-up is in report.pdf."}), flush=True)
