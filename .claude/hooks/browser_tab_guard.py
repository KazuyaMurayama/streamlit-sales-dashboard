# -*- coding: utf-8 -*-
"""Stop hook: block once when a Playwright MCP tab is left open at the end of a turn.

WHY (2026-10-24, user request for every repo)
---------------------------------------------
「Playwright の MCP で Web 操作を任せた後、新しいタブを開きっぱなしにして作業を完了させているので、
そのタブを閉じていいのかわからなくなっています。一通りタスクが終わり報告が終わったら閉じるように
してもらうことはできますか？すべてのリポジトリに対しての要望です。」

The agent cannot act after its final message, so "after the report" means:
close the tab as the last browser step of the turn, then report.

MEASURED 2026-10-24 (playwright-ext = the user's own Chrome via the Playwright Extension,
@playwright/mcp 0.0.80, tabs counted through Windows UI Automation):
  - browser_close          -> "No open tabs" is reported, but the Chrome tab STAYS
                              (reproduced twice). The connection is dropped, so the tab
                              is orphaned and can no longer be closed through MCP.
  - browser_tabs action=close -> the Chrome tab is really closed (tab count 18 -> 17).
So for playwright-ext only `browser_tabs` close counts. For the isolated `playwright`
server (its own browser profile) browser_close closes that browser, so either counts.

WHAT IT DOES
------------
For each Playwright server used by the MAIN agent in this turn (calls since the last
human prompt): after the last call that leaves a tab open (navigate, click, snapshot,
tabs new/select, and for playwright-ext also tabs list, which connects and opens the
extension's "Welcome" tab), at least as many closing calls must follow as tabs were opened
in the turn (1 + number of `browser_tabs new`). A playwright-ext turn whose only
"close" is browser_close is also blocked: the tab is orphaned and the final message
must name it. Otherwise block once per instruction.
Passes when the user asked to keep the tab (開いたまま / 閉じないで / keep open) or the
final message says why it is deliberately left open (タブ…開いたまま / 残して / 閉じずに),
e.g. the user must log in or look at the page.

REWRITTEN 2026-12-16 (user: 「大量のChromeのタブが開きっぱなしになっていて、異常にPCが重くなっています」
「終わったら閉じるように指示したのに、なんで直ってないんですか？ちゃんと修正かけてください」
「他のリポジトリでやるときも毎回閉じるべきなので、それを展開しといて」). Measured holes, all closed:
  1. stop_once rule 0 carried the block to the next prompt when it came after a final answer
     (6 times, 3 never delivered) -> stop_once.NO_DEFER exempts this hook.
  2. Playwright driven from Bash/PowerShell through a custom MCP bridge (`python pw.py browser_navigate
     '{...}'`) was invisible; every bridge restart left a "Playwright · bridge" tab group behind
     -> shell_calls() reads those commands; a bridge start/kill orphans the tabs it had open.
  3. Subagents' calls were not read -> subagent_calls() merges <transcript>/subagents/*.jsonl by time.
  4. A close that timed out or waits on a beforeunload dialog counted as closed -> results are read;
     only a close that went through (or a browser_handle_dialog accept after it) counts.
  5. Its own mark file and the stop_hook_active early return muted it after another hook's block
     -> when stop_once runs, once-per-instruction is left to stop_once.
  6. `browser_tabs list` after every tab was closed opens a new about:blank tab (measured 2026-12-16)
     -> it counts as opening a tab.
The count is now a simulation of open tabs per server (simulate()).

Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_firing
except Exception:
    def _record_firing(*_a, **_k):
        return False

NAME = "browser_tab_guard"
TAIL_BYTES = 4 * 1024 * 1024
STATE_DIR = os.path.join(os.path.expanduser("~"), ".claude", "state", NAME + "_seen")

EXT = "mcp__playwright-ext__"
ISO = "mcp__playwright__"
# Only a request to keep it open counts. The 2026-10-24 complaint itself says
# 「新しいタブを開きっぱなしにして作業を完了させている」, so a bare 開きっぱなしにして must not exempt.
KEEP_PROMPT = re.compile(r"(?:開いたまま|開きっぱなし)(?:に|で)(?:して(?:おいて|ください|ほしい|ね|[。！!]|$)|しておいて|いい|よい|OK)"
                         r"|閉じないで(?:ください|ほしい|おいて|いい|よい|OK|ね|[。！!]|$)|閉じなくて(?:いい|よい|OK)|残しておいて"
                         r"|keep (?:it |the tab )?open\b(?!-)", re.I | re.M)
# The keep-open request must be about the browser (「元のファイルは残しておいて」 is not; Fable review M1).
BROWSER_WORD = re.compile(r"タブ|ページ|ブラウザ|画面|サイト|ログイン|tab|browser|page", re.I)
# Affirmative only: 「タブは残していません」「閉じていません」 must not exempt (Fable review M2).
KEEP_FINAL = re.compile(r"(?:タブ|ページ|画面)[^。\n]{0,30}(?:開いたまま|残して(?!いません|いない|ない)|残した|閉じず)")


SH = "shell-bridge__"          # Playwright driven from Bash/PowerShell through a custom MCP bridge
TOOLS = (r"navigate_back|navigate|click|snapshot|tabs|close|evaluate|run_code_unsafe|run_code|take_screenshot|type|"
         r"fill_form|press_key|select_option|hover|wait_for|file_upload|handle_dialog|resize|drag|drop|"
         r"console_messages|network_requests?|find|emulate_media|install")
# `python pw.py browser_navigate '{"url": ...}'`: a script followed by a Playwright tool name and its JSON.
# A grep for the word (`grep browser_tabs x.py`) has no script before the name, so it does not match.
SHELL_CALL = re.compile(r"[\w.\-/\\~]+\.(?:py|js|mjs|cjs|ts|sh)[\"']?\s+(?:-{1,2}[\w-]+\s+)*[\"']?(browser_(?:" + TOOLS + r"))\b(?![.\w])"
                        r"[\"']?(?:\s+('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"))?")
# Starting, restarting or killing the bridge drops its connection: its tabs stay in Chrome, orphaned.
BRIDGE_RESET = re.compile(r"(?:^|[\s&;(])(?:python[\w.]*|py|node|bash|sh)(?:\s+-[Xu]\s*\S*|\s+-u)*\s+[\"']?[^\s\"']*bridge[^\s\"']*\.(?:py|sh|js|mjs)\b"
                          r"|Stop-Process|taskkill|\bkill\b|pkill", re.I)
BRIDGE_WORD = re.compile(r"bridge|playwright|\bpw[\w-]*\.(?:py|js|mjs)\b", re.I)
READONLY = re.compile(r"^\s*(?:cat|head|tail|less|grep|rg|sed\s+-n|ls|find|wc|type|Get-Content|Select-String|Get-ChildItem|git\s)\b")
PAGE_OUT = re.compile(r"^- Page URL: |^### Open tabs|^### Page\b", re.M)
FAILED = re.compile(r"(?i)timed? ?out|no response for|^\s*(?:###\s*)?Error\b|\bTool \S+ failed|not connected")
SHELL_TOOLS = ("Bash", "PowerShell")
INLINE_CODE = re.compile(r"\s-[ce]\s+(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')", re.S)
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\1[ \t]*(?=\n|$)|@'\r?\n.*?\n'@", re.S)


def _action(inp):
    return str((inp or {}).get("action") or "")


def _res(c):
    return c[2] if len(c) > 2 else None


def _failed(r):
    return bool(r) and (bool(r.get("err")) or bool(FAILED.search(r.get("text") or "")))


def _unload(r):
    return bool(r) and "beforeunload" in (r.get("text") or "")


def _listed(r):
    """Number of tabs a browser_tabs list result shows, or None when it does not show a list."""
    t = (r or {}).get("text") or ""
    if "No open tabs" in t:
        return 0
    k = len(re.findall(r"^- \d+: ", t, re.M))
    return k or None


def _json_arg(a):
    if not a:
        return {}
    body = a[1:-1].replace('\\"', '"')   # bash "...\"..." and PowerShell '{\"action\":...}' 
    try:
        v = json.loads(body)
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _split(cmd):
    """Split a shell command on newlines, ; && || outside quotes (JS code inside '...' has ;)."""
    out, cur, q, i = [], [], None, 0
    while i < len(cmd):
        ch = cmd[i]
        if q:
            if ch == "\\" and i + 1 < len(cmd):
                cur.append(cmd[i:i + 2])
                i += 2
                continue
            if ch == q:
                q = None
            cur.append(ch)
        elif ch in "'\"":
            q = ch
            cur.append(ch)
        elif ch in "\n;" or cmd[i:i + 2] in ("&&", "||"):
            out.append("".join(cur))
            cur = []
            i += 2 if cmd[i:i + 2] in ("&&", "||") else 1
            continue
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    return [x for x in out if x.strip()]


def shell_calls(cmd, result=None):
    """Playwright calls made from a shell command through a bridge script, as (SH+tool, input, result).
    A bridge start/restart/kill is returned as (SH+"__reset", {}, None)."""
    out = []
    cmd = HEREDOC.sub("", cmd or "")          # a script's text being written is not a call
    cmd = INLINE_CODE.sub(" -c ''", cmd)      # nor is code given inline (python -c "...", node -e '...')
    for seg in _split(cmd):
        if READONLY.match(seg):
            continue
        m_all = list(SHELL_CALL.finditer(seg))
        for m in m_all:
            inp = _json_arg(m.group(2))
            if not inp:
                # JSON passed in a variable ($c, "$J"): read the whole command for what matters
                if m.group(1).startswith("browser_run_code"):
                    inp = {"code": cmd}
                elif m.group(1) == "browser_tabs":
                    a = re.search(r"action\W{1,4}(close|list|new|select)", cmd[m.end():] or cmd)
                    inp = {"action": a.group(1)} if a else {}
            out.append((SH + m.group(1), inp, result))
        if not m_all and BRIDGE_RESET.search(seg) and BRIDGE_WORD.search(seg):
            out.append((SH + "__reset", {}, None))
    if (not out and result and PAGE_OUT.search(result.get("text") or "") and BRIDGE_WORD.search(cmd)
            and not READONLY.match(cmd)):
        out.append((SH + "browser_snapshot", {}, result))   # a script that drives the bridge itself
    return out


def simulate(srv, mine, start=0):
    """mine: [(tool, input, result)] for one server, in order. Counts the tabs this turn leaves open.
    start: tabs the previous instruction left open on this server (ledger). Returns (opened, closed, left, orphaned)."""
    n = start
    opened = closed = orphan = pend = 0
    seen = start > 0

    def open_(k=1):
        nonlocal n, opened
        n += k
        opened += k

    def close_(k=1):
        nonlocal n, closed
        k = min(k, n)
        n -= k
        closed += k

    for t, i, r in mine:
        ok = not _failed(r)
        if t == "__reset":
            orphan += n
            n = pend = 0
            continue
        if t == "browser_tabs" and _action(i) == "close":
            if n == 0 and not seen:
                pass                               # a tab left by an earlier turn
            elif not ok or _unload(r):
                pend += 1                          # timed out / waits on beforeunload: still open
            else:                                  # until a browser_handle_dialog accept
                close_()
            seen = True
            continue
        listed = _listed(r) if (t == "browser_tabs" and _action(i) == "list" and ok) else None
        if listed is not None and srv != ISO:
            # the list result is the real tab count of this connection (it includes the
            # about:blank tab a list opens when none was open)
            if listed > n:
                open_(listed - n)
            else:
                close_(n - listed)
            pend = 0
            seen = True
            continue
        if t == "browser_close":
            if srv == ISO:
                close_(n)
            else:
                orphan += n if (n or seen) else 1  # ext: the Chrome tab stays, out of MCP's reach
                n = pend = 0
            seen = True
            continue
        if t == "browser_handle_dialog":
            if ok and (i or {}).get("accept") is not False and pend:
                close_(pend)
                pend = 0
            seen = True
            continue
        if t in ("browser_run_code_unsafe", "browser_run_code"):
            code = str((i or {}).get("code") or "")
            news = len(re.findall(r"newPage\(", code))
            closes = len(re.findall(r"\bpage\w*\.close\(", code))
            if n == 0:
                open_()
            if news:
                open_(news)
            if closes and ok:
                if _unload(r) and not re.search(r"dialog[\s\S]{0,80}accept", code):
                    pend += closes
                else:
                    close_(closes)
            seen = True
            continue
        if t == "browser_tabs" and _action(i) == "new":
            open_(1 if n else 2)                   # connecting creates the first tab, `new` adds one
        elif t == "browser_tabs" and _action(i) == "list" and srv == ISO:
            pass
        elif n == 0:
            open_()                                # any other call (list too, measured 2026-12-16) opens a tab
        seen = True
    return opened, closed, n + orphan, orphan


def open_tabs_left(calls, start=None):
    """calls: [(tool_name, input[, result])] in order. Returns [(server, opened, closed, orphaned, left)]
    for each server whose tab is still open at the end of the turn."""
    out = []
    for srv in (EXT, ISO, SH):
        mine = [(c[0][len(srv):], c[1], _res(c)) for c in calls if c[0].startswith(srv)]
        if not mine:
            continue
        opened, closed, left, orphan = simulate(srv, mine, (start or {}).get(srv, 0))
        if left > 0:
            out.append((srv, opened, closed, orphan > 0, left))
    return out


def _keep_requested(prompt):
    return any(KEEP_PROMPT.search(s) and BROWSER_WORD.search(s) for s in re.split(r"[。\n！!？?]", prompt or ""))


def decide(calls, prompt="", final="", start=None):
    if _keep_requested(prompt) or KEEP_FINAL.search(final or ""):
        return None
    return open_tabs_left(calls, start) or None


def _text(msg):
    c = (msg or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _is_prompt(d):
    """A prompt the user typed -- not a tool result or harness notification."""
    if d.get("type") != "user" or d.get("isSidechain") or not ("promptSource" in d or "permissionMode" in d):
        return False
    if d.get("promptSource") == "system":
        return False
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return False
    t = _text(d.get("message")).strip()
    return bool(t) and not t.startswith(("<task-notification", "<local-command", "<command-name>", "Caveat:"))


def _result(d):
    """{tool_use_id: {"err": bool, "text": str}} from a user row's tool_result blocks."""
    out = {}
    c = (d.get("message") or {}).get("content")
    if not isinstance(c, list):
        return out
    for b in c:
        if isinstance(b, dict) and b.get("type") == "tool_result":
            x = b.get("content")
            if isinstance(x, list):
                x = "".join(y.get("text", "") for y in x if isinstance(y, dict))
            out[b.get("tool_use_id")] = {"err": bool(b.get("is_error")), "text": str(x or "")[:20000]}
    return out


