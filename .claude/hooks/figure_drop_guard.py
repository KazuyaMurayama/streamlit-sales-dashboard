#!/usr/bin/env python3
"""figure_drop_guard.py — 依頼者の承認なしに、文書から図（画像の埋め込み）を減らすコミットを止める。

    PreToolUse（Bash/PowerShell の git commit）: コミットの前に止める。
    PostToolUse（git commit・push・revert・cherry-pick・ci を含むコマンドの後）: この30分に、この作業ツリーでできたコミット
    （最大60本）を見直す。sed で図を外して同じ行でコミットする・変数や xargs で add する・alias など、実行前には中身が読めない形を
    ここで拾い、図を戻すよう知らせる。コミットは既にできているので、止めるのではなく通知で、同じコミットにつき1回だけ。

なぜ（訂正ダイジェスト 2026-12-28 の C01・採用扱い）
    2026-12-09、Soulful-Content の並行ワーカー（claude -p）が、AI が自分で決めた規則 W7-07「図は1記事2枚まで」を
    理由に、nt-538・nt-102・nt-054 の図を記事から外した（414c57f7・b28dfd2c・351e8d75）。依頼者の発言に図を消す指示は
    無かった。依頼者 2026-12-23「W7-07…は、何勝手につくってんだ。そのルールは消せ。…図はちゃんと正しくもどせ」。
    クラス: 依頼者の発言に無い理由（AI が作った規則・計画・好み）で、作り終えた図を消す。

何を止めるか
    Markdown の直前の版にあったローカルの画像の埋め込み（`![..](x.png)`・`![..][id]`・`<img src>`）が消える。
    または、文書が埋め込んでいる画像ファイルだけを消す。
    止めないもの: 近い場所（同じ塊の書き換え）での差し替え・拡張子だけの変更・同じ名前か同じ中身のままの移動・
    同じコミットで別の .md へ移す・重複して入っていた同じ図を1つにする・記事ごとの削除や移動・merge の相手側で既に消えていた図。

承認
    コミットメッセージに `Figure-Drop-Ok: 「依頼者の発言の引用」` の行。次のどちらか。
    A. 引用がこのセッションの依頼者の発言に逐語で含まれ、その文節が図を指し、「消して」「不要」「差し替えて」等の依頼の形で終わる。
       質問・「消さないで」・「消すのはやめて」・苦情（勝手・なぜ 等）は依頼の形でないので通らない。
    B. 発言が承認の語（「はい」「それで進めて」等）だけで、その前の Claude の回答の最後の質問が、消す図のファイル名を全部挙げて
       「消してよいか」と聞いている。
    一度照合できた引用と図の組は approved.jsonl に残し、同じリポの merge・amend・別の作業ツリーでは14日間、同じ組を通す。
    サブエージェントと claude -p のワーカーでは承認を通さない（ワーカーの「依頼者の発言」は親が書いた指示文で、
    AI が作った規則がそのまま入っている。事故はこの形）。transcript を読めないときも止める。

較正（measured 2026-12-28）
    2026-10-01 以降の全リポのコミット 3,275 本（md か画像を触ったもの）に replay を当て、発火 6 本（0.18%）。
    3本は上の事故。残り3本は依頼者の「この図は消して」「…図を消して」「…図を選べよ」の発言があり、引用を書けば通る。

既知の未対応（合格を報告するときは「見ていない」と書く）
    外部 URL の画像・Mermaid 等のコードブロックの図／画像の中身だけを削る・空にする上書き／図を <details> に畳む／
    近い場所で別の内容の図に差し替える／外した図を同じコミットで作業メモ等の別の .md に貼る／
    python 等のスクリプトの中だけでコミットし、コマンドに git commit・push 等が現れない形／A の引用がどの図を指すか／
    AskUserQuestion の回答での承認（チャットの返事だけを見る）／対話型の `claude "指示"` で起動したワーカー（普通のセッションと見分けられない）。
    同じ作業ツリーで、フックの無い手作業のコミットが図を外すと、その後の自分のコミットで鳴る（通知にそのコミットの番号を出す）。
"""
import difflib
import fnmatch
import io
import json
import os
import posixpath
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

