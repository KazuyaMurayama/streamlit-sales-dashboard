# -*- coding: utf-8 -*-
"""PreToolUse（Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell）: 依頼者が決めた対象の外の文書を、
1つのセッションで何本も変えるのを、書き換えの段階で止める。

WHY（2026-11-22 Soulful-Content・依頼者）
-----------------------------------------
「要レビューファイル一覧の、優先してレビューする原稿（特に入会した人に最初に紹介する記事（7テーマ））
だけが対象だぞ。伝えてきた。なんで285本とかになってんだ」「問題は、使用量のコストが大量にかかったこと、
時間がめちゃくちゃかかったこと」「どうやって二度と起こさないようにするか？」
欠陥の版: Soulful-Content f183500b（対象72本のところ記事293本を書き換え、226本が対象外。git commit-tree で
作ったコミットを同じコマンドの中で push した）。散文（前日の「いいえ」・記憶の「5本以内」）は効かなかった。

v1（commit/push の時点で判定）は Fable の攻撃（2026-11-22・64ケース中44が回避）で破れた: 実行前の状態しか
見ない・5本ずつ小分けで通る・Bulk-Ok が自己申告・宣言を書き手が書き換えられる・cwd 違い・push の解釈。
しかも書き換えた後に止めるので、依頼者の苦情の「コスト・時間」を止めない。v2 で判定の場所を変えた。

v3（2026-12-02 依頼者「bulk_scope_guard、どんな経緯で作った？…基準をあなたが誤ったのでは？」→ 推奨3点に「はい」）:
v2 は ①他のセッションのまだ commit していない変更まで自分の分として数え ②上限を超えると読むだけのコマンドまで
止め ③依頼者がチャットで名指しした記事（「対象の記事は 215、22、49、102、16 です」）も対象の外と数えた。
2026-12-02 Soulful-Content で、名指しされた nt-215 を直す作業が、他人の nt-088・089・016 の変更込みで8本と数えられ、
git status まで止まった。上限の5本は依頼者が決めた数でなく、記憶「改善・チェックは5本以内」（1回の報告の本数）の
流用だった（依頼者の指示で15本に変更済み）。

INVARIANT（固有名詞なし）
------------------------
1つのセッションの中で、あるリポで「このセッションのツール呼び出しが変えた文書」を累積で数え（push して差分から
消えても数え続ける）。Edit/Write は書く先、シェルは実行の前後（PreToolUse と PostToolUse）で origin から変わっている
文書の中身の blob を比べ、変わったものだけを自分の分とする（他のセッションの変更は数えない）。
v3.1（Fable の攻撃 26 経路への対処）: 実行の前に無かったファイルは、実行の前の origin の blob と比べる（fetch で
origin が動いても他人の push を自分の分にしない）。HEAD が動いた実行（merge・pull・checkout）で HEAD と同じ中身に
なったファイルは、この実行の中で作った自分のコミット（merge でない・author 時刻が実行の開始以後）に入るものだけを
自分の分とし、そのコミットのファイルは push で差分から消えても数える。HEAD と origin が動かずに差分から消えた
ファイルは戻したとみなして数えから外す。後のフックが来なかった実行は、次の前のフックで帰属を済ませる。
対象は宣言の ID に、会話記録の依頼者の発言（要約・通知・スラッシュコマンド・他のエージェントの文は除く）が
名指しした ID（「nt-215」「nt-22」「No.215」、または「記事」を含む文の「記事は 215」「215、22、49」の形）を足したもの。
  A) リポが .claude/work_scope.json で対象を宣言しているとき: 対象の外の文書が OUT_MAX 本を超える
  B) 宣言が無いとき: 文書が BULK_MAX 本を超える
状態になる書き込みを、その前に拒否する（exit 2）。Edit/Write は書く先のファイルを先に足して判定する。
シェルは、残す操作（git commit・commit-tree・push・update-ref）だけを前に止め、読むだけ・検査のコマンドは止めない。
シェルの実行で自分の分が上限を超えたら、実行の後（PostToolUse）に exit 2 で知らせ、戻すか承認を取るよう求める。
宣言は origin/HEAD の版を読む（作業ツリーで書き換えても効かない。宣言が origin に無ければ作業ツリーの版）。
超えてよいのは、依頼者が会話の中で実際に打った発言を `Bulk-Ok: 「<その発言の逐語>」` としてコマンドか書き込みの
中身に含めた時だけ（会話記録の人間の発言と MIN_QUOTE 字以上一致することを照合する。宣言の quote と同じ発言は不可）。
承認された時点の文書はそのセッションで数えから外し、以後の分は改めて上限まで数える（Edit ごとに書き直させない）。

.claude/work_scope.json の形:
  {"paths": ["deliverables/note/*.md"], "id_pattern": "nt-\\d{3}",
   "ids_from": {"file": "_meta/X.md", "start": "## 優先", "end": "## 0. "}, "ids": [], "quote": "依頼者の発言"}
"""
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_fired
except Exception:
    def _record_fired(name, ev):
        return False

