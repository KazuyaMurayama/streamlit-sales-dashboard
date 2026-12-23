# -*- coding: utf-8 -*-
"""Stop hook: 依頼した直し（ステータス・消す文・入れる文言）が、実物のファイルに入ったかを読んで照合する。

THE DEFECT CLASS (C02「依頼の取りこぼし」・reports/CORRECTION_DIGEST_20261221.md 第2位)
---------------------------------------------------------------------------------
固有名詞なしで言うと: 「1つの指示に並んだ付随の依頼（状態を N にする・この文を消す・この文言にする）
が、本文の直しに埋もれて実物に入っていないのに、回答はそれに触れて（または触れずに）終わる」。

request_ledger_guard（v3・撤回・再設計の判定 採用後29件再発）は、要求の語が回答文に出てくれば合格に
していた。回答が「ステータス5にしました」と書けば、ファイルが4のままでも通る。だから語ではなく
実物（ファイルの status 行・本文）を読む。

依頼者の指摘（逐語）:
  - 2026-12-15「だから、ステータス4は？なんで、タスクもれてんの？」
  - 2026-12-15「ただ、どれも調査で見た関連で、原因とは言い切れないんです。のような注釈は()にして目立たないようにしろ、
    もしくは、消せと言ったのに直ってないぞ。」
  - 2026-12-14（C02 記事104）「業績を高めるというようなエビデンスを入れるべきでしょう。…ミス」

WHAT IS CHECKED (invariant: 依頼の各項目を、実物の状態で照合する)
  依頼: このターンの依頼者の発言（貼り付けを含む）。
  対象ファイル: 依頼が名指しした記事（記事N・Nの記事・nt-N・ファイルの URL/パス）と、このターンに
                Write/Edit で書いた .md。名指しの記事は、cwd のリポと ~/Desktop/repos/*/deliverables/note から探す。
  S（状態）  「ステータス(を)N に」→ 対象の front matter の status 行が N（"(N)" か "N"）でなければ指摘。
  P（指した文）依頼者が引いた文（14字以上の、依頼の語を含まない行・「…」）で、消す・書き直す・おかしい と
                言ったもの → 対象の本文にそのまま残っていれば指摘。「OK」「そのまま」と言った文は見ない。
  R（入れる文言）「X」にして／X(改行)にして・にもどせ・と書け → X が対象の本文に無ければ指摘。
                「のような」「みたいに」「たとえば」で形だけを示したもの、「文言はそのまま使わない」
                「音声入力」と言った依頼は見ない。
  見ないターン: 予約（CronCreate 等）で後に回したターン、「計画だけ」「実行はまだ」の依頼、対象が見つからない依頼。
  ACTION: 1指示1回 block（stop_once）。項目ごとに、依頼の文と実物の状態を示す。

NON-GOALS
  - 直し方の良し悪し・言い換えの妥当さは見ない。言い換えたなら、その理由を回答に書けば2回目は止まらない。
  - Bash や別のセッションで書いたファイルも、名指しされていれば読む（実物を読むので書き方に依らない）。

Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import glob
import io
import json
import os
import re
import subprocess
import sys
import unicodedata

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from firing_log import record as _record_firing
except Exception:  # pragma: no cover
    def _record_firing(*_a, **_k):
        return None
try:
    from codex_transcript import resolve as _codex_transcript
except Exception:  # pragma: no cover
    def _codex_transcript(p, *_a, **_k):
        return p

MAX_REPORTED = 8
MIN_QUOTE = 14
Z2H = str.maketrans("０１２３４５６７８９", "0123456789")

STATUS_RQ = re.compile(r"ステータス\s*(?:は|を)?\s*(?:[0-9０-９]\s*から\s*)?([0-9０-９])\s*(?:に|へ|で(?=\s*(?:お願い|頼|よろしく)))")
# a question or a hold right after the request is not a request (「5にしていいと思う？」「5にするのはまだ待って」)
STATUS_NOT = re.compile(r"^[^。\n]{0,14}(ていい|てもいい|ていいか|べきか|か[？?]|[？?]|待って|まだ|しないで|するな|は後で|はあとで)")
ID_PATS = [
    re.compile(r"記事\s*(?:番号)?\s*([0-9０-９]{1,3})(?![0-9０-９])"),
    re.compile(r"(?<![0-9０-９])([0-9０-９]{1,3})\s*の記事"),
    re.compile(r"\bnt-?([0-9]{1,3})\b", re.I),
    re.compile(r"(?<![0-9０-９.])([0-9０-９]{2,3})\s*(?:は|を|の|、)\s*ステータス"),
    re.compile(r"(?<![0-9０-９])([0-9０-９]{2,3})(?:[、,，・と]([0-9０-９]{2,3}))+\s*(?:は|を|も)\s*ステータス"),
]
LIST_IDS = re.compile(r"((?:[0-9０-９]{2,3}[、,，・と]\s*)+[0-9０-９]{2,3})\s*(?:は|を|も)\s*ステータス")
INSTRUCTION = re.compile(
    r"((?<!そ)して(?=[。！!、]|$|ください|ほしい|欲しい|おいて|くれ)|しろ|せよ|直せ|消せ|ください|下さい|やめろ|やめて|にして|べき|だろ|でしょ|[？?]|ほしい|欲しい|しといて|"
    r"しとけ|と思う|では[。]?$|よね|かな|なさい|にしろ|書け|入れろ|入れて|戻せ|もどせ|いらない|不要|おかしい|意味不明|"
    r"わかりにくい|分かりにくい|ミスリード|以下|下記|について|記事[0-9０-９]|ステータス)")
REPL_AFTER = re.compile(r"^\s*[」』]?\s*[、,]?\s*(にして(?![いたる])|にしろ|に直せ|に直して|にもどせ|に戻せ|にもどして|に戻して|と書け|"
                        r"と書いて|に変えて|に変えろ|に替えて|にしてください|とする(?!前提|場合|仮定|と)|にする(?!前提|場合|と|の)|"
                        r"に書き換えて|に書き換えろ|に書き直して|に書き直せ|に改めて|に改めろ)")
PAIR = re.compile(r"[「『]([^「」『』]{2,120})[」』]\s*(?:は|を|→|から)\s*[「『]([^「」『』]{2,120})[」』]")
POINT_AFTER = re.compile(r"^\s*[」』]?\s*[、,]?\s*(は|を|って|も|の)?\s*(消せ|消して|削除|削って|削れ|いらない|不要|書き直|直せ|直して|"
                         r"おかしい|変(?!え|わ|更)|ミスリード|やめろ|やめて|意味不明|わかりにくい|分かりにくい|弱い|冗長)")
POINT_BEFORE = re.compile(r"(以下も?|下記も?|次も?)[^。\n]{0,12}(消せ|消して|削除|いらない|不要|書き直|直せ|直して|おかしい|"
                          r"ミスリード|変だ|意味不明)")
OK_NEAR = re.compile(r"(OK|ＯＫ|ok|良い|よい|いい[。ね]|そのまま|残して|残せ|はいい|変えるな|変えないで|触るな|いじるな|今のまま|伝わる)")
ARROW_POINT = re.compile(r"^(.{8,}?)\s*[←⇐<]\s*(?:これ|ここ|この文)?\s*(?:は|を)?\s*(消せ|消して|削除|削って|いらない|不要|書き直|直せ|直して|ミスリード)")
PATTERN_ONLY = re.compile(r"(のような|のように|みたいに|みたいな|など[のと]|たとえば|例えば|等の)")
NOT_LITERAL = re.compile(r"(そのまま使わ|音声入力|文言は(?:任せ|変えて|そのまま使わ)|言い回しは任せ)")
PLAN_ONLY = re.compile(r"(実行はまだ|計画だけ|計画を立てて(?!くれた)(?:ください|ほしい|欲しい|。|$)|計画を立てる(?:だけ|まで)|まだ直さな|直さなくて(?:いい|よい)|後で直|あとで直)")
LOCATOR = re.compile(r"^[^、]{0,24}(冒頭|質問|問い|タイトル|題|見出し|実践|手順|ところ|部分|箇所|Q[0-9]|一つ目|1つ目|二つ目|2つ目)[^、]{0,8}、")
DEFER_TOOLS = {"CronCreate", "ScheduleWakeup", "RemoteTrigger"}
EDIT_TOOLS = {"Write", "Edit", "MultiEdit"}


def _norm(t):
    t = unicodedata.normalize("NFKC", t or "")
    t = re.sub(r"\]\([^)]*\)", "]", t)          # link targets
    t = re.sub(r"[\s\*`#>_~\[\]、。，．,.・「」『』！!？?]", "", t)  # markdown, spaces, punctuation
    return t


def _unwrap(text):
    t = text or ""
    t = re.sub(r"<pasted_content[^>]*>(.*?)</pasted_content[^>]*>", r"\n\1\n", t, flags=re.S)
    t = re.sub(r"<(system-reminder|command-[a-z]+|local-command-[a-z]+|ide_[a-z_]+|task-notification)[^>]*>.*?</\1>",
               "", t, flags=re.S)
    return t


def _row_text(r):
    c = (r.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        return "\n".join(b.get("text") or "" for b in c if isinstance(b, dict) and b.get("type") == "text")
    return c if isinstance(c, str) else None


def read_turn(transcript_path):
    """(prompt, answer, edited_paths, deferred) of the latest genuine user turn."""
    try:
        with io.open(transcript_path, encoding="utf-8", errors="replace") as f:
            rows = [json.loads(l) for l in f.readlines()[-5000:] if l.strip()]
    except Exception:
        return "", "", [], False
    try:
        import turn_classify as _tc
        is_machine = _tc.is_machine_row
    except Exception:
        def is_machine(_r):
            return False
    start = -1
    for i, r in enumerate(rows):
        if r.get("type") == "user":
            t = _row_text(r)
            if t and not is_machine(r) and _unwrap(t).strip() and not t.lstrip().startswith(("Stop hook feedback", "[Request interrupted")):
                start = i
    if start < 0:
        return "", "", [], False
    prompt = _unwrap(_row_text(rows[start]))
    answer, paths, deferred = "", [], False
    for r in rows[start + 1:]:
        if r.get("type") != "assistant":
            continue
        for b in ((r.get("message") or {}).get("content") or []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and (b.get("text") or "").strip():
                answer = b["text"]
            elif b.get("type") == "tool_use":
                name = b.get("name") or ""
                inp = b.get("input") or {}
                if name in DEFER_TOOLS:
                    deferred = True
                if name in EDIT_TOOLS and str(inp.get("file_path") or "").lower().endswith(".md"):
                    paths.append(str(inp["file_path"]))
    return prompt, answer, paths, deferred


def article_ids(prompt):
    ids = set()
    for p in ID_PATS[:4]:
        for m in p.finditer(prompt):
            ids.add(int(m.group(1).translate(Z2H)))
    for m in LIST_IDS.finditer(prompt):
        for x in re.findall(r"[0-9０-９]{2,3}", m.group(1)):
            ids.add(int(x.translate(Z2H)))
    for m in re.finditer(r"deliverables/note/(nt-[0-9]{1,3}[^\s)\"'#?]*\.md)", prompt):
        ids.add(int(re.match(r"nt-([0-9]+)", m.group(1)).group(1)))
    return sorted(i for i in ids if 0 < i < 1000)


def _roots():
    out = []
    for base in [os.environ.get("CLAUDE_PROJECT_DIR"), os.getcwd()]:
        if base and os.path.isdir(os.path.join(base, "deliverables", "note")):
            out.append(base)
    out += [os.path.dirname(os.path.dirname(d)) for d in
            glob.glob(os.path.join(os.path.expanduser("~"), "Desktop", "repos", "*", "deliverables", "note"))]
    seen, uniq = set(), []
    for r in out:
        k = os.path.normcase(os.path.abspath(r))
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    return uniq


def resolve_ids(ids):
    files = []
    for i in ids:
        for root in _roots():
            hit = sorted(glob.glob(os.path.join(root, "deliverables", "note", "nt-%03d-*.md" % i)))
            hit = [h for h in hit if "_posts" not in h]
            if hit:
                files.append(hit[0])
                break
    return files


def _status_of(text):
    m = re.search(r"^status:\s*(.+)$", text or "", flags=re.M)
    return m.group(1).strip() if m else ""


def _status_ok(status, n):
    return bool(re.search(r"\(\s*%s\s*\)|^%s\b" % (n, n), status))


def items(prompt):
    """Return (status_targets, points, repls) from the user's words."""
    st = [m.group(1).translate(Z2H) for m in STATUS_RQ.finditer(prompt) if not STATUS_NOT.search(prompt[m.end():])]
    lines = [l.strip() for l in prompt.splitlines()]
    nonblank = [i for i, l in enumerate(lines) if l]
    points, repls = [], []
    not_literal = bool(NOT_LITERAL.search(prompt))
    before_ok = 0  # POINT_BEFORE (以下も消せ) applies until a line says the rest is fine
    for k, i in enumerate(nonblank):
        L = lines[i]
        am = ARROW_POINT.match(L)
        if am:
            points.append(am.group(1).strip())
            continue
        for m in PAIR.finditer(L):
            if len(_norm(m.group(1))) >= 8:
                points.append(m.group(1))   # 「A」は「B」にして: A must be gone
            if len(_norm(m.group(2))) >= 2 and REPL_AFTER.search(L[m.end():]) and not not_literal:
                repls.append(m.group(2))
        if OK_NEAR.search(L):
            before_ok = prompt.find(L) + len(L)
        nxt = lines[nonblank[k + 1]] if k + 1 < len(nonblank) else ""
        prv = lines[nonblank[k - 1]] if k > 0 else ""
        # 「…」 spans inside any line
        for m in re.finditer(r"[「『]([^「」『』]{4,120})[」』]", L):
            span, tail = m.group(1), L[m.end():]
            if len(_norm(span)) < 4:
                continue
            if span in repls or (span in points and PAIR.search(L)):
                continue
            if REPL_AFTER.search(tail) and not PATTERN_ONLY.search(tail[:12]) and not not_literal \
                    and len(_norm(span)) >= 6 and not re.search(r"[〜～…]", span):  # 「〜である」 is a pattern
                repls.append(span)
            elif POINT_AFTER.search(tail) and len(_norm(span)) >= 8 and not OK_NEAR.search(tail[:20]):
                points.append(span)
        # whole quoted lines (no instruction words)
        if len(_norm(L)) < MIN_QUOTE or INSTRUCTION.search(L) or L.startswith(("http", "-", "・")) and INSTRUCTION.search(L):
            continue
        if OK_NEAR.search(nxt[:20]) or OK_NEAR.search(L[-8:]):
            continue
        if REPL_AFTER.search(nxt) and not PATTERN_ONLY.search(nxt[:14]):
            if not not_literal:
                repls.append(L)
            continue
        pos = prompt.find(L)
        if POINT_AFTER.search(nxt) or POINT_BEFORE.search(prv) or (pos > before_ok and POINT_BEFORE.search(prompt[max(before_ok, pos - 200):pos])):
            points.append(L)
    return st, points, repls


