# -*- coding: utf-8 -*-
"""Run every Stop hook against a DRAFT answer, before the answer is written.

WHY (2026-11-03, user)
----------------------
「ほとんど回答しているのに、ほとんど同じ文言でもう一度同じような回答をしている…
最終的なチェックの上、1回の回答にまとめてくれないと…読む文章が増えてしまって鬱陶しい」

Replay of 262 human turns (2026-10-20 .. 11-03, all projects): 99 (37.8%) showed
two or more answers carrying the report format (留保 / Next Action / 成果物表).
The second answer comes from two places:
  * a Stop hook blocks AFTER the answer is on screen (review_gate, report_render_guard,
    scope_coverage_guard, request_ledger_guard, ... 26 Stop hooks), and the model
    writes the answer again;
  * the model reports while its own background work is still running, then reports
    again when the task notification wakes it.
A Stop hook cannot withdraw text already shown, so blocking harder only adds a
third answer. The checks have to run BEFORE the answer is written. This script is
that "final check": the model pipes its draft in, gets every Stop hook's verdict
on it, fixes the draft, and writes the answer once.

HOW
---
    python ~/.claude/hooks/answer_precheck.py <<'EOF'
    <draft answer>
    EOF
  1. Locates this session's transcript (CLAUDE_CODE_SESSION_ID).
  2. Builds a copy of it with the draft appended as the final assistant text.
  3. Runs every Stop hook registered in ~/.claude/settings.json and the project's
     .claude/settings*.json against that copy, in an isolated HOME / TEMP: the
     hooks' "once per instruction" state is a copy, so the real Stop run still
     checks the real answer.
  4. Adds its own checks: background work still running (do not report yet) and
     repetition of an answer already shown in this human turn.
  5. Prints the findings and records {turn, hash(draft), ok}. review_gate skips
     its forced re-review when the final answer is this draft and ok (the review
     checklist was shown here, before the answer). Every other Stop hook still
     runs on the real answer.

Exit code is always 0; the verdict is the first output line (PASS / FIX).

CALIBRATION (実測 2026-11-03)
  * Repetition check = response_length_guard.repetition. On 30 days of real turns
    (649 human turns) it flags 24.2% of turns (14 days: 29.7%, 78/263); a random
    sample of 12 flagged turns read by hand: about 8-9 were a second answer that
    restated the first (the user's complaint, incl. the 11-03 screenshot turn), 3-4
    were a genuinely new status report that shared format lines. A false hit costs
    one rewrite of a draft that has not been shown yet, so the threshold is kept.
  * Runtime: 25 Stop hooks in parallel, 10.7-11.2 s per run on this machine.
  * The user's 11-03 example (d192b99a, 交差検証の2本目) is FIX here
    (tests/fixtures/reanswer_20261103.json); HEAD without this file: no check at all.
Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import response_length_guard as R  # noqa: E402

NAME = "answer_precheck"
REAL_HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(REAL_HOME, ".claude", "state", NAME)
ADVISORY = {"review_gate.py": u"最終チェック（review_gate の点検項目。思考内で行い、答えに書かない）"}
SKIP = {"session_guard.py"}          # not about the answer
STATE_RECENT_S = 24 * 3600
HOOK_TIMEOUT_S = 90
REASON_MAX = 900


def norm_hash(text):
    t = re.sub(r"\s+", "", text or "")
    return hashlib.sha256(t.encode("utf-8", "replace")).hexdigest()[:24]


def _sid_key(sid):
    return hashlib.sha256((sid or "nosession").encode("utf-8", "replace")).hexdigest()[:16]


def find_transcript(sid):
    cands = glob.glob(os.path.join(REAL_HOME, ".claude", "projects", "*", sid + ".jsonl"))
    return max(cands, key=os.path.getmtime) if cands else None


def project_dir(rows):
    """The directory the session was started in (hooks get it as CLAUDE_PROJECT_DIR
    and defer to a repo-local copy registered there)."""
    for r in rows[:50]:
        if r.get("cwd"):
            return r["cwd"]
    return None


def session_start(tp):
    try:
        with io.open(tp, encoding="utf-8", errors="replace") as f:
            for _ in range(200):
                ln = f.readline()
                if not ln:
                    break
                ts = (json.loads(ln) if ln.strip() else {}).get("timestamp")
                if ts:
                    import calendar
                    return calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")) - 3600
    except Exception:
        pass
    return None


def turn_key(rows):
    for r in reversed(rows):
        if R._is_boundary(r):
            return r.get("uuid") or norm_hash(json.dumps(r, sort_keys=True))
    return None


def final_text(rows):
    """The answer the turn ends with: text after the last tool call or mark."""
    ev = R.turn_events(rows) or []
    ans = R.answers_of_turn(ev)
    if not ev or ev[-1][0] != "text":
        return ""
    return ans[-1] if ans else ""


# ---------------------------------------------------------------- own checks
def changed_since_last_answer(ev):
    """Basenames of files written after the last answer shown in this turn."""
    last = max([i for i, e in enumerate(ev) if e[0] == "mark"], default=-1)
    out = set()
    for e in ev[last + 1:]:
        if e[0] == "tool" and e[1] in R.WRITE_TOOLS:
            fp = (e[2] or {}).get("file_path") or (e[2] or {}).get("notebook_path") or ""
            if fp:
                out.add(os.path.basename(fp.replace("\\", "/")))
    return out

def own_checks(rows, draft):
    out = []
    ev = R.turn_events(rows) or []
    try:
        launched, done = R.pending_tasks(rows)
        pending = len(launched - done)
    except Exception:
        pending = 0
    if pending:
        out.append(u"[待ち] 自分で起動したバックグラウンド作業が%d件まだ終わっていない。結果が報告に入るなら、"
                   u"いま最終回答を書かずに終え、全件そろってから1回だけ書く（途中で書くと同じ報告が2本になる）。" % pending)
    prevs = R.answers_of_turn(ev)
    # After stop_once's 【この返答が最後の表示】 pushback a complete re-answer is the requested form.
    why = [] if R.lastview_flags(ev)[1] else R.repetition(prevs, draft, changed_since_last_answer(ev))
    if why:
        out.append(u"[再掲] この指示ですでに表示した回答と重なる（%s）。前に書いた結論・成果物表・留保・"
                   u"Next Action は書かず、変わった点だけを書く。" % u"・".join(why))
    return out


# ------------------------------------------------------- isolated environment
def _junction(src, dst):
    try:
        import _winapi
        _winapi.CreateJunction(src, dst)
        return True
    except Exception:
        try:
            os.symlink(src, dst, target_is_directory=True)
            return True
        except Exception:
            return False


def build_home(base, since=None):
    """HOME whose .claude/state is a fresh copy of the recent real state; every
    other entry points at the real one (hooks read repos, settings, memory)."""
    home = os.path.join(base, "home")
    dot = os.path.join(home, ".claude")
    if not os.path.isdir(dot):
        os.makedirs(dot)
        for name in os.listdir(REAL_HOME):
            src = os.path.join(REAL_HOME, name)
            if name == ".claude" or not os.path.isdir(src):
                continue
            _junction(src, os.path.join(home, name))
        real_dot = os.path.join(REAL_HOME, ".claude")
        for name in os.listdir(real_dot):
            src = os.path.join(real_dot, name)
            if name == "state":
                continue
            dst = os.path.join(dot, name)
            if os.path.isdir(src):
                _junction(src, dst)
            else:
                try:
                    os.link(src, dst)
                except Exception:
                    pass
    st = os.path.join(dot, "state")
    if os.path.lexists(st):
        if os.path.islink(st) or _is_junction(st):
            raise RuntimeError("isolated state is a link: refusing to delete " + st)
        shutil.rmtree(st, ignore_errors=True)
    real_st = os.path.join(REAL_HOME, ".claude", "state")
    # Everything written since the session started (its *_seen / once-per-instruction
    # state) and the last 24h (shared files). A 24h cut alone dropped 56 of 70 state
    # files of a 2-day session and re-fired once-only hooks here (Fable I1).
    cut = min(time.time() - STATE_RECENT_S, since or time.time())
    for root, dirs, files in os.walk(real_st):
        for fn in files:
            src = os.path.join(root, fn)
            try:
                if os.path.getmtime(src) < cut:
                    continue
                dst = os.path.join(st, os.path.relpath(src, real_st))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
            except Exception:
                pass
    os.makedirs(st, exist_ok=True)
    return home


def _is_junction(p):
    try:
        return bool(getattr(os.path, "isjunction", lambda _p: False)(p))
    except Exception:
        return False


def stop_commands(cwd, settings_paths=None):
    paths = settings_paths or [
        os.path.join(REAL_HOME, ".claude", "settings.json"),
        os.path.join(cwd, ".claude", "settings.json"),
        os.path.join(cwd, ".claude", "settings.local.json"),
    ]
    cmds, seen = [], set()
    for p in paths:
        try:
            with io.open(p, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            continue
        for grp in (cfg.get("hooks") or {}).get("Stop") or []:
            for h in grp.get("hooks") or []:
                c = h.get("command")
                if h.get("type", "command") != "command" or not c:
                    continue
                name = os.path.basename(c.strip().strip('"').split('"')[-1].strip().strip('"'))
                m = re.findall(r"([\w.-]+\.(?:py|js|sh|ps1))", c)
                name = m[-1] if m else name
                if name in SKIP or name == os.path.basename(__file__) or c in seen:
                    continue
                seen.add(c)   # a repo-local copy runs too; the global one defers to it
                cmds.append((name, c))
    return cmds


def git_bash():
    """Claude Code runs hook commands with Git Bash on Windows; repo settings use
    POSIX commands (`P=$(command -v python3 ...); exec "$P" ...`). cmd.exe fails on
    them and the global copy defers to the failed local one: zero checks, PASS
    (Fable review 2026-11-03 C1). WSL's System32\\bash.exe is not Git Bash."""
    if os.name != "nt":
        return shutil.which("bash")
    cands = [os.environ.get("CLAUDE_CODE_GIT_BASH_PATH") or ""]
    g = shutil.which("git")
    if g:
        root = os.path.dirname(os.path.dirname(g))
        cands += [os.path.join(root, "bin", "bash.exe"), os.path.join(root, "usr", "bin", "bash.exe")]
    cands += [r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe"]
    for c in cands:
        if c and os.path.isfile(c) and "system32" not in c.lower():
            return c
    return None


def run_hooks(cmds, payload, home, tmpd, cwd):
    env = dict(os.environ)
    env.update({"USERPROFILE": home, "HOME": home, "TEMP": tmpd, "TMP": tmpd,
                "ANSWER_PRECHECK": "1", "CLAUDE_PROJECT_DIR": cwd,
                "PYTHONIOENCODING": "utf-8"})
    data = json.dumps(payload).encode("utf-8")
    procs = []
    bash = git_bash()
    for name, c in cmds:
        try:
            argv = [bash, "-c", c] if bash else c
            p = subprocess.Popen(argv, shell=not bash, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            procs.append((name, p))
        except Exception as e:
            procs.append((name, e))
    # 入力は全部のフックへ先に渡してから待つ。1本ずつ communicate(data) で渡していたため、後ろのフックは
    # 前のフックが終わるまで標準入力を待ち、自己期限（55秒・_arm_self_deadline）で exit 1 になっていた
    # （2026-12-09: good_example_gate が json.loads(stdin.read()) のまま55秒で打ち切られ「実行できなかった検査」に）。
    # 入力は数百バイトでパイプの容量に収まるので、書いて閉じるだけで止まらない。
    for name, p in procs:
        if isinstance(p, Exception):
            continue
        try:
            p.stdin.write(data)
            p.stdin.close()
        except Exception:
            pass
    out = []
    t_end = time.time() + HOOK_TIMEOUT_S
    for name, p in procs:
        if isinstance(p, Exception):
            out.append((name, "error", str(p)))
            continue
        try:
            so, se = p.communicate(timeout=max(1.0, t_end - time.time()))
        except subprocess.TimeoutExpired:
            p.kill()
            out.append((name, "timeout", ""))
            continue
        so = so.decode("utf-8", "replace").strip()
        se = se.decode("utf-8", "replace").strip()
        if p.returncode == 2:
            out.append((name, "block", se or so))
            continue
        if p.returncode != 0:
            out.append((name, "error", "exit %d: %s" % (p.returncode, (se or so)[-200:])))
            continue
        try:
            j = json.loads(so) if so else {}
        except Exception:
            j = {}
        if isinstance(j, dict) and (j.get("decision") == "block" or j.get("continue") is False):
            out.append((name, "block", j.get("reason") or j.get("stopReason") or ""))
    return out


# --------------------------------------------------------------------- state
def _state_path(sid):
    return os.path.join(STATE_DIR, _sid_key(sid) + ".json")


def _records(sid):
    try:
        with io.open(_state_path(sid), encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, list) else [st]
    except Exception:
        return []


def save_state(sid, rec):
    # A list, not one record: a subagent runs with its parent's session id, and its
    # precheck must not erase the parent's PASS (Fable I5).
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        p = _state_path(sid)
        recs = (_records(sid) + [rec])[-20:]
        with io.open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(recs, f)
        os.replace(p + ".tmp", p)
    except Exception:
        pass


# PASSED DRAFT vs WRITTEN ANSWER (2026-12-02, user: 「スマホで見ると、肝心の表が回答から表示されなく
# なっていて、フックが起動した後のどうでもいい情報が表示される」)
# Session 7eab32f2 2026-12-02 04:14Z: the draft PASSED, the answer was the same draft reworded
# (「だった」→「でした」, similarity 0.969), the exact-hash match failed, review_gate re-opened the
# turn and two addenda became the last thing on screen. Measured over 30 days: of 82 (PASS draft,
# next answer) pairs only 10 were identical after whitespace removal; 71 had similarity >= 0.75
# with length ratio <= 1.4. Answers of OTHER turns against the same drafts: max 0.379.
SIM_MIN = 0.75
LEN_MAX = 1.4
SIM_CAP = 12000
INSERT_MAX = 24
URL_RE = re.compile(r"https?://[^\s)\]>\"'`|]+")
LINK_RE = re.compile(r"\]\(([^)\s]+)\)")
# Words whose count changing flips a claim (Fable 2026-12-02 F4: 「FAIL→PASS」「未push→push済」).
STATUS_CLASSES = (("FAIL", re.compile(u"FAIL|失敗|不合格")),
                  ("PASS", re.compile(u"PASS|成功|合格")),
                  ("PENDING", re.compile(u"未(?:push|確認|反映|対応|完了|検証|実行|着手|commit|コミット|配布|公開|作成)|まだ")),
                  ("DONE", re.compile(u"済|完了")),
                  ("YES", re.compile(u"はい")), ("NO", re.compile(u"いいえ")),
                  ("ACT", re.compile(u"push|commit|コミット|マージ|merge|公開し|公開済|送信|削除|配布|deploy")))
NEG_RE = re.compile(u"ない|ません|無い|ず[、。]")
FLIP_SPAN = 8    # a short changed span that adds or drops a negation is a polarity flip
TAIL_RE = re.compile(u"^\\s*\\*{0,2}(留保|代替案|Next Action|前提)", re.M)
READONLY_CMD = re.compile(
    r"^\s*(?:cd\s+\S+\s*$|cat|head|tail|type|echo|printf|ls|dir|wc|grep|rg|Get-Content|Select-String|"
    r"TZ=\S+\s+date|date|sleep|pwd|true|Select-Object|"
    r"git\s+(?:-C\s+\S+\s+)?(?:status|log|diff|show|ls-tree|rev-parse|fetch))\b")
UNSAFE_IN_CMD = re.compile(r"\$\(|`|(?<![&>|])&(?![&>])|--output|-delete|-exec|\btee\b")
TEMP_WRITE = re.compile(r">\s*[\"']?(?:\$\{?(?:TEMP|TMP)\}?|/tmp/|[^\s\"']*(?:AppData[/\\]+Local[/\\]+Temp|scratchpad))",
                        re.I)
TEMP_RM = re.compile(r"^\s*rm\s+(?:-f\s+)?[\"']?(?:\$\{?(?:TEMP|TMP)\}?|/tmp/|[^\s\"']*(?:AppData[/\\]+Local[/\\]+Temp|scratchpad))",
                     re.I)
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\1[ \t]*(?=\n|$)", re.S)
PRECHECK_SEG = re.compile(r"^\s*(?:\S*python[\d.]*(?:\.exe)?|py)\s+[^\n]*answer_precheck\.py\b")
QUIET_TOOLS = {"Read", "Grep", "Glob", "ToolSearch", "TodoWrite", "TaskList", "TaskGet",
               "mcp__playwright-ext__browser_tabs", "mcp__playwright__browser_tabs",
               "mcp__playwright-ext__browser_handle_dialog", "mcp__playwright__browser_handle_dialog",
               "mcp__claude-in-chrome__tabs_close_mcp", "mcp__claude-in-chrome__tabs_context_mcp"}


def _norm(t):
    return re.sub(r"\s+", "", t or "")


def _table_rows(t):
    return sum(1 for ln in (t or "").splitlines() if ln.strip().startswith("|"))


def matches(draft, final):
    """The written answer is the passed draft reworded: no new link, no flipped status word,
    no table row or tail line added/removed, no run of 25+ new or dropped characters.
    Used only by review_gate's skip (its review is a checklist, not a content check);
    stop_once's general suppression needs the identical text (Fable 2026-12-02 F4)."""
    a, b = _norm(draft), _norm(final)
    if not a or not b:
        return False
    if a == b:
        return True
    if len(b) > LEN_MAX * len(a) or len(a) > LEN_MAX * len(b):
        return False
    if set(URL_RE.findall(final or "")) - set(URL_RE.findall(draft or "")):
        return False   # a link the precheck never saw (unverified_identifier_guard runs on links)
    if set(LINK_RE.findall(final or "")) - set(LINK_RE.findall(draft or "")):
        return False
    if _table_rows(draft) != _table_rows(final):
        return False
    if sorted(TAIL_RE.findall(draft or "")) != sorted(TAIL_RE.findall(final or "")):
        return False
    import difflib
    sm = difflib.SequenceMatcher(None, a[:SIM_CAP], b[:SIM_CAP], autojunk=False)
    if sm.ratio() < SIM_MIN:
        return False
    # Rewording, not new content. Real PASS pairs (30 days, 71 with similarity >= 0.75): the
    # largest new run was <= 13 chars in a quarter, <= 35 in half; the incident's largest was 20.
    for t, i1, i2, j1, j2 in sm.get_opcodes():
        if t == "equal":
            continue
        if max(j2 - j1, i2 - i1) > INSERT_MAX:
            return False
        # a changed span may not flip a claim: 「FAIL→PASS」「未push→push済」 (Fable 2026-12-02 F4);
        # 「ない→ません」 stays in one class and is rewording
        sa, sb = a[max(0, i1 - 2):i2 + 2], b[max(0, j1 - 2):j2 + 2]
        ca = {k for k, rx in STATUS_CLASSES if rx.search(sa)}
        cb = {k for k, rx in STATUS_CLASSES if rx.search(sb)}
        if ca != cb:
            return False
        if max(i2 - i1, j2 - j1) <= FLIP_SPAN and bool(NEG_RE.search(sa)) != bool(NEG_RE.search(sb)):
            return False
    return True


def _segments(cmd):
    c = HEREDOC.sub("<<HEREDOC", cmd or "")
    c = re.sub(r"\d?>\s*/dev/null|2>&1|\d?>\s*\$null|\|\s*Out-Null", "", c)
    return [s for s in re.split(r"&&|\|\||;|\n|\|", c) if s.strip()]


def is_precheck_call(e):
    """A Bash/PowerShell call that runs answer_precheck.py (not one that merely names it:
    Grep, Edit, `precheck; git push`, a commit message -- Fable 2026-12-02 F3)."""
    if e[0] != "tool" or e[1] not in ("Bash", "PowerShell"):
        return False
    segs = _segments(str((e[2] or {}).get("command", "")))
    if not any(PRECHECK_SEG.match(s) for s in segs):
        return False
    return all(PRECHECK_SEG.match(s) or _readonly_seg(s, allow_temp_write=True) for s in segs)


def _readonly_seg(seg, allow_temp_write=False):
    if UNSAFE_IN_CMD.search(seg):
        return False
    # PowerShell runs a parenthesised argument: `echo (Remove-Item x)` (Fable 2026-12-02)
    if "(" in re.sub(r"'[^']*'|\"[^\"]*\"", "", seg):
        return False
    # `git fetch origin main:main` moves a local branch
    if re.match(r"^\s*git\s+(?:-C\s+\S+\s+)?fetch\b", seg) and ":" in seg:
        return False
    if TEMP_RM.match(seg) and not re.search(r"\s-\w*r", seg):
        return True
    if ">" in seg:
        if not (allow_temp_write and TEMP_WRITE.search(seg) and seg.count(">") == 1):
            return False
        seg = TEMP_WRITE.sub("", seg)
    if re.match(r"^\s*git\s+branch\b", seg):
        return False
    return bool(READONLY_CMD.match(seg)) or seg.strip().startswith("<<HEREDOC")


def _readonly(cmd):
    return all(_readonly_seg(s) for s in _segments(cmd))


def quiet_since_precheck(rows):
    """No tool call that can change files or outside state, and no prompt typed by the human,
    between the last precheck run of this turn and the answer."""
    ev = R.turn_events(rows) or []
    idx = [i for i, e in enumerate(ev) if is_precheck_call(e)]
    if not idx:
        return False
    for e in ev[idx[-1] + 1:]:
        if e[0] != "tool" or e[1] in QUIET_TOOLS:
            continue
        if e[1] in ("Bash", "PowerShell") and _readonly(str((e[2] or {}).get("command", ""))):
            continue
        return False
    # a prompt the human queued after the precheck (Fable 2026-12-02 F12)
    seen = False
    for r in rows:
        if r.get("type") == "assistant":
            for b in ((r.get("message") or {}).get("content") or []):
                if isinstance(b, dict) and b.get("type") == "tool_use" and is_precheck_call(
                        ("tool", b.get("name") or "", b.get("input") or {})):
                    seen = True
        elif seen and r.get("type") == "attachment":
            a = r.get("attachment") or {}
            p = a.get("prompt")
            if (a.get("type") == "queued_command" and isinstance(p, str) and p.strip()
                    and not p.lstrip().startswith(("<task-notification>", "<agent-message", "<cross-session",
                                                   "Another Claude session"))):
                return False
    return True


def last_precheck_said_pass(rows):
    """The result of this transcript's LAST precheck call starts with PASS. A later FIX of another
    draft is not outlived by an older PASS (Fable 2026-12-02 F2); a subagent's precheck (same
    session id, separate records) is not in the parent's rows, so it cannot erase the parent's PASS
    (Fable I5)."""
    last = None
    for r in rows:
        if r.get("isSidechain"):
            continue
        for b in ((r.get("message") or {}).get("content") or []):
            if not isinstance(b, dict):
                continue
            if r.get("type") == "assistant" and b.get("type") == "tool_use" and is_precheck_call(
                    ("tool", b.get("name") or "", b.get("input") or {})):
                last, res = b.get("id"), None
            elif r.get("type") == "user" and b.get("type") == "tool_result" and last and b.get("tool_use_id") == last:
                c = b.get("content")
                if isinstance(c, list):
                    c = "".join(x.get("text", "") for x in c if isinstance(x, dict))
                res = str(c or "")
    if not last:
        return False
    try:
        return res.lstrip().startswith("PASS")
    except Exception:
        return False


def passed(transcript_path, session_id, rows=None, exact=False):
    """True when the transcript's last precheck run PASSED, a PASSED record of this turn holds the
    final answer's draft, and nothing was changed after that run. exact=True (stop_once): the
    answer must be that draft verbatim (whitespace aside); otherwise rewording is allowed
    (review_gate)."""
    try:
        rows = rows if rows is not None else R.read_rows(transcript_path, need_boundary=True)
        tk, fin = turn_key(rows), final_text(rows)
        if not fin.strip() or not last_precheck_said_pass(rows):
            return False
        h = norm_hash(fin)
        recs = [r for r in _records(session_id) if r.get("turn") == tk and r.get("ok")]
        if not any(r.get("hash") == h or (not exact and matches(r.get("draft"), fin)) for r in recs):
            return False
        return quiet_since_precheck(rows)
    except Exception:
        return False


# ---------------------------------------------------------------------- main
def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="draft file (default: stdin)")
    ap.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    ap.add_argument("--transcript")
    ap.add_argument("--cwd", help="project dir (default: the session's start dir)")
    ap.add_argument("--settings", action="append", help="settings file(s) to read Stop hooks from (tests)")
    a = ap.parse_args(argv)
    if a.file:
        draft = io.open(a.file, encoding="utf-8-sig").read()
    else:
        draft = sys.stdin.buffer.read().decode("utf-8", "replace").lstrip(u"﻿")
    if not draft.strip():
        print(u"FIX: 下書きが空。最終回答の下書きを標準入力か --file で渡す。")
        return 0
    sid = a.session or ""
    tp = a.transcript or (find_transcript(sid) if sid else None)
    if not tp or not os.path.exists(tp):
        print(u"FIX: このセッションの transcript が見つからない（CLAUDE_CODE_SESSION_ID=%s）。"
              u"--transcript で渡す。" % (sid or u"未設定"))
        return 0

    rows = R.read_rows(tp, need_boundary=True)
    if not a.cwd:
        try:
            with io.open(tp, encoding="utf-8", errors="replace") as f:
                head = [json.loads(ln) for ln in [f.readline() for _ in range(50)] if ln.strip()]
        except Exception:
            head = []
        a.cwd = project_dir(head) or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    findings = own_checks(rows, draft)

    base = os.path.join(tempfile.gettempdir(), NAME, _sid_key(sid))
    os.makedirs(base, exist_ok=True)
    tmpd = os.path.join(base, "tmp")
    shutil.rmtree(tmpd, ignore_errors=True)
    os.makedirs(tmpd, exist_ok=True)
    home = build_home(base, session_start(tp))
    fake = os.path.join(base, "transcript.jsonl")
    shutil.copyfile(tp, fake)
    row = {"type": "assistant", "uuid": str(uuid.uuid4()), "sessionId": sid,
           "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
           "message": {"role": "assistant", "type": "message",
                       "content": [{"type": "text", "text": draft}]}}
    with io.open(fake, "ab") as f:
        f.write(b"\n" + json.dumps(row, ensure_ascii=False).encode("utf-8") + b"\n")
    payload = {"session_id": sid, "transcript_path": fake, "cwd": a.cwd,
               "hook_event_name": "Stop", "stop_hook_active": False}
    results = run_hooks(stop_commands(a.cwd, a.settings), payload, home, tmpd, a.cwd)

    blocks = [(n, r) for n, k, r in results if k == "block" and n not in ADVISORY]
    advice = [(n, r) for n, k, r in results if k == "block" and n in ADVISORY]
    broken = [(n, k + (": " + r[:120] if r else "")) for n, k, r in results if k in ("timeout", "error")]
    ok = not blocks and not findings and not broken   # a crashed check is not a pass (C2)
    save_state(sid, {"turn": turn_key(rows), "hash": norm_hash(draft), "ok": ok,
                     "draft": draft[:SIM_CAP * 2],
                     "t": int(time.time()), "blocks": [n for n, _ in blocks],
                     "own": len(findings)})

    lines = []
    if ok:
        lines.append(u"PASS: 下書きをそのまま最終回答として1回だけ書く。このあとファイル・外部を変える"
                     u"操作をしたら、もう一度通す（通した下書きと同じ回答なら、Stop フックは回答のあとに"
                     u"差し戻さない。一字でも変えると別の回答として検査される）。")
    else:
        lines.append(u"FIX: 指摘%d件。直した下書きをもう一度通してから最終回答を書く。"
                     % (len(blocks) + len(findings) + len(broken)))
    for f in findings:
        lines.append(u"- " + f)
    for n, r in blocks:
        r = re.sub(r"\n{2,}", "\n", (r or "").strip())
        lines.append(u"- [%s] %s" % (n, r[:REASON_MAX] + (u"…" if len(r) > REASON_MAX else "")))
    for n, r in advice:
        r = (r or "").strip()
        lines.append(u"【%s】%s" % (ADVISORY[n], r[:REASON_MAX * 2]))
    if broken:
        lines.append(u"- [実行できなかった検査] %s。本番の Stop では動くかもしれないが、ここでは未確認なので PASS にしない。"
                     % u"、".join(u"%s=%s" % (n, k) for n, k in broken))
    sys.stdout.buffer.write((u"\n".join(lines) + u"\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:
        sys.stdout.buffer.write((u"FIX: 事前チェック自体が失敗した（%s: %s）。"
                                 u"最終回答はそのまま書いてよいが、Stop フックが差し戻すことがある。\n"
                                 % (type(e).__name__, e)).encode("utf-8"))
        sys.exit(0)