NAME = "figure_drop_guard"
IMG_EXT = r"(?:png|svg|jpe?g|gif|webp|avif|bmp)"
IMG_FILE = re.compile(r"\." + IMG_EXT + r"$", re.I)
IMG_REF = re.compile(
    r"!\[[^\]\n]*\]\(\s*<?(?P<a>[^)\s>]+\." + IMG_EXT + r")>?(?:\s+[\"'][^\"'\n]*[\"'])?\s*\)"
    r"|<img\b[^>]*?\bsrc\s*=\s*[\"']?(?P<b>[^\"'\s>]+\." + IMG_EXT + r")"
    r"|!\[(?P<alt>[^\]\n]*)\](?:\[(?P<id>[^\]\n]*)\]|(?![(\[]))", re.I)
LINK_DEF = re.compile(r"^ {0,3}\[([^\]\n]+)\]:\s*<?(\S+?\." + IMG_EXT + r")>?(?:\s|$)", re.I | re.M)
DEL_WORD = re.compile(r"削|消|外|省|不要|いらない|要らない|カット|落と|取り除|廃止|なくす|無くす|減ら|抜|差し替え|置き換え")
FIG_WORD = re.compile(r"図|画像|イラスト|マトリックス|ピラミッド|グラフ|チャート|写真|スクショ|[0-9０-９一二三四五]\s*枚|\." + IMG_EXT, re.I)
# 図を消す依頼は、文節の終わりの形で見分ける（否定・苦情・質問の語を並べて除く形は、Fable の反証で9件すり抜けた）
_TAIL = r"(?:(?:しまって|おいて)?(?:も)?(?:いい|良い|よい|構わない|かまわない|OK|ok|大丈夫)?(?:です|だ)?(?:ください|下さい|くれ|ちょうだい|ほしい|欲しい|もらえますか|くれますか)?(?:です)?[よねな]*)"
DEL_REQ = re.compile(
    r"(?:(?:消|外|はず|無く|なく|減ら|落と)して|(?:削除|カット|省略|廃止)して|省いて|捨てて|取って|取り除いて|削って|抜いて|"
    r"差し替えて|入れ替えて|置き換えて|選んで)" + _TAIL + r"$"
    r"|(?:消せ|削れ|外せ|はずせ|省け|捨てろ|取れ|なくせ|無くせ|減らせ|抜け|削除しろ|カットしろ|差し替えろ|入れ替えろ|置き換えろ|選べ)よ?$"
    r"|(?:不要|いらない|要らない|いらん|要らん|なくていい|無くていい)(?:です|だ)?[よね]*$"
    r"|(?:削除|カット|省略|廃止|差し替え)(?:で|が)?(?:お願いします|お願い|(?:いい|良い|よい|OK|ok|大丈夫)(?:です)?)?[よね]*$")
COMPLAINT = re.compile(r"勝手|なぜ|なんで|何で|どうして|誰が")
YES = re.compile(r"^(?:はい|うん|ええ|ok|okです|おk|了解(?:です|しました)?|わかった|分かった|いいよ|いいです(?:よ)?|良いです|よいです|"
                 r"(?:よろしく)?お願い(?:します|いたします)?|承認(?:します|です)?|(?:それで)?(?:すすめて|進めて|やって)(?:ください|下さい|くれ)?|"
                 r"それで(?:お願い(?:します)?|(?:いい|良い|ok)(?:です)?[よ]?)|どうぞ|もちろん|そうして(?:ください|くれ)?)$", re.I)
KEEP = re.compile(r"消さ|残し|残す|残る|外さ|削らな|削除しな")
OK_LINE = re.compile(r"Figure-Drop-Ok:\s*「([^」]+)」")
STRIP = re.compile(r"```.*?```|~~~.*?~~~|<!--.*?-->|`[^`\n]*`", re.S)
TOKEN = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\s;&|\"']+|[;&|\n]")


def _git(root, args):
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", root] + args, capture_output=True, timeout=20,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""
    except Exception:
        return ""


def refs(text):
    """ローカルの画像の埋め込み（コードの中・HTML コメントの中・http の画像は除く）。"""
    blank = lambda m: re.sub(r"[^\n]", " ", m.group(0))      # 行番号を保つ
    text = STRIP.sub(blank, text or "")
    defs = {k.strip().lower(): v for k, v in LINK_DEF.findall(text)}
    out = []
    for m in IMG_REF.finditer(text):
        p = m.group("a") or m.group("b") or defs.get((m.group("id") or m.group("alt") or "").strip().lower())
        if p and not re.match(r"[a-z]+:", p, re.I):
            out.append((posixpath.normpath(p.replace("\\", "/")), text.count("\n", 0, m.start())))
    return out


