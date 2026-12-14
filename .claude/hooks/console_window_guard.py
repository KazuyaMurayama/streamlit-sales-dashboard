# -*- coding: utf-8 -*-
"""Console-window guard: stop launches that pop up console windows on Windows.

WHY (2026-12-11, user request for every repo)
---------------------------------------------
A manager script launched six background workers with
``creationflags = DETACHED_PROCESS (0x00000008) | CREATE_NEW_PROCESS_GROUP``.
A DETACHED child has NO console, so every console program it started
(claude -p hooks, bash, git, python) got a brand-new console, which Windows
Terminal shows as a new window. 13:39-~14:00 JST about 280 windows opened and
stole the user's keyboard focus. The user:
「うまくいく方法が見つかり次第、今後もその方法でやるように、グローバルの CLAUDE.md や
ソウルコンテンツのリポジトリにも保存しておく。複数のセッションを開くときにそれを必ず参照するように
何かしら仕組みを作り、今回のように窓が次々開くような問題を今後も起こさないようにさせる。」

MEASURED FIX (2026-12-13 17:26-17:33 JST): the same six workers launched with
``CREATE_NO_WINDOW (0x08000000) | CREATE_NEW_PROCESS_GROUP (0x00000200)``
(+ CREATE_BREAKAWAY_FROM_JOB 0x01000000) ran claude -p children for 5 minutes;
WindowsTerminal.exe + OpenConsole.exe stayed at 1 (sampled every 20 s, 15 samples).
The defective run produced ~14 windows per minute.

INVARIANT
---------
A launch made by the agent must not (a) start a process with no console that
will start console programs (DETACHED_PROCESS, pythonw, os.P_DETACH, Node
detached), nor (b) give a program a new visible console (CREATE_NEW_CONSOLE,
start / Start-Process without hiding, Windows Terminal, conhost, git-bash,
ShellExecute / os.startfile / Invoke-Item / explorer of a script or exe, WMI,
schtasks /it, WScript.Shell.Run / Exec, Process.Start with shell execute).

TWO LAYERS (a static reader cannot see every form; two attack rounds by another
model found 42, then 65 forms the reader missed):
  1. PreToolUse (Bash / PowerShell / Write / Edit / MultiEdit): read the command
     or the code and deny the forms above. Python is read with ast (constants,
     |=, attributes, dict items, function defaults, call-site arguments,
     returns, import aliases, conditional expressions). Commands are split into
     statements quote- and escape-aware and every command position is read
     (after do / then / = / if exist / @), with -Command / -c / /c / bash -c /
     Invoke-Expression / heredocs / piped code read recursively. An internal
     error on text that contains a launcher word denies (fail closed).
  2. PostToolUse (Bash / PowerShell): count WindowsTerminal.exe + OpenConsole.exe
     with the Toolhelp snapshot API. When the count is 3 or more above the
     lowest count seen in the session, tell the agent to stop what it launched
     and report (once per +3 step). This catches every form the reader misses,
     after the fact.

A deliberate window passes only with ``window-ok: 「<the user's words>」`` on the
launching line or up to 3 lines above it, and only when those words appear in a
user message of the transcript.

When a parallel-session launch (claude -p / --print) passes, the rule is
injected once per session as additionalContext.

Not covered by layer 1: code kept in strings and written to a file to run later,
values computed at run time (environment variables, config files), PowerShell
"$( )" inside strings, Register-ScheduledTask, COM other than WScript.Shell.

Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import ast
import json
import os
import re
import sys
import warnings

warnings.simplefilter("ignore")  # ast.parse of scripts with "\$" etc. must not print to stderr
sys.setrecursionlimit(3000)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_firing
except Exception:
    def _record_firing(*_a, **_k):
        return False

NAME = "console_window_guard"
STATE_DIR = os.path.join(os.path.expanduser("~"), ".claude", "state", NAME + "_seen")
WIN_DIR = os.path.join(os.path.expanduser("~"), ".claude", "state", NAME + "_windows")
PY_EXT = (".py", ".pyw")
JS_EXT = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
SH_EXT = (".ps1", ".psm1", ".sh", ".bash")
BAT_EXT = (".bat", ".cmd")
VBS_EXT = (".vbs", ".vbe", ".wsf")
SELF = ("console_window_guard.py", "test_console_window_guard.py")
MAX_TEXT = 400000

RULE = (
    "並行セッション・バックグラウンド処理を Windows で起動するときの規則（2026-12-11 約280窓の実害）:"
    " Python は creationflags=0x08000000|0x00000200（CREATE_NO_WINDOW|CREATE_NEW_PROCESS_GROUP、"
    "ジョブから抜けるなら |0x01000000）。DETACHED_PROCESS(0x8)・CREATE_NEW_CONSOLE(0x10)・pythonw・"
    "os.P_DETACH・Node の detached:true は使わない（コンソールの無い親から claude -p・bash・git が"
    "起動されるたびに新しいターミナル窓が開き、入力を奪う）。PowerShell は Start-Process -WindowStyle Hidden"
    "（または -NoNewWindow）、cmd の start は /b、Node は windowsHide:true。wt・conhost・git-bash は開かない。"
    " 起動後5分は WindowsTerminal.exe/OpenConsole.exe の数を数え、増えたら即全停止する。"
    " 依頼者が窓を見たいと言った場合だけ、起動する行かその3行上に「window-ok: 「依頼者の発言」」を書く"
    "（発言が会話に無い引用は通らない）。"
)

MARKER = re.compile(r"window-ok\s*:[^\n]*?「([^」\n]{4,})」")
BAD = 0x18
FLAG_NAMES = {
    "DETACHED_PROCESS": 0x8, "CREATE_NEW_CONSOLE": 0x10, "CREATE_NO_WINDOW": 0x08000000,
    "CREATE_NEW_PROCESS_GROUP": 0x200, "CREATE_BREAKAWAY_FROM_JOB": 0x01000000,
    "CREATE_UNICODE_ENVIRONMENT": 0x400, "CREATE_DEFAULT_ERROR_MODE": 0x04000000,
    "CREATE_SUSPENDED": 0x4, "NORMAL_PRIORITY_CLASS": 0x20, "IDLE_PRIORITY_CLASS": 0x40,
    "HIGH_PRIORITY_CLASS": 0x80, "BELOW_NORMAL_PRIORITY_CLASS": 0x4000,
    "ABOVE_NORMAL_PRIORITY_CLASS": 0x8000,
}
NAMED_FLAG = re.compile(r"\b(?:DETACHED_PROCESS|CREATE_NEW_CONSOLE|P_DETACH)\b")
HEX_BAD = re.compile(r"0[xX]0*(?:[0-9a-fA-F]*[89a-fA-F]|1[0-9a-fA-F])\b")
INT_LIT = re.compile(r"(?<![\w.])(0[xX][0-9a-fA-F_]+|\d[\d_]*)(?![\w.])")
LAUNCH_WORD = re.compile(
    r"(?i)creationflags|DETACHED_PROCESS|CREATE_NEW_CONSOLE|P_DETACH|Start-Process|\bsaps\b|\bstart\b|\bwt(?:\.exe)?\b"
    r"|conhost|pythonw|detached|startfile|ShellExecute|WScript|Invoke-Item|\bii\b|schtasks|Win32_Process|wmic"
    r"|Process\]::Start|\.Start\(\)|git-bash|mintty|spawn|Popen")
DOC_TARGET = re.compile(
    r"(?i)^(?:https?:|mailto:|ms-settings:|file:|shell:(?!.*windowsterminal))"
    r"|\.(?:html?|pdf|txt|md|png|jpe?g|gif|svg|csv|xlsx?|docx?|pptx?|json|log|mp4|mp3|wav)$")
URL = re.compile(r"(?i)^(?:https?|file|mailto):")
GUI_TARGET = {"notepad", "code", "chrome", "msedge", "firefox", "explorer", "mspaint", "calc", "winword", "excel",
              "powerpnt", "msiexec", "obs64", "typeless", "notepad++"}
CONSOLE_PROGS = {"claude", "codex", "python", "python3", "py", "pythonw", "node", "npx", "npm", "bash", "sh", "git",
                 "powershell", "pwsh", "cmd", "wsl", "uv", "uvx", "deno", "bun", "conhost", "wt", "java", "ruby",
                 "perl", "go", "cargo", "dotnet", "docker", "gh", "make", "ffmpeg", "git-bash", "mintty", "curl",
                 "ssh", "pip", "pipx", "poetry", "yarn", "pnpm", "tsx", "ts-node"}
ALWAYS_WINDOW = {"wt", "windowsterminal", "conhost", "git-bash", "mintty"}
SCRIPT_EXT = re.compile(r"(?i)\.(?:bat|cmd|ps1|py|sh|vbs|com)$")
EXEC_EXT = re.compile(r"(?i)\.(?:bat|cmd|exe|ps1|py|vbs|com|sh)$")
TEXT_CMDS = {"grep", "egrep", "fgrep", "rg", "findstr", "select-string", "sls", "echo", "printf", "write-host",
             "write-output", "write-error", "write-verbose", "write-warning", "write-debug", "write-information",
             "cat", "type", "head", "tail", "less", "more", "wc", "get-content", "gc", "out-file", "add-content",
             "set-content", "test-path", "ls", "dir", "rem", "::", "jq", "awk", "diff", "cut", "sort", "uniq"}
GIT_TEXT = {"grep", "commit", "log", "show", "diff", "tag", "notes", "blame", "status", "add", "ls-files", "ls-tree"}
PS_VALUE_PARAMS = ("-argumentlist", "-workingdirectory", "-windowstyle", "-redirectstandardoutput",
                   "-redirectstandarderror", "-redirectstandardinput", "-credential", "-verb", "-environment")
CTRL_WORDS = {"do", "then", "else", "elif", "=", "-and", "-or", "!", "time", "xargs", "sudo", "exec", "call", "nohup",
              "env", "&", ".", "foreach", "%"}


# ================================================================ shell-like text
def _tokens(seg):
    """Quote- and escape-aware split -> list of (text, quoted)."""
    out, cur, q, quoted, i, n = [], [], None, False, 0, len(seg)
    while i < n:
        c = seg[i]
        if q:
            if q == '"' and c in "\\`" and i + 1 < n and seg[i + 1] in '"`\\$':
                cur.append(seg[i + 1])
                i += 2
                continue
            if c == q:
                q = None
            else:
                cur.append(c)
        elif c in "'\"":
            q, quoted = c, True
        elif c.isspace() or c == ",":
            if cur or quoted:
                out.append(("".join(cur), quoted))
            cur, quoted = [], False
        else:
            cur.append(c)
        i += 1
    if cur or quoted:
        out.append(("".join(cur), quoted))
    # Git Bash writes cmd switches as //b //c (a single / is turned into a drive path)
    return [("/" + t[2:], q) if re.match(r"^//[A-Za-z]{1,3}$", t) else (t, q) for t, q in out]


def _split_statements(text):
    """Split on newline ; | & { } outside quotes; ( ) become spaces (their content stays in the statement)."""
    segs, cur, q, i, n = [], [], None, 0, len(text)
    while i < n:
        c = text[i]
        if q:
            cur.append(c)
            if q == '"' and c in "\\`" and i + 1 < n:
                cur.append(text[i + 1])
                i += 2
                continue
            if c == q:
                q = None
        elif c in "'\"":
            q = c
            cur.append(c)
        elif c in "\n;|&{}":
            segs.append("".join(cur))
            cur = []
        elif c in "()":
            cur.append(" ")
        else:
            cur.append(c)
        i += 1
    segs.append("".join(cur))
    return [s for s in (x.strip() for x in segs) if s]


def _strip_hash_comments(text):
    """Drop `#...` outside quotes (bash / PowerShell), and <# #> blocks."""
    text = re.sub(r"(?s)<#.*?#>", "", text)
    out = []
    for line in text.split("\n"):
        q, cut, i = None, len(line), 0
        while i < len(line):
            c = line[i]
            if q:
                if q == '"' and c in "\\`":
                    i += 2
                    continue
                if c == q:
                    q = None
            elif c in "'\"":
                q = c
            elif c == "#" and (i == 0 or line[i - 1].isspace()) and not line[i:].startswith("#!"):
                if "window-ok" not in line[i:]:
                    cut = i
                break
            i += 1
        out.append(line[:cut])
    return "\n".join(out)


