# -*- coding: utf-8 -*-
"""Shared limiter for every Stop hook: at most ONE block per hook per human instruction,
and no block at all while the model is only waiting for its own background work.

WHY (2026-11-22, user: 「なんで、こんなに細切れに合計で大量の報告してくるんだ？読みにくすぎだし、
ユーザーに不要だろが大半が。最終報告以外は、ほぼゼロか一行程度ってルールはどうなった？」)
----------------------------------------------------------------------------------------
Measured on the interactive sessions 2026-11-15..22 (127 human instructions, 16 sessions):
  * 46.5% of instructions got 4+ separate assistant messages (median 3, max 77).
  * The biggest source of messages after the 2nd: Stop-hook pushbacks (185), then
    subagent wakes (205 = peer 138 + notify 67), scheduled wakes (43).
  * A hook's 「1回のみ」 was per TURN, and one instruction has many turns (every subagent
    completion wakes the model). review_gate re-fired 276 times inside the same instruction,
    existence gate 27, report_render 31, completion check 26 (all repeats, 2026-11-15..22 window
    of all sessions). Every pushback forces one more visible message.
  * On wakes with background work still pending, 83 of 157 still wrote text.
    A pushback on such an interim line makes a second interim line.

CONTRACT
--------
    import stop_once; stop_once.install("review_gate")     # first lines of main(), before stdin is read

install() reads stdin once and puts it back (sys.stdin stays readable, text or .buffer).
For a Stop event it captures stdout; at exit, a {"decision": "block"} output is passed through
only if (a) this hook has not blocked yet for the current human instruction and (b) the turn was
not started by a background wake while background tasks are still pending. Everything else
(non-Stop events, non-block output, parse failures) passes through unchanged.

State: ~/.claude/state/stop_once/<session>/<hook>.json = {"key": <instruction id>}; one file per
hook so concurrently running Stop hooks never race. Suppressions are appended to
~/.claude/state/stop_once/suppressed.jsonl (counts only) for calibration.

FAIL-OPEN: any error inside this module passes the hook's output through untouched.
Deployed from claude-governance/templates/hooks/ -- edit there.
"""
import atexit
import hashlib
import io
import json
import os
import re
import sys
import time

STATE_ROOT = os.path.join(os.path.expanduser("~"), ".claude", "state", "stop_once")


def _is_block(data):
    try:
        obj = json.loads(data.decode("utf-8", "replace").strip() or "{}")
    except Exception:
        return False
    return isinstance(obj, dict) and obj.get("decision") == "block"


QUEUED_WAKE = ("<task-notification>", "<agent-message", "<cross-session", "Another Claude session")


def _queued_human(r):
    """A prompt the human typed while the model was working: recorded only as a queued_command
    attachment (Fable 2026-11-22 S2). Notifications use the same row type with a wake prefix."""
    if r.get("type") != "attachment":
        return False
    a = r.get("attachment") or {}
    p = a.get("prompt")
    return (a.get("type") == "queued_command" and isinstance(p, str) and p.strip() != ""
            and not p.lstrip().startswith(QUEUED_WAKE))