def status_map(prompt):
    """{article id or None: requested status}. A request pairs with the articles named in the same sentence."""
    out = {}
    for sent in re.split(r"[。\n]", prompt or ""):
        for m in STATUS_RQ.finditer(sent):
            if STATUS_NOT.search(sent[m.end():]):
                continue
            ids = article_ids(sent[:m.end()]) or [None]
            for i in ids:
                out[i] = m.group(1).translate(Z2H)
    return out


def check(prompt, texts, deferred=False):
    """texts: {path: content}. Return list of findings (str)."""
    if not prompt or not texts or PLAN_ONLY.search(prompt):
        return []
    st, points, repls = items(prompt)
    out = []
    smap = status_map(prompt)
    if st and not deferred:
        for p, t in texts.items():
            mid = re.match(r"nt-([0-9]{1,3})", os.path.basename(p))
            if not mid:
                continue  # only articles carry the 1..5 status (骨子一覧 etc. have their own)
            n = smap.get(int(mid.group(1)), smap.get(None))
            if n is None:
                continue
            if True:
                s = _status_of(t)
                if s and not _status_ok(s, n):
                    out.append("S %s: 依頼「ステータス%s」／実物の status 行「%s」" % (os.path.basename(p), n, s))
    bodies = {p: _norm(t) for p, t in texts.items()}
    for q in points:
        nq = _norm(q).rstrip("。")
        if len(nq) < 8:
            continue
        for p, b in bodies.items():
            if nq in b:
                out.append("P %s: 直すよう指した文がそのまま残っている「%s」" % (os.path.basename(p), q[:70]))
                break
    for q in repls:
        alts = [q]
        m = LOCATOR.match(q)
        if m:  # 「冒頭の一つ目の質問、<文言>」: the locator is not part of the wording
            alts.append(q[m.end():])
        alts = [_norm(a).rstrip("。") for a in alts]
        if max(len(a) for a in alts) < 4:
            continue
        if not any(a and a in b for a in alts for b in bodies.values()):
            out.append("R 依頼の文言が対象のどのファイルにも無い「%s」（%s）" % (q[:70], "・".join(os.path.basename(p) for p in bodies)))
    return out


