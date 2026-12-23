# -*- coding: utf-8 -*-
"""UserPromptSubmit + Stop: 読者が読み違える書き方（依頼者が禁じた語・数の食い違い・印の無い例）を、書いた .md で止める。

THE DEFECT CLASS (C06「用語・表現のミスリード」・reports/CORRECTION_DIGEST_20261221.md 第1位・7件・1.21億トークン)
------------------------------------------------------------------------------------------------
固有名詞なしで言うと: 「書き手の頭の中の語・数・例のまま書き、その文脈を知らない読者が読んだときの
意味のずれを検査していない」。ja_quality_guard・jargon_glossary_guard は最終回答と略号だけを見て、
成果物（.md）の本文の語と数は見ない。

依頼者の指摘（逐語）:
  - 2026-12-16「地図、という言葉やめろ。しかも地図、とだけ書く略するな。わかりにくいだろ。」
  - 2026-12-16「8つの行動の9番・10番を指す / 全部で8なのか10なのか、変な整理になってるだろ。」
    （記事は「3段階・8つの行動」と書き、同じ節に「**9. 仕組みと手順をつくる**」「**10. 感謝を示す**」を並べていた）
  - 2026-12-15「「決めた時刻（たとえば、夕食の後）」にしろ。たとえば、が無いとおかしいだろが。」
    （記事は「決めた時刻（夕食の後）」と、読者が選ぶ値に1つの値を例の印なしで添えていた）
  - 2026-12-10「「偏り」っていう言葉よりも「バイアス」の方がいい。何の偏りかわかんない」

WHAT IS CHECKED (invariants)
  U 依頼者が「X という言葉やめろ／使うな／わかりにくい」「「X」より「Y」の方がいい」と言った語 X を、
    UserPromptSubmit で辞書 ~/.claude/state/user_banned_terms.json に足す（発言の逐語・リポ・日時つき）。
    Stop で、このターンに書いた .md の新しい文に X があれば止める。禁じたその指示のターンは、名指しの
    記事と書いた .md の全文を見る（その語を消すのが依頼だから）。
  N 「N つの X」と書いた文の後ろ（同じ行・同じ H2 の節の太字の番号見出し・「M. …」の参照）に、
    N を超える番号 M の項目がある。
  E 読者が選ぶ値の枠（決めた時刻・選んだ場所 等）に、括弧で1つの値を「たとえば」の印なしで添えている。
  N・E は、このターンに書いた新しい文（Write の全文・Edit の new_string）に当たる箇所だけを見る
  （前からある記事の負債で止めない。2026-12-16 依頼者「本文を変えた記事に、いまの決まりを全部当てます。
  これおかしいのでは？」）。
  ACTION: 1指示1回 block（stop_once）。

NON-GOALS
  - 語の言い換え先の良し悪しは見ない。ほかの語に変えれば通る。
  - Bash（sed・スクリプト）で書いた文は N・E の対象外（新しい文を特定できない）。U は名指しの記事なら見る。

Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import glob
import io
import json
import os
import re
import sys
import time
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
try:
    import requested_edit_guard as _reg
except Exception:  # pragma: no cover
    _reg = None

STATE = os.path.join(os.path.expanduser("~"), ".claude", "state", "user_banned_terms.json")
MAX_REPORTED = 8
KANJI_NUM = {"二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

END = r'(?=\s*(?:[。、！!\n]|$|だろ|ぞ|よ|ね|って|と言|。))(?!\s*(?:人|から|ので|けど|ため|理由|か[？?]|の[？?]|[？?]))'
_T = r"[「『]?([^\s「」『』、。，,！!？?]{2,12}?)[」』]?"
BAN_PATS = [
    re.compile(_T + r"\s*[、,]?\s*(?:という|っていう|って|との|とかいう)\s*(?:言葉|語|表現|言い方|単語|呼び方|ワード|書き方)\s*(?:は|を|も)?\s*[、,]?\s*"
               r"(?:もう|二度と|絶対に?)?\s*"
               r"(?:やめろ|やめて|やめよう|使うな|使わないで|使わないこと|書くな|書かないで|禁止(?!され)|NG|ダメ|だめ|いらない|不要|変(?![えわ更])|おかしい|"
               r"わかりにくい|分かりにくい|意味不明|通じない)" + END),
    re.compile(r"[「『]([^」』]{2,12})[」』]\s*(?:は|も|って)?\s*[、,]?\s*(?:もう|二度と|絶対に?)?\s*(?:やめろ|やめて|使うな|使わないで|使わないこと|書くな|書かないで|"
               r"禁止(?!され)|NG|意味不明|わかりにくい|分かりにくい)" + END),
]
CANCEL = re.compile(r"(取り消|取消|解除|使っていい|使ってよい|使っても(?:いい|よい)|戻していい|解禁)")
TERM_MARK = re.compile(r"(この|その|あの|今回|記事|本文|文中|見出し|出てくる|出てきた|使って)")
PREFER_BARE = re.compile(r"(?:^|(?<=[\s、。,]))([^\s、。「」『』]{2,8}?)(?:よりも?)\s*([^\s、。「」『』]{2,10}?)の(?:方|ほう)が\s*"
                         r"(?:いい|良い|よい|わかりやすい|分かりやすい)")
PREFER = re.compile(r"[「『]([^」』]{2,12})[」』]\s*(?:っていう|という)?\s*(?:言葉|語|表現)?\s*(?:よりも?)\s*[「『]([^」』]{1,12})[」』]\s*"
                    r"(?:の方|のほう)が\s*(?:いい|良い|よい|ベター|わかりやすい|分かりやすい)")
STOP_TERMS = {"これ", "それ", "あれ", "ここ", "そこ", "こと", "もの", "記事", "文章", "以下", "下記", "表現", "言葉"}

DECL = re.compile(r"(?<![0-9０-９])([0-9０-９]{1,2}|[二三四五六七八九十])つの([^\s、。，（(「」『』*・:：|]{1,8}?)"
                  r"(?=[をがはにのでともへ、。）)（(\]\s*|]|$)")
BOLD_NUM = re.compile(r"^\s*(?:\*\*|#{3,6}\s*\**)\s*([0-9]{1,2})[\.．]\s*\S")
REF_NUM = re.compile(r"[「『]\s*([0-9]{1,2})[\.．]\s*[^」』]{1,30}[」』]")
SAME_LINE_REF = re.compile(r"の\s*[「『]?\s*([0-9]{1,2})\s*(?:番|[\.．](?![0-9]))")
PLAIN_NUM = re.compile(r"^\s*([0-9]{1,2})[\.．]\s+\S")
DECL_STEP = re.compile(r"(?<![0-9])([0-9]{1,2})\s*(?:ステップ|項目|か条|カ条|ヶ条)")
DECL_OTHER = re.compile(r"(?<![0-9])([0-9]{1,2})つ(?:です|あります|ある|に分かれ)|次の([0-9]{1,2})つ")
HEADINGISH = re.compile(r"^\s*(?:\*\*|#|!\[)")
TOTAL = re.compile(r"(?:全\s*([0-9]{1,2})|(?<![0-9.．第])([0-9]{1,2})\s*(?:つ|個|項目)?の(?:要素|項目|行動|手順|ステップ|ポイント|コツ|習慣|原則|方法)|"
                   r"(?<![0-9])([0-9]{1,2})項目|(?<![0-9])([0-9]{1,2})つ(?:です|あります|ある)|次の([0-9]{1,2})つ)")
EXAMPLE = re.compile(r"(決めた|決めておいた|決めておく|選んだ|選ぶ|自分で決めた|自分で選んだ|自分で選ぶ|好きな|任意の|好みの|決まった|"
                     r"いつもの|毎日同じ|同じ|都合のよい|都合のいい)"
                     r"(時刻|時間帯|時間|場所|曜日|日時|日|場面|タイミング|相手|人|ルール|合図|きっかけ)\s*([（(「『])([^）)」』]{1,40})")
EXAMPLE_OK = re.compile(r"(たとえば|例えば|例|など|等|〇|○|◯|^X|^Ｘ|^N$|何時でも|いつでも|どこでも|以下|下の|下記|後述|上の|参照|任意)")
EXAMPLE_RESEARCH = re.compile(r"(参加者|被験者|群|研究|実験|調査|対象者)")


def _nfkc(t):
    return unicodedata.normalize("NFKC", t or "")


def _num(s):
    s = _nfkc(s)
    return int(s) if s.isdigit() else KANJI_NUM.get(s, 0)


# ---- U: the dictionary --------------------------------------------------------
def _clean_term(t):
    """「この記事の地図」「記事に出てくるロードマップ」 -> the word itself."""
    if TERM_MARK.search(t):
        m = re.search(r"(?:の|る|た)([^のるた]{2,12})$", t)
        if m:
            return m.group(1)
    return t


def extract_cancels(prompt):
    """Terms the user takes back (「地図という言葉を禁止したのは取り消す」)."""
    out = []
    for line in (prompt or "").splitlines():
        if CANCEL.search(line):
            for m in re.finditer(r"[「『]?([^\s「」『』、。，,]{2,12}?)[」』]?\s*(?:という|って)\s*(?:言葉|語|表現|ワード)?", line):
                out.append(_clean_term(m.group(1)))
    return out


def extract_bans(prompt):
    """[(term, use)] the user's words ban."""
    out = []
    for line in (prompt or "").splitlines():
        if CANCEL.search(line):
            continue  # 「地図という言葉を禁止したのは取り消す」
        for p in BAN_PATS:
            for m in p.finditer(line):
                t = _clean_term(m.group(1).strip("「」『』、, "))
                if len(t) >= 2 and t not in STOP_TERMS:
                    out.append((t, "", line.strip()[:160]))
        for pp in (PREFER, PREFER_BARE):
            for m in pp.finditer(line):
                t = _clean_term(m.group(1))
                if t not in STOP_TERMS and len(t) >= 2:
                    out.append((t, m.group(2), line.strip()[:160]))
    seen, uniq = set(), []
    for t in out:
        if t[0] not in seen:
            seen.add(t[0])
            uniq.append(t)
    return uniq