def _collect(rows_iter, calls, since=""):
    """Append (name, input, result, ts) for tool calls in rows (results filled in place)."""
    idx = {}
    final = ""
    for d in rows_iter:
        ts = d.get("timestamp", "")
        if since and ts and ts < since:
            continue
        if d.get("type") == "assistant":
            t = _text(d.get("message")).strip()
            if t:
                final = t
            c = (d.get("message") or {}).get("content")
            if isinstance(c, list):
                for b in c:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        rec = [b.get("name", ""), b.get("input") or {}, None, ts]
                        idx[b.get("id")] = rec
                        calls.append(rec)
        elif d.get("type") == "user":
            for k, r in _result(d).items():
                if k in idx:
                    idx[k][2] = r
    return final


def expand(calls):
    """Shell commands that drive Playwright through a bridge become SH+tool calls."""
    out = []
    for rec in calls:
        name, inp, res = rec[0], rec[1], rec[2] if len(rec) > 2 else None
        if name in SHELL_TOOLS:
            out.extend(shell_calls(str((inp or {}).get("command") or ""), res))
        else:
            out.append((name, inp, res))
    return out


def turns(lines):
    """Yield (prompt, timestamp, calls, last assistant text) for each turn in the transcript lines.
    calls are (name, input, result) with shell-driven Playwright already expanded."""
    prompt, pts, rows = None, "", []
    for line in lines:
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("isSidechain"):
            continue
        if _is_prompt(d):
            if prompt is not None:
                calls = []
                final = _collect(rows, calls)
                yield prompt, pts, expand(calls), final
            prompt, pts, rows = _text(d.get("message")).strip(), d.get("timestamp", ""), []
        else:
            rows.append(d)
    if prompt is not None:
        calls = []
        final = _collect(rows, calls)
        yield prompt, pts, expand(calls), final