NAME = "bulk_scope_guard"
DOC_EXTS = {".md", ".mdx", ".markdown", ".rst", ".adoc", ".org", ".docx", ".txt"}
SKIP = re.compile(r"(?:^|/)(?:\.claude|\.git|node_modules|venv|\.venv|tests?/fixtures)(?:/|$)", re.I)
OUT_MAX = 15     # 2026-12-02 依頼者「題名を引く5本の関連記事の行（各1行）を、直す対象に入れることもあるのだから、上限5本はありえないだろ。…15本くらいにしろ」（旧: 5＝記憶「改善・チェックは5本以内」）
BULK_MAX = 40    # 宣言なし、または宣言の paths の外。較正は tests/calibrate_bulk_scope_guard.py
MIN_QUOTE = 10
SCOPE_REL = ".claude/work_scope.json"
OK_RE = re.compile(r"Bulk-Ok:\s*「([^」]{%d,})」" % MIN_QUOTE)
STATE_DIR = os.path.join(tempfile.gettempdir(), "claude_bulk_scope")
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}


def git(args, cwd, z=False):
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=false"] + args, cwd=cwd, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=30)
        if r.returncode != 0:
            return [] if z else ""
        return [x for x in r.stdout.split("\0") if x] if z else r.stdout
    except Exception:
        return [] if z else ""


def is_doc(p):
    p = p.replace("\\", "/")
    return os.path.splitext(p)[1].lower() in DOC_EXTS and not SKIP.search(p)


def repo_root(path):
    d = path if os.path.isdir(path) else os.path.dirname(path)
    while d and not os.path.isdir(d):
        up = os.path.dirname(d)
        if up == d:  # 無いドライブ（"s:/" 等）の根で dirname が動かなくなる。2026-12-09 無限ループで1コアを数時間使い続けた
            return ""
        d = up
    return git(["rev-parse", "--show-toplevel"], d).strip() if d else ""


def base_ref(root):
    for ref in ("origin/HEAD", "origin/main", "origin/master"):
        if git(["rev-parse", "--verify", "-q", ref], root).strip():
            return ref
    return ""


def read_at(root, ref, rel):
    """origin の版（あれば）を読む。無ければ作業ツリー。"""
    if ref:
        try:
            r = subprocess.run(["git", "show", "%s:%s" % (ref, rel)], cwd=root, capture_output=True,
                               stdin=subprocess.DEVNULL, timeout=20)
            if r.returncode == 0:
                return r.stdout.decode("utf-8", "replace")
        except Exception:
            pass
    try:
        return open(os.path.join(root, rel), encoding="utf-8").read()
    except Exception:
        return None


def load_scope(root, ref=None):
    """None（宣言なし）か (paths, id_re, ids, quote, problem)。"""
    ref = base_ref(root) if ref is None else ref
    raw = read_at(root, ref, SCOPE_REL)
    if raw is None:
        return None
    try:
        d = json.loads(raw)
        paths = list(d["paths"])
        id_re = re.compile(d["id_pattern"])
    except Exception as e:
        return ([], None, set(), "", "work_scope.json が読めない: %s" % e)
    quote = d.get("quote") or ""
    if len(quote) < MIN_QUOTE:
        return ([], None, set(), "", "work_scope.json の quote（依頼者の発言）が無い")
    ids = set(d.get("ids") or [])
    src = d.get("ids_from")
    if src:
        text = read_at(root, ref, src["file"])
        if text is None:
            return ([], None, set(), quote, "ids_from の文書 %s が読めない" % src["file"])
        s = text.find(src["start"]) if src.get("start") else 0
        if s < 0:
            return ([], None, set(), quote, "ids_from の start %r が文書に無い" % src["start"])
        e = text.find(src["end"], s + 1) if src.get("end") else -1
        ids |= set(id_re.findall(text[s:e if e > 0 else None]))
    if not ids:
        return ([], None, set(), quote, "対象の ID が1つも取れない（宣言が壊れている）")
    return (paths, id_re, ids, quote, None)