def _load():
    try:
        return json.load(io.open(STATE, encoding="utf-8"))
    except Exception:
        return []


def _save(entries):
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        tmp = STATE + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE)
    except Exception:
        pass


def _repo_of(path):
    d = os.path.dirname(os.path.abspath(path or ""))
    for _ in range(12):
        if os.path.isdir(os.path.join(d, ".git")):
            return os.path.basename(d)
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    return ""


def _guess_repo(prompt):
    if _reg is not None:
        f = _reg.resolve_ids(_reg.article_ids(prompt))
        if f:
            return _repo_of(f[0])
    base = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    return _repo_of(os.path.join(base, "x"))


def on_prompt(ev):
    prompt = ev.get("prompt") or ""
    if _reg is not None:
        prompt = _reg._unwrap(prompt)
    bans = extract_bans(prompt)
    cancels = extract_cancels(prompt)
    entries = _load()
    if cancels:
        kept = [e for e in entries if e.get("term") not in cancels]
        if len(kept) != len(entries):
            _save(kept)
            entries = kept
    if not bans:
        return None
    repo = _guess_repo(prompt)
    have = {(e.get("term"), e.get("repo")) for e in entries}
    added = []
    for term, use, quote in bans:
        if (term, repo) in have:
            continue
        entries.append({"term": term, "use": use, "repo": repo, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "quote": quote, "session": ev.get("session_id", "")})
        added.append(term)
    if added:
        _save(entries)
    return ("【user_wording】依頼者が使うなと言った語を辞書に足しました: %s（リポ: %s）。このターンで、名指しの記事と"
            "書く .md からこの語を消してください。以後、この語を .md に書くと Stop で止まります（辞書: %s）。"
            % ("・".join(t for t, _u, _q in bans), repo or "全リポ", STATE))