def _resolve(rel, p):
    return posixpath.normpath(posixpath.join(posixpath.dirname(rel), p)) if not p.startswith("/") else p.lstrip("/")


def _same_place(old, new):
    """[(old の行の範囲, new の行の範囲)]: 書き換えられた塊。同じ塊の中の図どうしだけを差し替えとみなす。"""
    a, b = old.splitlines(), new.splitlines()
    return [(range(i1, i2), range(j1, j2)) for t, i1, i2, j1, j2
            in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if t == "replace"]


def findings(root, mds, imgs, rev="HEAD", gone_md=(), new_rev=None, other=None):
    """[(説明, 消える図の basename のリスト)]。other は merge の相手の版（相手側で既に消えていた図は、ここでは問わない）。"""
    blobs = {}

    def blob(rev_, path):
        if (rev_, path) not in blobs:
            blobs[(rev_, path)] = _git(root, ["rev-parse", "-q", "--verify", "%s:%s" % (rev_, path)] if rev_
                                       else ["hash-object", "--", path]).strip()
        return blobs[(rev_, path)]

    def merged(rel, p):
        if not other:
            return False
        t = _git(root, ["show", "%s:%s" % (other, rel)])
        return bool(t) and p not in {q for q, _ in refs(t)}

    out = []
    olds = {rel: refs(o) for rel, o, _ in mds}
    news = {rel: refs(n) for rel, _, n in mds}
    moved_to = {}                                        # このコミットで .md に新しく入った図 → 入った先
    for rel in news:
        had = {p for p, _ in olds[rel]}
        for p, _ in news[rel]:
            if p not in had:
                moved_to.setdefault(_resolve(rel, p), set()).add(rel)
    for rel, old, new in mds:
        o, n = olds[rel], news[rel]
        have = {p for p, _ in n}
        lost = [(p, i) for k, (p, i) in enumerate(o) if p not in have and p not in {q for q, _ in o[:k]}]
        if not lost:
            continue
        lost = [x for x in lost if not merged(rel, x[0])]
        added = [(p, i) for p, i in n if p not in {q for q, _ in o}]
        blocks = None
        keep = []
        for p, i in lost:
            stem = posixpath.splitext(posixpath.basename(p))[0]
            same = [a for a in added if posixpath.splitext(posixpath.basename(a[0]))[0] == stem]
            if not same and moved_to.get(_resolve(rel, p), set()) - {rel}:
                continue
            if not same and added:
                if blocks is None:
                    blocks = _same_place(old, new)
                same = [a for a in added if any(
                    i in x and a[1] in y and (posixpath.dirname(a[0]) == posixpath.dirname(p) or len(x) <= 3 >= len(y))
                    for x, y in blocks)]
            if not same and added:                       # 中身が同じ画像なら、改名と移動を同時にしても同じ図
                b0 = blob(rev, _resolve(rel, p))
                same = [a for a in added if b0 and blob(new_rev, _resolve(rel, a[0])) == b0]
            if same:
                added.remove(same[0])
                continue
            keep.append(p)
        if keep:
            out.append(("%s: 図の埋め込みが消える（%d → %d・消える図: %s）" % (rel, len(o), len(n), ", ".join(keep[:5])),
                        [posixpath.basename(p) for p in keep]))
    for d in imgs:
        if other and not blob(other, d):
            continue
        base = posixpath.basename(d)
        for x in _git(root, ["grep", "-l", "-F", base, rev, "--", "*.md", "*.markdown"]).splitlines():
            rel = x.split(":", 1)[-1]
            if rel in gone_md:
                continue
            now = news[rel] if rel in news else refs(_git(root, ["show", "%s:%s" % (rev, rel)]))
            if any(_resolve(rel, p) == d for p, _ in now):
                out.append(("%s: %s が埋め込んでいる画像ファイルを消す" % (d, rel), [base]))
                break
    return out


