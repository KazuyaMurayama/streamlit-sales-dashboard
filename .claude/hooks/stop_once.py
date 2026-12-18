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
#   (Rules 2-3 were replaced by rule 0 below on 2026-12-03; kept here as the record of why.)
#   3. the block that opens a round on an answer with a table tells the model its reply is the
#      only thing the phone shows, so the reply must be the complete final answer again -- never
#      「以上」 or an addendum; response_length_guard flags a reply without the table on the next
#      prompt (Fable F1). 2026-12-03 the user's phone (Remote Control, mobile app) showed the
#      pushed-back answer folded into 「11 件のコマンドを実行…」 and only the reply 「以上」 -- the
#      12-02 note had offered 「以上」 on the premise that the earlier answer stays visible.
FINAL_RE = re.compile(u"(\\|\\s*成果物\\s*\\||留保\\**\\s*[:：]|Next Action|^#+\\s*結論|^\\*\\*結論)", re.M)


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
        if r.get("isSidechain"):
            continue
        c = (r.get("message") or {}).get("content")
        if r.get("type") == "user" and isinstance(c, str) and (
                c.lstrip().startswith(QUEUED_WAKE) or (r.get("isMeta") and u"予約" in c[:40])):
            work += 1   # a task notification / scheduled check-in re-opens a closed instruction (Fable 12-03)
            continue
        if r.get("type") != "assistant":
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


def close_round(d, key, rows):
    """The PASSED answer closes the instruction: later Stops are neither blocked nor carried over
    (the precheck already showed every block) unless new work follows (stop_once rule 1)."""
    work, _texts = _work_and_texts(rows)
    _save(d, os.path.join(d, "_round.json"), {"key": key, "work": work, "t": int(time.time()), "precheck": 1})


# NO PUSHBACK ON A FINAL ANSWER (2026-12-03, user: 「同じ内容が何度も掲載されるようなミスも同時に防ぐ
# 必要があります」「フックの設計を変えるとか、チェックのタイミングを変えるとか」)
# ------------------------------------------------------------------------------------------
# Rules 2/3 above kept one pushback round per instruction, and its reply had to choose between
# two complaints: a complete re-answer (PC shows the same report twice -- 11-27, 12-03) or a
# short reply (the phone shows only it -- 12-02, 12-03). No reply satisfies both, so the round
# itself goes. Measured 14 days to 2026-12-03 (tests/replay_post_answer_pushback.py --mode defer):
# 76% of the visible text of instructions with a final answer came AFTER that answer; of the
# pushbacks on it, 23% led to any change of files or outside state, 77% only to more text.
# Rule 0 (before rules 1-3): once the instruction has a final-looking answer, a block is not
# sent. It is written to _deferred.json and handed to the model with the NEXT human prompt
# (response_length_guard -> pop_deferred), so nothing is dropped and no message is forced. The
# check before the answer is answer_precheck (every hook on the draft). Blocks before any final
# answer (an interim stop) are unchanged: those make the model continue, not repeat.


def _sid(ev):
    tp = ev.get("transcript_path") or ""
    sid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(ev.get("session_id") or "nosession"))[:60]
    return sid + "_" + hashlib.sha1(os.path.normcase(os.path.abspath(tp)).encode("utf-8", "replace")).hexdigest()[:8]


def _has_final(rows):
    """Any final-looking answer text of the main thread in the current instruction."""
    for r in _instruction_rows(rows):
        if r.get("type") != "assistant" or r.get("isSidechain"):
            continue
        for b in ((r.get("message") or {}).get("content") or []):
            if isinstance(b, dict) and b.get("type") == "text" and FINAL_RE.search(b.get("text") or ""):
                return True
    return False


DEFER_MAX_ITEMS, DEFER_ITEM_CHARS = 12, 600


def _defer(d, key, hook, data):
    """One file per hook and instruction: Stop hooks run in parallel, so a shared read-modify-write
    file loses items (test P1, 2026-12-03)."""
    try:
        reason = (json.loads(data.decode("utf-8", "replace").strip()).get("reason") or "").strip()
    except Exception:
        reason = ""
    dd = os.path.join(d, "_deferred")
    p = os.path.join(dd, re.sub(r"[^A-Za-z0-9_.-]", "_", hook)[:60] + "_" + str(key)[:24] + ".json")
    # latest wins: a later answer of the same instruction (after more work) replaces the finding
    _save(dd, p, {"hook": hook, "key": key, "reason": reason[:DEFER_ITEM_CHARS], "t": int(time.time())})