# ---- N / E: the text checks ------------------------------------------------------
NEAR_LIST = 40
BOUND = 6        # a list running far past N is usually another list (calibrated 2026-12-23: no bound 16.8% of files)
USE_PLAIN = False  # plain "1. …" lists are mostly a practice's steps under 「2つの実践」 (calibration), not the set


def _decls(L):
    L = L.replace("*", "")
    ds = [(m.group(2), _num(m.group(1)), m.end()) for m in DECL.finditer(L)]
    ds += [("ステップ", int(m.group(1)), m.end()) for m in DECL_STEP.finditer(L)]
    return [d for d in ds if d[1] >= 2]


def count_findings(text):
    """[(line_no, message)]: 'N つの X' and, right after it, the list it introduces numbers its items past N.

    (a) the same line refers to item M > N (「8つの行動の「9. …」」).
    (b) the first numbered list (**1. …** / ### 5. / 1. …) that starts within NEAR_LIST lines after the
        line, with no other heading in between, runs past N (a set of N labelled 5..12 is the same defect)
        -- unless the list's own total is declared nearby (「10の行動」「全12項目」「次の7つ」).
    Both the declaration line and the list's last line are reported, so editing either one is seen.
    """
    lines = (text or "").splitlines()
    out = []
    for i, L0 in enumerate(lines):
        L = _nfkc(L0)
        ds = _decls(L)
        if not ds:
            continue
        Lp = L.replace("*", "")
        for word, n, e in ds:
            for r in list(SAME_LINE_REF.finditer(Lp[e:e + 30])) + list(REF_NUM.finditer(Lp[e:])):
                if int(r.group(1)) > n:
                    out.append((i, "「%dつの%s」の %s番を指している" % (n, word, r.group(1))))
                    break
        if re.match(r"^\s*(?:[-*+]\s|[0-9]{1,2}[.．)]\s)", L):
            continue  # a set named inside a bullet's sentence does not introduce the list below it
        ns = [n for _w, n, _e in ds]
        seq, start = [], None
        for j in range(i + 1, min(len(lines), i + 400)):
            if start is None and j >= i + NEAR_LIST:
                break
            Lj = _nfkc(lines[j])
            r = BOLD_NUM.match(Lj) or (USE_PLAIN and PLAIN_NUM.match(Lj))
            if not r and re.match(r"^#{1,6}\s", Lj):
                break  # another heading: the list below belongs to it
            other = [d[1] for d in _decls(Lj)] + [int(x) for m in DECL_OTHER.finditer(Lj) for x in m.groups() if x]
            if any(x not in ns for x in other) and (start is None or HEADINGISH.match(Lj)):
                break  # another set is introduced: the rest of the list belongs to that one
            if r:
                v = int(r.group(1))
                if start is None:
                    start = j  # the set may be numbered from 5 (「8つの行動」= items 5..12 of a 12-item frame)
                if seq and v != seq[-1][0] + 1:
                    break
                seq.append((v, j))
        if len(seq) < 2:
            continue
        top, where = seq[-1]
        near = _nfkc("\n".join(lines[max(0, i - 3):where + 1])).replace("*", "")
        if any(int(x) >= top for m in TOTAL.finditer(near) for x in m.groups() if x):
            continue
        word, n, _e = max(ds, key=lambda x: x[1])
        if n < top <= n + BOUND and not any(w == where for w, _x in out):
            msg = "「%dつの%s」（%d行目）の後の一覧が %d番まである（全部で%dなのか%dなのか）" % (n, word, i + 1, top, n, top)
            out.append((where, msg))
            out.append((i, msg))
    return out