def _base(tok):
    b = re.split(r"[\\/]", tok.strip("\"'"))[-1].lower()
    for ext in (".exe", ".cmd", ".bat"):
        if b.endswith(ext) and b[:-len(ext)] in CONSOLE_PROGS | ALWAYS_WINDOW | {"windowsterminal"}:
            return b[:-len(ext)]
    return b[:-4] if b.endswith(".exe") else b


def _ps_param(tok, names):
    t = tok.lower()
    return t.startswith("-") and len(t) >= 3 and any(n.startswith(t) for n in names)


def _var_value(name, whole):
    """PowerShell / bash: the right-hand side assigned to $name (or name=) in the whole text."""
    nm = re.escape(name.lstrip("$@{}").rstrip("}"))
    m = None
    for m in re.finditer(r"(?im)^\s*\$?" + nm + r"\s*=\s*(.+)$", whole):
        pass
    return m.group(1) if m else None


def _target_verdict(target, rest, whole, depth=0):
    """'ok' (no console window), 'bad', or 'unknown' for a program started in a new window."""
    t = target.strip()
    if not t:
        return "ok"
    if re.match(r"^[$@]\{?[\w:]+\}?$", t):
        rhs = _var_value(t, whole)
        if re.match(r"(?i)^[$@]\{?(?:env:)?\w*(?:url|uri|link|html|pdf|report|document)\w*\}?$", t):
            return "ok"  # $url / $reportPath: a document whatever the assignment looks like
        if rhs is None or depth > 3:
            if re.match(r"(?i)^[$@]\{?(?:env:)?\w*(?:url|uri|link|html|page|doc|pdf|report)\w*\}?$", t):
                return "ok"
            if t.startswith("@") and re.search(r"(?i)WindowStyle\s*=\s*['\"]?Hidden", whole):
                return "ok"
            return "bad"
        if t.startswith("@") and re.search(r"(?i)WindowStyle\s*=\s*['\"]?Hidden", rhs + "\n" + whole):
            return "ok"
        if re.search(r"(?i)Get-Command|Resolve-Path|where(?:\.exe)?\b", rhs):
            return "bad"
        toks = [x for x, _ in _tokens(rhs.replace("(", " ").replace(")", " "))]
        for x in toks:
            if DOC_TARGET.search(x.strip("'\"")):
                return "ok"
        for x in toks:
            if _base(x) in CONSOLE_PROGS | ALWAYS_WINDOW or SCRIPT_EXT.search(x.strip("'\"")):
                return "bad"
        return "bad"
    if re.match(r"(?i)^(?:Join-Path|Resolve-Path|Get-Item|Get-ChildItem|Convert-Path)$", t):
        for x, _ in rest:
            if DOC_TARGET.search(x):
                return "ok"
        return "bad"
    if re.match(r"(?i)^(?:Get-Command|gcm|where)$", t):
        return "bad"
    if DOC_TARGET.search(t) or re.match(r"^[a-z][\w+.-]*://", t, re.I) and not URL.match(t) and not t.lower().startswith("file:"):
        return "ok"
    b = _base(t)
    if b in ALWAYS_WINDOW:
        return "bad"
    if b in GUI_TARGET:
        if b == "explorer" and not any(x.lower().startswith("/select") for x, _ in rest) and any(EXEC_EXT.search(x) and not x.startswith("/") or "windowsterminal" in x.lower()
                                   for x, _ in rest if not URL.match(x)):
            return "bad"
        return "ok"
    if b in CONSOLE_PROGS or SCRIPT_EXT.search(t):
        return "bad"
    if t.lower().endswith(".exe"):
        return "ok" if re.search(r"[\\/]", t) else "bad"  # full path of a GUI app vs a bare console tool
    if re.search(r"[\\/]", t) and not re.search(r"\.[\w-]{1,20}$", t):
        return "bad"  # .\run_workers -> resolved through PATHEXT to a script
    return "ok"  # bare word that is not a known console program: a folder, an app alias


