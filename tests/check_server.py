#!/usr/bin/env python3
"""Start an MCP server over stdio and check that it behaves.

    python3 check_server.py [--call '{"name": "...", "arguments": {...}}'] [--timeout 10] -- command to start it

It checks the conversation, not everything the server could do. Use test data.
--call runs one of its tools for real, so choose a call that is safe. Without it, badly formed calls are sent only
to a tool that says it only reads, because a careless server may act before it checks.
"""
import argparse
import json
import queue
import subprocess
import sys
import threading


class Silent(Exception):
    pass


class Server:
    def __init__(self, command, timeout):
        self.timeout, self.lines, self.noise = timeout, queue.Queue(), []
        self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True)
        threading.Thread(target=self.listen, daemon=True).start()
        threading.Thread(target=lambda: self.noise.extend(self.child.stderr), daemon=True).start()

    def listen(self):
        for line in self.child.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, text):
        try:
            self.child.stdin.write(text + "\n")
            self.child.stdin.flush()
        except OSError:
            raise Silent("the server stopped")

    def read(self):
        try:
            line = self.lines.get(timeout=self.timeout)
        except queue.Empty:
            raise Silent(f"no answer after {self.timeout:g} s")
        if line is None:
            raise Silent("the server stopped")
        try:
            return json.loads(line)
        except ValueError:
            raise Silent(f"something other than JSON on standard output: {line.strip()[:80]!r}")

    def ask(self, method, params=None, number=1):
        self.send(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params or {}}))
        reply = self.read()
        if reply.get("id") != number:
            raise Silent(f"answered id {reply.get('id')!r} instead of {number}")
        return reply

    def close(self):
        self.child.stdin.close()
        try:
            self.child.wait(3)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()


def refused(reply):
    return "error" in reply or bool(reply.get("result", {}).get("isError"))


def check(command, call, timeout):
    failures = 0

    def line(good, name, detail=""):
        nonlocal failures
        failures += not good
        print(f"{'ok  ' if good else 'FAIL'}  {name}" + (f": {detail}" if detail else ""))

    server = Server(command, timeout)
    try:
        hello = server.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "check", "version": "1"}}).get("result", {})
        line(bool(hello.get("protocolVersion")) and "tools" in hello.get("capabilities", {}), "handshake",
             f"{hello.get('serverInfo', {}).get('name')} {hello.get('serverInfo', {}).get('version')}")
        server.send('{"jsonrpc":"2.0","method":"notifications/initialized"}')
        tools = server.ask("tools/list", number=2).get("result", {}).get("tools", [])
        line(bool(tools), "tool list", ", ".join(t["name"] for t in tools) or "empty")
        for tool in tools:
            text, schema = tool.get("description", ""), tool.get("inputSchema", {})
            line(len(text) >= 40, f"{tool['name']} has a useful description", f"{len(text)} characters")
            line(schema.get("type") == "object", f"{tool['name']} describes its inputs")
            line("readOnlyHint" in tool.get("annotations", {}), f"{tool['name']} says whether it only reads")
        if call:
            reply = server.ask("tools/call", call, 3)
            shown = json.dumps(reply.get("result", reply.get("error")), ensure_ascii=False)
            line(not refused(reply), "your call", shown[:300])
        safe = [tool["name"] for tool in tools if tool.get("annotations", {}).get("readOnlyHint") is True]
        name = call["name"] if call else safe[0] if safe else None
        known = call or {"name": name, "arguments": {}}  # a good call, spoiled by one argument too many
        bad = [("unknown tool", "tools/call", {"name": "no_such_tool", "arguments": {}}),
               ("unknown argument", "tools/call", {**known, "arguments": {**known.get("arguments", {}), "no_such_argument": 1}}),
               ("arguments of the wrong kind", "tools/call", {"name": name, "arguments": [1, 2]}),
               ("no tool name", "tools/call", {}),
               ("unknown method", "no/such/method", {})]
        if name is None:
            print("skip  badly formed calls: no tool says it only reads. Add --call with a safe call to run them.")
            bad = [entry for entry in bad if entry[0] not in ("unknown argument", "arguments of the wrong kind")]
        for number, (label, method, params) in enumerate(bad, 10):
            line(refused(server.ask(method, params, number)), f"refuses {label}")
        for label, text in (("broken JSON", "{not json"), ("a list instead of a message", "[]"), ("an empty object", "{}")):
            server.send(text)
            server.send('{"jsonrpc":"2.0","id":99,"method":"ping"}')
            reply = server.read()
            while reply.get("id") != 99:
                reply = server.read()
            line("result" in reply, f"still alive after {label}")
    except Silent as problem:
        line(False, "conversation", str(problem))
    finally:
        server.close()
    if failures and server.noise:
        print("\nThe server wrote:\n" + "".join(server.noise[-8:]).rstrip())
    print(f"\n{'Everything passed.' if not failures else str(failures) + ' to fix.'}")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--call", type=json.loads, help="a tool call to run for real, as JSON")
    parser.add_argument("--timeout", type=float, default=10)
    args = sys.argv[1:]
    cut = args.index("--") if "--" in args else len(args)
    given, command = parser.parse_args(args[:cut]), args[cut + 1:]
    if not command:
        parser.error("give the command that starts the server, after --")
    sys.exit(bool(check(command, given.call, given.timeout)))


if __name__ == "__main__":
    main()