REASON = (
    "⛔【requested_edit】依頼した直しが、実物のファイルに入っていません（%d件）。回答の文ではなくファイルを読んで照合しました。\n"
    "依頼者の指摘（2026-12-15）:「だから、ステータス4は？なんで、タスクもれてんの？」\n%s\n"
    "直し方: 各項目をファイルに反映して読み直す。言い換えた・残したなら、回答にその項目と理由を1行で書く"
    "（S=ステータス P=指した文が残っている R=依頼の文言が無い）。")


def main():
    try:
        me = os.path.abspath(__file__)
        local = os.path.abspath(os.path.join(
            (os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()), ".claude", "hooks", os.path.basename(__file__)))
        if os.path.normcase(me) != os.path.normcase(local) and os.path.exists(local):
            return
    except Exception:
        return
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    if ev.get("stop_hook_active"):
        return
    tp = _codex_transcript(ev.get("transcript_path"))
    if not tp:
        return
    prompt, _answer, paths, deferred = read_turn(tp)
    if not prompt:
        return
    files = resolve_ids(article_ids(prompt))
    for p in paths:
        if os.path.isfile(p) and all(os.path.normcase(p) != os.path.normcase(f) for f in files):
            files.append(p)
    texts = {}
    for f in files[:12]:
        try:
            texts[f] = io.open(f, encoding="utf-8", errors="replace").read()
        except Exception:
            pass
    found = check(prompt, texts, deferred)
    if not found:
        return
    shown = ["  - " + h for h in found[:MAX_REPORTED]]
    if len(found) > MAX_REPORTED:
        shown.append("  ... 他 %d 件" % (len(found) - MAX_REPORTED))
    _record_firing("requested_edit_guard", ev)
    out = {"decision": "block", "reason": REASON % (len(found), "\n".join(shown))}
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=True).encode("ascii"))
    sys.stdout.buffer.flush()


