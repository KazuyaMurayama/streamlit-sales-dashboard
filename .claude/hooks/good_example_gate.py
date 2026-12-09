# -*- coding: utf-8 -*-
"""依頼者の良い例の受理ゲート（PreToolUse: Bash/PowerShell の git commit ＋ Stop）

WHY (2026-12-07, Soulful-Content nt-102)
----------------------------------------
依頼者は論点の型を良い例として示した（2026-12-04）:
    「〇〇という状況の中、〇〇という課題を解決するための、比較的、簡単で効果的で信頼できる方法は何か」みたいなのが論点でしょう
Claude はこの型を『…夜や、…朝という状況の中、…』と、時を表す語に「という状況」を付けて使い、不自然な論点を書いた。
指摘されると Claude は、原因を自分の当てはめ方ではなく型の文言に置き、つなぎ言葉「という状況の中」を FAIL にする検査と
「型のつなぎ言葉は写さない」という規則を書いた。依頼者:
    「あなたが適用を間違えただけでしょう。私の例（「という状況の中」「という状況で」「という課題の解決のための」など）が
     適切な場面or適切なあてはめ方があるだろ？…つなぎ言葉を使うことがフェイルというのは、ありえません」
    「自分のミスをユーザーの指示が悪かったかのようにするという、あなたのミスを繰り返すなと伝えたはずなのに、なぜ再発してるんですか？
     どうすべきか、もっと有効な再発防止をしろ」
先例 2026-11-21（止める理由を依頼者の意思に作り替えた。delegation_guard）は「止める理由」だけを見ており、
「自分の誤りの原因を依頼者の例に置き、例を検査で禁止する」型は誰も見ていなかった。

INVARIANT
---------
依頼者が良い例・型として示した文言を正しく当てはめた見本文は、自分の検査・規則を必ず通る。
（通らないなら、悪いのは依頼者の例ではなく検査・規則の側）

不採用にした案（2026-12-07）: 回答・規則の文から「依頼者の例を禁止している文」を語の照合で探すフック。
Fable の攻撃で、言い換え・表・箇条書き・コードの文字列で 33通り中32通りがすり抜け、
正当な文（撤回の報告・自分を主語にした原因の文）15件中14件を誤って止めた。語ではなく検査そのものに見本を通す形にした。

HOW
---
リポの .claude/good_examples.json（依頼者の逐語の発言・日付・正しく当てはめた見本文・見本を検査に通すコマンド）を正典にする。
1. PreToolUse（git commit）: commit に watch のパス（検査・規則・指示文）が含まれるなら command を実行し、exit≠0 なら commit を止める。
   止めた後に見本を消して通すのは禁止（見本の削除を含む commit は、削除した見本の id を理由に止める）。
2. Stop: この依頼の文に依頼者の良い例（「X」みたいな／のような／私の例（「X」…）など、後ろが否定でないもの）があり、
   それが good_examples.json に無ければ、1回だけ止めて登録を求める（リポに台帳が無ければ作るよう求める）。
   ※ 依頼者の文の「良い例」の見分けは語による一次ふるい。取りこぼした例は台帳に入らず、ゲートも守れない（検査が見ていない項目）。
回答の文の言い方（原因を依頼者に置く書き方そのもの）は機械では見ていない。

較正（実測 2026-12-07）
- commit: Soulful-Content の直近30日の commit 1181 本のうち watch のパスを含むのは 128 本（10.8%）。1回の見本の検査は約0.5秒。
  台帳の見本6文は、当時の欠陥版（7620912c・dda2ceb1）で 6/6 NG、直した版で 0/6 NG。
- Stop: 全リポの直近30日の依頼の文 2113 件のうち、良い例の形（「X」みたいな 等）を含むのは 68 件（3.2%）。
  台帳の無いリポでは、そのターンに検査・規則を触ったときだけ求めるので、実際に止まるのはこの一部。
"""
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_firing
except Exception:  # pragma: no cover
    def _record_firing(*_a, **_k):
        return False