def changed_docs(root, ref):
    """origin から変わっている文書（作業ツリー・ステージ・未 push のコミット・未追跡）。"""
    files = set(git(["diff", "--name-only", "-z", ref], root, z=True)) if ref else set()
    files |= set(git(["diff", "--name-only", "-z", "--cached"], root, z=True))
    files |= set(git(["ls-files", "-o", "--exclude-standard", "-z"], root, z=True))
    if not ref:
        files |= set(git(["diff", "--name-only", "-z"], root, z=True))
    return {f.replace("\\", "/") for f in files if is_doc(f)}


def judge(files, scope, named=()):
    """拒否の理由（文字列）か None。files は累積の文書の相対パス。named は依頼者が会話で名指しした ID。"""
    docs = sorted(f for f in files if is_doc(f))
    if scope is not None:
        paths, id_re, ids, _q, problem = scope
        ids = set(ids) | set(named)
        if problem:
            return "対象の宣言（%s）が壊れている: %s" % (SCOPE_REL, problem)
        out, outside = [], []
        for g in docs:
            if any(fnmatch.fnmatchcase(g, p) for p in paths):
                m = re.match(r"(%s)(?!\d)" % id_re.pattern, os.path.basename(g))
                if not m or m.group(1) not in ids:
                    out.append(g)
            else:
                outside.append(g)
        if len(out) > OUT_MAX:
            return ("このセッションで、対象の外の文書を累計 %d 本変えることになる（上限 %d 本。対象は %s で宣言された %d 件）。例: %s"
                    % (len(out), OUT_MAX, SCOPE_REL, len(ids), ", ".join(out[:5])))
        if len(outside) > BULK_MAX:
            return ("このセッションで、宣言の範囲の外の文書を累計 %d 本変えることになる（上限 %d 本）。例: %s"
                    % (len(outside), BULK_MAX, ", ".join(outside[:5])))
        return None
    if len(docs) > BULK_MAX:
        return ("このセッションで、文書を累計 %d 本変えることになる（上限 %d 本）。例: %s"
                % (len(docs), BULK_MAX, ", ".join(docs[:5])))
    return None


NOT_HUMAN = re.compile(r"^\s*(?:This session is being continued|Caveat: The messages below|\[SYSTEM NOTIFICATION"
                       r"|\[Request interrupted|<(?:task-notification|command-name|command-message|command-args|local-command"
                       r"|cross-session|teammate-message|agent-message|user-prompt-submit-hook|bash-stdout|bash-stderr))")


