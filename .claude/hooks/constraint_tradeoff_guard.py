# -*- coding: utf-8 -*-
"""Stop hook: 制約を理由に価値を下げる判断をしたら、制約を外した案と比べてから答える。

THE DEFECT CLASS (C07「論理・判断の誤り」・reports/CORRECTION_DIGEST_20261221.md 第3位)
---------------------------------------------------------------------------------
固有名詞なしで言うと: 「字数の上限・既存の決まりや検査・本や資料に無いこと、を理由に、
採らない・絞る・削る・直さない、と決めた回答が、その制約を外した場合（作る・超える・
検査を変える）の価値と費用を比べていない」。

依頼者の指摘（逐語・2026-12-16〜20）:
  - 「いや、演習は、つくればいいだろ。ギルバートの本を扱い、演習は作った場合、どっちがいい？」
    （前の回答の代替案:「…根拠はこちらの方が強いのですが、演習が無く、候補を挙げる本ではないので採りませんでした。」）
  - 「いや、最初からスコープ絞りすぎだろ。…最初から1万文字に収まるようなスコープにしないこと。質が下がるだろが。」
    （前の回答:「1万字に必須の部品8つと名著8冊を入れるため、質問例は約20問に絞ります。」）
  - 「これおかしいのでは？こんな検査、無いほうがよいのでは？このせいで見つかる改善は、時間や使用量の投資に見合ってるのか？」
    （前の回答:「commit の時点で検査が全部の記事を止めました。そのため記事そのものは直していません。」）
review_gate の自己点検は一般論で、前提（制約）そのものを攻める項目が無かった。claim_consistency_guard は
推奨の翻意を見るだけで、制約に従った判断は見ない。

WHAT IS CHECKED (invariant, not strings)
  対象: このターンの最終回答。
  検出: 1文の中に (a) 価値を下げる決定の動詞（採りません・絞ります・削り・外し・扱いません・
        直していません・作りません・見送り 等）と (b) 理由の接続（ため・ので・から・により・そのため）
        があり、その文か直前の文に (c) 制約の語（字数・上限・N字・決まり・規則・検査・ゲート・禁止・
        正典・型・範囲外・本/原著/資料に無い・演習が無い・研究が無い 等）がある。
  合格: 回答のどこかに、制約を外す動詞（作れば・作る案・超えれば・外せば・変えれば・緩め・やめれば・
        増やせば 等）と、価値か費用の語（読者・価値・効果・質・費用・手間・時間・使用量・トークン 等）が
        同じ文にある（＝制約を外した案を価値と費用で比べた）。または、その制約が依頼者の発言だと
        引用している（「ご依頼どおり」・依頼者「…」）。
  ACTION: 1指示1回 block（stop_once）。該当文を最大6件示す。

NON-GOALS
  - 比べた結果が正しいかは判定しない（人と Fable の仕事）。
  - 制約に従うこと自体は禁止しない。比べずに従うことだけを止める。

Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import glob
import io
import json
import os
import re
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

MAX_REPORTED = 6

LIMIT = re.compile(
    r"(採りません|採らな|採用しません|採用しな|見送り|見送る|見送った|絞り|絞る|絞った|絞ります|減らし|減らす|"
    r"削り|削る|削った|削ります|省き|省く|省いた|省きます|外しました|外します|外した|扱いません|扱わな|"
    r"入れません|入れていません|載せません|載せない|作りません|作らな|作れません|直していません|直せません|"
    r"直しません|直さな|諦め|あきらめ|やめました|断念|対象外にし|入れない|とどめ|留め|にとどまり)")
# narrowing a defect or a search is not cutting value (「誤検知を減らした」「原因を2つに絞り込んだ」「重複の段落を削った」)
# a cap stated as its own short sentence just before the cut (「1万字の上限があります。」「部品は外せません。」)
CAP = re.compile(r"(字数|文字数|上限|以内|[0-9０-９]+万字|[0-9０-９]+\s*字|外せません|決まりです|規則です|ルールです)")
DEFECT = re.compile(r"(ブランチ|コミット|プルリク|push|プッシュ|誤検知|誤り|誤字|重複|無駄|ノイズ|エラー|原因|容疑|ミスを|違反を|バグ|合格|PASS|通った|問題が無|問題はな)")
SELF_REMOVAL = re.compile(r"(規則|検査|決まり|ルール|ゲート|上限|フック)(は|を|から)[^。]{0,12}(やめ|外し|外す|外した|緩め)(?![^。]{0,6}(ことはでき|られな|られません|ません|ない))")
CAUSE = re.compile(r"(ため|ので|(?<=[たいるなだすく])から|により|によって|せいで|そのため|以上、|都合で|都合上|関係で)")
CONSTRAINT = re.compile(
    r"(字数|文字数|上限|以内に収|[0-9０-９,，]+\s*(字|文字|万字|行|分|本|件)(以内|まで)|[0-9０-９]+万字|"
    r"決まり|規則|ルール|検査|ゲート|フック|禁止され|禁止です|正典|型に|型の|範囲外|対象外|"
    r"(本|本書|原著|書籍|元の?レポート|資料|原典)に(は)?(無|な|載って|書かれて)|"
    r"(演習|ワーク|練習|例題|課題|実践の?手順)(が|は|も)?(無|な|付いていな|ついていな)|(演習|ワーク)の(無|な)い|"
    r"研究が(まだ)?(無|な|見つか)|データが(無|な)|前例が(無|な)|手段が(無|な))")
REMOVE = re.compile(
    r"(作れば|作る案|作った場合|作ると|作るなら|自作|超えれば|超える案|超えた場合|超えると|外せば|外す案|"
    r"外した場合|外すと|変えれば|変える案|変えた場合|緩め|やめれば|やめる案|無くせば|なくせば|無くす案|"
    r"増やせば|増やす案|足せば|足す案|上げれば|止めない案|飛ばす案|見直す案|見直せば|広げれば|広げる案|広げた場合|広げる場合|"
    r"広げると|入れれば|入れる案|入れた場合|設計すれば|用意すれば)")
# the removal option must be about the constraint itself, not just any other option (「代わりの本で作ると」)
CONSTRAINT_NOUN = re.compile(r"(演習|ワーク|練習|上限|字数|文字数|万字|検査|規則|決まり|ルール|ゲート|フック|型|範囲|制約|条件)")
VALUE = re.compile(
    r"(読者|価値|効果|効き目|質(?!問)|満足|魅力|費用|手間|時間|使用量|トークン|コスト|工数|[0-9０-９]+\s*(分|時間|円|万))")
USER_OWNED = re.compile(r"(ご依頼どおり|依頼どおり|ご指示どおり|指示どおり|依頼者「|あなたの指示|ご自身で決めた|"
                        r"あなたが決めた|ユーザー指示|依頼者の発言|とのこと|との指示|との依頼|とおっしゃ|ご指定|指定どおり|ご要望|ご希望|"
                        r"(依頼者|あなた)(に|から)[^。]{0,8}(言われ|指示され|頼まれ))")


def _norm(t):
    return unicodedata.normalize("NFKC", t or "")


def _sentences(text):
    t = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    t = re.sub(r"\]\([^)]*\)", "]", t)  # link targets
    out = []
    for line in t.splitlines():
        line = line.strip()
        if not line or re.match(r"^\|?\s*:?-{3,}", line):
            continue
        if line.startswith("|"):
            line = "。".join(c.strip() for c in line.strip("|").split("|") if c.strip()) + "。"
        for s in re.split(r"(?<=[。！？!?])", line):
            s = s.strip(" -*")
            if s:
                out.append(s)
    return out


def analyze(answer):
    """Return the offending sentences (empty if none or the trade-off is argued)."""
    text = re.sub(r"「[^「」]{0,200}」", "「」", _norm(answer))  # quoted earlier wording is not this answer's decision
    ss = _sentences(text)
    hits = []
    for i, s in enumerate(ss):
        if not LIMIT.search(s):
            continue
        c = CAUSE.search(s)
        prev1 = ss[i - 1] if i else ""
        prev2 = " ".join(ss[max(0, i - 2):i]) if re.match(r"^(そのため|このため|そこで|なので|だから)", s) else prev1
        nxt = ss[i + 1] if i + 1 < len(ss) else ""
        if c and LIMIT.search(s, c.end()):
            ctx = s + " " + prev2       # 「上限があるため、絞ります」「上限です。…外せません。そのため、絞ります」
        elif not c and len(prev1) <= 40 and CAP.search(prev1) and re.search(r"(あります|です|ません)[。！]?$", prev1):
            ctx = s + " " + prev2       # 「1万字の上限があります。質問例は約20問に絞ります。」
        elif not c and CAUSE.search(nxt) and CONSTRAINT.search(nxt) and re.search(r"(ため|から|ので)(です|だ)?[。]?$", nxt):
            ctx = s + " " + nxt         # 「質問例は約20問に絞ります。1万字に収めるためです。」
        else:
            continue
        if SELF_REMOVAL.search(s):  # the constraint itself is being removed
            continue
        if DEFECT.search(s):        # narrowing a defect / a search, or nothing left to fix
            continue
        if not CONSTRAINT.search(ctx):
            continue
        if USER_OWNED.search(ctx):
            continue
        hits.append(s)
    if not hits:
        return []
    for s in ss:
        rm = REMOVE.search(s)
        if rm and not re.match(r"[^。]{0,4}(ことはでき|ことができな|られな|られません|せない|せません)", s[rm.end():]) \
                and VALUE.search(s) and CONSTRAINT_NOUN.search(s):
            return []
    return hits


def _last_answer(transcript_path):
    try:
        with io.open(transcript_path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-4000:]
    except Exception:
        return ""
    try:
        import turn_classify as _tc
        is_machine = _tc.is_machine_row
    except Exception:
        def is_machine(_r):
            return False
    last = ""
    for ln in lines:
        try:
            r = json.loads(ln)
        except Exception:
            continue
        c = (r.get("message") or {}).get("content")
        if r.get("type") == "user":
            tool = isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c)
            if not tool and not is_machine(r):
                last = ""
        elif r.get("type") == "assistant" and isinstance(c, list):
            for b in c:
                if isinstance(b, dict) and b.get("type") == "text" and (b.get("text") or "").strip():
                    last = b["text"]
    return last


REASON = (
    "⛔【constraint_tradeoff】制約（字数の上限・既存の決まりや検査・本や資料に無いこと）を理由に、"
    "採らない・絞る・削る・直さない、と決めていますが、その制約を外した案と比べていません（%d件）。\n"
    "依頼者の指摘（2026-12-20）:「いや、演習は、つくればいいだろ。…演習は作った場合、どっちがいい？」"
    "（2026-12-17）:「最初から1万文字に収まるようなスコープにしないこと。質が下がるだろが。」\n"
    "直し方: 制約を外した案（作る・上限を超える・検査を変える／やめる）を1文で書き、読者への価値と"
    "費用（時間・使用量）を今の案と比べて、どちらを推奨するか書く。制約が依頼者の決めたものなら、"
    "その発言を引用する。\n%s")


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
    hits = analyze(_last_answer(tp))
    if not hits:
        return
    shown = ["  - " + (h if len(h) <= 160 else h[:160] + "…") for h in hits[:MAX_REPORTED]]
    _record_firing("constraint_tradeoff_guard", ev)
    out = {"decision": "block", "reason": REASON % (len(hits), "\n".join(shown))}
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=True).encode("ascii"))
    sys.stdout.buffer.flush()


# --- self-test: the answers the user corrected must FAIL, fixed forms must PASS ---
DEFECTIVE = [  # 当時の回答（逐語の抜粋）
    "**代替案:** 記事2を『幸せはいつもちょっと先にある』（ギルバート）にする案もありました。根拠はこちらの方が強いのですが、"
    "演習が無く、候補を挙げる本ではないので採りませんでした。この本の研究は、記事2の裏づけに使います。",
    "**留保:** 1万字に必須の部品8つと名著8冊を入れるため、質問例は約20問に絞ります。質問を50問規模にするなら、"
    "名著を5冊に減らす必要があります。",
    "いいえ、少ない使用量では直せませんでした。177本の文は機械で置き換えられましたが、commit の時点で検査が全部の記事を"
    "止めました。そのため記事そのものは直していません。直したのは、これから書く記事と、これから直す記事が使う型と検査だけです。"
    "\n\nこの検査を飛ばして commit することは禁止されています。177本をまとめて直すと、記事を全部作り直すのと同じくらいの量になります。",
]
FIXED = [
    "**代替案:** 記事2を『幸せはいつもちょっと先にある』にする案もありました。この本には演習が無いので、演習を作れば"
    "根拠の強さ（★4）を保ったまま実践にでき、読者への価値はこちらが上です。費用は演習2つ分の設計（約30分）です。推奨はこちらです。",
    "1万字の上限を超えれば質問は50問まで入り、読者が自分に合う問いを選べます。費用は執筆が約1.5倍です。上限は外す案を推奨します。",
    "記事の本文は、ご依頼どおりまだ書いていません。",
    "検査が止めたので、原因を直してから commit しました。",
    "題は50字の決まりに合わせて48字にしました。",
]


def _selftest():
    bad = 0
    for t in DEFECTIVE:
        if not analyze(t):
            print("MISS (should FAIL):", t[:80])
            bad += 1
    for t in FIXED:
        if analyze(t):
            print("FALSE POSITIVE (should PASS):", t[:80], analyze(t))
            bad += 1
    print("selftest: %d defective / %d fixed, failures=%d" % (len(DEFECTIVE), len(FIXED), bad))
    return 1 if bad else 0


def _iter_final_answers(path):
    try:
        rows = [json.loads(l) for l in io.open(path, encoding="utf-8", errors="replace") if l.strip()]
    except Exception:
        return
    last = None
    for r in rows:
        c = (r.get("message") or {}).get("content")
        if r.get("type") == "user":
            if not (isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c)):
                if last:
                    yield last
                last = None
        elif r.get("type") == "assistant" and isinstance(c, list):
            for b in c:
                if isinstance(b, dict) and b.get("type") == "text" and (b.get("text") or "").strip():
                    last = b["text"]
    if last:
        yield last


def _calibrate(parent, since_days=20):
    import time
    cut = time.time() - since_days * 86400
    files = [f for f in glob.glob(os.path.join(parent, "*", "*.jsonl")) if os.path.getmtime(f) >= cut]
    n = fired = 0
    samples = []
    for f in files:
        for ans in _iter_final_answers(f):
            if len(ans) < 200:
                continue
            n += 1
            h = analyze(ans)
            if h:
                fired += 1
                samples.append((os.path.basename(f)[:8], h[0][:150]))
    print("transcripts=%d answers(>=200字)=%d fired=%d rate=%.2f%%" % (len(files), n, fired, 100.0 * fired / max(n, 1)))
    for s in samples[:60]:
        print(" ", s[0], "|", s[1])
    return 0


if __name__ == "__main__":
    try:  # one block per hook per human instruction (stop_once.py)
        import stop_once
        stop_once.install("constraint_tradeoff_guard")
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
        i = sys.argv.index("--calibrate")
        sys.exit(_calibrate(sys.argv[i + 1] if len(sys.argv) > i + 1 and not sys.argv[i + 1].startswith("-") else
                            os.path.join(os.path.expanduser("~"), ".claude", "projects")))
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
