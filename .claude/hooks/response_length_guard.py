# -*- coding: utf-8 -*-
"""Chat-answer length guard (UserPromptSubmit + PostToolUse + Stop).

WHY THIS EXISTS (2026-09-24, measured -- not chosen)
----------------------------------------------------
User: 「全体的にチャットの回答が長すぎます … 20〜50%短縮を希望 … 途中回答も
もっと短くしてほしい（後で『間違ってました』となることが結構ある）」.

Replay of 820 real turns (2026-08-24 .. 09-24, all projects):
    final answer        median 1,754 chars, p90 2,928
    intermediate text   13.2 messages/turn; 1.84M chars in total, MORE than
                        all final answers combined (1.38M)
    turns where a later intermediate retracts an earlier one: 68
    Stop-hook re-answers (18% of turns): final median 2,089 vs 1,691 (+24%)

The last row decides the design. Text already shown cannot be withdrawn. A
Stop hook that BLOCKS an over-long answer does not shorten it -- the harness
keeps the long version on screen and the model appends a second one. So:

  * UserPromptSubmit  states the budget BEFORE anything is written, plus last
                      turn's overrun (the feedback loop). User choice
                      2026-09-24: 「次ターンで警告」, not block.
  * PostToolUse       checks the intermediate message written just before the
                      tool call (1 line, <=100 chars, no conclusions/tables)
                      and warns inside the same turn, so the NEXT intermediate
                      is short. It cannot un-show the one already written.
  * Stop              measures the final answer, records it, never blocks.

BUDGET IS KEYED ON WHAT THE TURN DID, NOT ON THE PROMPT
-------------------------------------------------------
turn_classify.py measured that 56% of this user's prompts carry pasted prose,
so prompt keywords misclassify. The turn's tool calls cannot be faked by
pasting:  wrote files / committed -> 作業報告;  web / subagent / >=5 reads ->
調査・設計;  otherwise -> 質問への回答.

What is counted: the answer body with markdown-link URLs removed. The
deliverables table and the 留保/代替案/Next Action tail are measured
separately (user choice: tail <=300 chars, each 1 line; table 説明 <=15 chars),
so the mandatory report format is never what pushes a turn over.

Budgets 600/1,000/1,500 were picked by replaying 576 real turns: implied
cut 46.7% / 29.7% / 22.1% (overall ~30%), inside the user's 20-50% band.
400 for 質問への回答 measured 62.6% -- outside the band, rejected.

Adversarial review (Fable, 2026-09-24) found 10 confirmed holes; each fix
below is tagged "Fable #N" at the line it changed, and each has a RED case
in tests/test_response_length_guard.py.

COUNT CAP (2026-10-13, measured)
---------------------------------
User: 「VS Code の途中報告が必要以上に多い … 8割くらいカットして 1/5 以下に …
最終報告があれば、あとは途中のわずかな進捗報告だけを1行で短く」.
Replay of 335 turns (2026-10-01 .. 10-13, intermediates as defined by
split_inters): 2,066 intermediates, mean 6.17 per turn (median 2, p90 20). A
cap of N per turn keeps, even if obeyed perfectly: N=1 11.3%, N=2 20.5%,
N=3 28.6%. N=2 already misses the requested <=1/5, so N=1. The 100-char
format rule alone never reduced the COUNT, which is what fills the screen.
PostToolUse counts every intermediate of the turn (not just the latest) and
warns when the cap is reached, before the next one is written.

WAKE SUPPRESSION (2026-10-19, measured)
---------------------------------------
After the cap, 2026-10-14 .. 10-19 still averaged 2.67 per turn (43% of
baseline, target <= 20%). Split by what follows each intermediate: 372 of 441
(84%) were written right after a background task / subagent woke the model
("1本目が終わりました。残りを待ちます"), only 69 before a tool call. Warnings
after the fact never reach those: the wake reply is written and the sub-turn
ends before any PostToolUse. But UserPromptSubmit fires on the wake BEFORE the
model writes, so on_prompt now injects, in place of RULES: how many launched
background tasks are still pending, and that a wake with work still pending
gets NO text at all (it overrides the VS Code Focus-view "end each turn with
text"). Text cannot be withdrawn once shown, so this is the only point where
it can be stopped. The 2026-10-13 prefix test missed real wakes (RULES was
re-sent on 6 of 8 peer wakes after 10-17), so a wake is now recognised from
the prompt prefix (the transcript's last row only when the payload has no
prompt); wake_probe.jsonl records which signal fired (counts only) for live
verification. Fable QC (10-19) on 3,714 real wakes: counting tool calls
mis-stated the pending count (a failed launch never notifies; one completion
is recorded twice), so pending is now tracked by task id.

It never blocks and never exits non-zero. Calibration:
tests/calibrate_response_length_guard.py (replays real transcripts).
Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import hashlib
import io
import json
import os
import re
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_firing
except Exception:
    def _record_firing(*_a, **_k):
        return False

NAME = "response_length_guard"
BUDGET = {"answer": 600, "work": 1000, "research": 1500}
LABEL = {"answer": u"質問への回答", "work": u"作業報告", "research": u"調査・設計"}
TAIL_MAX = 300
TAIL_WINDOW = 15          # the tail is searched only in the last N non-empty lines
DESC_MAX = 15
ROW_ALLOW = 60            # per deliverables-table row; anything beyond counts as body
INTER_MAX = 100
INTER_N_MAX = 1           # per turn; measured above (2026-10-13)
INTER_TOTAL_MAX = INTER_N_MAX * INTER_MAX   # 30 short one-liners must not escape (Fable #6)
CAP_WARN_PER_TURN = 2     # "cap reached" once, "cap exceeded" once
INTER_WARN_PER_TURN = 2   # each warning costs context; stop after this many
TAIL_BYTES = 2 * 1024 * 1024
MAX_BACK_BYTES = 64 * 1024 * 1024   # Stop: read further back until the turn start
POST_TAIL_BYTES = 256 * 1024        # PostToolUse runs on every tool call
HIST_N = 10
STATE_DIR = os.environ.get("RLG_STATE_DIR") or os.path.join(
    os.path.expanduser("~"), ".claude", "state", NAME + "_turns")

WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
RESEARCH_TOOLS = {"WebSearch", "WebFetch", "Agent", "Task", "Workflow"}
READ_TOOLS = {"Read", "Grep", "Glob"}
# A throwaway file in temp does not make a turn a 作業報告 (Fable #3).
SCRATCH_RE = re.compile(r"([\\/]te?mp[\\/]|scratchpad|AppData[\\/]Local[\\/]Temp)", re.I)
# Only a git command in command position -- not `echo "git commit"` (Fable #3).
COMMIT_RE = re.compile(
    r"(?:^|&&|;|\|\||\n)\s*(?:cd\s+\S+\s*(?:&&|;)\s*)?git\s+(?:-C\s+\S+\s+)?(?:commit|push)\b")

LINK_RE = re.compile(r"\[([^\]\n]*)\]\([^)\s]*\)")
URL_RE = re.compile(r"https?://[\x21-\x7e]+")      # ASCII only: stops at CJK
FENCE_RE = re.compile(r"^\s*(```|~~~)")
# 推奨 is NOT a tail label: §11 tells the model to write 推奨 mid-body (Fable #8).
TAIL_RE = re.compile(u"^\\s*(?:[-*]\\s*)?\\*{0,2}(留保|代替案|Next Action)\\*{0,2}\\s*[:：]")

# An intermediate message may say WHAT is being done, never WHAT WAS FOUND:
# a finding stated mid-turn is exactly the text that gets retracted later.
# Finding FORMS only -- 「間違いがないか確認します」 is a doing-statement (Fable #7).
CONCLUSION_JA = re.compile(
    u"(原因は|真因は|判明し(?:た|ました)|結論(?:は|として)|確定し(?:た|ました)|"
    u"分かりました|わかりました|分かった|問題ありません|問題なし[。.]|完了しました|"
    u"成功しました|失敗しました|誤りでした|間違(?:い|っ)(?:でした|ていました)|"
    u"訂正します|撤回します|^実は[、,]|でした[。.]?\\s*$)", re.M)
CONCLUSION_EN = re.compile(
    r"\b(root cause|turns out|it was caused by|is caused by|confirmed that|"
    r"the (?:bug|issue|problem|culprit) (?:is|was)|in conclusion|that fixed it|"
    r"now passes|all tests pass)\b", re.I)
PASSFAIL_RE = re.compile(r"\b(PASS|FAIL)(?:ED|ES|S)?\b")
# OBVIOUS SUPPLEMENTS (2026-10-19, loop action C10 -- CORRECTION_DIGEST_20261019).
# User: 「書くまでもないことを書くな。ユーザーには重要なことのみ報告しなさい」 about
# 「補足が1点あります。…誤検出と判断して、そのままにしています」; same shape in the
# 10-14 and 10-17 answers (「補足が2点あります」) and 「…終わりましたが、今回の計画への
# 影響はありません」. The guard measured only length, so a short answer made of such
# notes passed. Class: a sentence whose content is "nothing to do / no impact /
# I left it as is / here is a supplement". Measured on the final answer.
OBVIOUS_RE = re.compile(
    u"(補足が?[0-9０-９一二三四五]+点(?:あります|です)"
    u"|念のため(?:の)?(?:補足|付け加え|お伝え|共有)"
    u"|(?:影響|支障|関係|問題)は(?:特に|一切)?(?:ありません|ない(?:です)?)[。]"
    u"|(?:誤検出|対象外|問題ない)と判断し(?:て|、)?そのまま(?:に)?して(?:います|おきます|あります)"
    r"|(?:終わり|完了し)ました(?:が)?、?[^。\n]{0,30}(?:影響|関係)は(?:ありません|ない)"
    r"|(?m:^\s*以上(?:です)?。?\s*$))")


def obvious_supplements(text):
    """Phrases in an answer that report nothing the user needs (OBVIOUS_RE)."""
    v = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    return [m.group(1).strip() for m in OBVIOUS_RE.finditer(v)]


def _visible(text):
    s = LINK_RE.sub(r"\1", text or "")
    s = URL_RE.sub("URL", s)
    return s.replace(u"​", "")


def _count(text):
    """Visible characters, newlines excluded (a blank line is not content)."""
    return len(re.sub(r"[\r\n]+", "", _visible(text).strip()))


WAKE_KINDS = {"peer", "task-notification"}
WAKE_PREFIX = ("<task-notification>", "Another Claude session")
# Hook payloads for a wake need not start with the transcript's prefix (2026-10-19).
# The harness may wrap a task notification in a ~500-char "[SYSTEM NOTIFICATION" preamble.
# Prefix match only: a human prompt that QUOTES a notification mid-text is a prompt (Fable 10-19 #1).
WAKE_MARKERS = WAKE_PREFIX + ("<agent-message", "<cross-session", "[Subagent hand-back]",
                              "[SYSTEM NOTIFICATION - NOT USER INPUT]")
LAUNCH_RE = re.compile(r"(Async agent launched|running in background|moved to the background)")
LAUNCH_ID_RE = re.compile(r"(?:agentId:|with ID:|\(ID:)\s*([A-Za-z0-9_-]+)")
DONE_ID_RE = re.compile(r"(?:<task-id>\s*([A-Za-z0-9_-]+)|<agent-message from=\"([A-Za-z0-9_-]+)\")")
QUEUED_WAKE = ("<task-notification>", "<agent-message", "<cross-session", "Another Claude session")
BG_TOOLS = {"Agent", "Task"}      # background unless run_in_background is false


def _user_text(row):
    c = (row.get("message") or {}).get("content")
    if isinstance(c, list):
        return " ".join(b.get("text", "") for b in c
                        if isinstance(b, dict) and b.get("type") == "text").lstrip()
    return (c if isinstance(c, str) else "").lstrip()


def _row_kind(row):
    """'wake' (background task / subagent woke the model), 'stopfb' (another
    Stop hook forced a re-answer) or None.

    Both arrive as user rows inside ONE human turn (2026-10-13, Fable #3: 2,575
    such rows in 13 days; treating them as turn starts reset the count).
    A wake can also be recorded ONLY as a queued_command attachment (2026-10-19:
    every task notification of this session; 1,700+ such rows 10-01..10-19 were
    invisible, so text written on those wakes was counted as final)."""
    if row.get("type") == "attachment":
        a = row.get("attachment") or {}
        p = a.get("prompt")
        if (a.get("type") == "queued_command" and isinstance(p, str)
                and p.lstrip().startswith(QUEUED_WAKE)):
            return "wake"
        return None
    if row.get("type") != "user":
        return None
    if (row.get("origin") or {}).get("kind") in WAKE_KINDS:
        return "wake"
    t = _user_text(row)
    if t.startswith(WAKE_PREFIX):
        return "wake"
    if t.startswith("Stop hook feedback"):
        return "stopfb"
    if row.get("isMeta") and _is_sched_text(t):
        return "sched"
    return None


# SCHEDULED PROMPTS (2026-11-27, user: 「ほとんど同じことを何度も報告してるんだけど、これ止める
# ように依頼したと思うんだけど」). A CronCreate check-in arrives as a user row with isMeta=true
# and the stored prompt as plain text (59 in the last 60 transcripts). It is not a human
# instruction; the answers before it are already on screen (PC and claude.ai alike). Session
# 321f5390: the check-in fired after its work was done and the same report was written again.
_NOT_SCHED = ("Stop hook feedback", "Another Claude session", "[", "<",
              "This session is being continued", "Base directory for this skill", "Caveat:")


def _is_sched_text(t):
    t = (t or "").lstrip()
    return bool(t) and not t.startswith(_NOT_SCHED)


def _is_boundary(row):
    """A genuine human prompt (not a tool result, hook feedback or meta row)."""
    if row.get("type") != "user" or row.get("isMeta"):
        return False
    if _row_kind(row):
        return False
    c = (row.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return False
        if any(isinstance(b, dict) and b.get("type") == "image" for b in c):
            return True   # an image-only prompt is still a prompt (Fable #10)
        txt = " ".join(b.get("text", "") for b in c
                       if isinstance(b, dict) and b.get("type") == "text")
    else:
        txt = c if isinstance(c, str) else ""
    t = txt.lstrip()
    if not t or t.startswith("Stop hook feedback") or t.startswith("<local-command"):
        return False
    # Compaction summaries arrive as a user row; auto-compact can land mid-turn.
    if t.startswith("This session is being continued from a previous"):
        return False
    if t.startswith("<task-notification>") or t.startswith("<system-reminder>"):
        return False
    return True


def _parse(data):
    rows = []
    for ln in data.splitlines():
        try:
            rows.append(json.loads(ln))
        except Exception:
            continue
    return rows


def read_rows(path, tail_bytes=None, need_boundary=False):
    """Tail of the transcript. With need_boundary, keep doubling the window
    until a turn start is inside it (Fable #9: the biggest turns exceeded 2MB
    and were silently never measured)."""
    n = tail_bytes or TAIL_BYTES
    try:
        size = os.path.getsize(path)
    except Exception:
        return []
    while True:
        try:
            with io.open(path, "rb") as f:
                if size > n:
                    f.seek(size - n)
                    f.readline()
                rows = _parse(f.read().decode("utf-8", "replace"))
        except Exception:
            return []
        if (not need_boundary or size <= n or n >= MAX_BACK_BYTES
                or any(_is_boundary(r) for r in rows)):
            return rows
        n *= 2


def turn_events(rows):
    """Flatten the latest turn into [('text', s) | ('tool', name, input)]."""
    start = None
    for i in range(len(rows) - 1, -1, -1):
        if _is_boundary(rows[i]):
            start = i
            break
    if start is None:
        return None
    ev = []
    for r in rows[start + 1:]:
        k = _row_kind(r)
        if k:
            ev.append(("mark", k))
            if k == "stopfb" and LASTVIEW_MARK in _user_text(r):
                ev.append(("note", "lastview"))
            continue
        if r.get("type") != "assistant" or r.get("isSidechain") or r.get("isApiErrorMessage"):
            continue
        for b in ((r.get("message") or {}).get("content") or []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and (b.get("text") or "").strip():
                ev.append(("text", b["text"]))
            elif b.get("type") == "tool_use":
                ev.append(("tool", b.get("name") or "", b.get("input") or {}))
    return ev


# stop_once.py appends this to the LAST pushback an instruction may get after a final answer
# that carried the deliverables table (2026-12-02). The answer written after it is the one the
# user sees last, so a complete re-answer there is the requested form, not a repetition.
LASTVIEW_MARK = u"【この返答が最後の表示】"


def lastview_flags(ev):
    """-> (flags aligned with answers_of_turn(ev), pending): an answer is flagged when it was
    written after a pushback carrying LASTVIEW_MARK; pending = such a pushback is the last
    thing in ev (the next answer, e.g. a precheck draft, follows it)."""
    flags, cur, pend = [], [], False
    for e in ev:
        if e[0] == "note":
            if e[1] == "lastview":
                pend = True
        elif e[0] == "text":
            cur.append(e[1])
        elif e[0] == "tool":
            cur = []
        elif e[0] == "mark":
            if cur:
                flags.append(pend)
                pend = False
            cur = []
    if cur:
        flags.append(pend)
        pend = False
    return flags, pend


def classify(ev):
    reads = 0
    kind = "answer"
    for e in ev:
        if e[0] != "tool":
            continue
        name, inp = e[1], e[2]
        if name in WRITE_TOOLS:
            fp = inp.get("file_path") or inp.get("notebook_path") or ""
            if fp and not SCRATCH_RE.search(fp):
                return "work"
            continue
        if name in ("Bash", "PowerShell") and COMMIT_RE.search(inp.get("command") or ""):
            return "work"
        if name in RESEARCH_TOOLS or name.startswith("mcp__"):
            kind = "research"
        elif name in READ_TOOLS or name in ("Bash", "PowerShell"):
            reads += 1
    if kind == "answer" and reads >= 5:
        kind = "research"
    return kind


def split_final(text):
    """-> (body, tail, table_descs, table_excess).

    tail  = from the first 留保/代替案/Next Action label found in the LAST
            TAIL_WINDOW non-empty lines (outside code fences). Text moved far
            below the tail is therefore body again (Fable #8).
    table = the deliverables table. Each row may use ROW_ALLOW visible chars;
            the rest counts as body, whatever column it is stuffed in (#2).
    """
    lines = (text or "").splitlines()
    fenced, in_f = [], False
    for ln in lines:
        if FENCE_RE.match(ln):
            in_f = not in_f
            fenced.append(True)
            continue
        fenced.append(in_f)
    nonempty = [i for i, ln in enumerate(lines) if ln.strip()]
    window = set(nonempty[-TAIL_WINDOW:])
    cut = None
    for i, ln in enumerate(lines):
        if i in window and not fenced[i] and TAIL_RE.match(ln):
            cut = i
            break
    head_lines = lines if cut is None else lines[:cut]
    tail = "" if cut is None else "\n".join(lines[cut:])

    body_lines, descs, excess, in_tbl = [], [], 0, False
    for i, ln in enumerate(head_lines):
        s = ln.strip()
        if (not fenced[i] and s.startswith("|") and u"成果物" in s
                and (u"リンク" in s or u"開く" in s)):
            in_tbl = True
            continue
        if in_tbl and s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            if len(cells) >= 3:
                descs.append(_visible(cells[1]))
            excess += max(0, _count(s.replace("|", "")) - ROW_ALLOW)
            continue
        in_tbl = False
        body_lines.append(ln)
    return "\n".join(body_lines), tail, descs, excess


def inter_problem(text):
    """None if an intermediate message is fine, else a short reason."""
    v = _visible(text).strip()
    nl = [ln for ln in v.splitlines() if ln.strip()]
    if len(nl) > 1:
        return u"%d行" % len(nl)
    if len(v) > INTER_MAX:
        return u"%d字" % len(v)
    if re.search(r"^\s*(\||#{1,6}\s)", v, re.M):
        return u"表/見出し"
    for rx in (CONCLUSION_JA, CONCLUSION_EN, PASSFAIL_RE):
        m = rx.search(v)
        if m:
            return u"結論語「%s」" % m.group(1)
    return None


def split_inters(ev):
    """-> (intermediates, final texts).

    Shown before a tool call or before a wake (the model went idle waiting):
    intermediate. Followed directly by another Stop hook's feedback: it was a
    final answer that got re-opened, not a progress note (Fable #1, 8.8% of
    turns over the cap from this alone)."""
    cut = max([i for i, e in enumerate(ev) if e[0] == "tool" or e == ("mark", "wake")],
              default=-1)
    inters = []
    for i, e in enumerate(ev[:cut + 1]):
        if e[0] != "text":
            continue
        nxt = next((x for x in ev[i + 1:] if x[0] != "text"), None)
        if nxt not in (("mark", "stopfb"), ("mark", "sched")):
            inters.append(e[1])   # text right before a check-in was the answer on screen
    return inters, [e[1] for e in ev[cut + 1:] if e[0] == "text"]


# RE-ANSWERS THAT REPEAT THE PREVIOUS ONE (2026-11-03, user: 「ほとんど回答しているのに、
# ほとんど同じ文言でもう一度同じような回答をしている…最終的なチェックの上、1回の回答に
# まとめてくれないと…鬱陶しい」). Replay of 262 human turns (10-20..11-03): 99 (37.8%)
# showed two or more answers carrying the report format (留保 / Next Action / 成果物表);
# the second one is written after a Stop hook re-opens the turn or a background task
# wakes the model. Text already shown cannot be withdrawn, so this is measured here and
# fed back at the next prompt; prevention is answer_precheck.py (run before writing).
REPEAT_MIN = 150          # a re-answer shorter than this is a delta, not a re-answer
REPEAT_OVERLAP = 0.30     # share of the re-answer's 4-grams already shown this turn
REPEAT_TAIL_SIM = 0.60    # a 留保 / Next Action line this close to an earlier one
TAIL_LABEL_RE = re.compile(u"^\\s*(?:[-*]\\s*)?\\*{0,2}(留保|代替案|Next Action)\\*{0,2}\\s*[:：]\\s*\\*{0,2}\\s*(.*)$")


def _grams(text, n=4):
    s = re.sub(r"\s+", "", _visible(text))
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))}


def answers_of_turn(ev):
    """Visible answers of one human turn, oldest first: the text written right
    before each Stop-hook re-open or wake (what the user had on screen then) and
    the final text. Text followed by a tool call is an intermediate, not an answer."""
    out, cur = [], []
    for e in ev:
        if e[0] == "text":
            cur.append(e[1])
        elif e[0] == "tool":
            cur = []
        elif e[0] == "mark":
            if cur:
                out.append("\n".join(cur))
            cur = []
    if cur:
        out.append("\n".join(cur))
    return out


def _table_files(text):
    files, in_tbl = [], False
    for ln in (text or "").splitlines():
        t = ln.strip()
        if t.startswith("|") and u"成果物" in t and (u"リンク" in t or u"開く" in t):
            in_tbl = True
            continue
        if in_tbl and t.startswith("|"):
            cells = [c.strip() for c in t.strip("|").split("|")]
            if cells and not set(cells[0]) <= set("-: "):
                files.append(_visible(cells[0]).strip("` *"))
            continue
        in_tbl = False
    return [f for f in files if f]


def _tail_lines(text):
    out = {}
    for ln in (text or "").splitlines()[-TAIL_WINDOW:]:
        m = TAIL_LABEL_RE.match(ln)
        if m and m.group(2).strip():
            out.setdefault(m.group(1), m.group(2).strip())
    return out


def repetition(prevs, draft, changed=()):
    """-> reasons the draft repeats answers already shown in this human turn.
    `changed`: basenames written after the last shown answer; their rows may return."""
    prevs = [p for p in prevs if p and p.strip()]
    if not prevs or _count(draft) < 30:
        return []
    out = []
    shown = set()
    for p in prevs:
        shown |= _grams(p)
    mine = _grams(draft)
    if _count(draft) >= REPEAT_MIN and mine:
        ov = len(mine & shown) / float(len(mine))
        if ov >= REPEAT_OVERLAP:
            out.append(u"前の回答と同じ文言が%d%%" % round(100 * ov))
    old_files = set()
    for p in prevs:
        old_files.update(_table_files(p))
    changed = {c.lower() for c in (changed or ())}
    again = [f for f in _table_files(draft) if f in old_files
             and not any(c and (c in f.lower() or f.lower() in c) for c in changed)]
    if again:
        out.append(u"成果物表の再掲%d行（%s）" % (len(again), again[0][:30]))
    old_tail = {}
    for p in prevs:
        for k, v in _tail_lines(p).items():
            old_tail.setdefault(k, []).append(v)
    for k, v in _tail_lines(draft).items():
        g = _grams(v)
        for o in old_tail.get(k, []):
            go = _grams(o)
            if g and go and len(g & go) / float(len(g)) >= REPEAT_TAIL_SIM:
                out.append(u"%sの再掲" % k)
                break
    return out


# any markdown table (header + separator row), same test as stop_once.TABLE_RE (Fable F10/S9)
_ANY_TABLE = re.compile(r"^\s*\|.*\|\s*\n\s*\|[\s:|-]*-[\s:|-]*\|?\s*$", re.M)


def _has_table(t):
    return bool(_ANY_TABLE.search(_visible(t) or ""))


def analyze(ev):
    kind = classify(ev)
    inters, finals = split_inters(ev)
    final = "\n\n".join(finals)
    body, tail, descs, excess = split_final(final)
    tail_lines = [ln for ln in tail.splitlines() if ln.strip()]
    res = {
        "kind": kind,
        "budget": BUDGET[kind],
        "body": _count(body) + excess,
        "tail": _count(tail),
        "tail_items": sum(1 for ln in tail_lines if TAIL_RE.match(ln)),
        "tail_lines": len(tail_lines),
        "long_descs": [d for d in descs if len(d) > DESC_MAX],
        "obvious": obvious_supplements(final),
        "inter_n": len(inters),
        "inter_chars": sum(_count(t) for t in inters),
        "inter_bad": [(inter_problem(t), _visible(t).strip()[:40]) for t in inters
                      if inter_problem(t)],
    }
    answers = answers_of_turn(ev)
    res["answers"] = len(answers)
    lv = lastview_flags(ev)[0]
    res["repeat"] = [(i + 1, why) for i in range(1, len(answers))
                     if not (i < len(lv) and lv[i])
                     for why in [repetition(answers[:i], answers[i])] if why]
    # the reply to a 【この返答が最後の表示】 pushback must be the complete answer, table included --
    # 「以上」 too is flagged: 2026-12-03 the phone showed only 「以上」 (the answer was folded away)
    # (stop_once 2026-12-02; Fable F1: nothing checked its form)
    res["lastview_bad"] = [i + 1 for i in range(1, len(answers)) if i < len(lv) and lv[i]
                           and any(_has_table(a) for a in answers[:i]) and not _has_table(answers[i])]
    res["violations"] = violations(res)
    return res


def violations(r):
    """Most severe first: on_prompt shows only the head of this list."""
    out = []
    if r.get("lastview_bad"):
        out.append(u"差し戻し（【この返答が最後の表示】）のあとの%d本目が、表の無い返答（「以上」・追記）で"
                   u"終わった。スマホにはこの返答しか出ない。直すことが無くても結論・表ごと最終回答を1本で"
                   u"書き直す" % r["lastview_bad"][-1])
    if r.get("repeat"):
        n, why = r["repeat"][0]
        out.append(u"前の回答の再掲 %d本（%d本目: %s）" % (len(r["repeat"]), n, u"・".join(why)))
    if r["body"] > r["budget"]:
        out.append(u"本文 %d字／上限 %d字（%s・+%d%%）" % (
            r["body"], r["budget"], LABEL[r["kind"]],
            round(100.0 * (r["body"] - r["budget"]) / r["budget"])))
    if r.get("obvious"):
        out.append(u"自明な補足 %d件（例:「%s」）" % (len(r["obvious"]), r["obvious"][0][:30]))
    if r["inter_n"] > INTER_N_MAX:
        out.append(u"途中メッセージ %d本／上限 %d本" % (r["inter_n"], INTER_N_MAX))
    if r["inter_chars"] > INTER_TOTAL_MAX:
        out.append(u"途中メッセージ合計 %d字／上限 %d字" % (r["inter_chars"], INTER_TOTAL_MAX))
    if r["inter_bad"]:
        why, ex = r["inter_bad"][0]
        out.append(u"途中メッセージ違反 %d/%d件（例: %s「%s…」）" % (
            len(r["inter_bad"]), r["inter_n"], why, ex))
    if r["tail"] > TAIL_MAX:
        out.append(u"留保・代替案・Next Action 計 %d字／上限 %d字" % (r["tail"], TAIL_MAX))
    if r["tail_items"] and r["tail_lines"] > r["tail_items"]:
        out.append(u"留保等が各1行でない（%d項目で%d行）" % (r["tail_items"], r["tail_lines"]))
    if r["long_descs"]:
        out.append(u"成果物表の説明 %d件が%d字超" % (len(r["long_descs"]), DESC_MAX))
    return out


# The class rule is stated; the classifier's mechanics are not (Fable #3:
# printing "a write makes it 1,000" is a recipe for inflating the budget).
RULES = (u"【回答の長さ上限】本文は 質問への回答600字／作業報告1,000字／調査・設計1,500字 以内"
         u"（区分は実際に行った作業で判定）。留保・代替案・Next Action は各1行・計300字以内、"
         u"成果物表の説明は15字以内。途中メッセージは1ターン1本まで・1行100字以内で"
         u"「何をしているか」だけ（原因・結論・表は最終回答まで書かない。長い待ちに入る時・"
         u"大きな節目だけ書き、ツールを呼ぶたびには書かない。通知で起きてまだ待つだけなら書かない）。"
         u"削る順: 自分の作業経緯→確認済みの細部→重複。残す: 結論・判断に効く数値・ユーザーがすること。"
         u"「補足が N 点あります」「影響はありません」「誤検出と判断してそのままにしています」のような、"
         u"ユーザーが何もしなくてよい補足は書かない。"
         u"最終回答は1回にまとめる: ファイルを変えたターンは、最終回答を書く前に下書きを"
         u"`python ~/.claude/hooks/answer_precheck.py` に標準入力で通し、出た指摘を直してから1回だけ書く"
         u"（Stop フックに差し戻されて2本目を書かないため）。Stop フックの差し戻しや通知のあとで書き足すときは、"
         u"前の回答の結論・成果物表・留保・Next Action を再掲せず、変わった点だけを書く。")


def _state_path(ev, suffix=""):
    sid = ev.get("session_id") or "nosession"
    return os.path.join(STATE_DIR, hashlib.sha256(
        sid.encode("utf-8", "replace")).hexdigest()[:16] + suffix + ".json")


def _hist_path():
    return os.path.join(STATE_DIR, "history.jsonl")


def _load(p):
    try:
        with io.open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(p, obj):
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".%d.tmp" % os.getpid()
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception:
        pass


def _trend():
    """Median body/budget over the last HIST_N answers (the goal metric)."""
    try:
        with io.open(_hist_path(), encoding="utf-8") as f:
            recs = [json.loads(ln) for ln in f.readlines()[-HIST_N:] if ln.strip()]
        ratios = [r["body"] / float(r["budget"]) for r in recs if r.get("budget")]
        if len(ratios) >= 3:
            return int(round(100 * statistics.median(ratios))), len(ratios)
    except Exception:
        pass
    return None


def _emit(event_name, text):
    # ensure_ascii + binary write: CP932 kanji ending in 0x5C corrupt text JSON.
    payload = json.dumps({"hookSpecificOutput": {
        "hookEventName": event_name, "additionalContext": text}}, ensure_ascii=True)
    sys.stdout.buffer.write(payload.encode("ascii"))
    sys.stdout.buffer.flush()


def _is_wake_prompt(prompt):
    return (prompt or "").lstrip().startswith(WAKE_MARKERS)


WAKE_FRESH_S = 20   # a silent wake from long ago must not turn the next human prompt into a wake


def _age_s(ts):
    try:
        import calendar
        return time.time() - calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception:
        return None


def _last_row_is_wake(rows):
    """The newest user row is a wake written seconds ago, nothing after it."""
    for r in reversed(rows):
        if r.get("type") == "assistant" and not r.get("isSidechain"):
            return False
        k = _row_kind(r)
        if r.get("type") == "user" or k:
            if k != "wake":
                return False
            age = _age_s(r.get("timestamp") or "")
            return age is not None and age <= WAKE_FRESH_S
    return False


def _result_text(b):
    c = b.get("content")
    if isinstance(c, list):
        return " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return c if isinstance(c, str) else ""


def pending_tasks(rows):
    """-> (launched ids, completed ids) of background tasks in this human turn.

    By task id, not by counting (Fable 10-19 #3/#4): one completion is often
    recorded twice (peer row + queued_command), and a launch that FAILED (hook
    block, unknown agent type) never notifies -- counting tool calls told the
    model 「残り1件・書くな」 for the rest of the turn. Launched = a tool result
    that says it went to the background and names its id; completed = the
    <task-id> / agent-message sender of a wake."""
    start = 0
    for i in range(len(rows) - 1, -1, -1):
        if _is_boundary(rows[i]):
            start = i + 1
            break
    launched, done = set(), set()
    for r in rows[start:]:
        if _row_kind(r) == "wake":
            a = r.get("attachment") or {}
            t = a.get("prompt") if isinstance(a.get("prompt"), str) else _user_text(r)
            t += " " + str((r.get("origin") or {}).get("from") or "")
            for m in DONE_ID_RE.finditer(t):
                done.add(m.group(1) or m.group(2))
            frm = (r.get("origin") or {}).get("from")
            if frm:
                done.add(frm)
            continue
        if r.get("type") != "user":
            continue
        c = (r.get("message") or {}).get("content")
        for b in (c if isinstance(c, list) else []):
            if isinstance(b, dict) and b.get("type") == "tool_result":
                t = _result_text(b)[:600]
                if LAUNCH_RE.search(t):
                    launched.update(LAUNCH_ID_RE.findall(t))
    return launched, done


def _probe(rec):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        p = os.path.join(STATE_DIR, "wake_probe.jsonl")
        with io.open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        if os.path.getsize(p) > 64 * 1024:
            with io.open(p, encoding="utf-8") as f:
                keep = f.readlines()[-200:]
            with io.open(p, "w", encoding="utf-8") as f:
                f.writelines(keep)
    except Exception:
        pass


def on_wake(ev, rows, in_tx):
    """Before the model writes anything on a wake: pending tasks get no text."""
    tev = turn_events(rows) or []
    launched, done = pending_tasks(rows)
    for m in DONE_ID_RE.finditer((ev.get("prompt") or "")[:3000]):
        done.add(m.group(1) or m.group(2))   # this wake is usually not in the transcript yet
    pending = len(launched - done)
    inters, _ = split_inters(tev)
    _probe({"t": int(time.time()), "prompt_hit": _is_wake_prompt(ev.get("prompt")),
            "tx_hit": in_tx, "launched": len(launched), "done": len(done & launched),
            "pending": pending})
    head = u"【通知で再開・途中メッセージ 既に%d本／上限%d本】" % (len(inters), INTER_N_MAX)
    if pending:
        msg = head + (u"待ちが残り%d件ある。この応答ではテキストを1字も書かずに終える"
                      u"（「終わりました」「残りを待ちます」も書かない。VS Code の"
                      u"「毎ターン文で終える」より優先）。全件そろってから最終回答を1本だけ書く。" % pending)
    else:
        msg = head + (u"まだ待っているタスクがあるなら、テキストを書かずに終える。"
                      u"全件そろった・続きの作業をするなら、途中経過は書かずにツールへ進むか"
                      u"最終回答を1本だけ書く。前の回答に書いた結論・成果物表・留保・Next Action は"
                      u"再掲せず、変わった点だけを書く（同じ文言の回答が2本並ぶのを防ぐ）。")
    _record_firing(NAME, ev)
    _emit("UserPromptSubmit", msg)


SCHED_MSG = (u"【予約の起動】これは自分で予約した確認の起動で、ユーザーの新しい指示ではない。"
             u"前の回答はもう画面に出ている（PC にも claude.ai・スマホにも）。予約した作業が済んでいて、"
             u"前の回答のあと変わったことが無いなら、1行だけ書く（例「予約の作業は 13:39 の回答の時点で済んでいました」）。"
             u"結論・表・成果物表・留保・Next Action を書き直さない。変わったことがあれば、その点だけを書く"
             u"（2026-11-27 ユーザー指摘「ほとんど同じことを何度も報告してるんだけど、これ止めるように依頼したと思うんだけど」）。済んだ予約は CronDelete で消す。")
SCHED_WAIT_S = (0.0, 0.4, 1.0)   # the isMeta row may be written just after this hook starts


def _newest_user_text(rows):
    for r in reversed(rows[-400:]):
        if r.get("type") != "user":
            continue
        c = (r.get("message") or {}).get("content")
        if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            continue
        return r, (c if isinstance(c, str) else _user_text(r))
    return None, ""


def _sched_store(ev):
    return _state_path(ev, "_sched")


def remember_sched(ev):
    """PostToolUse(CronCreate): keep the stored prompt. Live 2026-11-27: at
    UserPromptSubmit the check-in's own transcript row is NOT written yet (the newest row
    was the previous check-in, also after 1.4 s of waiting), so the transcript cannot tell
    a check-in from a human prompt; the prompt CronCreate registered can."""
    if ev.get("tool_name") != "CronCreate":
        return
    p = ((ev.get("tool_input") or {}).get("prompt") or "").strip()
    if not p:
        return
    st = _load(_sched_store(ev))
    keep = [x for x in (st.get("prompts") or []) if x != p][-49:] + [p]
    _save(_sched_store(ev), {"prompts": keep})


def is_sched_prompt(ev, rows, reread=None):
    """The prompt is a scheduled check-in (CronCreate), not a human instruction: the
    NEWEST user row carries exactly this text and isMeta=true (an older check-in with the
    same text does not count -- Fable 11-27 #8)."""
    p = (ev.get("prompt") or "").strip()
    if not p or not _is_sched_text(p):
        return False
    if p in (_load(_sched_store(ev)).get("prompts") or []):
        return True
    for i, wait in enumerate(SCHED_WAIT_S):
        if wait:
            if not reread:
                break
            time.sleep(wait)
            rows = reread()
        r, t = _newest_user_text(rows)
        if r is not None and (t or "").strip() == p:
            return bool(r.get("isMeta"))
    return False


def on_prompt(ev):
    rows = []
    if ev.get("transcript_path"):
        rows = read_rows(ev["transcript_path"], POST_TAIL_BYTES)
    if (ev.get("prompt") or "").strip() and _is_sched_text(ev.get("prompt")):
        # live calibration (2026-11-27: the first real check-in was missed): what the
        # payload and the newest transcript row look like at this moment
        _r, _t = _newest_user_text(rows)
        _probe({"t": int(time.time()), "ups": 1, "keys": sorted(ev.keys())[:12],
                "p": (ev.get("prompt") or "")[:24], "row": (_t or "")[:24],
                "meta": bool(_r and _r.get("isMeta"))})
    if is_sched_prompt(ev, rows, lambda: read_rows(ev.get("transcript_path") or "", POST_TAIL_BYTES)):
        _probe({"t": int(time.time()), "sched": 1})
        _record_firing(NAME, ev)
        _emit("UserPromptSubmit", SCHED_MSG)
        return
    # The transcript is consulted only when the payload has no prompt text: a
    # human prompt sent seconds after a silent wake is still a prompt (Fable 10-19 #1).
    in_tx = not (ev.get("prompt") or "").strip() and _last_row_is_wake(rows)
    if in_tx or _is_wake_prompt(ev.get("prompt")):
        if not rows or turn_events(rows) is None:
            rows = read_rows(ev.get("transcript_path") or "", need_boundary=True)
        on_wake(ev, rows, in_tx)
        return
    st = _load(_state_path(ev))
    msg = RULES
    try:  # blocks carried over from the previous final answer (stop_once rule 0, 2026-12-03)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import stop_once
        pr = (ev.get("prompt") or "").lstrip()
        # slash commands (/compact, /clear, skills) are not the next request: keep the findings
        carried = "" if pr.startswith(("/", "<command-")) else stop_once.pop_deferred(ev)
        if carried:
            msg += u"\n" + carried
    except Exception:
        pass
    prev = st.get("violations") or []
    if prev:
        # Worst item + trend only. Listing every item every turn is wallpaper
        # (Fable #1: 93% of historical turns had at least one violation).
        msg += u"\n【前回】" + prev[0]
        if len(prev) > 1:
            msg += u" ほか%d件" % (len(prev) - 1)
        tr = _trend()
        if tr:
            msg += u"。直近%d回の本文は上限の中央値%d%%" % (tr[1], tr[0])
        msg += u"。今回はこの分を削ること。"
        rpt = [v for v in prev[1:] if v.startswith(u"前の回答の再掲")]
        if rpt:
            msg += u"\n【前回・再掲】" + rpt[0] + u"。最終回答は下書きを answer_precheck.py に通してから1回だけ書き、"\
                   u"差し戻し・通知の後は変わった点だけを書く。"
        obv = [v for v in prev[1:] if v.startswith(u"自明な補足")]
        if obv:   # a different class from length: show it even when it is not the worst item
            msg += u"\n【前回・自明な補足】" + obv[0] + u"。「補足が N 点」「影響はありません」「そのままにしています」"\
                   u"のような、ユーザーが何もしなくてよい事項は書かない（重要なことだけ報告）。"
        _record_firing(NAME, ev)
    _save(_state_path(ev, "_inter"), {"warned": 0})
    _emit("UserPromptSubmit", msg)


def last_text_before_tool(rows):
    """The assistant text written before the most recent tool call (or batch).

    Parallel tool calls put several tool_use blocks after one text; skipping
    the whole batch is required, or 22.9% of real intermediates are never
    checked (Fable #4). Re-checks of the same text are deduped by the caller.
    """
    blocks = []
    for r in reversed(rows):
        if r.get("type") == "user" and _is_boundary(r):
            break
        if r.get("type") != "assistant" or r.get("isSidechain"):
            continue
        for b in reversed((r.get("message") or {}).get("content") or []):
            if isinstance(b, dict):
                blocks.append(b)
        if len(blocks) > 400:
            break
    seen_tool = False
    for b in blocks:  # newest first
        if b.get("type") == "tool_use":
            seen_tool = True
        elif b.get("type") == "text" and (b.get("text") or "").strip():
            return b["text"] if seen_tool else None
    return None


def turn_inter_keys(rows):
    """-> (turn key, [keys of this turn's intermediates]) for split_inters'
    definition, keyed by row position so a repeated one-liner counts twice
    (Fable #5). Turn key None when the turn start is outside the tail."""
    start, tkey = 0, None
    for i in range(len(rows) - 1, -1, -1):
        if _is_boundary(rows[i]):
            start = i + 1
            tkey = rows[i].get("uuid") or _key(json.dumps(rows[i], sort_keys=True))
            break
    ev, keys = [], []
    for r in rows[start:]:
        k = _row_kind(r)
        if k:
            ev.append(("mark", k))
            continue
        if r.get("type") != "assistant" or r.get("isSidechain") or r.get("isApiErrorMessage"):
            continue
        for j, b in enumerate((r.get("message") or {}).get("content") or []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and (b.get("text") or "").strip():
                ev.append(("text", "%s#%d" % (r.get("uuid") or _key(b["text"]), j)))
            elif b.get("type") == "tool_use":
                ev.append(("tool", b.get("name") or "", {}))
    inters, _ = split_inters(ev)
    return tkey, inters


def _key(text):
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:12]


def check_count(ev, rows):
    """-> warning text when this turn's intermediates reach / pass the cap."""
    p = _state_path(ev, "_count")
    st = _load(p)
    tkey, keys = turn_inter_keys(rows)
    if tkey and tkey != st.get("turn"):
        st = {"turn": tkey}    # a new human prompt (wakes do not reach here)
    seen = st.get("seen") or []
    for k in keys:
        if k not in seen:
            seen.append(k)
    st["seen"] = seen[-200:]
    n, warned = len(seen), st.get("cap_warned", 0)
    msg = None
    if n >= INTER_N_MAX and warned < CAP_WARN_PER_TURN and (
            warned == 0 or n > INTER_N_MAX):
        st["cap_warned"] = warned + 1
        msg = u"【途中 %d本目／上限%d本】最終回答まで途中は書かない（通知で起きても）。" % (
            n, INTER_N_MAX)
    _save(p, st)
    return msg


def _emit_cap(ev, cap_msg):
    if cap_msg:
        _record_firing(NAME, ev)
        _emit("PostToolUse", cap_msg)


def on_post_tool(ev):
    try:
        remember_sched(ev)
    except Exception:
        pass
    rows = read_rows(ev.get("transcript_path") or "", POST_TAIL_BYTES)
    cap_msg = check_count(ev, rows)
    text = last_text_before_tool(rows)
    why = inter_problem(text) if text else None
    if not why:
        _emit_cap(ev, cap_msg)
        return
    p = _state_path(ev, "_inter")
    st = _load(p)
    key = _key(text)
    if st.get("warned", 0) >= INTER_WARN_PER_TURN or key in (st.get("keys") or []):
        _emit_cap(ev, cap_msg)
        return
    st["warned"] = st.get("warned", 0) + 1
    st["keys"] = (st.get("keys") or [])[-20:] + [key]
    _save(p, st)
    _record_firing(NAME, ev)
    fmt = (u"【途中メッセージ（%s）】途中は1行100字以内で「何をしているか」"
           u"だけ書く。発見・原因・結論は最終回答にまとめる。" % why)
    _emit("PostToolUse", fmt + (u"\n" + cap_msg if cap_msg else u""))


def on_stop(ev):
    ev_list = turn_events(read_rows(ev.get("transcript_path") or "",
                                    need_boundary=True))
    if ev_list is None:
        return
    r = analyze(ev_list)
    _save(_state_path(ev), {"violations": r["violations"], "kind": r["kind"],
                            "body": r["body"]})
    _save(_state_path(ev, "_inter"), {"warned": 0})
    if ev.get("stop_hook_active"):
        return  # a re-answer forced by another hook: history keeps the first
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with io.open(_hist_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "kind": r["kind"], "body": r["body"],
                                "budget": r["budget"], "inter": r["inter_chars"],
                                "inter_n": r["inter_n"]}) + "\n")
    except Exception:
        pass
    if r["violations"]:
        _record_firing(NAME, ev)


def main():
    try:
        me = os.path.normcase(os.path.abspath(__file__))
        local = os.path.normcase(os.path.abspath(os.path.join(
            (os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()), ".claude", "hooks", os.path.basename(__file__))))
        if os.path.normcase(me) != os.path.normcase(local) and os.path.exists(local):
            return  # a repo-local copy is registered; let it run instead
    except Exception:
        pass
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    name = ev.get("hook_event_name") or ""
    if name == "UserPromptSubmit":
        on_prompt(ev)
    elif name == "PostToolUse":
        on_post_tool(ev)
    elif name == "Stop":
        on_stop(ev)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