def user_rows(transcript_path):
    """[(依頼者の発言, その直前の Claude の文)]。承認を通さない記録なら 'closed'、読めなければ None。"""
    try:
        with io.open(transcript_path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception:
        return None
    out, prev, main_rows, side_rows = [], "", 0, 0
    for ln in lines:
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if not isinstance(r, dict):
            continue
        if r.get("isSidechain") or r.get("agentId"):
            side_rows += 1
            continue
        if str(r.get("entrypoint") or "").startswith("sdk"):
            return "closed"                   # claude -p・SDK のワーカー: user 行は親の指示文
        if r.get("type") not in ("user", "assistant"):
            continue
        main_rows += 1
        c = (r.get("message") or {}).get("content")
        if r["type"] == "assistant":
            t = c if isinstance(c, str) else "\n".join(
                b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
            if t.strip():
                prev += "\n" + t             # 差し戻しのあとの短い追記で、提案が隠れないように全部つなぐ
            continue
        if r.get("isMeta") or r.get("isCompactSummary"):
            continue
        if (r.get("origin") or {}).get("kind") in ("peer", "task-notification", "scheduled"):
            continue
        if isinstance(c, list):
            if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
                continue
            c = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
        if not isinstance(c, str):
            continue
        c = re.sub(r"<system-reminder[^>]*>.*?</system-reminder[^>]*>", "", c, flags=re.S)
        c = re.sub(r"<(pasted_content|ide_selection|ide_opened_file|browser_instruction)[^>]*>.*?</\1[^>]*>", "", c, flags=re.S)
        if not c.strip() or c.lstrip().startswith((
                "<command-", "<local-command", "[SYSTEM NOTIFICATION", "[SCHEDULED TASK", "<scheduled", "<task-notification", "Stop hook feedback",
                "This session is being continued", "[Request interrupted", "Another Claude session",
                "<cross-session-message", "Base directory for this skill")):
            continue
        out.append((c, prev))
        prev = ""
    return "closed" if side_rows and not main_rows else out


def _sq(s):
    return re.sub(r"\s+", "", s)


def _clauses(text, q):
    """text の中で q にかかる文節（。！？、改行で区切る）[(文節, 区切り)]。逐語で無ければ None。"""
    t = re.sub(r"[ \t\u3000\r]+", "", text)
    pos = [i for i, ch in enumerate(t) if ch != "\n"]
    k = "".join(t[i] for i in pos).find(_sq(q))
    if k < 0 or not _sq(q):
        return None
    a, b = pos[k], pos[k + len(_sq(q)) - 1]
    out = []
    for m in re.finditer(r"([^。！？!?、\n]+)([。！？!?、\n]?)", t):
        if m.start() <= b and m.end(1) > a:
            out.append((m.group(1), m.group(2)))
    return out


def _is_yes(t):
    """返事が承認の語だけでできているか（「はい。ただし図は残して」は承認とみなさない）。"""
    if re.search(r"[?？]", t):
        return False
    cs = [c for c in re.split(r"[。！!、,，\s]+", t.strip()) if c]
    return 0 < len(cs) <= 4 and all(YES.match(c) or DEL_REQ.search(c) and not COMPLAINT.search(c) for c in cs)


def _proposed(prev, lost):
    """直前の回答の最後の質問が、消す図のファイル名を全部挙げて「消してよいか」と聞いているか。"""
    ss = [x.strip() for x in re.split(r"(?<=[。？?])|\n", re.sub(r"[（(]\s*はい[^）)\n]*[）)]|[*]", "", prev)) if x.strip()]
    ks = [k for k, x in enumerate(ss) if re.search(r"(?:[？?]|か。?)$", x)]
    if not ks or not lost:
        return False
    q = ss[ks[-1]]
    if ks[-1] and re.match(r"^(?:これで|それで|この形で|(?:この図を)?(?:消して|削除して|外して))?(?:も)?(?:よい|いい|良い|よろしい)(?:です|でしょう)?か", q):
        q = ss[ks[-1] - 1] + q                       # 「…を消すのを勧めます。よいですか？」
    return bool(DEL_WORD.search(q) and not KEEP.search(q) and all(b in q for b in lost))


def _store(repo, q=None, lost=()):
    """本人のセッションで照合が済んだ承認（引用と図の組）。merge・amend・別の作業ツリーで同じ組を通すために使う。"""
    p = os.path.join(_dir(), "approved.jsonl")
    if q is not None:
        with io.open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"q": _sq(q), "lost": sorted(lost), "repo": repo, "t": time.time()}, ensure_ascii=False) + "\n")
        return []
    try:
        es = [json.loads(x) for x in io.open(p, encoding="utf-8") if x.strip()]
        return [e for e in es if e.get("repo") == repo and time.time() - e.get("t", 0) < 14 * 86400]
    except Exception:
        return []