NAME = "good_example_gate"
REG = os.path.join(".claude", "good_examples.json")
STATE_DIR = os.path.join(os.path.expanduser("~"), ".claude", "state", NAME + "_seen")
ADD_RE = re.compile(r"\bgit(?:\.exe)?(?:\s+-C\s+\S+)?\s+add\b")
COMMIT_RE = re.compile(r"\bgit(?:\.exe)?[\s\\]+(?:-[^\s]+[\s\\]+(?:[^\s-][^\s]*[\s\\]+)?|[\w.=-]+=[^\s]*[\s\\]+)*commit\b")
PLACEHOLDER = r"[〇○◯＿_]+|X{2,}|ＸＸ|\.\.\.|…+"
POS_AFTER = re.compile(r"^[」』]?\s*(?:みたいな|みたいに|という形|の形で|が自然|のような|のように|がいい|が良い|でいい|で良い|が適切|が正しい|が論点|にして|にしろ|にせよ|で書|と書け|と書いて|を使え|を使って|を例に)")
POS_BEFORE = re.compile(r"(?:例えば|たとえば|例[:：]|私の例|自分の例|僕の例|この例|次の例|お手本|手本)[^。\n]{0,6}$")
CHECKY = re.compile(r"/scripts/|/rules/|/hooks/|check|lint|gate|guard|rule|_test|test_|selftest|検査|規則", re.I)
NEG_AFTER = re.compile(r"下手|変な|へんな|おかしな|おかし|ダメ|だめ|駄目|使わな|書かな|書くな|使うな|やめ|ではな|じゃな|NG|不自然|いらな|要らな|不要|誤|間違|残さな|消し|削|嫌|(?<!い)いや")


def norm(s):
    s = re.sub(PLACEHOLDER, "\u3000", s or "")
    return re.sub(r"[\s、。，,．.・「」『』（）()]", "", s)


def _balanced(text, i):
    depth, j = 0, i
    while j < len(text):
        if text[j] == "「":
            depth += 1
        elif text[j] == "」":
            depth -= 1
            if depth == 0:
                return text[i + 1:j]
        j += 1
    return text[i + 1:]


def positives_in(text):
    """依頼者の文の中で良い例として示された「X」（4字以上の断片。空欄 〇〇 で区切る）。"""
    out = []
    for m in re.finditer(r"「", text or ""):
        inner = _balanced(text, m.start())
        if not inner or len(inner) > 300 or "「" in inner:
            continue
        end = m.start() + len(inner) + 2
        tail = re.split(r"[。！？\n]", text[end:end + 40])[0]
        if NEG_AFTER.search(tail):
            continue
        k, before = m.start(), text[max(0, m.start() - 40):m.start()]
        while k > 0 and text[k - 1] == "」":
            k = text.rfind("「", 0, k - 1)
            if k < 0:
                break
            before = text[max(0, k - 40):k]
        if POS_AFTER.search(text[end:end + 12]) or POS_BEFORE.search(re.sub(r"[（(]\s*$", "", before)) or re.search(r"(?:例|手本)[（(]\s*$", before):
            out.extend(p for p in (norm(x) for x in re.split(PLACEHOLDER, inner)) if len(p) >= 4)
    return out


def _git(repo, args, timeout=20):
    try:
        r = subprocess.run(["git", "-C", repo] + args, capture_output=True, timeout=timeout)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""
    except Exception:
        return ""


def repo_of(cmd, cwd):
    """コマンドの cd <path> / git -C <path> を優先し、無ければ cwd。git の最上位を返す。"""
    cand = None
    m = re.search(r"git\s+-C\s+(\"[^\"]+\"|'[^']+'|\S+)", cmd) or re.search(r"(?:^|[;&|]\s*)cd\s+(\"[^\"]+\"|'[^']+'|\S+)", cmd)
    if m:
        cand = m.group(1).strip("\"'")
        if re.match(r"^/[a-zA-Z]/", cand):            # Git Bash の /c/... を C:/... に
            cand = cand[1].upper() + ":" + cand[2:]
        if cand.startswith("~"):
            cand = os.path.expanduser(cand)
        if not os.path.isabs(cand):
            cand = os.path.join(cwd or os.getcwd(), cand)
    top = _git(cand or cwd or os.getcwd(), ["rev-parse", "--show-toplevel"]).strip()
    return top or None


def commit_paths(repo, cmd):
    files = set(_git(repo, ["diff", "--cached", "--name-only"]).split())
    m = re.search(r"\s--\s+(.+)$", cmd.split("&&")[-1].split(";")[0] if "commit" in cmd else cmd)
    if m:
        files.update(x.strip("\"'") for x in m.group(1).split())
    if re.search(r"commit\b[^;&|]*\s-(?:a|am|[a-zA-Z]*a[a-zA-Z]*)\b", cmd) or ADD_RE.search(cmd):
        # 同じコマンドの git add は実行前のステージに出ないので、作業ツリーの変更と未追跡も対象にする（2026-12-07 Fable の反証）
        files.update(_git(repo, ["diff", "--name-only"]).split())
        files.update(_git(repo, ["ls-files", "--others", "--exclude-standard"]).split())
    return files