# --- self-test ------------------------------------------------------------------
P104 = ("104の記事はステータス5にして。\n冒頭の一つ目の質問、あなたは、ごく一部の人しか意見を言わないミーティングに覚えありますか。\nにして\n\n"
        "研究で確かめられたことは、次の1点です。\nは書き直せ。ミスリード、まるで一つしかないみたいだろが。\n\n"
        "以下も消せ。中身薄い文章だ。\n\nこの現象に名前を付け、変えられるものにしたのが、本書の著者なんです。\n\n"
        "「決めた時刻（たとえば、夕食の後）」にしろ。たとえば、が無いとおかしいだろが。")
ART_BAD = ("---\nstatus: Almost Ready (4)\n---\n# 題\n研究で確かめられたことは、次の1点です。\n"
           "この現象に名前を付け、変えられるものにしたのが、本書の著者なんです。\n決めた時刻（夕食の後）に開く。\n")
ART_FIX = ("---\nstatus: Ready (5)\n---\n# 題\nQ1 あなたは、ごく一部の人しか意見を言わないミーティングに覚えありますか。\n"
           "研究で確かめられたことは、いくつもあります。\n決めた時刻（たとえば、夕食の後）に開く。\n")


def _selftest():
    bad = 0
    f = check(P104, {"nt-104-x.md": ART_BAD})
    kinds = sorted(set(x[0] for x in f))
    if kinds != ["P", "R", "S"]:
        print("MISS on defective article:", f)
        bad += 1
    f2 = check(P104, {"nt-104-x.md": ART_FIX})
    if f2:
        print("FALSE POSITIVE on fixed article:", f2)
        bad += 1
    for pr in ["ステータス5で、まだ公開してない記事ある？", "Wave7 の修正の計画を立てます（実行はまだで大丈夫です）。ステータス5にして",
               "「目標に縛られて苦しくなるのはなぜか」まではOKとして、その後を直して"]:
        if check(pr, {"nt-104-x.md": ART_BAD}):
            print("FALSE POSITIVE:", pr, check(pr, {"nt-104-x.md": ART_BAD}))
            bad += 1
    if check("記事43をステータス5にして", {"nt-043-x.md": ART_BAD}, deferred=True):
        print("FALSE POSITIVE on deferred turn")
        bad += 1
    if article_ids("530、531、532はステータス4にして") != [530, 531, 532] or article_ids("記事５７、ひとをうごかす") != [57]:
        print("ID parse:", article_ids("530、531、532はステータス4にして"), article_ids("記事５７、ひとをうごかす"))
        bad += 1
    print("selftest failures=%d" % bad)
    return 1 if bad else 0