def _rows(path, tail=TAIL_BYTES):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(max(0, size - tail))
        for line in f.read().decode("utf-8", "replace").splitlines():
            try:
                yield json.loads(line)
            except Exception:
                continue


def subagent_calls(tp, since):
    """Tool calls made by this session's subagents since the instruction started (they use the same
    Playwright connection, so their tabs count). Measured 2026-12-16: one session's subagents left ~9 tabs."""
    d = tp[:-6] if tp.endswith(".jsonl") else tp
    sub = os.path.join(d, "subagents")
    calls = []
    if not os.path.isdir(sub):
        return calls
    for name in os.listdir(sub):
        p = os.path.join(sub, name)
        if not name.endswith(".jsonl"):
            continue
        try:
            if os.path.getmtime(p) < _epoch(since) - 60:
                continue
        except Exception:
            pass
        try:
            _collect(_rows(p), calls, since=since)
        except Exception:
            continue
    return calls


def _epoch(ts):
    try:
        import datetime
        return datetime.datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except Exception:
        return 0


def read_turn(tp):
    # A turn longer than the tail was passed silently (Fable 2026-12-16 H1: 21 of 98 Playwright turns
    # were over 4 MB, among them the sessions that left the tabs). Read further back until the prompt.
    for tail in (TAIL_BYTES, 8 * TAIL_BYTES, 1 << 62):
        rows, prompt, pts = [], None, ""
        for d in _rows(tp, tail):
            if d.get("isSidechain"):
                continue
            if _is_prompt(d):
                rows, prompt, pts = [], _text(d.get("message")).strip(), d.get("timestamp", "")
            else:
                rows.append(d)
        if prompt is not None or os.path.getsize(tp) <= tail:
            break
    if prompt is None:
        return None
    calls = []
    final = _collect(rows, calls)
    sub = subagent_calls(tp, pts) if pts else []
    if sub:
        # merged by time: a tab a subagent opened and the main agent closed nets out
        calls = sorted(calls + sub, key=lambda r: r[3] or "")
    return prompt, pts, expand(calls), final