DEFER_HEAD = (u"【前の回答のあとに見つかった指摘（差し戻さずに持ち越した）】前の回答はもう画面に出ている。"
              u"下の指摘のうち、依頼者の判断・行動が変わるもの（誤り・未確認・未対応）だけを今回の作業で直し、"
              u"今回の回答で直した点を1行で触れる。前の回答の再掲・指摘への逐一の返答はしない。"
              u"今回の依頼と関係なく、直す価値も無いものは無視してよい。")


def pop_deferred(ev):
    """UserPromptSubmit (a human prompt): the carried-over blocks as one context text, then cleared."""
    import glob
    items = []
    try:
        for fp in glob.glob(os.path.join(STATE_ROOT, _sid(ev), "_deferred", "*.json")):
            try:
                with io.open(fp, encoding="utf-8") as f:
                    items.append(json.load(f))
            except Exception:
                pass
            try:
                os.remove(fp)
            except Exception:
                pass
    except Exception:
        return ""
    items = sorted(items, key=lambda i: i.get("t", 0))[-DEFER_MAX_ITEMS:]
    if not items:
        return ""
    lines = [u"- [%s] %s" % (i.get("hook"), re.sub(r"\s+", " ", i.get("reason") or "")[:DEFER_ITEM_CHARS])
             for i in items]
    return DEFER_HEAD + u"\n" + u"\n".join(lines)


# Hooks whose pushback is about something still running on the user's machine, not about the
# text of the answer: carrying it to the next prompt leaves the harm in place until then. WHY
# (2026-12-16, user: 「大量のChromeのタブが開きっぱなしになっていて、異常にPCが重くなっています」
# 「終わったら閉じるように指示したのに、なんで直ってないんですか？」): rule 0 deferred
# browser_tab_guard 6 times after a final answer (3 never delivered) and the tabs stayed open.
# These hooks are still held while own background work runs. They may block again in the same
# instruction, up to NO_DEFER_MAX times, but only when the finding changed (a fix attempt made
# progress or made it worse); the same reason twice ends it, so a tab that cannot be closed does
# not loop. WHY (2026-12-18, user: 「今もまだ、つかってないタブひらいているのでは？」): a session closed
# its last tab after the one block, then called list, which reopened about:blank, and the second
# Stop was muted by the once-per-instruction rule; the blank tab stayed open for 3.5 hours.
NO_DEFER = {"browser_tab_guard"}
NO_DEFER_MAX = 3


def _reason_of(data):
    """The finding of a block: server names and tab counts when the reason has them (Fable
    2026-12-18 M1: the full text also switches between the before/after-final templates and the
    orphan sentence while the tabs stay the same, which re-blocked 3 times without progress)."""
    try:
        r = (json.loads((data or b"").decode("utf-8", "replace").strip()).get("reason") or "").strip()
    except Exception:
        return ""
    nums = re.findall(u"(\\d+) \u679a", r)          # N 枚
    srv = re.findall(u"Playwright\uff08([^\uff09]+)\uff09", r)
    return (u"|".join(srv) + u"#" + u",".join(nums)) if nums else r


def _n(v):
    try:
        return int(v)
    except Exception:
        return 1 if v else 0   # Fable L2: an odd value must not let every block through