# --- calibration on real turns: article state at the end of each turn from git history ---
def _git(repo, *a):
    p = subprocess.run(["git", "-C", repo] + list(a), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=60)
    return p.stdout


def _calibrate(parent, days=30):
    import time
    import datetime
    repo = os.path.join(os.path.expanduser("~"), "Desktop", "repos", "Soulful-Content")
    names = _git(repo, "ls-tree", "-r", "--name-only", "origin/main", "--", "deliverables/note").split()
    byid = {}
    for n in names:
        m = re.match(r"deliverables/note/nt-(\d+)-.*\.md$", n)
        if m and "_posts" not in n:
            byid.setdefault(int(m.group(1)), n)
    cut = time.time() - days * 86400
    turns = fired = 0
    kinds = {}
    samples = []
    for f in glob.glob(os.path.join(parent, "*", "*.jsonl")):
        if os.path.getmtime(f) < cut:
            continue
        try:
            rows = [json.loads(l) for l in io.open(f, encoding="utf-8", errors="replace") if l.strip()]
        except Exception:
            continue
        gen = []
        for i, r in enumerate(rows):
            if r.get("type") == "user":
                t = _row_text(r)
                if t and _unwrap(t).strip() and not t.lstrip().startswith(("Stop hook", "[Request", "This session is being",
                                                                             "Another Claude", "<task-")) \
                        and "ユーザー発言の一覧" not in t and "Claude Code に対する" not in t:
                    gen.append((i, r.get("timestamp", ""), _unwrap(t)))
        for k, (i, ts, prompt) in enumerate(gen):
            ids = [x for x in article_ids(prompt) if x in byid]
            if not ids or len(prompt) > 8000:
                continue
            end_ts = gen[k + 1][1] if k + 1 < len(gen) else rows[-1].get("timestamp", "")
            if not end_ts or end_ts < datetime.datetime.utcfromtimestamp(cut).isoformat():
                continue
            rev = _git(repo, "rev-list", "-1", "--before=" + end_ts, "origin/main").strip()
            if not rev:
                continue
            texts = {byid[x]: _git(repo, "show", "%s:%s" % (rev, byid[x])) for x in ids[:6]}
            deferred = any(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in DEFER_TOOLS
                           for r in rows[i + 1:(gen[k + 1][0] if k + 1 < len(gen) else len(rows))]
                           if r.get("type") == "assistant" for b in ((r.get("message") or {}).get("content") or []))
            turns += 1
            found = check(prompt, texts, deferred)
            if found:
                fired += 1
                for x in found:
                    kinds[x[0]] = kinds.get(x[0], 0) + 1
                nxt = gen[k + 1][2][:120].replace("\n", " ") if k + 1 < len(gen) else ""
                samples.append((ts[:16], found[0][:110], nxt))
    print("turns naming articles=%d fired=%d rate=%.1f%% kinds=%s" % (turns, fired, 100.0 * fired / max(turns, 1), kinds))
    for s in samples[:80]:
        print(" ", s[0], "|", s[1], "|| next:", s[2])
    return 0


if __name__ == "__main__":
    try:
        import stop_once
        stop_once.install("requested_edit_guard")
    except Exception:
        pass
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    if "--calibrate" in sys.argv:
        sys.exit(_calibrate(os.path.join(os.path.expanduser("~"), ".claude", "projects")))
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