def load_reg(repo):
    p = os.path.join(repo, REG)
    if not os.path.isfile(p):
        return None
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception as e:
        return {"_broken": str(e)}


def deny(reason):
    sys.stdout.buffer.write(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": reason}}, ensure_ascii=True).encode("ascii"))


def pre_commit(ev):
    cmd = (ev.get("tool_input") or {}).get("command") or ""
    if not COMMIT_RE.search(cmd):
        return
    repo = repo_of(cmd, ev.get("cwd"))
    if not repo:
        return
    reg = load_reg(repo)
    if reg is None:
        return
    if "_broken" in reg:
        deny("【良い例の受理ゲート】%s が読めない（%s）。直してから commit する。" % (REG, reg["_broken"]))
        return
    files = commit_paths(repo, cmd)
    watch = reg.get("watch") or []
    if not any(f.replace("\\", "/").startswith(tuple(watch)) or f.replace("\\", "/") == REG.replace("\\", "/") for f in files):
        return
    # 見本を消して通すのを止める: HEAD の台帳にあった見本が今の台帳から消えていれば止める
    old = _git(repo, ["show", "HEAD:" + REG.replace("\\", "/")])
    if old:
        try:
            was = {x for e in json.loads(old).get("examples", []) for x in e.get("exemplars", [])}
            now = {x for e in reg.get("examples", []) for x in e.get("exemplars", [])}
            oldreg = json.loads(old)
            ok_rm = {x for r in reg.get("removed_by_user", []) if (r.get("quote") or "").strip() for x in r.get("exemplars", [])}
            gone = sorted(was - now - ok_rm)
            if gone:
                deny("【良い例の受理ゲート】依頼者の良い例の見本文が台帳から消えている（「%s」ほか %d 件）。"
                     "見本が検査を通らないなら、直すのは検査・規則の側。依頼者がその例をやめると言った場合だけ、"
                     "台帳の removed_by_user に {\"exemplars\": [消す見本], \"quote\": \"依頼者の逐語の発言\"} を足して消す。" % (gone[0][:40], len(gone)))
                return
            # 台帳の設定の書き換えで無効化するのを止める（command の差し替え・watch の縮小・kind の変更。2026-12-07 Fable の反証）
            kinds_old = {e.get("id"): e.get("kind") for e in oldreg.get("examples", [])}
            kinds_now = {e.get("id"): e.get("kind") for e in reg.get("examples", [])}
            changed = []
            if (oldreg.get("command") or "") != (reg.get("command") or ""):
                changed.append("command")
            if not set(reg.get("watch") or []) >= set(oldreg.get("watch") or []):
                changed.append("watch の縮小")
            if any(i in kinds_now and kinds_now[i] != k for i, k in kinds_old.items()):
                changed.append("kind")
            q_old = json.dumps(oldreg.get("config_change_by_user"), ensure_ascii=False)
            q_now = json.dumps(reg.get("config_change_by_user"), ensure_ascii=False)
            if changed and (not reg.get("config_change_by_user") or q_now == q_old):
                deny("【良い例の受理ゲート】台帳の %s を変えている。見本を検査に通さなくする変更になりうるので止める。"
                     "依頼者が変更を指示した場合だけ、台帳の config_change_by_user に依頼者の逐語の発言と日付を新しく書いて commit する。" % "・".join(changed))
                return
        except Exception:
            pass
    c = reg.get("command") or ""
    if not c:
        deny("【良い例の受理ゲート】%s に command（見本を検査に通すコマンド）が無い。" % REG)
        return
    try:
        r = subprocess.run(c, shell=True, cwd=repo, capture_output=True, timeout=170,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        out = (r.stdout + r.stderr).decode("utf-8", "replace")
        rc = r.returncode
    except subprocess.TimeoutExpired:
        out, rc = "timeout", 1
    if rc == 0:
        return
    _record_firing(NAME, ev)
    ng = [l for l in out.splitlines() if l.startswith(("NG", "FAIL"))][:5]
    deny("【良い例の受理ゲート】依頼者が良い例として示した文言を正しく当てはめた見本文が、今の検査・規則で通らない（commit を止めた）。\n"
         + "\n".join(ng or out.strip().splitlines()[-5:]) +
         "\n悪いのは依頼者の例ではなく検査・規則の側。誤りの原因は、自分がその例をどの場面に・どの形で当てはめたかにある。"
         "例の文言を禁止・FAIL にせず、不適だった当てはめ方を見る検査に直してから commit する。見本を消して通さない。"
         "（2026-12-07 依頼者「あなたが適用を間違えただけでしょう」「自分のミスをユーザーの指示が悪かったかのようにするという、あなたのミスを繰り返すな」）")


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


def last_prompt(tp):
    size = os.path.getsize(tp)
    with open(tp, "rb") as f:
        f.seek(max(0, size - 8 * 1024 * 1024))
        data = f.read().decode("utf-8", "replace").splitlines()
    prompt, pts, touched = "", "", False
    for line in data:
        if '"user"' not in line and '"assistant"' not in line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if _is_prompt(d):
            prompt = re.sub(r"<system-reminder>.*?</system-reminder>", "", _text(d.get("message")), flags=re.S)
            pts, touched = d.get("timestamp", ""), False
        elif d.get("type") == "assistant" and not d.get("isSidechain"):
            for b in (d.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    inp = b.get("input") or {}
                    tgt = (inp.get("file_path") or "") + " " + (inp.get("command") or "")
                    if b.get("name") in ("Write", "Edit", "MultiEdit") or "git commit" in tgt:
                        if CHECKY.search(tgt.replace("\\", "/")):
                            touched = True
    return prompt, pts, touched


def on_stop(ev):
    if ev.get("stop_hook_active"):
        return
    tp = ev.get("transcript_path") or ""
    if not os.path.isfile(tp):
        return
    prompt, pts, touched = last_prompt(tp)
    pos = positives_in(prompt)
    if not pos:
        return
    repo = repo_of("", ev.get("cwd"))
    reg = load_reg(repo) if repo else None
    if reg is None and not touched:
        return      # 台帳の無いリポで、このターンに検査・規則を触っていなければ求めない（較正: 依頼の文の3.2%が良い例を含む）
    have = norm(json.dumps(reg, ensure_ascii=False)) if reg else ""
    missing = [p for p in pos if p not in have]
    if not missing:
        return
    sid = "".join(ch for ch in (ev.get("session_id") or "x") if ch.isalnum() or ch in "-_")
    key = sid + "_" + hashlib.sha1((pts + "".join(missing)).encode("utf-8", "replace")).hexdigest()[:16]
    os.makedirs(STATE_DIR, exist_ok=True)
    mark = os.path.join(STATE_DIR, key)
    if os.path.exists(mark):
        return
    open(mark, "w").close()
    _record_firing(NAME, ev)
    where = ("%s に" % os.path.join(repo, REG)) if reg is not None else (
        "作業中のリポに %s を作り（command は見本を検査に通すコマンド、watch は検査・規則のパス）、" % REG)
    sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": (
        "【依頼者の良い例を台帳へ（1回のみ）】この依頼の文に依頼者の良い例がある（「%s」）が、良い例の台帳に無い。"
        "%s依頼者の逐語の発言・日付と、その例を正しく当てはめた見本文を2つ以上足せ。"
        "台帳に入った見本は、検査・規則を変える commit のたびに good_example_gate が検査に通し、通らなければ commit を止める"
        "（依頼者の例を自分のミスの原因にして禁止する再発を止めるため。2026-12-07）。"
        "依頼の主題と関係の無い引用なら、そう1文書いて続けてよい。") % ("」「".join(missing[:3]), where)}, ensure_ascii=True).encode("ascii"))


def main():
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    if ev.get("hook_event_name") == "Stop":
        if os.environ.get("CLAUDE_HEADLESS_JOB") != "1":   # 無人の job は依頼の文が無いので Stop だけ外す。commit の検査は外さない
            on_stop(ev)
    elif ev.get("tool_name") in ("Bash", "PowerShell"):
        pre_commit(ev)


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
    _arm_self_deadline()
    try:
        if "--stop" in sys.argv:
            import stop_once
            stop_once.install(NAME)
    except Exception:
        pass
    try:
        main()
    except Exception:
        pass