def example_findings(text):
    out = []
    for i, L in enumerate((text or "").splitlines()):
        Ln = _nfkc(L)
        if EXAMPLE_RESEARCH.search(Ln):
            continue  # a study's condition, not a value the reader picks
        for m in EXAMPLE.finditer(Ln):
            if EXAMPLE_OK.search(m.group(4)):
                continue
            out.append((i, "読者が選ぶ値に、例の印なしで値を1つだけ添えている「%s」→「%s（たとえば、…）」"
                        % (Ln[m.start():m.end() + 6], m.group(1) + m.group(2))))
    return out


def _new_text_norm(chunks):
    return [re.sub(r"\s", "", _nfkc(c)) for c in chunks if c]


def _in_new(line, news):
    """The line was written this turn: it is inside a new chunk, or a new chunk (>= 6 chars) is inside it
    (an Edit that replaced part of a line)."""
    k = re.sub(r"\s", "", _nfkc(line))
    if len(k) < 6:
        return False
    return any(k in c or (len(c) >= 6 and c in k) for c in news)


def check(files, new_chunks, terms_all, terms_now):
    """files: {path: text}; new_chunks: {path: [new text]}; terms_*: [entry]. -> [str]."""
    out = []
    for p, text in files.items():
        name = os.path.basename(p)
        news = _new_text_norm(new_chunks.get(os.path.normcase(os.path.abspath(p)), []))
        repo = _repo_of(p)
        lines = text.splitlines()
        for e in terms_all:
            if e.get("repo") and repo and e["repo"] != repo:
                continue
            whole = any(e is t for t in terms_now)
            for i, L in enumerate(lines):
                if e["term"] in L and (whole or _in_new(L, news)):
                    out.append("U %s:%d 依頼者が使うなと言った語「%s」（%s）%s" % (
                        name, i + 1, e["term"], e.get("quote", "")[:60],
                        ("→「%s」" % e["use"]) if e.get("use") else ""))
                    break
        seen = set()
        for kind, found in (("N", count_findings(text)), ("E", example_findings(text))):
            for i, msg in found:
                if msg in seen or not _in_new(lines[i] if i < len(lines) else "", news):
                    continue
                seen.add(msg)
                out.append("%s %s:%d %s" % (kind, name, i + 1, msg))
    return out