def _repo(root):
    return _git(root, ["config", "--get", "remote.origin.url"]).strip() or \
        os.path.abspath(os.path.join(root, _git(root, ["rev-parse", "--git-common-dir"]).strip()))


def approved(msg_text, transcript_path, lost=(), agent=False, repo=""):
    """(通すか, 理由)。"""
    qs = OK_LINE.findall(msg_text or "")
    if not qs:
        return False, "コミットメッセージに `Figure-Drop-Ok: 「依頼者の発言の引用」` が無い"
    for e in _store(repo):
        if lost and set(lost) <= set(e.get("lost") or ()) and any(_sq(q) == e.get("q") for q in qs):
            return True, "照合済みの承認"
    rows = "closed" if agent else user_rows(transcript_path)
    if rows is None:
        return False, "transcript を読めず、引用が依頼者の発言か確かめられない"
    if rows == "closed":
        return False, "サブエージェント・claude -p のワーカーでは承認を通さない（図を残して親に報告する）"
    why = "引用がこのセッションの依頼者の発言に逐語で無い"
    for q in qs:
        for t, prev in rows:
            cs = _clauses(t, q)
            if cs is None:
                continue
            if len(_sq(q)) >= 6 and any(FIG_WORD.search(c) and DEL_REQ.search(c) and not COMPLAINT.search(c)
                                        and (d not in "？?" or not d or re.search(r"(?:くれ|もらえ)", c)) for c, d in cs):
                _store(repo, q, lost)
                return True, q
            if _is_yes(t) and _proposed(prev, lost):
                _store(repo, q, lost)
                return True, q
            why = ("引用した発言が「図を消して」という依頼の形でなく、直前の回答の最後の質問が"
                   "「%s を消してよいですか」の形でもない" % "・".join(lost))
    return False, why


def collect(root, cmd, m, cwd):
    """このコミットに入る (md の [(rel, old, new)], 消す画像, 消す .md)。"""
    import topic_split_guard as T
    # commit の引数（次の ; & | 改行まで。引用符の中は1語）
    toks = []
    for t in TOKEN.findall(cmd[m.end():]):
        if t in (";", "&", "|", "\n"):
            break
        toks.append(t)
    chg = [ln.split("\t") for ln in _git(root, ["diff", "--name-status", "--no-renames"]).splitlines() if "\t" in ln]
    mod, gone = [f[-1] for f in chg], {f[-1] for f in chg if f[0] == "D"}
    has_add = any(a.start() < m.start() for a in T._ADD.finditer(cmd))
    unt = T._lines(_git(root, ["ls-files", "-o", "--exclude-standard"])) if has_add else []

    def base_dir(mm):
        d = T.effective_cwd(cmd, mm.start(), cwd)
        dm = T._DASH_C.search(mm.group("opts") or "")
        return T._abspath(d, dm.group(1)) if dm else d

    def match(spec, here, pool):
        rel = os.path.relpath(os.path.normpath(T._abspath(here, spec)), root).replace("\\", "/")
        if rel == ".":
            return set(pool)
        return {f for f in pool if f == rel or f.startswith(rel.rstrip("/") + "/")
                or (re.search(r"[*?\[]", rel) and fnmatch.fnmatch(f, rel))}

    worktree, only = set(), None
    for a in T._ADD.finditer(cmd):
        if a.start() >= m.start():
            continue
        here = base_dir(a)
        for s in (T._unq(x) for x in re.findall(r"\"[^\"]*\"|'[^']*'|\S+", a.group("args"))):
            if s in ("-A", "--all", ":/"):
                worktree |= set(mod) | set(unt)
            elif s in ("-u", "--update"):
                worktree |= set(mod)
            elif not s.startswith("-"):
                worktree |= match(s, here, mod + unt)
    skip = False
    for t in toks:
        if skip:
            skip = False
            continue
        if re.match(r"^-[a-zA-Z]*a[a-zA-Z]*$", t) or t == "--all":
            worktree |= set(mod)
        if re.match(r"^-[a-zA-Z]*[mFCct]$|^--(?:message|file|author|date|template|reuse-message|reedit-message|fixup|squash)$", t):
            skip = True
            continue
        if t == "--" or t.startswith("-"):
            continue
        hit = match(T._unq(t), base_dir(m), mod)
        if hit:
            only = (only or set()) | hit
    status, old_name = {}, {}
    if only is None:                     # パスを指定したコミットは stage の中身を入れない
        for ln in _git(root, ["diff", "--cached", "--name-status", "-M"]).splitlines():
            f = ln.split("\t")
            if len(f) >= 2 and f[0]:
                status[f[-1]] = f[0][0]
                if f[0][0] == "R" and len(f) >= 3:
                    old_name[f[2]] = f[1]
    else:
        worktree = only
    deleted = {p for p, s in status.items() if s == "D"} | (gone & worktree)
    mds = []
    for rel in sorted({p for p, s in status.items() if s in "AMR"} | (worktree - gone)):
        if not rel.lower().endswith((".md", ".markdown")):
            continue
        if rel in worktree:
            try:
                new = io.open(os.path.join(root, rel), encoding="utf-8", errors="replace").read()
            except Exception:
                continue
        else:
            new = _git(root, ["show", ":" + rel])
        mds.append((rel, _git(root, ["show", "HEAD:" + old_name.get(rel, rel)]), new))
    return mds, sorted(d for d in deleted if IMG_FILE.search(d)), {d for d in deleted if not IMG_FILE.search(d)}


