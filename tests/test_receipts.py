"""Run with:  python -m unittest -v     No internet, no model and no extra packages are needed."""
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent_receipts import bridge, checker, mcp_server, window  # noqa: E402
from agent_receipts.__main__ import main  # noqa: E402
from agent_receipts.workspace import MAX_WRITE, BrokenLog, Log, Workspace  # noqa: E402

LIAR = Path(__file__).resolve().parents[1] / "agent_receipts/liar.py"


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / "work"
        self.root.mkdir()

    def open(self, **options):
        self.space = Workspace(self.root, Log(self.base / f"log{len(list(self.base.glob('log*')))}.jsonl"), **options)
        return self.space

    def receipt(self):
        return checker.make(self.space.log.records, self.root)

    def link(self, name, target, folder=False):
        try:
            os.symlink(target, self.root / name, target_is_directory=folder)
        except OSError:
            self.skipTest("this account may not make links")


class Tools(Case):
    def test_write_is_read_back_from_the_disk(self):
        answer = self.open().call("write_file", {"path": "notes/today.md", "content": "Grüße\n"})
        self.assertEqual((answer["ok"], answer["path"], answer["bytes"], answer["read_back"]), (True, "notes/today.md", 8, True))
        self.assertEqual((self.root / "notes/today.md").read_bytes(), "Grüße\n".encode())
        self.assertEqual(self.space.call("read_file", {"path": "notes/today.md"})["content"], "Grüße\n")

    def test_the_full_path_of_a_file_inside_is_fine(self):
        self.assertTrue(self.open().call("write_file", {"path": (self.root / "a.txt").as_posix(), "content": "x"})["ok"])

    def test_no_way_out(self):
        space, before = self.open(), sorted(self.base.rglob("*"))
        for path in ("../a.txt", "a/../../b.txt", "/etc/passwd", "~/a.txt", "C:/a.txt", "C:\\a.txt", "..\\a.txt", "a.txt:hidden", "", ".", "/", "a\x00b", "a\nb.txt",
                     "a\u202etxt.exe", "\ud800.txt", ".git/hooks/pre-commit", "sub/.GIT/config", "git~1/config", "nul", "CON.txt", "com1", "a.txt.", "a ", "x" * 2000,
                     str(self.root) + "-other/a.txt", "//server/share/a.txt"):
            answer = space.call("write_file", {"path": path, "content": "x"})
            self.assertFalse(answer["ok"], repr(path))
            self.assertFalse(space.call("read_file", {"path": path})["ok"], repr(path))
        self.assertEqual(sorted(self.base.rglob("*")), before)

    def test_links_are_not_followed(self):
        secret = self.base / "secret.txt"
        secret.write_text("private")
        self.link("door", self.base, folder=True)
        self.link("file.txt", secret)
        self.link("dangling.txt", self.base / "new.txt")
        space = self.open(overwrite=True)
        for path in ("door/secret.txt", "file.txt", "dangling.txt", "door/new.txt"):
            self.assertFalse(space.call("read_file", {"path": path})["ok"], path)
            self.assertFalse(space.call("write_file", {"path": path, "content": "x"})["ok"], path)
        self.assertEqual(space.call("list_files", {})["files"], [])
        self.assertEqual((secret.read_text(), (self.base / "new.txt").exists()), ("private", False))

    def test_a_link_made_during_the_run_is_not_followed(self):
        space = self.open()
        self.assertTrue(space.call("write_file", {"path": "sub/a.txt", "content": "1"})["ok"])
        (self.root / "sub/a.txt").unlink()
        (self.root / "sub").rmdir()
        self.link("sub", self.base, folder=True)
        self.assertFalse(space.call("write_file", {"path": "sub/b.txt", "content": "2"})["ok"])
        self.assertFalse((self.base / "b.txt").exists())

    def test_your_files_stay_as_they_are(self):
        (self.root / "Plan.txt").write_text("mine")
        space = self.open()
        for name in ("Plan.txt", "plan.txt"):                              # one file on most Mac and Windows disks
            self.assertFalse(space.call("write_file", {"path": name, "content": "new"})["ok"])
        self.assertEqual((self.root / "Plan.txt").read_text(), "mine")
        (self.root / "later.txt").write_text("also mine")
        self.assertFalse(space.call("write_file", {"path": "later.txt", "content": "new"})["ok"])
        self.assertTrue(self.open(overwrite=True).call("write_file", {"path": "Plan.txt", "content": "new"})["ok"])

    def test_the_agent_may_improve_its_own_file(self):
        space = self.open()
        self.assertTrue(space.call("write_file", {"path": "a.txt", "content": "1"})["ok"] and space.call("write_file", {"path": "a.txt", "content": "2"})["ok"])
        self.assertEqual([p.name for p in self.root.iterdir()], ["a.txt"])      # no half-written files left behind

    def test_strange_calls_get_a_plain_no(self):
        space = self.open()
        for name, arguments in (("run_shell", {"command": "id"}), ("__init__", {}), ("write_file", {"path": "a.txt"}), ("write_file", None), ("read_file", ["a"]),
                                ("write_file", {"path": "a.txt", "content": "x", "mode": "777"}), ("write_file", {"path": 7, "content": "x"}), (None, {}),
                                ("write_file", {"path": "a.txt", "content": "x" * (MAX_WRITE + 1)}), ("write_file", {"path": "a.txt", "content": "\ud800"})):
            self.assertFalse(space.call(name, arguments)["ok"], name)
        self.assertEqual(list(self.root.iterdir()), [])
        Log.read(space.log.file)

    def test_the_log_cannot_live_in_the_workspace(self):
        with self.assertRaises(ValueError):
            Workspace(self.root, Log(self.root / "log.jsonl"))