def read_turn(tp):
    """(prompt, {path: [new text]}) for the latest genuine user turn."""
    prompt, _a, paths, _d = _reg.read_turn(tp) if _reg else ("", "", [], False)
    chunks = {}
    try:
        rows = [json.loads(l) for l in io.open(tp, encoding="utf-8", errors="replace").readlines()[-5000:] if l.strip()]
    except Exception:
        rows = []
    start = 0
    for i, r in enumerate(rows):
        if r.get("type") == "user":
            t = _reg._row_text(r) if _reg else None
            if t and _reg._unwrap(t).strip() and not t.lstrip().startswith(("Stop hook feedback", "[Request interrupted")):
                try:
                    import turn_classify as _tc
                    if _tc.is_machine_row(r):
                        continue
                except Exception:
                    pass
                start = i
    for r in rows[start + 1:]:
        if r.get("type") != "assistant":
            continue
        for b in ((r.get("message") or {}).get("content") or []):
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Write", "Edit", "MultiEdit"):
                inp = b.get("input") or {}
                fp = str(inp.get("file_path") or "")
                if not fp.lower().endswith(".md"):
                    continue
                c = chunks.setdefault(os.path.normcase(os.path.abspath(fp)), [])
                for k in ("content", "new_string"):
                    if isinstance(inp.get(k), str):
                        c.append(inp[k])
                for e in inp.get("edits") or []:
                    if isinstance(e, dict) and isinstance(e.get("new_string"), str):
                        c.append(e["new_string"])
    return prompt, chunks


REASON = (
    "⛔【user_wording】書いた .md に、読者が読み違える書き方があります（%d件）。\n"
    "依頼者の指摘（2026-12-16）:「地図、という言葉やめろ。…わかりにくいだろ。」「全部で8なのか10なのか、変な整理になってるだろ。」"
    "（2026-12-15）:「たとえば、が無いとおかしいだろが。」\n%s\n"
    "直し方: U=依頼者が禁じた語を別の語に替える／N=数と番号をそろえる（N つと言うなら N 番まで。番号を変えないなら数を直す）"
    "／E=「（たとえば、…）」と例の印を付ける。")


def on_stop(ev):
    if ev.get("stop_hook_active") or _reg is None:
        return None
    tp = _codex_transcript(ev.get("transcript_path"))
    if not tp:
        return None
    prompt, chunks = read_turn(tp)
    if not prompt and not chunks:
        return None
    entries = _load()
    now_terms = [t for t, _u, _q in extract_bans(prompt)]
    terms_now = [e for e in entries if e.get("term") in now_terms]
    named = _reg.resolve_ids(_reg.article_ids(prompt)) if terms_now else []
    paths = list(chunks.keys()) + [os.path.normcase(os.path.abspath(f)) for f in named]
    files = {}
    for p in paths:
        if p in files or not os.path.isfile(p):
            continue
        try:
            files[p] = io.open(p, encoding="utf-8", errors="replace").read()
        except Exception:
            pass
    found = check(files, chunks, entries, terms_now)
    if not found:
        return None
    shown = ["  - " + h for h in found[:MAX_REPORTED]]
    if len(found) > MAX_REPORTED:
        shown.append("  ... 他 %d 件" % (len(found) - MAX_REPORTED))
    _record_firing("user_wording_guard", ev)
    return {"decision": "block", "reason": REASON % (len(found), "\n".join(shown))}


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
    if ev.get("hook_event_name") == "UserPromptSubmit" or ("prompt" in ev and "stop_hook_active" not in ev):
        ctx = on_prompt(ev)
        if ctx:
            out = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ctx}}
            sys.stdout.buffer.write(json.dumps(out, ensure_ascii=True).encode("ascii"))
        return
    out = on_stop(ev)
    if out:
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=True).encode("ascii"))
        sys.stdout.buffer.flush()