def decide(hook, ev, data=None):
    """True = let the block through (and remember it); False = suppress (or carry it over)."""
    tp = ev.get("transcript_path")
    if not tp or not os.path.exists(tp):
        return True
    key, pending = instruction_state(tp)
    # The transcript file is part of the identity: a session id reused with another transcript
    # (tests, a resumed copy) is another conversation.
    sid = _sid(ev)
    d = os.path.join(STATE_ROOT, sid)
    p = os.path.join(d, hook + ".json")
    rows = None
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import response_length_guard as g
        import answer_precheck as ap
        rows = g.read_rows(tp, need_boundary=True)
        if hook not in NO_DEFER and ap.passed(tp, ev.get("session_id"), rows=rows, exact=True):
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
    reason = _reason_of(data)
    again = st.get("key") == key and st.get("blocked")
    if again and not (hook in NO_DEFER and _n(st.get("blocked")) < NO_DEFER_MAX
                      and reason and reason != st.get("reason")):
        _log(hook, sid, "already_blocked")
        return False
    if pending:
        # Interim stop while own background work runs: hold the block, do not use it up. The same
        # pending set is held only once (Fable S1b: a task that never notifies must not mute the hook).
        ps = ",".join(sorted(pending))
        if not (st.get("key") == key and st.get("held") == ps):
            keep = {k: st[k] for k in ("blocked", "reason") if k in st} if st.get("key") == key else {}
            # Fable 2026-12-18 M2: overwriting dropped blocked/reason, so the cap never applied
            _save(d, p, dict(keep, key=key, held=ps, t=int(time.time())))
            _log(hook, sid, "pending")
            return False
    try:
        final = rows is not None and _has_final(rows)
    except Exception:
        final = False
    if final and hook not in NO_DEFER:
        try:
            with io.open(os.path.join(d, "_round.json"), encoding="utf-8") as f:
                rd = json.load(f)
            if rd.get("key") == key and rd.get("precheck") and _work_and_texts(rows)[0] <= rd.get("work", 0):
                _log(hook, sid, "post_precheck_closed")
                return False
        except Exception:
            pass
        _defer(d, key, hook, data or b"")
        _log(hook, sid, "deferred")
        return False
    n = _n(st.get("blocked")) + 1 if again else 1
    _save(d, p, {"key": key, "blocked": n, "reason": reason, "t": int(time.time())})
    return True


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


def _strip_screen(hook, ev, data):
    """Take systemMessage out of a Stop hook's output and write it to ~/.claude/logs/stop_warn.log.

    WHY (2026-12-07, user: 「stop says の連続、ユーザーには表示させるなといったはず」; first said 2026-11-04
    「大量のStop says:、ユーザーに知らせる意味あんのか？」): a Stop hook's systemMessage is shown on the
    user's screen as "Stop says: ..." and never reaches the model. The 11-04 fix moved two hooks
    (report_render_guard, near_duplicate_guard) to the log one by one; countermeasure_gate,
    delegation_guard, claim_consistency_guard, plain_language_guard and ja_quality_guard kept printing.
    Doing it here, at the exit every Stop hook shares, covers every hook, present and future.
    A block's reason still goes to the model; only the screen line is removed.
    STOP_WARN_LOG moves the log (tests)."""
    try:
        obj = json.loads(data.decode("utf-8", "replace").strip() or "null")
    except Exception:
        return data
    if not isinstance(obj, dict) or "systemMessage" not in obj:
        return data
    msg = obj.pop("systemMessage")
    try:
        p = os.environ.get("STOP_WARN_LOG") or os.path.join(os.path.expanduser("~"), ".claude", "logs", "stop_warn.log")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with io.open(p, "a", encoding="utf-8") as f:
            f.write(u"%s\t%s\t%s\t%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), _sid(ev), hook,
                                            str(msg).replace("\n", " / ")))
    except Exception:
        pass
    return json.dumps(obj, ensure_ascii=False).encode("utf-8") if obj else b""


class _Sink(io.BytesIO):
    """Capture buffer that survives a hook re-wrapping or closing sys.stdout (Fable S5)."""
    def close(self):
        pass


def install(hook=None):
    if os.environ.get("ANSWER_PRECHECK") == "1":
        return   # answer_precheck shows every pushback on the draft; its HOME is a copy (Fable S6)
    if os.environ.get("STOP_ONCE_OFF") == "1":
        return   # unit tests of one hook's detection (what answer_precheck sees); rule 0 has its own tests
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
            try:
                data = _strip_screen(hook, ev, data)
            except Exception:
                pass
            if not data:
                return
            try:
                ok = (not _is_block(data)) or decide(hook, ev, data)
            except Exception:
                ok = True
            if ok:
                if hasattr(real, "buffer"):
                    real.buffer.write(data)
                    real.buffer.flush()
                else:   # a text-only stdout, e.g. the Codex tee (_TeeOut) of pre_index_read_guard
                    real.write(data.decode("utf-8", "replace"))
                    real.flush()
        except Exception:
            pass

    atexit.register(_finish)