REASON = ("【ブラウザのタブ閉じ忘れ】このターンで Playwright（%s）を使ったが、タブが %d 枚開いたまま"
          "（開いた %d 枚・閉じた %d 枚。サブエージェントと Bash/PowerShell 経由の操作も数えた）。"
          "ユーザー指示（2026-10-24・全リポ）「一通りタスクが終わり報告が終わったら閉じるように」、"
          "2026-12-16「大量のChromeのタブが開きっぱなしになっていて、異常にPCが重くなっています」。"
          "今すぐ、自分が開いたタブを閉じること。playwright-ext（本人の Chrome）は browser_tabs の action=\"close\"。"
          "閉じた後に確かめるための list を呼ばない（全部閉じた後の list は about:blank のタブを新しく開く・2026-12-16 実測、2026-12-18 に1枚が3.5時間残った）。"
          "beforeunload の確認が出るページは browser_run_code_unsafe で "
          "`async (page) => { page.once('dialog', d => d.accept().catch(() => {})); await page.close({ runBeforeUnload: true }); }` "
          "を使うか、close の後に browser_handle_dialog（accept: true）で閉じる。"
          "browser_close は本人の Chrome ではタブを閉じず、接続だけ切れて閉じられなくなる（2026-10-24 実測）。"
          "自作のブリッジ（Bash から MCP を呼ぶスクリプト）は、止める・再起動する前にそのタブを閉じる。%s"
          "最終回答をもう書いた後なら、タブを閉じるだけで終え、回答の再掲や追記はしない。"
          "ユーザーがログインやページの確認をする必要があって残す場合は、閉じずに「タブを開いたままにした理由」を最終回答に1文で書く。")