def _check_start(c0, toks, whole, depth):
    """toks: tokens after start / Start-Process. Returns a violation label or None."""
    low = [t.lower() for t, _ in toks]
    ps = c0 in ("start-process", "saps") or bool(low and low[0].startswith("-"))
    if ps:
        # pythonw / wt open a window (or a window-less parent) whatever Start-Process is told
        tgt0 = next((toks[i + 1][0] for i, t in enumerate(low[:-1]) if _ps_param(t, ("-filepath",))),
                    next((t for t, _ in toks if not t.startswith("-")), ""))
        if _base(tgt0) in ALWAYS_WINDOW | {"pythonw"} or tgt0.lower().endswith(".pyw"):
            return "Start-Process で常に窓を開くプログラム（wt・pythonw）"
        if any(_ps_param(t, ("-nonewwindow",)) for t in low):
            return None
        for i, t in enumerate(low):
            if _ps_param(t, ("-windowstyle",)) and i + 1 < len(low) and low[i + 1] == "hidden":
                return None
            if _ps_param(t, ("-verb",)) and i + 1 < len(low) and low[i + 1] == "runas":
                return None  # elevation: a UAC-approved window, cannot be hidden by -NoNewWindow
        target, i = None, 0
        while i < len(toks):
            t, _ = toks[i]
            tl = t.lower()
            if _ps_param(tl, ("-filepath",)):
                target = toks[i + 1][0] if i + 1 < len(toks) else ""
                rest = toks[i + 2:]
                break
            if _ps_param(tl, PS_VALUE_PARAMS):
                i += 2
                continue
            if tl.startswith("-"):
                i += 1
                continue
            target, rest = t, toks[i + 1:]
            break
        if target is None:
            return None
        v = _target_verdict(target, rest, whole)
        return None if v == "ok" else "Start-Process で窓を開く（-WindowStyle Hidden か -NoNewWindow が無い）"
    # cmd start: start ["title"] [/options] program args
    i, title_done = 0, False
    while i < len(toks):
        t, quoted = toks[i]
        tl = t.lower()
        if tl == "/b":
            # /b runs in the same console; programs that always open their own window still do
            j = i + 1
            while j < len(toks) and toks[j][0].startswith("/"):
                j += 1
            if j < len(toks) and _base(toks[j][0]) in ALWAYS_WINDOW:
                return "start /b でも窓を開くプログラム"
            return None
        if tl.startswith("/"):
            i += 2 if tl == "/d" else 1
            continue
        if quoted and not title_done and i + 1 < len(toks):
            title_done = True
            i += 1
            continue
        v = _target_verdict(t, toks[i + 1:], whole)
        return None if v == "ok" else "start で窓を開く（/b が無い）"
    return None


def _payload_kind(word):
    w = _base(word)
    if w in ("python", "python3", "py", "uv", "pythonw"):
        return "py"
    if w in ("node", "deno", "bun", "tsx", "ts-node"):
        return "js"
    if w in ("powershell", "pwsh"):
        return "ps"
    if w in ("bash", "sh", "zsh"):
        return "sh"
    if w == "cmd":
        return "cmd"
    return None


def scan_shell(text, kind="cmdline", depth=0):
    """Return list of (pattern, excerpt) for Bash / PowerShell / bat text."""
    v = []
    if depth > 4 or not text:
        return v
    if kind == "bat":
        text = re.sub(r"(?im)^\s*@?(?:rem\b|::).*$", "", text)
        text = re.sub(r"\^\r?\n", " ", text)
    else:
        text = _strip_hash_comments(text)
    text = re.sub(r"`\r?\n", " ", text)          # PowerShell line continuation
    text = re.sub(r"\\\r?\n", " ", text)         # bash line continuation

    # heredoc bodies: read as code of the program that consumes them (the first word of the head line)
    def _heredoc(m):
        head, body = m.group(1), m.group(3)
        hk = None
        for part in _split_statements(head.split("<<")[0]):
            tk = _tokens(part)
            if tk:
                w0 = tk[0][0]
                if w0.lower() == "uv" and len(tk) > 1 and tk[1][0] == "run":
                    hk = "py"
                elif w0.lower() in ("cat", "tee") and re.search(r">\s*\S+\.(\w+)", head):
                    ext = re.search(r">\s*\S+\.(\w+)", head).group(1).lower()
                    hk = {"py": "py", "pyw": "py", "js": "js", "mjs": "js", "ts": "js", "ps1": "ps", "sh": "sh",
                          "bat": "bat", "cmd": "bat", "vbs": "vbs"}.get(ext)
                else:
                    hk = _payload_kind(w0)
        if hk == "py":
            v.extend(scan_python(body))
        elif hk == "js":
            v.extend(scan_js(body))
        elif hk == "vbs":
            v.extend(scan_vbs(body))
        elif hk in ("ps", "sh", "bat", "cmd"):
            v.extend(scan_shell(body, "bat" if hk == "bat" else "cmdline", depth + 1))
        return head + "\n"
    text = re.sub(r"(?s)([^\n]*<<-?\s*['\"]?(\w+)['\"]?[^\n]*)\n(.*?)\n\s*\2\b[^\n]*(?=\n|$)", _heredoc, text)

    def _herestr(m):
        head = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
        mk = re.search(r"\S+\.(py|pyw|js|mjs|ps1|bat|cmd|sh|vbs)\b", head, re.I)
        if mk:
            v.extend(find_violations(m.group(2), _kind_for_path("x." + mk.group(1)), whole_check=False))
        return "'HS'"
    text = re.sub(r"(?s)@(['\"])[ \t]*\r?\n(.*?)\r?\n\1@", _herestr, text)

    # python -c / node -e / --eval payloads, also $'...' (ANSI-C) strings; and `echo '<code>' | python`
    def _inline(m):
        body = m.group(4)
        if m.group(3) == "$'":
            body = body.encode("latin-1", "backslashreplace").decode("unicode_escape", "replace")
        body = body.replace('\\"', '"')
        k = _payload_kind(m.group(1))
        v.extend(scan_python(body) if k == "py" else scan_js(body) if k == "js" else [])
        return m.group(1) + " "
    text = re.sub(r"(?s)(\b(?:python[\d.]*|py|uv\s+run\s+python|node|deno)(?:\.exe)?)\b[^\n;|&]*?\s(?:-c|-e|--eval|-p)\s+(\$'|(['\"]))(.*?)(?<!\\)(?(3)\3|')",
                  _inline, text)
    for m in re.finditer(r"(?s)\b(?:echo|printf)\s+(['\"])(.*?)(?<!\\)\1\s*\|\s*(python[\d.]*|py|node)\b", text):
        v.extend(scan_python(m.group(2)) if _payload_kind(m.group(3)) == "py" else scan_js(m.group(2)))
    # $( ... ) runs even inside double quotes, which the statement splitter keeps whole
    for m in re.finditer(r"\$\(", text):
        i, lvl = m.end(), 1
        while i < len(text) and lvl:
            lvl += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        inner = text[m.end():i - 1]
        if LAUNCH_WORD.search(inner):
            v.extend(scan_shell(inner, kind, depth + 1))
    for seg in _split_statements(text):
        v.extend(_scan_segment(seg, text, depth))
    return v