def replay(root, sha):
    """できあがったコミットを見る（PostToolUse・較正・欠陥版での発火の確認）。"""
    par = sha + "^"
    mds, imgs, gone_md = [], [], set()
    touched = {ln.split("\t")[-1] for ln in _git(root, ["diff", "--name-status", "-M", "-G", r"!\[|<img|\.(png|svg|jpe?g|gif|webp|avif|bmp|PNG|JPG)",
                                                        par, sha, "--", "*.md", "*.markdown"]).splitlines()}
    for ln in _git(root, ["diff", "--name-status", "-M", par, sha]).splitlines():
        f = ln.split("\t")
        if len(f) < 2:
            continue
        if f[0][0] == "D":
            (imgs.append(f[1]) if IMG_FILE.search(f[1]) else gone_md.add(f[1]))
        elif f[-1] in touched and f[-1].lower().endswith((".md", ".markdown")):
            mds.append((f[-1], _git(root, ["show", "%s:%s" % (par, f[1])]), _git(root, ["show", "%s:%s" % (sha, f[-1])])))
    return findings(root, mds, imgs, rev=par, gone_md=gone_md, new_rev=sha) if mds or imgs else []


def _vars(cmd):
    """同じコマンドの中で代入した変数を展開する（リポの場所を変数で渡す形を見落とさないため。2026-12-28 の実機の試験で両層とも見逃した）。"""
    vals = {}
    for m in re.finditer(r"(?:^|[;&|\n(]|\bexport)\s*\$?([A-Za-z_]\w*)\s*=\s*(\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|()]+)", cmd):
        v = m.group(2)
        v = v[1:-1] if v[0] in "\"'" else v
        if "$(" not in v and "`" not in v:
            vals[m.group(1)] = re.sub(r"\$\{?(\w+)\}?", lambda x: vals.get(x.group(1), x.group(0)), v)
    return re.sub(r"\$(?:\{(\w+)\}|(\w+))", lambda x: vals.get(x.group(1) or x.group(2), x.group(0)), cmd)


def _dir():
    d = os.path.join(os.path.expanduser("~"), ".claude", "state", NAME)
    os.makedirs(d, exist_ok=True)
    return d