REASON_AFTER_FINAL = (
    "【ブラウザのタブ閉じ忘れ】最終回答のあとだが、Playwright（%s）のタブが %d 枚開いたまま"
    "（開いた %d 枚・閉じた %d 枚。サブエージェントと Bash/PowerShell 経由の操作も数えた）。"
    "依頼者 2026-12-16「大量のChromeのタブが開きっぱなしになっていて、異常にPCが重くなっています」。"
    "browser_tabs の action=\"close\" で自分が開いたタブを閉じ（応答が止まったら browser_handle_dialog の accept: true）、"
    "文章は1字も書かずに終える（回答の再掲・追記・「閉じました」もしない。閉じた後に確かめるための list を呼ばない）。"
    "ブリッジ経由なら同じ close をブリッジで呼ぶ。閉じられないタブは次の依頼の回答で1行触れる。")
FINAL_LOOK = re.compile(u"(\\|\\s*成果物\\s*\\||留保\\**\\s*[:：]|Next Action|^#+\\s*結論|^\\*\\*結論)", re.M)
LEDGER_DIR = os.path.join(os.path.expanduser("~"), ".claude", "state", NAME + "_left")


def _ledger(sid):
    return os.path.join(LEDGER_DIR, "".join(ch for ch in (sid or "x") if ch.isalnum() or ch in "-_") + ".json")


