"""Starts the packaged Linux window and checks that it works and stays off the network. Used by build-linux.yml.

    dbus-run-session -- xvfb-run -a python3 scripts/check_linux_app.py OUT_DIR PROGRAM [PROGRAM_FOR_STRACE]

1. PROGRAM: the window opens, its start screen runs the bundled engine, and the engine asks the Ollama address on this
   PC (a stand-in server here). The window and the WebKit processes run under the seccomp filter, the engine does not.
2. The same under strace: the window sets the filter before it starts WebKit, no process connects or sends to an address
   other than this PC's, only the engine gets an IP socket at all, and the engine ends without an error. (An AppImage cannot mount itself under strace, so give its extracted AppRun as the second program.)
Needs xdotool, ImageMagick and strace. Writes screenshot.png and strace.txt to OUT_DIR.
"""
import http.server
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

TITLE = "로컬 OCR"
LOCKED = ("local-ocr-app", "WebKitNetworkProcess", "WebKitWebProcess")
asked = []


class Ollama(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        asked.append(self.path)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"models": []}')


def wait(what, test, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        found = test()
        if found:
            return found
        time.sleep(0.5)
    screenshot()
    sys.exit(f"[error] not within {seconds} s: {what}. Running: {sorted(processes())}")


def screenshot():
    subprocess.run(["import", "-window", "root", str(Path(sys.argv[1]) / "screenshot.png")], check=True)


def processes():
    """{program name: value of Seccomp in /proc/PID/status} (2 = filter)."""
    out = {}
    for d in Path("/proc").glob("[0-9]*"):
        try:
            name = os.path.basename(os.readlink(d / "exe"))
            out[name] = re.search(r"^Seccomp:\s*(\d)", (d / "status").read_text(), re.M)[1]
        except OSError:  # ended, or not ours
            pass
    return out


def run(command, during):
    asked.clear()
    app = subprocess.Popen(command, start_new_session=True)
    try:
        wait("the window", lambda: subprocess.run(["xdotool", "search", "--name", TITLE], capture_output=True).stdout)
        wait("the engine's question to Ollama", lambda: asked)
        during()
    finally:
        os.killpg(app.pid, signal.SIGTERM)
        app.wait(30)


def settle():
    wait("the end of the engine's check", lambda: "local-ocr-engine" not in processes())
    time.sleep(5)  # let the page draw the answer


def check_locks():
    settle()
    screenshot()
    seccomp = processes()
    print("Seccomp:", {n: seccomp.get(n) for n in LOCKED})
    if any(seccomp.get(n) != "2" for n in LOCKED):
        sys.exit("[error] a process of the window runs without the filter")


def calls(text):
    """The lines of the trace, with a call that strace wrote in two parts ("<unfinished ...>", "resumed") as one."""
    begun, out = {}, []
    for line in text.splitlines():
        pid = line.split()[0]
        if line.endswith("<unfinished ...>"):
            begun[pid] = line.removesuffix("<unfinished ...>")
        elif m := re.match(r"\d+ +<\.\.\. \w+ resumed>(.*)", line):
            out.append(begun.pop(pid, f"{pid} ") + m[1])
        else:
            out.append(line)
    return out + list(begun.values())


def check_trace(trace):
    program, parent, bad, refused, local = {}, {}, [], 0, 0
    filtered, asking = False, set()
    lines = calls(trace.read_text(errors="replace"))
    for line in lines:  # who started whom; a child's own lines can come before the return of clone()
        pid = line.split()[0]
        if m := re.search(r"(?:clone3?|v?fork)\b.* = (\d+)$", line):
            parent[m[1]] = pid
        if (m := re.search(r'execve\("([^"]+)"', line)) and line.endswith("= 0"):
            program[pid] = os.path.basename(m[1])
            if program[pid].startswith("WebKit") and not filtered:
                sys.exit(f"[error] {program[pid]} was started before the filter")
        if "PR_SET_SECCOMP, SECCOMP_MODE_FILTER" in line and line.endswith("= 0") and program.get(pid) == "local-ocr-app":
            filtered = True

    def owner(pid):
        while pid not in program and pid in parent:
            pid = parent[pid]
        return program.get(pid, "?")

    for line in lines:
        who = owner(line.split()[0])
        if re.search(r"socket\(AF_INET6?,", line):
            if "EACCES" in line:
                refused += 1
            elif who != "local-ocr-engine":
                bad.append(f"{who}: {line}")
        elif "sa_family=AF_INET" in line and "recv" not in line:
            if re.search(r'inet_addr\("127\.0\.0\.1"\)|"::1"', line):
                local += 1
                asking.add(line.split()[0])
            else:
                bad.append(f"{who}: {line}")
    seen = set(program.values())
    print(f"strace: {len(lines)} calls of {sorted(seen)}; to this PC: {local}, refused IP sockets: {refused}, outside: {len(bad)}")
    if bad:
        sys.exit("[error] network use:\n" + "\n".join(bad[:20]))
    if not local or not {*LOCKED, "local-ocr-engine"} <= seen:
        sys.exit("[error] the trace does not cover the window, WebKit and the engine")
    ended = {line.split()[0] for line in lines if line.endswith("+++ exited with 0 +++")}
    if not asking | {pid for pid, name in program.items() if name == "local-ocr-engine"} <= ended:
        sys.exit("[error] the engine did not finish its check without an error")


def main():
    out, program = Path(sys.argv[1]), sys.argv[2]
    out.mkdir(parents=True, exist_ok=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 11434), Ollama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    run([program], check_locks)
    trace = out / "strace.txt"
    which = "trace=execve,prctl,clone,clone3,fork,vfork,socket,connect,sendto,sendmsg,sendmmsg"
    run(["strace", "-f", "-s", "300", "-e", which, "-o", str(trace), sys.argv[-1]], settle)
    check_trace(trace)


if __name__ == "__main__":
    main()
