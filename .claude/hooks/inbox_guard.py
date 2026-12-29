# -*- coding: utf-8 -*-
"""Inbox guard (UserPromptSubmit + Stop): an unattended job's output must reach
the user in a chat answer, not only exist as a file.

WHY (2026-10-06)
----------------
The weekly correction digest (scripts/correction_digest.py, scheduled task
ClaudeCorrectionDigest) ran on 2026-10-05, wrote
reports/CORRECTION_DIGEST_20261005.md and pushed it. The report asks the user
for a decision (「採用 C02」). Nothing told the user it existed. They found it
only because they happened to ask 「今週分の起動が行われていないのでは？」 a day
later, and then had to point out the omission themselves.

The job's design (docs/HERMES_GAP_PLAN_20260927.md P1) assumed "the user reads
the report". A pipeline whose last step is a person must have a delivery step;
writing the file is not delivery. Prose could not fix this: the job runs
headless, at 09:00 on a Sunday, with no conversation to put prose into.

Class (not this one job): **an output produced without the user present that
needs the user's attention is undelivered until a chat answer has shown it.**

WHAT IT DOES
------------
Producers (any scheduled job) call ``add_item()`` -- or
``python inbox_guard.py add --id ... --title ... --url ... [--path ...]`` --
to append to ~/.claude/state/inbox.jsonl.

UserPromptSubmit: if undelivered items exist, inject them into context with
the instruction to report them at the top of this answer, with the link.

Stop: the FINAL answer text (after the turn's last tool call, code blocks
removed) must link each injected item: its URL, or a markdown link whose
target contains the file name. A bare file name in passing, a mention in an
intermediate message, or one inside a code block does not count (Fable attack
2026-10-06, F1/F2). Missing -> block ONCE per prompt.

Delivered = shown AND the user wrote again in that session. Showing alone is
not delivery: a `claude -p` run started by some other tool also gets the
injection and would "show" it into a JSON result nobody reads (reproduced by
the Fable attack, HIGH #1). A -p run has one prompt, so it never confirms.
Until confirmed, other sessions keep showing the item -- a duplicate report is
cheap; a lost one is the defect.

OPEN TASKS (2026-12-29)
----------------------
User: 「これタスクとして完了してんの？ちゃんと進めてる？…ネクストアクションからも漏れてるし、
普通に聞いてる他のタスクの中に埋もれてますし。いい加減な報告の仕方や打診の仕方はやめろ」
The digest of 2026-12-28 asked its reader to IMPLEMENT something. This hook only
tracked "was it shown", so its duty ended with one line. Measured that day: five
sessions got the item, each wrote a variant of 「まだ始めていません」 above an unrelated
answer whose Next Action was about something else, and none owned it. The digest of
2026-12-14 was marked delivered and never implemented; the user had to ask on 12-21.

Class: **an output that asks for work is not finished when it is reported.**
An item may carry ``task`` = {"classes": [...], "names": [...], "ledger": path}:
  * It stays open until index/LOOP_ACTIONS.jsonl holds a row for every class adopted
    after the item was created (or ``done --id --note`` for a task without a ledger).
    The ledger is read; an answer saying "done" does not close it. No age limit.
  * One owner. The first session that gets it holds a claim (6h; 24h from each later
    prompt of the user in it); other sessions are not told about it, so five of them
    cannot all say "not started". An expired claim passes to the next session prompted.
  * Every answer of the owner, while the task is open, must name it in the FIRST sentence
    of the Next Action, outside brackets, saying what happens next: not asking whether to
    start, not putting it off. When the task closes, that answer must link the item.
  * ``release --id --reason`` passes it on (a session walled off from the repo), at most
    MAX_RELEASE times; that answer must say so with the link. The releasing session is
    asked again after 24h, so a task all have released still has someone.
  * ``drop --id --class --quote``: the user withdrew it. The quote must be in a prompt the
    user typed in the owner's transcript.
WHERE IT STOPS AN ANSWER (Fable 2026-12-29 F1, reproduced): answer_precheck runs this check
on the draft. In the live Stop event stop_once rule 0 (user instruction 2026-12-03: nothing
after a final answer) defers the finding to the next prompt, so an answer written without
the precheck is NOT stopped; the task stays open and is injected again.
Not covered: a ledger row written without the work being done; wording outside the patterns.

Skipped entirely when CLAUDE_HEADLESS_JOB=1 (the producing jobs) or when
CLAUDE_CODE_ENTRYPOINT starts with "sdk" (a standalone `claude -p`), so their
output is not polluted. A -p nested inside an interactive session inherits
that session's entrypoint and still gets the injection; the confirmation rule
above keeps it from stealing the delivery.

CALIBRATION
-----------
Firing is deterministic on the inbox, not a text heuristic: it fires only while
an undelivered item exists. With one weekly producer that is 1 item per week.
tests/test_inbox_guard.py runs this file as a subprocess, including the Fable
attack cases (link only in an intermediate message / in a code block, bare
name, -p session never confirming, concurrent adds).

Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import argparse
import datetime
import io
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_firing
except Exception:
    def _record_firing(*_a, **_k):
        return False

NAME = "inbox_guard"
STATE_ROOT = os.path.join(os.path.expanduser("~"), ".claude", "state")
INBOX = os.path.join(STATE_ROOT, "inbox.jsonl")
# NOT STATE_ROOT/<NAME>: firing_log owns that directory and writes
# <session_id>.json there, which overwrote this hook's per-session state
# (found by tests/test_inbox_guard.py on the first run).
SESS_DIR = os.path.join(STATE_ROOT, NAME + "_sessions")
MAX_AGE_DAYS = 30          # an item nobody saw for a month is stale, not urgent
TAIL_BYTES = 4 * 1024 * 1024
CLAIM_HOURS = 6            # one prompt so far (a nested -p never gets a second one)
CLAIM_HOURS_USED = 24      # the user wrote again in the owning session
RELEASE_HOURS = 24         # a session that passed it on is asked again after this
MAX_RELEASE = 2


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _inbox_path():
    return os.environ.get("CLAUDE_INBOX_PATH") or INBOX


def _load():
    try:
        with io.open(_inbox_path(), encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except Exception:
        return []


def _save(items):
    """Unique temp name + retried replace: two jobs adding at once used to
    collide on one fixed .tmp and drop items (Fable attack, MED #6)."""
    p = _inbox_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.%d.%d.tmp" % (p, os.getpid(), int(time.time() * 1e6))
    with io.open(tmp, "w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    for _ in range(20):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, p)


def _update(fn):
    """Read-modify-write under a crude lock file, so concurrent writers do
    not overwrite each other's items."""
    lock = _inbox_path() + ".lock"
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    fd = None
    for _ in range(100):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > 30:
                    os.remove(lock)          # stale lock from a killed process
                    continue
            except Exception:
                pass
            time.sleep(0.05)
    try:
        items = _load()
        fn(items)
        _save(items)
    finally:
        if fd is not None:
            os.close(fd)
            try:
                os.remove(lock)
            except Exception:
                pass


def add_item(item_id, title, summary="", url="", path="", match=None, task=None):
    """Register an output for delivery. Same id = replace (a re-run of the
    same job updates its item and makes it undelivered again). An item needs
    a URL or a path: with neither, nothing could ever prove it was shown."""
    if not (url or path):
        raise ValueError("inbox item needs a url or a path")
    match = [m for m in (match or []) if m] or [os.path.basename(url or path)]
    new = {"id": item_id, "created": _now(), "title": title, "summary": summary,
           "url": url, "path": path, "match": match, "shown": None, "delivered": None}
    if task:
        new["task"] = task

    def fn(items):
        items[:] = [it for it in items if it.get("id") != item_id] + [new]
    _update(fn)


def _created(it):
    s = it.get("created", "")
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def open_classes(it):
    """What is still to be done for an item's task; [] = no task, or finished.
    Read from the ledger, never from what an answer claims."""
    t = it.get("task")
    if not t or it.get("done"):
        return []
    dropped = [d.get("class") for d in it.get("dropped") or []]
    classes = [c for c in t.get("classes") or [] if c not in dropped]
    if not classes and dropped:
        return []
    if not classes:
        return [it.get("title") or it.get("id")]
    created, adopted, lines = it.get("created", ""), {}, []
    try:
        with io.open(t.get("ledger") or "", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except Exception:
        pass                          # unreadable ledger: still open, never silently closed
    for l in lines:
        try:
            r = json.loads(l)
        except Exception:
            continue                  # one broken row must not silence the hook (Fable F8)
        if not isinstance(r, dict):
            continue
        a = str(r.get("adopted") or "")
        if a and a >= (created if "T" in a else created[:10]):
            adopted[r.get("class_id")] = a
    return [c for c in classes if c not in adopted]


def _within(ts, hours):
    t = _created({"created": ts or ""})
    return bool(t) and datetime.datetime.now(datetime.timezone.utc) - t < datetime.timedelta(hours=hours)


def _released_by(it, sid):
    return any(r.get("session") == sid and _within(r.get("ts"), RELEASE_HOURS) for r in it.get("released") or [])


def _held_by_other(it, sid):
    """True if this session should not be told: another one owns the task, or
    this one passed it on."""
    if _released_by(it, sid):
        return True
    c = it.get("claim") or {}
    if not c or c.get("session") == sid:
        return False
    return _within(c.get("ts"), CLAIM_HOURS_USED if c.get("used") else CLAIM_HOURS)


def pending(sid=None):
    cut = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=MAX_AGE_DAYS)
    out = []
    for it in _load():
        if open_classes(it):
            if sid is None or not _held_by_other(it, sid):
                out.append(it)
        elif not it.get("delivered") and (it.get("task") or (_created(it) or cut) >= cut):
            out.append(it)
    return out


def _claim(ids, sid):
    """Take the free ones under the lock; returns the ids this session holds."""
    got = []

    def fn(items):
        for it in items:
            if it.get("id") not in ids or not open_classes(it) or _held_by_other(it, sid):
                continue
            again = (it.get("claim") or {}).get("session") == sid
            it["claim"] = {"ts": _now(), "session": sid, "used": again}
            got.append(it["id"])
    if ids:
        _update(fn)
    return got


def release(item_id, reason):
    """Pass an open task to another session. Returns an error text or None."""
    res = ["no such open task: %s" % item_id]

    def fn(items):
        for it in items:
            if it.get("id") != item_id or not open_classes(it):
                continue
            rel = it.get("released") or []
            who = (it.get("claim") or {}).get("session")
            if len(rel) >= MAX_RELEASE:
                res[0] = ("すでに %d セッションが見送った。もう回せない。実装するか、最終回答の "
                          "Next Action をこの件にする" % len(rel))
            elif not who:
                res[0] = "担当のセッションが無い（回す必要がない）"
            else:
                it["released"] = rel + [{"session": who, "ts": _now()}]
                it["claim"] = None
                it.setdefault("release_reasons", []).append(reason)
                res[0] = None
    _update(fn)
    return res[0]


def _user_said(sid, quote):
    """The quote is in a prompt the user typed in that session's transcript."""
    import glob
    for p in glob.glob(os.path.join(os.path.expanduser("~"), ".claude", "projects", "*", sid + ".jsonl")):
        with io.open(p, encoding="utf-8", errors="replace") as f:
            for l in f:
                if '"user"' not in l:
                    continue
                try:
                    d = json.loads(l)
                except Exception:
                    continue
                if _is_prompt(d) and quote in re.sub(r"<system-reminder>.*?</system-reminder>", "",
                                                     _text(d.get("message")), flags=re.S):
                    return True
    return False


def drop(item_id, cls, quote):
    """The user withdrew a class (「撤回 C01」)."""
    it = next((i for i in _load() if i.get("id") == item_id and cls in open_classes(i)), None)
    if not it:
        return "no such open class: %s %s" % (item_id, cls)
    sid = (it.get("claim") or {}).get("session") or ""
    if len(quote.strip()) < 2 or not sid or not _user_said(sid, quote.strip()):
        return "依頼者の発言にその文言が無い（担当セッションの会話を検索した）。自分の判断では取り下げられない"

    def fn(items):
        for i in items:
            if i.get("id") == item_id:
                i.setdefault("dropped", []).append({"class": cls, "quote": quote, "ts": _now()})
                if not open_classes(i):
                    i["delivered"] = {"ts": _now(), "session": sid}   # the user knows: they said it
    _update(fn)
    return None


def finish(item_id, note):
    """Close a task that has no ledger. A task with one closes by its ledger row."""
    res = ["no such open task: %s" % item_id]

    def fn(items):
        for it in items:
            if it.get("id") == item_id and open_classes(it):
                if it["task"].get("classes"):
                    res[0] = "この件は %s に行を足すと閉じる（done では閉じない）" % it["task"].get("ledger")
                else:
                    it["done"] = {"ts": _now(), "note": note}
                    res[0] = None
    _update(fn)
    return res[0]


def _names(it):
    """How an answer may refer to the task."""
    t = it.get("task") or {}
    title = it.get("title") or ""
    out = [title, re.sub(r"\s*\d{4}-\d{2}-\d{2}\s*$", "", title)] + list(t.get("names") or [])
    out += [m for m in it.get("match") or [] if m] + open_classes(it)
    return [n for n in out if n and len(n) >= 3]


def _named(it, text):
    return any(re.search(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", text) for n in _names(it))


PUT_OFF = re.compile(r"後日|当面|いずれ|そのうち|後回し|保留|見送|未着手|(?:着手|実装|対応|手を付け|始め)(?:は|を)?(?:しません|していません|ません|ていません|ない)")
ASK_START = re.compile(r"(?:ますか|ましょうか|ですか|でしょうか|いい|よい|良い)\s*[？?]?\s*$")


def next_action(answer):
    """First sentence of the last Next Action, without bracketed asides and link targets: a task
    mentioned only in an aside or after another question is what the user could not find."""
    i = (answer or "").rfind("Next Action")
    if i < 0:
        return ""
    t = re.sub(r"\[([^\]]*)\]\([^)\s]*\)", r"\1", answer[i + len("Next Action"):])
    for _ in range(3):
        t = re.sub(r"（[^（）]*）|\([^()]*\)|【[^【】]*】", " ", t)
    t = re.sub(r"^[\s*:：]+", "", t)
    return re.split(r"(?<=[。？?])|\n", t)[0].strip()


def carried(it, answer):
    """The Next Action is this task, stated as what will be done."""
    na = next_action(answer)
    return _named(it, na) and not PUT_OFF.search(na) and not ASK_START.search(na)


def _mark(ids, key, session):
    if not ids:
        return

    def fn(items):
        for it in items:
            if it.get("id") in ids and (it.get("task") or not it.get("delivered")):
                it[key] = {"ts": _now(), "session": session}
    _update(fn)


def shown(item, answer):
    """The final answer links the item: its URL, or a markdown link whose
    target names the file. Code blocks do not count."""
    a = re.sub(r"```.*?```", " ", answer or "", flags=re.S)
    a = re.sub(r"`[^`\n]*`", " ", a)
    if item.get("url") and item["url"] in a:
        return True
    targets = re.findall(r"\]\(([^)\s]+)\)", a)
    names = [m for m in item.get("match") or [] if m] + [os.path.basename(item.get("path") or "")]
    return any(n and n in t for t in targets for n in names)


def _sid(ev):
    return "".join(ch for ch in (ev.get("session_id") or "x") if ch.isalnum() or ch in "-_")[:64]


def _sess_path(ev):
    return os.path.join(SESS_DIR, _sid(ev) + ".json")


def _sess_load(ev):
    try:
        with io.open(_sess_path(ev), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _sess_save(ev, d):
    os.makedirs(SESS_DIR, exist_ok=True)
    with io.open(_sess_path(ev), "w", encoding="utf-8") as f:
        json.dump(d, f)


def _text(msg):
    c = (msg or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _is_prompt(d):
    if d.get("type") != "user" or d.get("isSidechain") or not ("promptSource" in d or "permissionMode" in d):
        return False
    if d.get("promptSource") == "system":
        return False
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return False
    t = _text(d.get("message")).strip()
    return bool(t) and not t.startswith(("<task-notification", "<local-command", "<command-name>", "Caveat:"))


def final_answer(tp):
    """Assistant text after the turn's last tool call -- what the user reads
    as the answer. Intermediate messages are excluded."""
    size = os.path.getsize(tp)
    with open(tp, "rb") as f:
        f.seek(max(0, size - TAIL_BYTES))
        data = f.read().decode("utf-8", "replace").splitlines()
    parts = []
    for line in data:
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("isSidechain"):
            continue
        if _is_prompt(d):
            parts = []
        elif d.get("type") == "assistant":
            c = (d.get("message") or {}).get("content")
            if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_use" for b in c):
                parts = []
                continue
            t = _text(d.get("message")).strip()
            if t:
                parts.append(t)
    return "\n".join(parts)


def _line(it):
    if it.get("task"):     # finished: its summary still says "start implementing"
        return "- %s: 対策の実装は終わっている（%s）。その結果をユーザーにまだ伝えていない %s" % (
            it.get("title", ""), (it.get("done") or {}).get("note") or "LOOP_ACTIONS.jsonl に行あり",
            it.get("url") or it.get("path", ""))
    return "- %s: %s %s" % (it.get("title", ""), it.get("summary", ""), it.get("url") or it.get("path", ""))


def _task_line(it):
    left = open_classes(it)
    names = dict(zip((it.get("task") or {}).get("classes") or [], (it.get("task") or {}).get("names") or []))
    what = "／".join("%s %s" % (c, names.get(c, "")) if c in names else c for c in left)
    return "- [%s] %s（登録 %s）残り: %s %s" % (
        it.get("id"), it.get("title", ""), it.get("created", "")[:10], what, it.get("url") or it.get("path", ""))


def on_prompt(ev):
    sid = _sid(ev)
    # the user wrote again in a session that showed an item: that is delivery
    _mark([it["id"] for it in _load() if not it.get("delivered")
           and (it.get("shown") or {}).get("session") == sid], "delivered", sid)
    items = pending(sid)
    held = _claim([it["id"] for it in items if open_classes(it)], sid)
    tasks = [it for it in items if it["id"] in held]
    plain = [it for it in items if not open_classes(it)]
    if not (tasks or plain):
        _sess_save(ev, {"ids": [], "tasks": [], "blocked": False})
        return None
    _sess_save(ev, {"ids": [it["id"] for it in plain], "tasks": held, "blocked": False,
                    "first": [it["id"] for it in tasks if (it.get("shown") or {}).get("session") != sid]})
    out = []
    if plain:
        out.append("【未報告の自動成果物 %d件（inbox_guard）】ユーザー不在の定期ジョブが作った成果物で、"
                   "まだユーザーに届いていない。今回の回答の冒頭で、依頼への回答とは別に各1〜2行で報告し、"
                   "Markdown リンク [名前](URL) を必ず付けること（最終回答にリンクが無いと終了時に止まる）:\n"
                   % len(plain) + "\n".join(_line(it) for it in plain))
    if tasks:
        out.append("【未完了の自動タスク %d件・担当はこのセッション（inbox_guard）】報告しただけでは終わらない。"
                   "今回の依頼を片付けたら、確認を取らずに実装まで進め、結果をリンク付きで報告する。"
                   "この回答までに終わらないときは、本文に「まだ始めていません」と1行書いて済ませず、"
                   "最終回答の Next Action の最初の文をこの件にする（括弧の中・別の質問のついで・「後日」は不可。何をするかを書き、"
                   "始めてよいかは聞かない）。依頼者がやめると言ったときは "
                   "`inbox_guard.py drop --id ID --class 分類 --quote 発言の逐語`。完了は本文の申告でなく、"
                   "claude-governance/index/LOOP_ACTIONS.jsonl に分類ごとの行を足すと閉じる"
                   "（台帳の無い件は `python ~/.claude/hooks/inbox_guard.py done --id ID --note 結果`）。"
                   "このセッションから対象のリポを触れないときだけ "
                   "`python ~/.claude/hooks/inbox_guard.py release --id ID --reason 理由` で次のセッションへ回す"
                   "（回したことは回答に1行、リンク付きで書く）:\n" % len(tasks) + "\n".join(_task_line(it) for it in tasks))
    return "\n\n".join(out)


def _task_findings(st, sid, answer):
    """(items whose answer hides an open task, items finished but not linked, items passed on silently)"""
    items = {it["id"]: it for it in _load()}
    hidden, unlinked, passed = [], [], []
    first = st.get("first") or []
    for i in st.get("tasks") or []:
        it = items.get(i)
        if not it:
            continue
        linked = shown(it, answer)
        if _released_by(it, sid):
            if not linked:
                passed.append(it)
            continue
        if open_classes(it):
            if (it.get("claim") or {}).get("session") != sid:
                continue                              # someone else took it over
            if not (carried(it, answer) and (linked or i not in first)):
                hidden.append(it)
                continue
        elif not linked:
            unlinked.append(it)
            continue
        if linked:
            _mark([i], "shown", sid)
    return hidden, unlinked, passed


def on_stop(ev):
    st = _sess_load(ev)
    ids = st.get("ids") or []
    if not ids and not st.get("tasks"):
        return None
    tp = ev.get("transcript_path") or ""
    if not os.path.isfile(tp):
        return None
    answer = final_answer(tp)
    live = {it["id"]: it for it in pending()}
    todo = [live[i] for i in ids if i in live]       # someone else may have delivered it
    done = [it["id"] for it in todo if shown(it, answer)]
    _mark(done, "shown", _sid(ev))
    missing = [it for it in todo if it["id"] not in done]
    hidden, unlinked, passed = _task_findings(st, _sid(ev), answer)
    if not (missing or hidden or unlinked or passed):
        return None
    if ev.get("stop_hook_active") or st.get("blocked"):
        return None                                   # never block twice for one prompt
    st["blocked"] = True
    _sess_save(ev, st)
    _record_firing(NAME, ev)
    out = []
    if missing:
        out.append("【報告漏れ（1回のみ）】ユーザー不在の定期ジョブの成果物が、この回答で報告されていない。"
                   "ファイルを作っただけでは届いたことにならない（2026-10-05 の訂正ダイジェストを誰も報告せず、"
                   "ユーザーが自分で気づいた実害）。最終回答の冒頭に各1〜2行で追記し、Markdown リンクを付けて"
                   "回答し直せ:\n" + "\n".join(_line(it) for it in missing))
    if hidden:
        out.append("【未完了のタスクが埋もれている（1回のみ）】このセッションが担当の自動タスクが終わっていないのに、"
                   "Next Action の最初の文がその件の次の手順になっていない（括弧の中・「後日」・「始めてよいですか」は数えない）。2026-12-28 に5つのセッションが"
                   "「まだ始めていません」と本文に1行書いて別の質問で終え、依頼者は進んでいるのか分からなかった。"
                   "いま実装まで進めるか、進められないなら冒頭にリンク付きで状態を書き、"
                   "Next Action をこの件（いつ・何をするか）にして回答し直せ:\n"
                   + "\n".join(_task_line(it) for it in hidden))
    if passed:
        out.append("【回したことの報告漏れ（1回のみ）】自動タスクを別のセッションへ回したのに、回答に書いていない。"
                   "「〜の対策は、ここから触れないので次のセッションが作る」と理由つきで1行、リンクを付けて書け:\n"
                   + "\n".join(_task_line(it) for it in passed))
    if unlinked:
        out.append("【完了の報告漏れ（1回のみ）】自動タスクが終わったのに、どの件が終わったのかを回答がリンク付きで"
                   "書いていない。「〜の対策は完了」と1行書き、リンクを付けて回答し直せ:\n"
                   + "\n".join(_line(it) for it in unlinked))
    return "\n\n".join(out)


def _skip():
    if os.environ.get("CLAUDE_HEADLESS_JOB") == "1":
        return True
    return (os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "").startswith("sdk")


def main():
    try:
        me = os.path.abspath(__file__)
        local = os.path.abspath(os.path.join((os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()),
                                             ".claude", "hooks", os.path.basename(__file__)))
        if os.path.normcase(me) != os.path.normcase(local) and os.path.exists(local):
            return
    except Exception:
        pass
    if _skip():
        return
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    name = ev.get("hook_event_name") or ""
    if name == "UserPromptSubmit":
        text = on_prompt(ev)
        if text:
            sys.stdout.buffer.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit", "additionalContext": text}},
                ensure_ascii=True).encode("ascii"))
    elif name == "Stop":
        reason = on_stop(ev)
        if reason:
            sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": reason},
                                               ensure_ascii=True).encode("ascii"))


def cli(argv):
    ap = argparse.ArgumentParser(prog="inbox_guard.py")
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("add")
    a.add_argument("--id", required=True)
    a.add_argument("--title", required=True)
    a.add_argument("--summary", default="")
    a.add_argument("--url", default="")
    a.add_argument("--path", default="")
    a.add_argument("--match", action="append")
    a.add_argument("--task-class", action="append", help="class id that must appear in --ledger")
    a.add_argument("--task-name", action="append")
    a.add_argument("--ledger", default="")
    a.add_argument("--todo", action="store_true", help="work without a ledger; closed by `done`")
    r = sub.add_parser("release")
    r.add_argument("--id", required=True)
    r.add_argument("--reason", required=True)
    d = sub.add_parser("drop")
    d.add_argument("--id", required=True)
    d.add_argument("--class", dest="cls", required=True)
    d.add_argument("--quote", required=True)
    f = sub.add_parser("done")
    f.add_argument("--id", required=True)
    f.add_argument("--note", required=True)
    sub.add_parser("list")
    args = ap.parse_args(argv)
    if args.cmd == "add":
        if args.task_class and not args.ledger:
            ap.error("--task-class needs --ledger")
        task = ({"classes": args.task_class or [], "names": args.task_name or [], "ledger": args.ledger}
                if args.task_class or args.todo else None)
        add_item(args.id, args.title, args.summary, args.url, args.path, args.match, task)
    elif args.cmd in ("release", "done", "drop"):
        err = (release(args.id, args.reason) if args.cmd == "release" else
               drop(args.id, args.cls, args.quote) if args.cmd == "drop" else finish(args.id, args.note))
        print(err or "ok")
        sys.exit(1 if err else 0)
    elif args.cmd == "list":
        for it in _load():
            print(json.dumps(it, ensure_ascii=False))


if __name__ == "__main__":
    try:  # one block per hook per human instruction (stop_once.py, 2026-11-22)
        import stop_once
        stop_once.install("inbox_guard")
    except Exception:
        pass
    if len(sys.argv) > 1:
        cli(sys.argv[1:])
    else:
        try:
            main()
        except Exception:
            pass