def load_left(sid, key):
    """Tabs the PREVIOUS instruction of this session left open, per server (Fable 2026-12-16 M1:
    after the one block, a turn that wrote 「閉じました」 without closing left nothing behind)."""
    try:
        with open(_ledger(sid), encoding="utf-8") as f:
            d = json.load(f)
        if d.get("key") == key:   # Fable 2026-12-18 M3: a later Stop of the same instruction
            return dict(d.get("start") or {})
        return dict(d.get("left_prev") or {}, **(d.get("left") or {}))
    except Exception:
        return {}


def save_left(sid, key, left, prev, start=None):
    try:
        os.makedirs(LEDGER_DIR, exist_ok=True)
        with open(_ledger(sid), "w", encoding="utf-8") as f:
            json.dump({"key": key, "left": left, "left_prev": prev, "start": start or {}}, f)
    except Exception:
        pass


ORPHAN = ("MCP から閉じられないタブがある（browser_close やブリッジの停止・再起動で接続が切れた）。"
          "最終回答に、残ったタブの名前と「閉じてよい」ことを書く。")
LABEL = {EXT: "playwright-ext", ISO: "playwright", SH: "Bash/PowerShell 経由のブリッジ"}


def _stop_once_runs(ev):
    """True when stop_once wraps this run (it then enforces once per instruction itself)."""
    return ("stop_once" in sys.modules and ev.get("hook_event_name") == "Stop"
            and os.environ.get("STOP_ONCE_OFF") != "1")


def main():
    try:
        me = os.path.abspath(__file__)
        local = os.path.abspath(os.path.join((os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()), ".claude", "hooks", os.path.basename(__file__)))
        if os.path.normcase(me) != os.path.normcase(local) and os.path.exists(local):
            return
    except Exception:
        pass
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    once = _stop_once_runs(ev)
    precheck = os.environ.get("ANSWER_PRECHECK") == "1"
    # Without stop_once (unit tests, old copies) keep the old guard against a block loop.
    if ev.get("stop_hook_active") and not (once or precheck):
        return
    tp = ev.get("transcript_path") or ""
    if not os.path.isfile(tp):
        return
    t = read_turn(tp)
    if not t:
        return
    prompt, pts, calls, final = t
    key = hashlib.sha1((pts + (prompt or "")).encode("utf-8", "replace")).hexdigest()[:16]
    sid = ev.get("session_id") or "x"
    start = load_left(sid, key)
    used = {srv for srv in (EXT, ISO, SH) if any(c[0].startswith(srv) for c in calls)}
    # only a server used in this instruction is checked: its tabs are visible to MCP again
    hit = decide(calls, prompt, final, {k: v for k, v in start.items() if k in used})
    if not precheck:
        left = {h[0]: h[4] for h in (hit or [])}
        save_left(sid, key, left, {k: v for k, v in start.items() if k not in used}, start)
    if not hit:
        return
    if not (once or precheck):
        mark = os.path.join(STATE_DIR, "".join(ch for ch in (ev.get("session_id") or "x") if ch.isalnum() or ch in "-_") + "_" + key)
        if os.path.exists(mark):
            return          # already blocked once for this instruction
        try:
            os.makedirs(STATE_DIR, exist_ok=True)
            open(mark, "w").close()
        except Exception:
            pass
    _record_firing(NAME, ev)
    left = sum(h[4] for h in hit)
    srvs = "・".join(LABEL.get(h[0], h[0]) for h in hit)
    opened = sum(h[1] for h in hit)
    closed = sum(h[2] for h in hit)
    if FINAL_LOOK.search(final or ""):
        reason = REASON_AFTER_FINAL % (srvs, max(left, 1), opened, closed)
    else:
        reason = REASON % (srvs, max(left, 1), opened, closed, ORPHAN if any(h[3] for h in hit) else "")
    sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=True).encode("ascii"))


if __name__ == "__main__":
    try:  # one block per hook per human instruction (stop_once.py, 2026-11-22)
        import stop_once
        stop_once.install("browser_tab_guard")
    except Exception:
        pass
    try:
        main()
    except Exception:
        pass