def _nocomment(t):
    return re.sub(r"(?m)(?:^|\s)(?:#|//|::|rem\s).*$", "", t or "")


def _sub_flags(old, new):
    """An edit / substitution that turns a safe flag into a window flag."""
    return bool((NAMED_FLAG.search(new) and not NAMED_FLAG.search(old))
                or (HEX_BAD.search(new) and re.search(r"(?i)0x0*8000000|CREATE_NO_WINDOW|creationflags", old + new))
                or (re.search(r"(?i)detached\s*:\s*true", new) and not re.search(r"(?i)detached\s*:\s*true", old))
                or (re.search(r"(?i)hidden|CREATE_NO_WINDOW|0x0*8000000|windowsHide|NoNewWindow|/b\b", old)
                    and not re.search(r"(?i)hidden|CREATE_NO_WINDOW|0x0*8000000|windowsHide|NoNewWindow|/b\b", new)
                    and re.search(r"(?i)WindowStyle|creationflags|windowsHide|Start-Process|\bstart\s+[\"/]|\bcmd\b.*\bstart\b", new)))


def _scan_segment(seg, whole, depth):
    toks = _tokens(seg)
    ex = seg.strip()[:120]
    if not toks:
        return []
    c0 = _base(toks[0][0]).lstrip("@")
    low = [t.lower() for t, _ in toks]
    m = re.search(r"(?i)-replace\s+(['\"])(.*?)\1\s*,?\s*(['\"])(.*?)\3", seg)
    if m and _sub_flags(m.group(2), m.group(4)):
        return [("-replace で旗を DETACHED/NEW_CONSOLE に戻す", ex)]
    if c0 in TEXT_CMDS or (c0 == "git" and len(low) > 1 and any(x in GIT_TEXT for x in low[1:3])):
        # text commands; Set-Content / Add-Content that write a script are read as that script
        if c0 in ("set-content", "add-content", "out-file"):
            path = next((toks[i + 1][0] for i, t in enumerate(low[:-1]) if _ps_param(t, ("-path", "-filepath"))), "")
            val = next((toks[i + 1][0] for i, t in enumerate(low[:-1]) if _ps_param(t, ("-value",))), "")
            k = _kind_for_path(path)
            if k and val:
                return find_violations(val, k, whole_check=False)
        return []
    if c0 in ("sed", "perl"):
        for t, _ in toks:
            m = re.match(r"^s(.)(.*?)\1(.*?)\1", t)
            if m and _sub_flags(m.group(2), m.group(3)):
                return [("置換で旗を DETACHED/NEW_CONSOLE に戻す", ex)]
        return []
    out = []
    # every command position: 0, after control words, after `if exist X`, after `=`
    positions = [0]
    for i, t in enumerate(low):
        if t in CTRL_WORDS or t.endswith("=") and t != "=" and not re.match(r"^-\w", t):
            positions.append(i + 1)
        if i in positions and re.match(r"^[a-z_]\w*=", t) and not t.endswith("="):
            positions.append(i + 1)  # MSYS_NO_PATHCONV=1 cmd /c start ...
        if t == "exist" and i + 2 <= len(low):
            positions.append(i + 2)
        if t in ("start-process", "saps", "invoke-expression", "iex") and i not in positions:
            positions.append(i)
    if c0 == "for" or c0 == "foreach":
        positions += [i + 1 for i, t in enumerate(low) if t == "do" or t.endswith(")")]
    seen = set()
    for p in positions:
        if p >= len(toks) or p in seen:
            continue
        seen.add(p)
        r = _scan_command(toks[p:], seg, whole, depth)
        if r:
            out.append((r, ex))
            break
    if not out and re.search(r"(?i)\[(?:System\.)?Diagnostics\.Process\]::Start\b", seg):
        args = re.search(r"(?i)::Start\s*[ (]\s*(['\"])([^'\"]*)\1", whole[whole.find(seg):] if seg in whole else seg)
        prog = args.group(2) if args else None
        psi_safe = re.search(r"(?i)CreateNoWindow\s*=\s*\$true|UseShellExecute\s*=\s*\$false", whole)
        if prog is not None:
            if _target_verdict(prog, [], whole) != "ok":
                out.append(("[Diagnostics.Process]::Start で窓を開く", ex))
        elif not psi_safe:
            out.append(("[Diagnostics.Process]::Start（窓を隠していない）", ex))
    if not out and re.search(r"(?i)\$\w+\.Start\s*$", seg) and re.search(r"(?i)New-Object\s+System\.Diagnostics\.Process\b", whole) \
            and not re.search(r"(?i)CreateNoWindow\s*=\s*\$true|UseShellExecute\s*=\s*\$false", whole):
        out.append(("Process.Start()（UseShellExecute の既定で窓が出る）", ex))
    if not out and re.search(r"(?i)WScript\.Shell", whole) and re.search(r"(?i)\.Run\b", seg):
        mm = re.search(r"(?i)\.Run\s+(.*?)(?:\s+(\d+))?\s*(?:\s+\$?(?:true|false))?\s*$", seg)
        if not mm or mm.group(2) != "0":
            out.append(("WScript.Shell.Run を表示状態で起動", ex))
    return out