def instruction_state(tp):
    """-> (instruction key, pending background task ids) for the transcript tail."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import response_length_guard as g
    rows = g.read_rows(tp, need_boundary=True)
    start = None
    for i in range(len(rows) - 1, -1, -1):
        if g._is_boundary(rows[i]) or _queued_human(rows[i]):
            start = i
            break
    if start is None:
        # No human prompt in the readable tail (resumed file, a turn over the read limit):
        # one key for the whole tail, so the hook still blocks at most once (Fable S4).
        return "tail", frozenset()
    b = rows[start]
    # No uuid (old or hand-made transcripts): the prompt, its time and the row before it, so the same
    # words typed again later are a new instruction.
    prev = json.dumps(rows[start - 1], ensure_ascii=False, sort_keys=True)[:2000] if start else ""
    key = b.get("uuid") or hashlib.sha1(
        (g._user_text(b) + str((b.get("attachment") or {}).get("prompt")) + str(b.get("timestamp")) + prev
         ).encode("utf-8", "replace")).hexdigest()[:16]
    # Pending = launched in this instruction and not yet reported done, whatever started the
    # current turn (Fable S1a: a 「待ちます」 stop inside the human turn itself must not use up the block).
    launched, done = g.pending_tasks(rows[start:])
    return key, frozenset(launched - done)


# AFTER THE FINAL ANSWER (2026-12-02, user: 「スマホで見ると、肝心の表が回答から表示されなくなっていて、
# フックが起動した後のどうでもいい情報が表示されるようなミスが起きている」)
# ------------------------------------------------------------------------------------------
# Session 7eab32f2 2026-12-02 04:14Z: the answer with the deliverables table had PASSED
# answer_precheck (reworded, so review_gate's exact-hash skip missed it); review_gate re-opened
# the turn -> addendum 1; at the next Stop article_quality_gate (via repo_hook_bridge) blocked on
# 14 articles other sessions had changed -> addendum 2 + Next Action. Every Stop hook here was
# "once per hook", so two different hooks gave two extra messages.
# CLASS: a Stop hook forces another visible message after the instruction's final answer.
# Measured 14 days, VS Code / Remote Control sessions: 128 of 175 instructions had a final-looking
# answer followed by a pushback and another message; in 49 the last message lacked the table the
# final answer had. Rules (any Stop hook that calls install()):
#   1. the final answer is, verbatim, the draft of this turn's LATEST answer_precheck run, that run
#      PASSED, and nothing was changed after it -> no block at all (the precheck already showed
#      every pushback). Rewording is tolerated only by review_gate's own skip (a checklist, not a
#      content check); content hooks still see a reworded answer (Fable 2026-12-02 F4).
#   2. a block on a final-looking answer opens the instruction's ONE round. Later Stops of the
#      same instruction are not pushed back -- unless the model did new work (a tool call that can
#      change files or outside state) after the round opened: that answer is new and gets a round
#      of its own (Fable F5). Hooks of the same Stop share the round (same answer, same count).
#   3. the block that opens a round on an answer with a table tells the model its reply is the
#      only thing the phone shows, so the reply must be the complete final answer again -- never
#      「以上」 or an addendum; response_length_guard flags a reply without the table on the next
#      prompt (Fable F1). 2026-12-03 the user's phone (Remote Control, mobile app) showed the
#      pushed-back answer folded into 「11 件のコマンドを実行…」 and only the reply 「以上」 -- the
#      12-02 note had offered 「以上」 on the premise that the earlier answer stays visible.
FINAL_RE = re.compile(u"(\\|\\s*成果物\\s*\\||留保\\**\\s*[:：]|Next Action|^#+\\s*結論|^\\*\\*結論)", re.M)
# any markdown table (header row + separator row): the table the user needs may not be 成果物 (Fable F10/S9)
TABLE_RE = re.compile(u"^\\s*\\|.*\\|\\s*\\n\\s*\\|[\\s:|-]*-[\\s:|-]*\\|?\\s*$", re.M)
LASTVIEW_NOTE = (u"\n\n【この返答が最後の表示】この指示で、回答のあとの差し戻しはこれが最後。スマホ（Remote "
                 u"Control）では前の回答がツール実行の折りたたみ行に入り、この返答だけが見える（2026-12-03 "
                 u"画面で確認）。直すことが無くても、結論・表・留保・Next Action を含む最終回答を1本で書き直す"
                 u"（直す点があれば直した版で）。「以上」や追記だけで終えない。上の「再掲しない」「以上だけ書く」"
                 u"より、この指示を優先する。")


def _final_text(rows):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import response_length_guard as g
    ev = g.turn_events(rows) or []
    if not ev or ev[-1][0] != "text":
        return ""
    ans = g.answers_of_turn(ev)
    return ans[-1] if ans else ""


def _instruction_rows(rows):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import response_length_guard as g
    for i in range(len(rows) - 1, -1, -1):
        if g._is_boundary(rows[i]) or _queued_human(rows[i]):
            return rows[i:]
    return rows


def _work_and_texts(rows):
    """-> (tool calls that can change files / outside state, answer texts) in this instruction."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import answer_precheck as ap
    work = texts = 0
    for r in _instruction_rows(rows):
        if r.get("type") != "assistant" or r.get("isSidechain"):
            continue
        for b in ((r.get("message") or {}).get("content") or []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and (b.get("text") or "").strip():
                texts += 1
            elif b.get("type") == "tool_use":
                name, inp = b.get("name") or "", b.get("input") or {}
                e = ("tool", name, inp)
                if name in ap.QUIET_TOOLS or ap.is_precheck_call(e):
                    continue
                if name in ("Bash", "PowerShell") and ap._readonly(str(inp.get("command", ""))):
                    continue
                work += 1
    return work, texts


def _round_gate(d, key, rows, fin=None):
    """-> 'pass' | 'suppress' | 'open' (pass, and this block opens a round on a table answer)."""
    fin = _final_text(rows) if fin is None else fin
    h = hashlib.sha1(re.sub(r"\s+", "", fin).encode("utf-8", "replace")).hexdigest()[:16]
    work, texts = _work_and_texts(rows)
    p = os.path.join(d, "_round.json")
    try:
        with io.open(p, encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        st = {}
    if st.get("key") == key:
        if st.get("h") == h and st.get("texts") == texts:
            return "pass"                      # another hook of the same Stop
        if work <= st.get("work", 0):
            return "suppress"                  # the reply to the round, no new work
    if fin and FINAL_RE.search(fin):
        _save(d, p, {"key": key, "h": h, "texts": texts, "work": work, "t": int(time.time())})
        return "open" if TABLE_RE.search(fin) else "pass"
    return "pass"


def close_round(d, key, rows):
    """The PASSED answer closes the instruction like a round does (stop_once rule 1)."""
    fin = _final_text(rows)
    work, texts = _work_and_texts(rows)
    _save(d, os.path.join(d, "_round.json"), {
        "key": key, "h": hashlib.sha1(re.sub(r"\s+", "", fin).encode("utf-8", "replace")).hexdigest()[:16],
        "texts": texts, "work": work, "t": int(time.time()), "precheck": 1})


def decide(hook, ev):
    """True / 'open' = let the block through (and remember it); False = suppress."""
    tp = ev.get("transcript_path")
    if not tp or not os.path.exists(tp):
        return True
    key, pending = instruction_state(tp)
    sid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(ev.get("session_id") or "nosession"))[:60]
    # The transcript file is part of the identity: a session id reused with another transcript
    # (tests, a resumed copy) is another conversation.
    sid += "_" + hashlib.sha1(os.path.normcase(os.path.abspath(tp)).encode("utf-8", "replace")).hexdigest()[:8]
    d = os.path.join(STATE_ROOT, sid)
    p = os.path.join(d, hook + ".json")
    rows = None
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import response_length_guard as g
        import answer_precheck as ap
        rows = g.read_rows(tp, need_boundary=True)
        if ap.passed(tp, ev.get("session_id"), rows=rows, exact=True):
            # The PASSED answer is the instruction's final answer: it also closes the round, so a
            # message written after it (a hook outside stop_once re-opened the turn) is not pushed
            # back either unless new work follows.
            close_round(d, key, rows)
            _log(hook, sid, "post_precheck")
            return False
    except Exception:
        pass
    st = {}
    try:
        with io.open(p, encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        st = {}
    if st.get("key") == key and st.get("blocked"):
        _log(hook, sid, "already_blocked")
        return False
    if pending:
        # Interim stop while own background work runs: hold the block, do not use it up. The same
        # pending set is held only once (Fable S1b: a task that never notifies must not mute the hook).
        ps = ",".join(sorted(pending))
        if not (st.get("key") == key and st.get("held") == ps):
            _save(d, p, {"key": key, "held": ps, "t": int(time.time())})
            _log(hook, sid, "pending")
            return False
    gate = "pass"
    try:
        if rows is not None:
            gate = _round_gate(d, key, rows)
    except Exception:
        gate = "pass"
    if gate == "suppress":
        _log(hook, sid, "second_round")
        return False
    _save(d, p, {"key": key, "blocked": 1, "t": int(time.time())})
    return "open" if gate == "open" else True


def _with_note(data):
    try:
        obj = json.loads(data.decode("utf-8", "replace").strip())
        obj["reason"] = (obj.get("reason") or "") + LASTVIEW_NOTE
        return json.dumps(obj, ensure_ascii=True).encode("ascii")
    except Exception:
        return data


def _save(d, p, obj):
    try:
        os.makedirs(d, exist_ok=True)
        with io.open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f)
    except Exception:
        pass


def _log(hook, sid, why):
    try:
        os.makedirs(STATE_ROOT, exist_ok=True)
        with io.open(os.path.join(STATE_ROOT, "suppressed.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "hook": hook, "sid": sid[:8], "why": why}) + "\n")
    except Exception:
        pass


class _Sink(io.BytesIO):
    """Capture buffer that survives a hook re-wrapping or closing sys.stdout (Fable S5)."""
    def close(self):
        pass


def install(hook=None):
    if os.environ.get("ANSWER_PRECHECK") == "1":
        return   # answer_precheck shows every pushback on the draft; its HOME is a copy (Fable S6)
    hook = hook or os.path.splitext(os.path.basename(sys.argv[0] or "hook"))[0]
    try:
        raw = sys.stdin.buffer.read()
    except Exception:
        return
    sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace")
    try:
        ev = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return
    if not isinstance(ev, dict) or ev.get("hook_event_name") != "Stop":
        return
    real = sys.stdout
    cap = _Sink()
    wrapper = io.TextIOWrapper(cap, encoding="utf-8", errors="replace", write_through=True)
    sys.stdout = wrapper

    def _finish():
        try:
            try:
                wrapper.flush()
                if sys.stdout is not wrapper:
                    sys.stdout.flush()
            except Exception:
                pass
            data = cap.getvalue()
            if not data:
                return
            try:
                ok = (not _is_block(data)) or decide(hook, ev)
            except Exception:
                ok = True
            if ok == "open":
                data = _with_note(data)
            if ok:
                real.buffer.write(data)
                real.buffer.flush()
        except Exception:
            pass

    atexit.register(_finish)