def human_texts(transcript_path):
    """会話記録の、人間が打った発言（tool_result・システムの差し込み・要約・通知・スラッシュコマンド・
    他のエージェントの文を除く）。"""
    out = []
    try:
        for line in open(transcript_path, encoding="utf-8"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") != "user" or d.get("isMeta") or d.get("toolUseResult") is not None:
                continue
            if d.get("isCompactSummary") or d.get("isSidechain") or d.get("isVisibleInTranscriptOnly"):
                continue
            c = (d.get("message") or {}).get("content")
            if isinstance(c, list):
                if any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
                    continue
                c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
            if not isinstance(c, str):
                continue
            c = re.sub(r"<system-reminder>.*?</system-reminder>", "", c, flags=re.S)
            if c.strip() and not NOT_HUMAN.match(c):
                out.append(c)
    except Exception:
        pass
    return out


def approved(text, transcript_path, scope):
    norm = lambda s: re.sub(r"\s+", "", s)
    said = [norm(t) for t in human_texts(transcript_path)] if transcript_path else []
    for m in OK_RE.finditer(text or ""):
        q = norm(m.group(1))
        if scope and scope[3] and q in norm(scope[3]):
            continue  # 宣言の根拠の発言で広げることはできない
        if any(q in s for s in said):
            return True
    return False


UNIT_AFTER = (r"(?:本|件|字|文|%|％|回|日|時|分|秒|週|年|月|円|行|個|人|歳|章|節|弾|位|倍|段|枚|問|点|ページ|頁|KB|MB|GB"
              r"|万|千|百|ヶ月|か月|カ月|テーマ|番目|項|割|名|語|種|社|冊|度|周|代|期|色|層|案|通|ターン|体|部)")
NUM = r"(?<![0-9A-Za-z.\-/:第])\d{1,4}(?![0-9A-Za-z.\-/:])(?!\s*" + UNIT_AFTER + ")"
NUM_RUN = re.compile("(" + NUM + r")((?:\s*(?:[、,，・]|と|および|及び)\s*" + NUM + ")*)")
LEAD = re.compile(r"(?:記事(?:番号)?\s*(?:は|が|を|の|:|：)?|No\.?|#)\s*$")
BULLET = re.compile(r"^\s*(?:[•・\-*]|\d+[.)])\s*")


def named_ids(transcript_path, id_re):
    """会話記録の依頼者の発言が名指しした ID。id_pattern が「接頭辞-\\d{N}」の形なら、「nt-22」「No.215」と、
    「記事」を含む文の「記事は 215」「215、22、49」（番号が2つ以上並ぶ）の形も ID に直す。日付・時刻（/ : - に
    接する番号）・単位の付いた数（5本・7テーマ）は取らない。ツールの出力・システムの差し込みは見ない。"""
    if not transcript_path or id_re is None:
        return set()
    out = set()
    m = re.match(r"^([A-Za-z][A-Za-z0-9_]*)-\\d\{(\d)\}$", id_re.pattern)
    exact = re.compile(r"(?<![A-Za-z0-9])(%s)(?!\d)" % id_re.pattern)
    for t in human_texts(transcript_path):
        out |= {x if isinstance(x, str) else x[0] for x in exact.findall(t)}
        if not m:
            continue
        pre, width = m.group(1), int(m.group(2))
        fmt = lambda n: "%s-%0*d" % (pre, width, int(n))
        for n in re.findall(r"(?i)(?<![A-Za-z0-9])(?:%s-?|No\.?\s*|#)(\d{1,%d})(?![0-9A-Za-z./:\-])" % (re.escape(pre), width), t):
            out.add(fmt(n))
        bullets = False  # 「• 記事226」の次の行の「• 111」も同じ並びとして取る
        for sent in re.split(r"[。！？!?\n]", t):
            bullet = BULLET.match(sent)
            if bullet and bullets and re.fullmatch(r"\s*" + NUM + r"\s*", sent[bullet.end():]):
                out.add(fmt(sent[bullet.end():].strip()))
                continue
            bullets = False
            if "記事" not in sent:
                continue
            for r in NUM_RUN.finditer(sent):
                if LEAD.search(sent[:r.start()]):  # 「記事は 215、22」「記事54」。番号だけの並び（手順の5と6）は取らない
                    out |= {fmt(n) for n in re.findall(r"\d+", r.group(0)) if len(n) <= width}
                    bullets = bool(bullet)
    return out


def state_path(session, root):
    key = hashlib.sha1(("v31|%s|%s" % (session, root)).encode("utf-8")).hexdigest()[:16]
    return os.path.join(STATE_DIR, key + ".json")


def load_state(p):
    st = {"mine": [], "allow": [], "pre": {}, "head": "", "refsha": "", "t0": 0, "pending": False}
    try:
        st.update(json.load(open(p, encoding="utf-8")))
    except Exception:
        pass
    return st


def save_state(p, st):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        st = dict(st, mine=sorted(st["mine"]), allow=sorted(st["allow"]))
        json.dump(st, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass


def rev(root, r):
    return git(["rev-parse", "--verify", "-q", r], root).strip() if r else ""


def blobs_worktree(root, files):
    """作業ツリーの中身の blob id（git の改行の扱いを通す。無いファイルは ""）。"""
    out = {f: "" for f in files}
    exist = [f for f in files if os.path.isfile(os.path.join(root, f))]
    if not exist:
        return out
    try:
        r = subprocess.run(["git", "hash-object", "--stdin-paths"], cwd=root, input="\n".join(exist) + "\n",
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        ids = r.stdout.split()
        if r.returncode == 0 and len(ids) == len(exist):
            out.update(zip(exist, ids))
            return out
    except Exception:
        pass
    for f in exist:
        try:
            b = open(os.path.join(root, f), "rb").read()
            out[f] = hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()
        except Exception:
            pass
    return out


def tree_blobs(root, commit, files):
    """commit の版の blob id（無いファイルは入れない）。"""
    out = {}
    files = list(files)
    for i in range(0, len(files), 100):
        for e in git(["ls-tree", "-r", "-z", commit, "--"] + files[i:i + 100], root, z=True):
            meta, _, path = e.partition("\t")
            parts = meta.split()
            if len(parts) == 3:
                out[path] = parts[2]
    return out


def own_commit_docs(root, head0, head1, t0):
    """head0..head1 のうち、merge でなく author 時刻が実行の開始以後のコミットが変えた文書。"""
    out, keep = set(), False
    for line in git(["log", "--no-merges", "-n", "200", "--format=@@%at", "--name-only", "%s..%s" % (head0, head1)],
                    root).splitlines():
        if line.startswith("@@"):
            try:
                keep = int(line[2:]) >= int(t0) - 2
            except Exception:
                keep = False
        elif line.strip() and keep and is_doc(line.strip()):
            out.add(line.strip())
    return out


def snapshot(root, ref):
    """origin から変わっている文書 → 作業ツリーの blob id（消えたファイルは ""）。"""
    return blobs_worktree(root, sorted(changed_docs(root, ref)))


def begin(root, ref, st):
    """シェルの実行の前: 前後で比べるための状態を取る。"""
    snap = snapshot(root, ref)
    st.update(pre=snap, head=rev(root, "HEAD"), refsha=rev(root, ref), t0=time.time(), pending=True)
    return snap


def attribute(root, ref, st):
    """前の状態（begin）と今を比べ、(この実行が変えた文書, 戻した文書) を返し、st を今の状態にする。"""
    pre = st.get("pre") or {}
    head0, ref0, t0 = st.get("head") or "", st.get("refsha") or "", st.get("t0") or 0
    now = snapshot(root, ref)
    head1, ref1 = rev(root, "HEAD"), rev(root, ref)
    moved = bool(head0 and head1 and head0 != head1)
    fresh = [f for f in now if f not in pre]
    old_ref = tree_blobs(root, ref0, fresh) if (ref0 and fresh) else {}
    own = own_commit_docs(root, head0, head1, t0) if moved else set()
    at_head = tree_blobs(root, head1, list(now)) if moved and now else {}
    new = set()
    for f, h in now.items():
        old = pre[f] if f in pre else old_ref.get(f, "")
        if h == old:
            continue
        if moved and h and h == at_head.get(f) and f not in own:
            continue  # merge・pull・checkout で入った他人の中身
        new.add(f)
    new |= own
    gone = set() if (moved or ref0 != ref1) else {f for f in pre if f not in now}
    st.update(pre=now, head=head1, refsha=ref1, pending=False)
    return new, gone


# ドライブ文字の前に英数字があれば取らない（"https://" の "s:/" をドライブと読んでいた・2026-12-09）
SHELL_PATH = re.compile(r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|/[a-z]/|~/|\$TEMP|%TEMP%)[^\s\"';&|()<>]+")
GIT_SUB = r"\bgit(?:\s+-[Cc]\s+(?:\"[^\"]*\"|'[^']*'|\S+)|\s+--?[\w.-]+(?:=\S+)?)*\s+"
# 残す操作は git のサブコマンドの位置だけを見る（HEAD^{commit}・コメントの commit・git stash push を拾わない）
PERSIST = re.compile(GIT_SUB + r"(?:commit|commit-tree|push|update-ref|send-pack)\b")
# 書き換えと残す操作が同じコマンドにある形（v1 の欠陥の形: 書き換えて同じコマンドで commit-tree・push）。
# 実行の前には何が変わるか分からないので、この形だけは他のセッションの分も含めて数える（分ければ通る）。
WRITER = re.compile(r"\b(?:python3?|py|node|perl|ruby|sed|awk|tee)\b|Set-Content|Out-File|Add-Content|Copy-Item|Move-Item"
                    r"|\bcp\b|\bmv\b|" + GIT_SUB + r"(?:checkout|restore|apply|am|cherry-pick|merge|rebase|reset|pull|stash)\b"
                    r"|(?<![<>2&=\-])>(?![>&=])(?!\s*(?:/dev/null|\$null|NUL)\b)")


def roots_for(tool, ti, cwd):
    roots = set()
    if tool in WRITE_TOOLS:
        p = ti.get("file_path") or ti.get("notebook_path") or ""
        if p:
            r = repo_root(os.path.abspath(os.path.join(cwd, p)))
            if r:
                roots.add((r, os.path.relpath(os.path.abspath(os.path.join(cwd, p)), r).replace("\\", "/")))
    else:
        r = repo_root(cwd)
        if r:
            roots.add((r, None))
        for m in SHELL_PATH.finditer(ti.get("command") or ""):
            p = os.path.expandvars(os.path.expanduser(m.group(0).replace("%TEMP%", "$TEMP")))
            if re.match(r"^/[a-z]/", p):
                p = p[1].upper() + ":" + p[2:]
            r = repo_root(p)
            if r:
                roots.add((r, None))
    return roots


def check(d):
    """理由のリスト（空なら通す）。PreToolUse と PostToolUse の両方で呼ぶ。"""
    tool = d.get("tool_name") or ""
    if tool not in WRITE_TOOLS | SHELL_TOOLS:
        return []
    post = (d.get("hook_event_name") or "") == "PostToolUse"
    if post and tool not in SHELL_TOOLS:
        return []
    ti = d.get("tool_input") or {}
    cwd = d.get("cwd") or os.getcwd()
    session = d.get("session_id") or "nosession"
    content = json.dumps(ti, ensure_ascii=False)
    tp = d.get("transcript_path")
    reasons = []
    for root, target in roots_for(tool, ti, cwd):
        ref = base_ref(root)
        scope = load_scope(root, ref)
        named = named_ids(tp, scope[1]) if scope else set()
        sp = state_path(session, os.path.normcase(root))
        st = load_state(sp)
        mine, allow = set(st["mine"]), set(st["allow"])
        if not post and st.get("pending"):
            new, gone = attribute(root, ref, st)  # 前の実行の後のフックが来なかった（失敗した呼び出し等）
            mine = (mine - gone) | new
        if tool in WRITE_TOOLS:
            if not (target and is_doc(target)):
                st["mine"], st["allow"] = mine, allow
                save_state(sp, st)
                continue
            cand = mine | {target}
            r = judge(cand - allow, scope, named)
            if r:
                if not approved(content, tp, scope):
                    reasons.append("%s: %s" % (os.path.basename(root), r))
                    st["mine"], st["allow"] = mine, allow
                    save_state(sp, st)
                    continue
                allow |= cand
            st["mine"], st["allow"] = cand, allow
        elif not post:
            snap = begin(root, ref, st)  # 実行の前の中身。後で比べて自分の分を決める
            cmd = ti.get("command") or ""
            if PERSIST.search(cmd):
                counted = mine | set(snap) if WRITER.search(cmd) else mine
                r = judge(counted - allow, scope, named)
                if r and counted is not mine:
                    r += "（書き換えと commit・push が同じコマンドにあるので、作業ツリーの変更を全部数えた。分けて実行すれば自分の分だけを数える）"
                if r:
                    if approved(content, tp, scope):
                        allow |= counted
                    else:
                        reasons.append("%s: %s" % (os.path.basename(root), r))
            st["mine"], st["allow"] = mine, allow
        else:
            if not st.get("pending"):
                continue  # 前の状態が無い（前のフックが記録していない）ので比べられない
            new, gone = attribute(root, ref, st)
            before = judge(mine - allow, scope, named)
            mine = (mine - gone) | new
            r = judge(mine - allow, scope, named)
            if r and r != before:
                if approved(content, tp, scope):
                    allow |= mine
                else:
                    reasons.append("%s: %s（このコマンドで変えた: %s）" % (
                        os.path.basename(root), r, ", ".join(sorted(new)[:5])))
            st["mine"], st["allow"] = mine, allow
        save_state(sp, st)
    return reasons


def main():
    try:
        d = json.load(sys.stdin)
    except Exception:
        return 0
    reasons = check(d)
    if not reasons:
        return 0
    _record_fired(NAME, d)
    if (d.get("hook_event_name") or "") == "PostToolUse":
        sys.stderr.write(
            "【対象の外への一括変更（実行後）】" + " / ".join(reasons) + "\n"
            "このコマンドが対象の外の文書を変えた。依頼者が名指ししていない文書なら、git checkout などで戻してから続ける。"
            "広げる必要があるなら、推奨と本数を示して依頼者の返事を待ち、返事の逐語を Bulk-Ok: 「…」で添える。\n")
        return 2
    sys.stderr.write(
        "【対象の外への一括変更】" + " / ".join(reasons) + "\n"
        "依頼者が決めた対象だけを変えること（「全記事」「全部」は宣言された対象の全部と読む）。"
        "対象の外へ広げる必要があると思ったら、作業を止めて依頼者に推奨と本数を示し、返事を待つ。\n"
        "依頼者が広げると言った後だけ、コマンドか書き込みに Bulk-Ok: 「<その発言の逐語>」を含める（会話記録と照合する）。"
        "宣言は " + SCOPE_REL + "（origin の版を読む）。\n")
    return 2


def self_test():
    ok = True
    sc = (["deliverables/note/*.md"], re.compile(r"nt-\d{3}"), {"nt-001", "nt-002"}, "依頼者の宣言の発言です。ここまで", None)
    N = lambda a, b: ["deliverables/note/nt-%03d-x.md" % i for i in range(a, b)]
    cases = [
        ("対象内", ["deliverables/note/nt-001-a.md", "deliverables/note/nt-002-b.md"], sc, False),
        ("対象外16本", N(10, 26), sc, True),
        ("対象外15本", N(10, 25), sc, False),
        ("前方一致 nt-0010", ["deliverables/note/nt-0010-x.md"] * 1 + N(20, 35), sc, True),
        ("宣言の外41本", ["docs/r%02d.md" % i for i in range(41)], sc, True),
        ("宣言なし41本", ["docs/r%02d.md" % i for i in range(41)], None, True),
        ("宣言なし40本", ["docs/r%02d.md" % i for i in range(40)], None, False),
        ("コードは数えない", ["src/m%02d.py" % i for i in range(100)], None, False),
        ("mdx も数える", ["docs/r%02d.mdx" % i for i in range(41)], None, True),
        ("壊れた宣言", ["deliverables/note/nt-001-a.md"], ([], None, set(), "", "x"), True),
    ]
    for name, files, s, want in cases:
        got = judge(set(files), s) is not None
        print(("  OK  " if got == want else "  NG  ") + name)
        ok &= got == want
    tp = os.path.join(tempfile.gettempdir(), "bsg_selftest.jsonl")
    with open(tp, "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "message": {"content": "うん、全部の記事に広げて直してほしい"}}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "Bulk-Ok: 「ツールの出力に書いた文です」"}]}}, ensure_ascii=False) + "\n")
    for name, text, want in (("本人の発言で承認", "Bulk-Ok: 「全部の記事に広げて直してほしい」", True),
                             ("自作の発言は不可", "Bulk-Ok: 「依頼者が全部やれと言った気がする」", False),
                             ("ツール出力は不可", "Bulk-Ok: 「ツールの出力に書いた文です」", False),
                             ("宣言の発言で広げない", "Bulk-Ok: 「依頼者の宣言の発言です。ここまで」", False)):
        got = approved(text, tp, sc)
        print(("  OK  " if got == want else "  NG  ") + name)
        ok &= got == want
    print("self-test: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


_DEADLINE_LOG = None


def _arm_self_deadline(sec=None):
    """自己期限（2026-12-09）: このフックが止まったら sec 秒で自分を終了する（終了コード1＝止めずに通す）。
    親の Claude Code がフックを見捨てても Python のプロセスは残り、無限ループで CPU 1コアを3時間使い続けた事故の対策。
    スレッドの時計（threading.Timer）は正規表現の実行中に動けないため faulthandler を使う。期限に達したときの
    スタックは一時フォルダの claude_hook_timeouts.log に残す（黙って通ると守りが消えたことに気づけないため）。"""
    global _DEADLINE_LOG
    try:
        import faulthandler
        import tempfile
        sec = sec or float(os.environ.get("CLAUDE_HOOK_DEADLINE_SEC") or 55)
        _DEADLINE_LOG = open(os.path.join(tempfile.gettempdir(), "claude_hook_timeouts.log"), "a", encoding="utf-8")
        faulthandler.dump_traceback_later(sec, exit=True, file=_DEADLINE_LOG)
    except Exception:
        pass


if __name__ == "__main__":
    if not {"--self-test", "--check-range"} & set(sys.argv):
        _arm_self_deadline()
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    if "--check-range" in sys.argv:  # 赤緑・較正用: --check-range <repo> <rev>（1コミットの変更を累積とみなして判定）
        i = sys.argv.index("--check-range")
        repo, rev = sys.argv[i + 1], sys.argv[i + 2]
        files = git(["diff-tree", "--no-commit-id", "--name-only", "-z", "-r", "--root", rev], repo, z=True)
        r = judge(set(files), load_scope(repo, rev + "^"))
        print(r or "PASS")
        sys.exit(1 if r else 0)
    sys.exit(main())