def _log(ev):
    try:
        ev["ts"] = datetime.now(timezone.utc).isoformat()
        with io.open(os.path.join(_dir(), "firing_log.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _names(found):
    return sorted({b for _, bs in found for b in bs})


def _message(head, found, why, tail):
    return ("⛔【" + head + "（figure_drop_guard）】依頼者の承認なしに、作った図を文書から減らしている。\n"
            + "".join("  - %s\n" % f for f, _ in found[:10])
            + "理由: %s。\n" % why
            + "依頼者の発言に無い理由（AI が作った規則・計画・枚数の目安・見た目の好み）で図を消さない"
              "（2026-12-09 に AI の規則「図は1記事2枚まで」で nt-538・nt-102 の図を消し、依頼者に「何勝手につくってんだ」と言われた）。\n"
            + tail +
            "承認の取り方: 理由を書いたうえで、回答の最後の質問を「%s を消してよいですか？」にして返事をもらってから、"
            "コミットメッセージに `Figure-Drop-Ok: 「返事の逐語」` を書く。依頼者が既に図を消すよう言っているなら、その発言を引用する。\n"
            "ワーカー（claude -p・サブエージェント）は図を残し、消したい理由を親への報告に書く。\n" % "・".join(_names(found)))


def on_commit(payload):
    import topic_split_guard as T
    cmd = _vars((payload.get("tool_input") or {}).get("command") or "")
    for m in T._COMMIT.finditer(cmd):
        cwd = T.effective_cwd(cmd, m.start(), payload.get("cwd") or os.getcwd())
        root = T._root_for(m, cwd)
        if not root:
            continue
        mds, imgs, gone_md = collect(root, cmd, m, cwd)
        other = "MERGE_HEAD" if _git(root, ["rev-parse", "-q", "--verify", "MERGE_HEAD"]).strip() else None
        found = findings(root, mds, imgs, gone_md=gone_md, other=other)
        if not found:
            continue
        text = cmd[m.start():]
        fm = T._MSGFILE.search(text)
        if fm:
            try:
                text += "\n" + io.open(T._abspath(cwd, fm.group(1)), encoding="utf-8", errors="replace").read()
            except Exception:
                pass
        ok, why = approved(text, payload.get("transcript_path"), _names(found), bool(payload.get("agent_id")), _repo(root))
        _log({"event": "pre", "session_id": payload.get("session_id"), "root": root,
              "found": [f for f, _ in found[:10]], "approved": ok, "why": why})
        if not ok:
            sys.stderr.write(_message("図を消すコミット", found, why, "図を戻してコミットする。\n"))
            return 2
    return 0


def after(payload):
    """この30分に、この作業ツリーでできたコミット（最大60本）のうち、まだ見ていないものを見直す。"""
    import topic_split_guard as T
    cmd = _vars((payload.get("tool_input") or {}).get("command") or "")
    ms = list(re.finditer(T._GIT_PREFIX + r"(?:commit|push|ci|revert|cherry-pick)\b", cmd))
    if not ms:
        return 0
    seen_path = os.path.join(_dir(), "seen.txt")
    try:
        seen = set(io.open(seen_path, encoding="utf-8").read().split()[-4000:])
    except Exception:
        seen = set()
    bad = []
    for root in {T._root_for(m, T.effective_cwd(cmd, m.start(), payload.get("cwd") or os.getcwd())) for m in ms} - {None}:
        for ln in _git(root, ["log", "-g", "-n", "60", "--date=unix", "--format=%H%x09%gd%x09%gs"]).splitlines():
            sha, when, what = (ln.split("\t") + ["", ""])[:3]
            t = re.search(r"@\{(\d+)", when)
            if (not re.match(r"commit(?! \(merge\))|revert|cherry-pick", what) or not t
                    or time.time() - int(t.group(1)) > 1800 or sha in seen):
                continue
            seen.add(sha)
            with io.open(seen_path, "a", encoding="utf-8") as f:
                f.write(sha + "\n")
            found = replay(root, sha)
            if not found:
                continue
            ok, why = approved(_git(root, ["log", "-1", "--format=%B", sha]), payload.get("transcript_path"),
                               _names(found), bool(payload.get("agent_id")), _repo(root))
            _log({"event": "post", "session_id": payload.get("session_id"), "root": root, "sha": sha,
                  "found": [f for f, _ in found[:10]], "approved": ok, "why": why})
            if not ok:
                bad.append((sha, found, why))
    if not bad:
        return 0
    for sha, found, why in bad:
        sys.stderr.write(_message("図を消したコミット %s" % sha[:8], found, why,
                                  "このコミットはもうできている。消えた図を `git show %s^:<パス>` から戻す新しいコミットを作る"
                                  "（自分のコミットでなければ、戻さずに最終回答で依頼者に知らせる）。\n" % sha[:8]))
    return 2


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "--replay":
        r = replay(sys.argv[2], sys.argv[3])
        print("\n".join(f for f, _ in r) if r else "（発火しない）")
        return 1 if r else 0
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if not isinstance(payload, dict) or payload.get("tool_name") not in ("Bash", "PowerShell"):
        return 0
    try:
        return after(payload) if payload.get("hook_event_name") == "PostToolUse" else on_commit(payload)
    except Exception as e:
        _log({"event": "error", "error": repr(e)[:300]})
        return 0                      # 検査の故障で作業を止めない（故障は firing_log に残す）


if __name__ == "__main__":
    sys.exit(main())