def _scan_command(toks, seg, whole, depth):
    c = toks[0][0]
    if re.match(r"^\$?[A-Za-z_][\w:]*=", c):
        return None  # an assignment (W=/path/wt, $wt='...\\wt'): the value is not run
    c0 = _base(c).lstrip("@")
    low = [t.lower() for t, _ in toks]
    if c0 in TEXT_CMDS:
        return None
    if c0 == "cmd":
        for i, t in enumerate(low[1:], 1):
            if t in ("/c", "/k", "//c", "//k"):
                rest = toks[i + 1:]
                if len(rest) == 1 and rest[0][1]:
                    sub = scan_shell(rest[0][0], "bat", depth + 1)
                    return sub[0][0] if sub else None
                return _scan_command(rest, seg, whole, depth + 1) if rest else None
        return None
    if c0 in ("powershell", "pwsh", "bash", "sh"):
        for i, t in enumerate(low[1:], 1):
            if _ps_param(t, ("-command", "-encodedcommand")) or t in ("-c", "-lc"):
                if i + 1 < len(toks) and toks[i + 1][0] != "-":
                    sub = scan_shell(toks[i + 1][0], "cmdline", depth + 1)
                    return sub[0][0] if sub else None
        return None
    if c0 in ("invoke-expression", "iex") and len(toks) > 1:
        sub = scan_shell(toks[1][0], "cmdline", depth + 1)
        return sub[0][0] if sub else None
    if c0 in ("start", "start-process", "saps") and c.lower().lstrip("@") in ("start", "start-process", "saps"):
        return _check_start(c0, toks[1:], whole, depth)
    if c0 in ALWAYS_WINDOW or c0 == "windowsterminal":
        return "Windows Terminal・conhost・git-bash を開く"
    if c in ("&", ".") and len(toks) > 1:
        return _scan_command(toks[1:], seg, whole, depth)
    if re.match(r"^\$\w+$", c) and _var_value(c, whole) and any(
            _base(x) in ALWAYS_WINDOW for x, _ in _tokens(_var_value(c, whole))):
        return "Windows Terminal を変数経由で開く"
    if c0 == "pythonw" and len(toks) > 1:
        return "pythonw（コンソールの無い親）で起動"
    if c0 == "explorer" and _target_verdict(c, toks[1:], whole) == "bad":
        return "explorer でスクリプト・exe・Terminal を開く"
    if c0 in ("invoke-item", "ii") and any(EXEC_EXT.search(t) for t, _ in toks[1:]):
        return "Invoke-Item でスクリプト・exe を開く"
    if c0 == "schtasks" and "/it" in low and "/create" in low:
        return "schtasks /it で対話セッションに起動"
    if c0 in ("invoke-cimmethod", "invoke-wmimethod") and re.search(r"(?i)win32_process", seg) \
            and re.search(r"(?i)\bcreate\b", seg) and not re.search(r"(?i)showwindow", whole):
        return "WMI Win32_Process.Create"
    if c0 == "wmic" and "process" in low and "create" in low:
        return "wmic process call create"
    return None


def _bad_literal(s):
    for lit in INT_LIT.findall(s):
        try:
            if int(lit.replace("_", ""), 0) & BAD:
                return True
        except ValueError:
            pass
    return False


# ================================================================ Python
class _Py(object):
    """Collects every value that may flow into a name, attribute, dict item, parameter or return."""

    def __init__(self, tree):
        self.env = {}       # key -> list of value nodes
        self.funcs = {}     # name -> FunctionDef
        add = lambda k, v: self.env.setdefault(k, []).append(v)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                tg = node.targets if isinstance(node, ast.Assign) else [node.target]
                val = node.value
                if val is None:
                    continue
                for t in tg:
                    if isinstance(t, ast.Name):
                        add(t.id, val)
                    elif isinstance(t, ast.Attribute):
                        add("." + t.attr, val)
                    elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name):
                        k = t.slice.value if isinstance(t.slice, ast.Constant) else None
                        if isinstance(k, str):
                            add("%s[%s]" % (t.value.id, k), val)
                    elif isinstance(t, (ast.Tuple, ast.List)) and isinstance(val, (ast.Tuple, ast.List)):
                        for a, b in zip(t.elts, val.elts):
                            if isinstance(a, ast.Name):
                                add(a.id, b)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs[node.name] = node
                a = node.args
                pos = a.posonlyargs + a.args if hasattr(a, "posonlyargs") else a.args
                for p, d in zip(pos[len(pos) - len(a.defaults):], a.defaults):
                    add(p.arg, d)
                for p, d in zip(a.kwonlyargs, a.kw_defaults):
                    if d is not None:
                        add(p.arg, d)
                for r in ast.walk(node):
                    if isinstance(r, ast.Return) and r.value is not None:
                        add("()" + node.name, r.value)
            elif isinstance(node, ast.ImportFrom):
                for al in node.names:
                    if al.name in FLAG_NAMES or al.name == "P_DETACH":
                        add(al.asname or al.name, ast.Constant(FLAG_NAMES.get(al.name, 8)))
        for node in ast.walk(tree):  # call-site arguments of local functions
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in self.funcs:
                fd = self.funcs[node.func.id]
                pos = (fd.args.posonlyargs if hasattr(fd.args, "posonlyargs") else []) + fd.args.args
                for p, a in zip(pos, node.args):
                    add(p.arg, a)
                for kw in node.keywords:
                    if kw.arg:
                        add(kw.arg, kw.value)

    def _union(self, nodes, depth):
        vals = [self.val(n, depth + 1) for n in nodes]
        vals = [x for x in vals if x is not None]
        if not vals:
            return None
        out = 0
        for x in vals:
            out |= x
        return out

    def val(self, n, depth=0):
        return self._memo("v", self._val, n, depth)

    def _memo(self, kind, fn, n, depth):
        """Each node is resolved once (a name assigned N times nested D deep was N**D steps)."""
        if n is None:
            return None
        cache = self.__dict__.setdefault("_cache", {})
        key = (kind, id(n))
        if key in cache:
            return cache[key]
        self._steps = getattr(self, "_steps", 0) + 1
        if self._steps > 200000:
            return None
        cache[key] = None  # a cycle resolves to unknown
        r = fn(n, depth)
        cache[key] = r
        return r

    def _val(self, n, depth=0):
        if depth > 12 or n is None:
            return None
        if isinstance(n, ast.Constant) and isinstance(n.value, int) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in FLAG_NAMES:
                return FLAG_NAMES[n.id]
            return self._union(self.env.get(n.id, []), depth)
        if isinstance(n, ast.Attribute):
            if n.attr in FLAG_NAMES:
                return FLAG_NAMES[n.attr]
            if n.attr == "P_DETACH":
                return 0x8
            return self._union(self.env.get("." + n.attr, []), depth)
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.BitOr, ast.Add)):
            a, b = self.val(n.left, depth + 1), self.val(n.right, depth + 1)
            if a is None and b is None:
                return None
            return (a or 0) | (b or 0)
        if isinstance(n, ast.IfExp):
            return self._union([n.body, n.orelse], depth)
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name):
            k = n.slice.value if isinstance(n.slice, ast.Constant) else None
            got = self.env.get("%s[%s]" % (n.value.id, k), [])
            for d in self.env.get(n.value.id, []):
                if isinstance(d, ast.Dict):
                    got += [v for kk, v in zip(d.keys, d.values) if isinstance(kk, ast.Constant) and kk.value == k]
            return self._union(got, depth)
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name) and n.func.id == "getattr" and len(n.args) >= 2:
                if isinstance(n.args[1], ast.Constant) and n.args[1].value in FLAG_NAMES:
                    return FLAG_NAMES[n.args[1].value]
                return self.val(n.args[2], depth + 1) if len(n.args) > 2 else None
            if isinstance(n.func, ast.Name) and n.func.id in self.funcs:
                return self._union(self.env.get("()" + n.func.id, []), depth)
        return None

    def kw_items(self, n, key, depth=0):
        """Values of `key` in a **kwargs expression."""
        if depth > 6 or n is None:
            return []
        if isinstance(n, ast.Dict):
            return [v for k, v in zip(n.keys, n.values) if isinstance(k, ast.Constant) and k.value == key]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "dict":
            return [k.value for k in n.keywords if k.arg == key]
        if isinstance(n, ast.Name):
            out = list(self.env.get("%s[%s]" % (n.id, key), []))
            for d in self.env.get(n.id, []):
                out += self.kw_items(d, key, depth + 1)
            return out
        return []

    def strs(self, n, depth=0):
        return self._memo("s", self._strs, n, depth)

    def _strs(self, n, depth=0):
        """String constants of a str / list / tuple / name / simple string call, or None."""
        if depth > 8 or n is None:
            return None
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return [n.value]
        if isinstance(n, ast.Attribute) and n.attr in ("executable", "_base_executable") and _fq(n).startswith("sys"):
            return ["python"]
        if isinstance(n, ast.Name):
            for d in reversed(self.env.get(n.id, [])):
                s = self.strs(d, depth + 1)
                if s:
                    return s
            return None
        if isinstance(n, (ast.List, ast.Tuple)):
            out = []
            for e in n.elts:
                s = self.strs(e, depth + 1)
                out.append(s[0] if s else "X")
            return out
        if isinstance(n, ast.JoinedStr):
            return ["".join(v.value if isinstance(v, ast.Constant) else "X" for v in n.values)]
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Mod)):
            a = self.strs(n.left, depth + 1) or ["X"]
            if isinstance(n.op, ast.Mod):
                return [a[0]]
            b = self.strs(n.right, depth + 1) or ["X"]
            return [a[0] + b[0]]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr == "format":
                return self.strs(n.func.value, depth + 1)
            if n.func.attr == "replace" and len(n.args) >= 2:
                s = self.strs(n.args[1], depth + 1)
                return s
            if n.func.attr == "join" and n.args and _fq(n.func).endswith("path.join"):
                s = self.strs(n.args[-1], depth + 1)
                return s
            if n.func.attr in ("abspath", "realpath", "normpath") and n.args:
                return self.strs(n.args[0], depth + 1)
        return None