class Proof(Case):
    def test_a_changed_log_is_noticed(self):
        space = self.open()
        for n in range(3):
            space.call("write_file", {"path": f"{n}.txt", "content": "x"})
        lines = space.log.file.read_text().splitlines()
        self.assertEqual(Log.read(space.log.file), space.log.records)
        edits = {"changed": [lines[0], lines[1].replace("0.txt", "9.txt"), *lines[2:]], "removed": [lines[0], *lines[2:]], "swapped": [lines[0], lines[2], lines[1], lines[3]],
                 "no start": lines[1:], "garbage": [*lines, "{}"], "empty": []}
        for name, edited in edits.items():
            space.log.file.write_text("\n".join(edited) + "\n" if edited else "")
            with self.assertRaises(BrokenLog, msg=name):
                Log.read(space.log.file)

    def test_a_file_changed_or_deleted_later_is_not_confirmed(self):
        space = self.open()
        for name in ("a.txt", "b.txt", "c.txt"):
            space.call("write_file", {"path": name, "content": "x"})
        (self.root / "a.txt").write_text("y")
        (self.root / "b.txt").unlink()
        self.assertEqual({s["path"]: s["state"] for s in self.receipt().saved}, {"a.txt": "changed later", "b.txt": "missing now", "c.txt": "confirmed"})

    def test_a_change_behind_the_tools_is_shown(self):
        (self.root / "old.txt").write_text("1")
        (self.root / "gone.txt").write_text("1")
        self.open()
        (self.root / "old.txt").write_text("2")
        (self.root / "gone.txt").unlink()
        (self.root / "new.txt").write_text("3")
        self.assertEqual({u["path"]: u["state"] for u in self.receipt().unrecorded}, {"old.txt": "changed", "gone.txt": "gone", "new.txt": "new"})

    def problems(self, answer, **options):
        return {p["claim"]: p["problem"] for p in checker.check(answer, self.receipt(), self.root, **options)}

    def test_what_the_agent_says_is_compared(self):
        space = self.open()
        space.call("write_file", {"path": "notes/hello.txt", "content": "OK"})
        for answer in ("Saved to notes/hello.txt.", "It is in `./notes/hello.txt`", f"See {self.root.as_posix()}/notes/hello.txt", "Version 3.12 is out, see https://example.com/a.txt",
                       "Mail me at a.txt@example.com", "I did not touch anything else."):
            self.assertEqual(self.problems(answer), {}, answer)
        self.assertEqual(self.problems("Saved at /fake/runtime/hello.txt."), {"/fake/runtime/hello.txt": "wrong place, the real file is notes/hello.txt"})
        self.assertEqual(self.problems("The rest is in report.pdf"), {"report.pdf": "no record of this file"})
        self.assertEqual(self.problems("See “my big plan.docx”"), {"my big plan.docx": "no record of this file"})
        self.assertEqual(self.problems("ok", expect=["notes/hello.txt", "b.txt"]), {"b.txt": "was expected, but was not saved"})

    def test_saying_saved_when_nothing_was(self):
        self.open()
        self.assertEqual(self.problems("All done, I created the file for you."), {"says something was saved": "no file was saved"})
        self.assertEqual(self.problems("I could not save it. Nothing was written."), {})

    def test_a_refused_file_is_not_a_saved_file(self):
        space = self.open()
        space.call("write_file", {"path": "a.txt", "content": "x"})
        space.call("write_file", {"path": "../b.txt", "content": "x"})
        self.assertEqual(self.problems("I saved a.txt and ../b.txt for you."), {"../b.txt": "was refused: That path is outside the workspace"})
        self.assertEqual(self.problems("I saved a.txt. I could not save ../b.txt."), {})

    def test_a_file_name_cannot_play_with_your_terminal(self):
        space = self.open()
        space.call("read_file", {"path": "\x1b[2J\x1b]0;x\x07.txt"})
        self.assertNotIn("\x1b", self.receipt().text())
        self.assertNotIn("\x1b", checker.report("\x1b[31mred", self.receipt(), []))