# ---- self-test: the articles as they were when the user corrected them --------------------
NT104_BAD = ("## 活用：4つのゾーンと3段階・8つの行動の全体像\n\n**本書の全体像：リーダーの3段階・8つの行動（第7章）**\n\n"
             + "".join("**%d. 行動%d**\n\n" % (k, k) for k in range(1, 8)) +
             "**8. 問いを立てる**\n\n**9. 仕組みと手順をつくる**\n\n**10. 感謝を示す**\n\n"
             "1. 問いを具体的に言い直す ← 8つの行動の「8. 問いを立てる」に当たります\n"
             "2. 1分間、各自メモに書いてもらう ← 「9. 仕組みと手順をつくる」に当たります\n")
NT104_FIX = NT104_BAD.replace("8つの行動", "10の行動")
NT529_BAD = "1. 決めた時刻（夕食の後）に、ノートを開く（1分）。\n"
NT529_FIX = "1. 決めた時刻（たとえば、夕食の後）に、ノートを開く（1分）。\n"


def _selftest():
    bad = 0
    p = os.path.abspath("nt-104-x.md")
    for name, text, want in [("nt104 bad", NT104_BAD, True), ("nt104 fix", NT104_FIX, False),
                             ("nt529 bad", NT529_BAD, True), ("nt529 fix", NT529_FIX, False)]:
        got = bool(check({p: text}, {os.path.normcase(p): [text]}, [], []))
        if got != want:
            print("WRONG:", name, check({p: text}, {os.path.normcase(p): [text]}, [], []))
            bad += 1
    # old debt is not reported when the turn did not write those lines
    if check({p: NT104_BAD}, {os.path.normcase(p): ["別の段落を足した。"]}, [], []):
        print("WRONG: old debt reported")
        bad += 1
    bans = extract_bans("地図、という言葉やめろ。しかも地図、とだけ書く略するな。わかりにくいだろ。")
    if [b[0] for b in bans] != ["地図"]:
        print("WRONG ban parse:", bans)
        bad += 1
    pref = extract_bans("「偏り」っていう言葉よりも「バイアス」の方がいい。何の偏りかわかんない")
    if [(b[0], b[1]) for b in pref] != [("偏り", "バイアス")]:
        print("WRONG prefer parse:", pref)
        bad += 1
    if extract_bans("この記事、わかりにくいだろ") or extract_bans("以下という表現はやめて、下記にして"):
        print("WRONG: false ban", extract_bans("この記事、わかりにくいだろ"), extract_bans("以下という表現はやめて、下記にして"))
        bad += 1
    e = [{"term": "地図", "use": "", "repo": "", "quote": "地図、という言葉やめろ"}]
    art = "**実践1：関係の地図を作り、期待と時間の配分を決める（10分）**\n"
    if not check({p: art}, {}, e, e):
        print("WRONG: banned term in the named article not reported")
        bad += 1
    if check({p: art}, {}, e, []):
        print("WRONG: banned term reported in old text of a later turn")
        bad += 1
    print("selftest failures=%d" % bad)
    return 1 if bad else 0


def _calibrate():
    """N/E over every current article (as if every line were new): how often would a new article trip?"""
    files = glob.glob(os.path.join(os.path.expanduser("~"), "Desktop", "repos", "*", "deliverables", "note", "nt-*.md"))
    files += glob.glob(os.path.join(os.path.expanduser("~"), "Desktop", "repos", "deep-research", "outputs", "*.md"))
    hitf = 0
    kinds = {}
    samples = []
    for f in files:
        t = io.open(f, encoding="utf-8", errors="replace").read()
        fs = [("N", x) for x in count_findings(t)] + [("E", x) for x in example_findings(t)]
        if fs:
            hitf += 1
            for k, (i, msg) in fs:
                kinds[k] = kinds.get(k, 0) + 1
                samples.append("%s %s:%d %s" % (k, os.path.basename(f)[:30], i + 1, msg[:110]))
    print("files=%d with findings=%d (%.1f%%) kinds=%s" % (len(files), hitf, 100.0 * hitf / max(len(files), 1), kinds))
    for s in samples[:70]:
        print(" ", s)
    return 0


if __name__ == "__main__":
    try:
        if "--selftest" not in sys.argv and "--calibrate" not in sys.argv:
            import stop_once
            stop_once.install("user_wording_guard")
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
        sys.exit(_calibrate())
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