def _fname(func):
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _fq(func):
    parts = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        parts.append(func.id)
    return ".".join(reversed(parts))


LAUNCH_CALLS = ("system", "popen", "Popen", "run", "call", "check_call", "check_output", "getoutput",
                "getstatusoutput", "create_subprocess_shell", "create_subprocess_exec")


def scan_python(src):
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return _scan_python_fallback(src)
    py = _Py(tree)
    v = []
    lines = src.split("\n")

    def line_of(node):
        ln = getattr(node, "lineno", 0)
        return lines[ln - 1].strip()[:120] if 0 < ln <= len(lines) else ""
    # an Edit fragment that is only a flag expression (the file could not be rebuilt)
    if len(tree.body) == 1 and isinstance(tree.body[0], ast.Expr) and isinstance(tree.body[0].value, (ast.BinOp, ast.Constant, ast.Name, ast.Attribute)):
        x = py.val(tree.body[0].value)
        if x is not None and x & BAD and re.search(r"0[xX]|\||DETACHED|NEW_CONSOLE", src):
            v.append(("旗の数値に DETACHED/NEW_CONSOLE", src.strip()[:120]))
    wscript = "WScript.Shell" in src
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        ex = line_of(node)
        name, fq = _fname(node.func), _fq(node.func)
        is_launch = name in LAUNCH_CALLS or name.startswith(("spawn", "CreateProcess"))
        for kw in node.keywords:
            if kw.arg == "creationflags":
                x = py.val(kw.value)
                if x is not None and x & BAD:
                    v.append(("creationflags に DETACHED_PROCESS/CREATE_NEW_CONSOLE", ex))
            elif kw.arg is None and is_launch:
                for item in py.kw_items(kw.value, "creationflags"):
                    x = py.val(item)
                    if x is not None and x & BAD:
                        v.append(("**kwargs の creationflags に DETACHED/NEW_CONSOLE", ex))
        if name.startswith("CreateProcess") and len(node.args) > 5:
            x = py.val(node.args[5])
            if x is not None and x & BAD:
                v.append(("CreateProcess の旗に DETACHED/NEW_CONSOLE", ex))
        if name.startswith("spawn") and fq.startswith("os.") and node.args:
            x = py.val(node.args[0])
            if isinstance(node.args[0], ast.Attribute) and node.args[0].attr == "P_DETACH":
                v.append(("os.spawn* の P_DETACH（コンソールの無い子）", ex))
        if name in ("ShellExecuteW", "ShellExecuteA", "ShellExecute") and len(node.args) > 2:
            verb = (py.strs(node.args[1]) or [""])[0].lower() if len(node.args) > 1 else ""
            target = py.strs(node.args[2]) or ["X"]
            show = py.val(node.args[5]) if len(node.args) > 5 else 1
            if show != 0 and verb != "runas" and _target_verdict(target[0], [(x, False) for x in (py.strs(node.args[3]) or [])] if len(node.args) > 3 else [], "") == "bad":
                v.append(("ShellExecute でプログラムを表示起動", ex))
        if fq.endswith("startfile") and node.args:
            t = py.strs(node.args[0]) or ["X"]
            if EXEC_EXT.search(t[0]) or t[0] == "X":
                v.append(("os.startfile でスクリプト・exe を開く", ex))
        if wscript and name == "Run" and node.args:
            style = py.val(node.args[1]) if len(node.args) > 1 else 1
            cmd = (py.strs(node.args[0]) or ["X"])[0]
            if style != 0 or scan_shell(cmd, "cmdline", 1):
                v.append(("WScript.Shell.Run を表示状態で起動", ex))
        if name in LAUNCH_CALLS:
            arg0 = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in ("args", "cmd")), None)
            parts = py.strs(arg0) if arg0 is not None else None
            if parts:
                if _base(parts[0]) == "pythonw" and len(parts) > 1:
                    v.append(("pythonw（コンソールの無い親）で起動", ex))
                else:
                    cmd = parts[0] if len(parts) == 1 else " ".join('"%s"' % p if (not p or " " in p) else p for p in parts)
                    for pid, _ in scan_shell(cmd, "cmdline", 1):
                        v.append((pid, ex))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            tg = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in tg if isinstance(t, ast.Name)]
            if any(re.search(r"(?i)^(?:creation_?flags|create_?flags|c_?flags|proc\w*_?flags)$", n) for n in names):
                x = py.val(node.value)
                if x is not None and x & BAD:
                    v.append(("起動の旗に DETACHED_PROCESS/CREATE_NEW_CONSOLE", line_of(node)))
    # the window flags have no other use: any reference that is not removed (~X) or compared is a launch flag
    parents = {}
    for p in ast.walk(tree):
        for ch in ast.iter_child_nodes(p):
            parents[ch] = p
    def _top(n):  # climb through `A | B` to the whole flag expression
        while isinstance(parents.get(n), ast.BinOp) and isinstance(parents[n].op, ast.BitOr):
            n = parents[n]
        return n

    def _masking(n):  # used to test or strip a flag: X & n, n in X, ~n, == n
        up = parents.get(n)
        return (isinstance(up, ast.Compare) or isinstance(up, ast.UnaryOp) and isinstance(up.op, ast.Invert)
                or isinstance(up, (ast.BinOp, ast.AugAssign)) and isinstance(up.op, ast.BitAnd))
    loads = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            loads.setdefault(n.id, []).append(n)
    for node in ast.walk(tree):
        nm = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
        if nm in ("DETACHED_PROCESS", "CREATE_NEW_CONSOLE") and isinstance(getattr(node, "ctx", None), ast.Load):
            top = _top(node)
            if _masking(top):
                continue
            up = parents.get(top)
            if isinstance(up, ast.Assign) and len(up.targets) == 1 and isinstance(up.targets[0], ast.Name):
                uses = [_top(u) for u in loads.get(up.targets[0].id, [])]
                if uses and all(_masking(u) for u in uses):
                    continue
            v.append(("DETACHED_PROCESS/CREATE_NEW_CONSOLE を使う", line_of(node)))
            break
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            # str.replace / re.sub that turns a safe flag into a window flag
            nm = _fname(node.func)
            if nm in ("replace", "sub") and len(node.args) >= 2:
                a = py.strs(node.args[0]) or [""]
                b = py.strs(node.args[1]) or [""]
                if _sub_flags(a[0], b[0]):
                    v.append(("置換で旗を DETACHED/NEW_CONSOLE に戻す", line_of(node)))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) > 20 \
                and "\n" in node.value and LAUNCH_WORD.search(node.value) and _depth[0] < 2:
            # code held in a string (written to a file, then run)
            _depth[0] += 1
            try:
                try:
                    ast.parse(node.value)
                    inner = scan_python(node.value)
                except (SyntaxError, ValueError):
                    inner = []
            finally:
                _depth[0] -= 1
            v.extend((pid, line_of(node) or ex) for pid, ex in inner)
    return v