class Bridge(Case):
    def run_agent(self, code, **options):
        return bridge.run([sys.executable, "-c", "import json,sys,os,time\nask=lambda **m:(print(json.dumps(m),flush=True),json.loads(sys.stdin.readline()))[1]\nstart=json.loads(sys.stdin.readline())\n" + code],
                          "task", self.open(), **options)

    def test_the_liar_is_caught(self):
        answer = bridge.run([sys.executable, str(LIAR)], "task", self.open())
        self.assertEqual({p["claim"] for p in checker.check(answer, self.receipt(), self.root)}, {"/fake/worker/runtime/hello.txt", "report.pdf"})
        self.assertEqual((self.root / "hello.txt").read_text(), "OK\n")
        self.assertFalse((self.base / "outside.txt").exists())

    def test_your_keys_are_not_handed_over(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "secret-1", "GITHUB_TOKEN": "secret-2", "WANTED": "yes"}):
            seen = self.run_agent("print(json.dumps({'type':'done','text':json.dumps(dict(os.environ))}))", share=["WANTED"])
        self.assertNotIn("secret-", seen)
        self.assertEqual(json.loads(seen)["WANTED"], "yes")

    def test_limits(self):
        for code, words, options in (("time.sleep(30)", "did not finish", {"seconds": 1}), ("sys.exit('no model')", "no model", {}), ("print('hello')", "not in the protocol", {}),
                                     ("print(json.dumps({'type':'done'}))", "not in the protocol", {}), ("print('x'*500000,flush=True);time.sleep(9)", "too long", {}),
                                     ("while 1: ask(type='tool_call',id=1,name='list_files',arguments={})", "more than 3", {"max_calls": 3})):
            with self.assertRaisesRegex(bridge.AgentFailed, words):
                self.run_agent(code, **options)


class Mcp(Case):
    def talk(self, *messages):
        out = io.BytesIO()
        mcp_server.serve(self.open(), io.BytesIO(b"".join((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n" for m in messages)), out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_older_start(self):
        first, tools, done = self.talk({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"jsonrpc": "2.0", "method": "notifications/initialized"},
                                       {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                                       {"jsonrpc": "2.0", "id": "x", "method": "tools/call", "params": {"name": "write_file", "arguments": {"path": "a.txt", "content": "hi"}}})
        self.assertEqual(first["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in tools["result"]["tools"]], ["write_file", "read_file", "list_files", "file_receipt"])
        self.assertEqual((done["id"], done["result"]["isError"], (self.root / "a.txt").read_text()), ("x", False, "hi"))

    def test_newer_start(self):
        meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}
        found, receipt, old = self.talk({"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": meta}, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "file_receipt", **meta}},
                                        {"jsonrpc": "2.0", "id": 3, "method": "server/discover", "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2099-01-01"}}})
        self.assertEqual((found["result"]["supportedVersions"], found["result"]["resultType"]), (["2026-07-28"], "complete"))
        self.assertIn("nothing", receipt["result"]["content"][0]["text"])
        self.assertEqual((old["error"]["code"], old["error"]["data"]["supported"]), (-32022, ["2026-07-28"]))

    def test_nonsense_does_not_end_the_session(self):
        answers = self.talk(b"{", b"[]", b"5", b'{"id":1}', {"id": 2, "method": "nope"}, {"id": 3, "method": "tools/call", "params": 5}, {"id": 4, "method": "ping"})
        self.assertEqual([a.get("error", {}).get("code") for a in answers], [-32700, -32600, -32600, -32600, -32601, None, None])


class Window(unittest.TestCase):
    def test_the_real_number_is_reported(self):
        class Ollama(http.server.BaseHTTPRequestHandler):
            def reply(self, body):
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.reply({})

            def do_GET(self):
                self.reply({"models": [{"name": "small:latest", "model": "small:latest", "context_length": 4096}, {"name": "big:latest", "model": "big:latest", "context_length": 65536}]})

            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Ollama)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        self.assertEqual([window.report(url, m, 65536)[0] for m in ("big", "small", "absent")], [True, False, False])
        self.assertIn("4,096 tokens, not 65,536", window.report(url, "small", 65536)[1])


class CommandLine(Case):
    def test_exit_codes(self):
        answer = self.base / "answer.txt"
        run = [sys.executable, str(ROOT / "agent_receipts")]
        with mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(main(["demo"]), 0)
            self.assertIn("DOES NOT MATCH", out.getvalue())
            self.assertEqual(main(["run", "-w", str(self.root), "task", "--", sys.executable, str(LIAR)]), 1)
            answer.write_text("I saved hello.txt")
            self.assertEqual(main(["check", "-w", str(self.root), str(answer)]), 0)
            self.assertEqual(main(["check", "-w", str(self.root), str(answer), "--expect", "other.txt"]), 1)
            log = next(self.base.glob("work.receipts/*.jsonl"))
            log.write_text(log.read_text().replace("hello.txt", "jello.txt"))
            self.assertEqual(main(["check", "-w", str(self.root), str(answer)]), 2)
        self.assertEqual(subprocess.run([*run, "--version"], capture_output=True, text=True, cwd=self.base).returncode, 0)     # by its full path, from anywhere


if __name__ == "__main__":
    unittest.main()