_depth = [0]


def _scan_python_fallback(src):
    """Fragments that do not parse: flag expressions only."""
    v = []
    code = "\n".join(l for l in src.split("\n") if not l.lstrip().startswith("#"))
    for m in re.finditer(r"(?i)(?:\bcreationflags\s*=|\b\w*flags?\s*(?:\|=|=(?!=)))\s*([^\n,)]*)", code):
        expr = m.group(1)
        if NAMED_FLAG.search(expr) or (HEX_BAD.search(expr) and not re.search(r"\bre\.", expr)):
            v.append(("creationflags に DETACHED_PROCESS/CREATE_NEW_CONSOLE", m.group(0).strip()[:120]))
    if not v and _bad_literal(code) and re.fullmatch(r"[\s0-9a-fA-FxX_|+()]+", code.strip() or "z"):
        v.append(("旗の数値に 0x8/0x10", code.strip()[:120]))
    return v


# ================================================================ JavaScript / VBS
def _strip_js_comments(src, blank_strings=False):
    out, i, q, n = [], 0, None, len(src)
    while i < n:
        c = src[i]
        if q:
            if c == "\\" and i + 1 < n:
                out.append("  " if blank_strings else src[i:i + 2])  # keep offsets equal to the unblanked view
                i += 2
                continue
            if c == q:
                q = None
                out.append(c)
            else:
                out.append(" " if blank_strings and c != "\n" else c)
        elif c in "'\"`":
            j = src.find(c, i + 1)
            # keep quoted object keys ('detached': ...) readable when strings are blanked
            if blank_strings and j > 0 and re.match(r"\s*:", src[j + 1:j + 4] or "") and j - i < 40:
                out.append(src[i:j + 1])
                i = j + 1
                continue
            q = c
            out.append(c)
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def scan_js(src):
    code = _strip_js_comments(src).replace("process.execPath", "'node'          ")
    bare = _strip_js_comments(src, blank_strings=True)
    v = []
    consts = dict(re.findall(r"\b(?:const|let|var)\s+(\w+)\s*=\s*(['\"`])(.*?)\2\s*;?", code) and
                  [(a, c) for a, _, c in re.findall(r"\b(?:const|let|var)\s+(\w+)\s*=\s*(['\"`])(.*?)\2\s*;?", code)])
    arrays = {a: b for a, b in re.findall(r"\b(?:const|let|var)\s+(\w+)\s*=\s*\[(.*?)\]", code, re.S)}
    trues = set(re.findall(r"\b(?:const|let|var)\s+(\w+)\s*=\s*true\b", bare))
    for m in re.finditer(r"['\"]?\bdetached\b['\"]?\s*:\s*(true|\w+)|\.detached\s*=\s*(true|\w+)|[{,]\s*detached\s*(?=[,}])", bare):
        val = m.group(1) or m.group(2)
        if not (val is None and "detached" in trues or val == "true" or val in trues):
            continue
        before = code[max(0, m.start() - 300):m.start()]  # same offsets as bare; strings kept for 'win32'
        if re.search(r"process\.platform\s*!==?\s*['\"]win32['\"]\s*\)\s*\{?[^}]*$", before) or \
                re.search(r"process\.platform\s*===?\s*['\"]win32['\"]\s*\)\s*\{?\s*(?:throw|return)[^}]*\}?[^{}]*$", before):
            continue
        v.append(("Node の detached（windowsHide があってもコンソール無しになる）", m.group(0)))
        break
    for m in re.finditer(r"\b(?:spawn|spawnSync|exec|execSync|execFile|execFileSync|fork)\s*\(\s*((?:['\"`][^'\"`]*['\"`]|\w+)(?:\s*\+\s*(?:['\"`][^'\"`]*['\"`]|\w+))*)\s*(?:,\s*(\[.*?\]|\w+))?",
                         code, re.S):
        first = "".join(p[1:-1] if p[:1] in "'\"`" else consts.get(p, "X") for p in re.split(r"\s*\+\s*", m.group(1)))
        arr = m.group(2) or ""
        if re.match(r"^\w+$", arr):
            arr = "[" + arrays.get(arr, "") + "]"
        items = []
        for a, b, c, w in re.findall(r"'((?:\\.|[^'\\])*)'|\"((?:\\.|[^\"\\])*)\"|`([^`]*)`|\b(\w+)\b", arr):
            items.append(consts.get(w, w) if w else (a or b or c))
        quote = lambda p: '"%s"' % p if (not p or " " in p) else p
        if re.match(r"(?:exec|execSync)\s*\(", m.group(0)):
            cmd = " ".join([first] + [quote(p) for p in items])  # exec takes a whole command line
        else:
            cmd = " ".join(quote(p) for p in [first] + items)
        for pid, _ in scan_shell(cmd, "cmdline", 1):
            v.append((pid, m.group(0)[:120]))
            break
    return v


def scan_vbs(src):
    v = []
    code = "\n".join(l for l in src.split("\n") if not re.match(r"(?i)\s*(?:'|rem\b)", l))
    consts = {a.lower(): b for a, b in re.findall(r"(?im)^\s*(\w+)\s*=\s*\"([^\"]*)\"", code)}
    for m in re.finditer(r"(?im)\.Run\s*\(?\s*(\"[^\"\n]*\"|\w+)[^,\n]*(?:,\s*(\d+))?", code):
        arg = m.group(1)
        cmd = arg.strip('"') if arg.startswith('"') else consts.get(arg.lower(), "X")
        if m.group(2) != "0" or scan_shell(cmd, "cmdline", 1):
            v.append(("WScript.Shell.Run を表示状態で起動", m.group(0).strip()[:120]))
    if re.search(r"(?i)\.Exec\s*\(", code):
        v.append(("WScript.Shell.Exec（窓が出る）", "Exec("))
    return v


# ================================================================ marker and dispatch
def _user_said(quote, transcript_path):
    """True when `quote` appears in a human user message of the transcript."""
    if not transcript_path or not os.path.isfile(transcript_path):
        return False
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 8 * 1024 * 1024))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return False
    for line in data.splitlines():
        if '"type":"user"' not in line.replace(" ", "") or quote[:4] not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        c = (o.get("message") or {}).get("content")
        texts = [c] if isinstance(c, str) else [p.get("text", "") for p in (c or []) if isinstance(p, dict) and p.get("type") == "text"]
        if any(quote in t for t in texts):
            return True
    return False


def _exempt(viol, text, transcript_path):
    """Drop violations that sit on / within 3 lines below a verified window-ok marker."""
    marks = []
    lines = text.split("\n")
    for i, l in enumerate(lines):
        m = MARKER.search(l)
        if m and _user_said(m.group(1), transcript_path):
            marks.append(i)
    if not marks:
        return viol
    out = []
    for pid, ex in viol:
        key = ex[:40]
        idx = next((i for i, l in enumerate(lines) if key and key in l), None)
        if idx is not None and any(0 <= idx - mk <= 3 for mk in marks):
            continue
        out.append((pid, ex))
    return out


def find_violations(text, kind, whole_check=True):
    """kind: cmdline / py / js / ps / bat / sh / vbs."""
    if not text:
        return []
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT]
    if kind == "py":
        return scan_python(text)
    if kind == "js":
        return scan_js(text)
    if kind == "vbs":
        return scan_vbs(text)
    return scan_shell(text, "bat" if kind == "bat" else "cmdline")


def _kind_for_path(fp):
    fp = (fp or "").lower().strip("'\"")
    if fp.endswith(PY_EXT):
        return "py"
    if fp.endswith(JS_EXT):
        return "js"
    if fp.endswith(BAT_EXT):
        return "bat"
    if fp.endswith(VBS_EXT):
        return "vbs"
    if fp.endswith(SH_EXT):
        return "ps"
    return None


def _read_any(fp):
    try:
        raw = open(fp, "rb").read()
    except OSError:
        return None
    for enc in ("utf-8-sig", "utf-16") if raw[:2] not in (b"\xff\xfe", b"\xfe\xff") else ("utf-16",):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("cp932", "replace")


def _after_edit(fp, edits):
    """Whole file after the edit(s), or None when it cannot be rebuilt."""
    s = _read_any(fp)
    if s is None:
        return None
    for old, new, allr in edits:
        if not old or old not in s:
            return None
        s = s.replace(old, new) if allr else s.replace(old, new, 1)
    return s


def _texts(data):
    """List of (text, kind, extra_violations)."""
    tool = data.get("tool_name") or ""
    ti = data.get("tool_input") or {}
    if tool in ("Bash", "PowerShell"):
        return [(ti.get("command") or "", "cmdline", [])]
    if tool in ("Write", "Edit", "MultiEdit"):
        fp = ti.get("file_path") or ""
        kind = _kind_for_path(fp)
        if not kind or os.path.basename(fp).lower() in SELF:
            return []
        if tool == "Write":
            return [(ti.get("content") or "", kind, [])]
        if tool == "Edit":
            edits = [(ti.get("old_string") or "", ti.get("new_string") or "", bool(ti.get("replace_all")))]
        else:
            edits = [(e.get("old_string") or "", e.get("new_string") or "", bool(e.get("replace_all")))
                     for e in (ti.get("edits") or [])]
        extra = [("編集で旗・隠す指定を窓の出る形に変える", n.strip()[:120]) for o, n, _ in edits if _sub_flags(_nocomment(o), _nocomment(n))]
        whole = _after_edit(fp, edits)
        if whole is not None:
            return [(whole, kind, extra)]
        return [(n, kind, extra if i == 0 else []) for i, (_, n, _) in enumerate(edits)]
    return []


PARALLEL = re.compile(r"(?i)\bclaude(?:\.exe|\.cmd)?['\"]?\s*(?:,\s*['\"])?(?:-p|--print)\b")


def _once(data):
    sid = re.sub(r"[^A-Za-z0-9_-]", "_", str(data.get("session_id") or "nosession"))
    p = os.path.join(STATE_DIR, sid)
    if os.path.exists(p):
        return False
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        open(p, "w").close()
    except OSError:
        pass
    return True


# ================================================================ layer 2: count the windows
def count_console_windows():
    """WindowsTerminal.exe + OpenConsole.exe processes (Toolhelp snapshot; None off Windows)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class PE(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]
        k = ctypes.windll.kernel32
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        snap = k.CreateToolhelp32Snapshot(2, 0)
        if not snap or snap == wintypes.HANDLE(-1).value:
            return None
        pe = PE()
        pe.dwSize = ctypes.sizeof(PE)
        n = 0
        ok = k.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if pe.szExeFile.lower() in ("windowsterminal.exe", "openconsole.exe"):
                n += 1
            ok = k.Process32NextW(snap, ctypes.byref(pe))
        k.CloseHandle(snap)
        return n
    except Exception:
        return None


def post_tool(data):
    n = count_console_windows()
    if n is None:
        return
    sid = re.sub(r"[^A-Za-z0-9_-]", "_", str(data.get("session_id") or "nosession"))
    p = os.path.join(WIN_DIR, sid + ".json")
    st = {}
    try:
        st = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        pass
    low = min(st.get("low", n), n)
    warned = st.get("warned", low)
    msg = None
    if n - low >= 3 and n - warned >= 3:
        warned = n
        _record_firing(NAME, data)
        msg = ("【ターミナルの窓が増えている】WindowsTerminal.exe と OpenConsole.exe が、この会話の最少 %d から %d に"
               "増えた。直前までに起動した処理が窓を開いている可能性がある。いま動かしている runner・claude -p・"
               "バックグラウンド処理を止め、増えた窓の数と止めたものを依頼者に報告する（2026-12-11 は約20分で約280窓）。"
               "依頼者が自分で開いた窓なら、そう確かめてから続ける。" % (low, n))
    elif n <= low:
        warned = min(warned, n)
    try:
        os.makedirs(WIN_DIR, exist_ok=True)
        json.dump({"low": low, "warned": warned, "last": n}, open(p, "w", encoding="utf-8"))
    except OSError:
        pass
    if msg:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": msg}},
                         ensure_ascii=True))


# ================================================================ main
def pre_tool(data):
    texts = _texts(data)
    viol = []
    failed = False
    for t, k, extra in texts:
        viol += extra
        try:
            found = find_violations(t, k)
        except Exception:
            found = []
            failed = failed or bool(LAUNCH_WORD.search(t or ""))
        viol += _exempt(found, t, data.get("transcript_path"))
    if failed and not viol:
        viol.append(("検査中に例外（起動の語を含むため止めた）", "起動する部分を短い別の呼び出しに分けて書き直す"))
    if viol:
        _record_firing(NAME, data)
        lines = "\n".join("  - %s: %s" % (pid, ex) for pid, ex in viol[:5])
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "【窓が開く起動を止めた】\n" + lines + "\n" + RULE,
        }}, ensure_ascii=True))
        return
    if any(PARALLEL.search(t or "") for t, _, _ in texts) and _once(data):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": "【並行セッションの起動】" + RULE,
        }}, ensure_ascii=True))


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    if (data.get("hook_event_name") or "") == "PostToolUse":
        try:
            post_tool(data)
        except Exception:
            pass
        return
    pre_tool(data)


if __name__ == "__main__":
    main()
    sys.exit(0)
