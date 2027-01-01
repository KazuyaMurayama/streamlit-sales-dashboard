# -*- coding: utf-8 -*-
"""レポートの「見る場所によって壊れる」箇所を、悪化したターンで止める（Stop）。

WHY（2026-10-05 依頼者指摘・知的生産レポートで2件同時に実測）
  ① 印刷用（PDF・紙）にすると §3 の図が空の枠になった。GitHub の Mermaid 図はブラウザで実行時に
     描かれるため、印刷・PDF 化・note・メールでは描かれない。
  ② 「採点した全51行動の表」の順位（同点は同じ順位: 3,3,3…）と、下の章の見出し番号（4. 5. 6.）が
     食い違った。読み手はどちらが正しいのか分からない。
  依頼者「修正と、すべてのリポで、レポート作成時の再発防止して」。

不変条件（固有の文書名・図の名前ではなく、形で検査する）
  A. 実行時に描かれる図（```mermaid / geojson / topojson / stl）には、同じリポに実在する静的画像
     （.svg/.png/.jpg）を直前に併記する。画像はこのフォルダの render_diagrams.py で作れる
     （python .claude/hooks/render_diagrams.py <file.md>。Mermaid を SVG にして本文へ差し込む）。
  B. 番号の付いた見出し（### 7. 〇〇）と、順位・番号の列を持つ表の行が同じ対象を指すなら、番号を一致させる
     （対象の対応は near_duplicate_guard と同じ表記揺れ照合。見出しが3件以上表に対応した文書だけを見る）。
  例外: 図・表の直前の行に <!-- render-ok: 理由（10字以上） --> / <!-- numbering-ok: 理由 --> を書く。

  C. 番号列（順位・No.・#）が上から増える（減る）表は連番にする。「順位」の列は重複も飛びも違反。
     「#」「No.」の列は同点を同じ番号にして飛ぶ形（1,2,2,4）だけ違反（1,1,2,2 は行のまとまり、2 の次の 4 は
     本文から参照される行 ID のことがある）。
  E. 1ターンで同じフォルダに同じ日付・同じ接頭辞の新しい .md を2本以上作らない（警告）。
  F. 1ターンで1フォルダに日付で始まる名前のファイルを5本以上作るなら、名前の昇順を新しい順にする（警告）。
  G. 表の最小幅（改行できない並びの幅の列ごとの最大＋余白）を印刷時の本文幅 PRINT_WIDTH（595px）以下にする
     （2026-10-20 追加。詳細は G 節）。例外: 表の直前の行に <!-- width-ok: 理由（10字以上） -->。
  H. 折り返されない枠（コードブロック）の中に、本文幅を超える文章の行を置かない（2026-10-29 追加。詳細は H 節）。
     作業台帳（tasks.md 等）も対象（画面でも右が切れるため）。例外: ブロックの直前の行に <!-- width-ok: 理由 -->。
  I. 本を挙げる行（書名の列のセル・本の節の表の『』・本の節の箇条書きと「ラベル: 『…』」の行）に、その本の実物ページ
     （出版社・書店・図書館の書誌）への http リンクを『』の数だけ置く（2026-12-20 追加。詳細は I 節）。
     git commit の直前（--commit-gate）にも同じ検査をする。リンク先の実在・書名の一致は見ない（I 節の「残る穴」）。

止める範囲（2026-10-12 改訂。旧: 「違反の数が HEAD より増えたターンだけ」）:
  比べる相手はターン開始時点の版（ターン内でコミットしても失われない）。止めるのは ①新しい文書 ②違反の数が
  増えた ③このターンで中身が変わった表・図に違反がある。触れていない古い違反は知らせるだけ（形骸化防止）。
  テストの fixture（パスに tests/fixtures/）は見ない。

C05 改訂（2026-10-12, 訂正ダイジェスト C05「表の重複・順序・印刷時の図を成果物全体で機械検査していない」4件）
  クラス: 「読み手の使う順・単位（1表・1文書・新しい順）を崩した成果物を、作ったターンで機械が止めていない」。
  実例ごとの検出（旧版 → 新版。tests/test_c05_report_structure.py、旧版は RRG_HOOK_DIR で当てた）:
    ① deep-research ea33aa2 重複表: 関数は検出するが、ターン内コミットで旧 Stop は知らせるだけ → 新 block
       （near_duplicate_guard の比べる相手を同じく開始時点の版に変更）
    ② 581b50d 「No. ずれ」: 番号 8→8 で増えず旧は知らせるだけ・連番の検査なし → 新 block（触れた表＋連番）
    ③ Soulful-Content aadbcba 2本に分割: 旧は検査なし → 新 警告（E）
    ④ 8669766/7933908 日付名ファイルが古い順: 旧は検査なし → 新 警告（F）
  較正（48リポ・直近30日・各最大50コミット＝2,255コミット。コミット＝ターンの近似）:
    止める 3/2,255（0.13%）＝ 581b50d・ea33aa2・4c4804c の3件とも知的生産レポートの真陽性（旧判定 2件）。
    連番の飛びを全列で数えた初版は 8件で、book_briefs の「#」列（削った主張の行 ID）4件と記事番号 001… の
    飛び1件が灰色→飛びは「順位」列だけにした。E は 2件（運動会カメラの本文＋仕様＝真陽性、NAVAL の作業メモ2本＝灰色）
    で判定不能があるため警告。F は 2件とも狙った実例で警告。日付の列が古い順の表は 3件とも時系列として自然
    （年表・週次の推移・採用日）で不採用。負債（触れたら止める候補）: 画像の無い図 67/2,075、番号の食い違い 13、
    連番崩れ 29、いずれも触れなければ知らせるだけ。
    直近30日の transcript で .md を書いたターン 2,132 のうち 1,064（49.9%）がターン内で git commit していた
    ＝旧判定が半数のターンで「悪化なし」になっていた穴の大きさ。
  Fable 攻撃検証（2026-10-12）で直した点（tests/test_c05_report_structure.py の後半）:
    (1) 時間切れで無言: ファイルごとに git を2〜3回起動し、日付名の新規600本で 74〜94秒（既定 60秒で殺され無出力）。
        → 開始時点の版はリポごとに ls-tree・diff -M・cat-file --batch を各1回（nd.Baseline）、全体に TIME_BUDGET
        （20秒）。超えたら「未検査」を警告と stderr で知らせる。600本の再現で 1.2秒。
    (4) 番号でない行（計・-・16位以下）が1行でもあると列ごと捨てていた → 数として読める行だけで判定、「3位タイ」「=1」は数。
    (5) git mv した古い文書を新規扱いで止めた → diff -M の旧パスの版と比べる。
    (6) 時刻の無い transcript・コミット日付を過去にしたコミットで無言 → 時刻はターン内の最初の行、無ければ直近30分
        （安全側）。開始時点の HEAD は reflog と loose object の更新時刻（環境変数で変えられない）で取る。
    (8) 行をまとめた表（# が 1,1,2,2,3,3）を連番崩れで止めた → # / No. の重複は「同点で飛ぶ形」だけ違反。
  Fable 再検証（2026-10-12）で直した点:
    [高] 開始時点の版と比べるため、ターン内の git pull --rebase --autostash・別セッションのコミット・checkout で
        入った他人の欠陥レポートで止めた（README しか触っていない）→ 止めるのは Claude 自身が書いたファイルだけ
        （transcript の Write/Edit/MultiEdit/NotebookEdit とシェルのコマンドに現れたパス、ターン開始以降に更新した
        未コミットの変更）。それ以外は知らせるだけ。transcript が無ければ何も止めない。
    [中] 上位3＋下位3（1,2,3,49,50,51）の抜粋表、群を削った「#」1,1,2,2,4,4 を止めた → 行数より大きい番号が出る表は
        飛びを見ない（重複だけ）、同じ番号の組が2つ以上ある「#」列は飛びを見ない。
        その代わり、順位の純粋な飛び（1,2,4）は見逃す（行数より大きい番号になるため）。

赤緑: 実物の欠陥版（deep-research 581b50d）で図1件・番号8件を検出、直した版で0件（tests/test_report_render_guard.py）。
攻撃検証（2026-10-05, Fable）: 初版は A 見逃し 14/17・B 見逃し 19/21（同点の多い表で沈黙＝依頼者の元事象そのもの）。
  直した点: 字下げ・4連・引用内のフェンス、コメント/インラインコード内の画像を数えない、空の画像、前の図の画像の流用、
  「1位」「第N位」等の番号の書式、一致率ゲート→順序の一致（8割）ゲート。残る穴: 画像が図の後ろ、参照形式の画像、
  HTML の <table>、章（##）見出しの番号。
較正（2026-10-05, tests/calibrate_report_render_guard.py。48リポ・直近30日・各最大50コミット）:
  止めたコミット 2/2,263（0.09%）＝どちらも狙った実例（知的生産レポート）。HEAD の負債（触っても悪化しなければ
  知らせるだけ）: 画像の無い図 67/2,829本（2.37%）、番号の食い違い 13本（0.46%。freelance-compass の「第1位」見出しと
  表の順位2 など、目視で多くが実際の食い違い）。

Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import html
import io
import json
import os
import re
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_firing
except Exception:  # pragma: no cover
    def _record_firing(*_a, **_k):
        return False
try:
    import near_duplicate_guard as nd
except Exception:  # pragma: no cover
    nd = None

DIAGRAM_LANGS = ("mermaid", "geojson", "topojson", "stl")
IMG = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+\.(?:svg|png|jpe?g|gif|webp))>?(?:\s+\"[^\"]*\")?\s*\)|<img\b[^>]*\bsrc=\"([^\"]+)\"", re.I)
RENDER_OK = re.compile(r"<!--\s*render-ok\s*[:：]\s*(.{10,}?)\s*-->")
NUMBERING_OK = re.compile(r"<!--\s*numbering-ok\s*[:：]\s*(.{10,}?)\s*-->")
_NONWORD = re.compile(r"[\W_]+", re.U)


def _norm(s):
    return _NONWORD.sub("", unicodedata.normalize("NFKC", s).lower())


# ---- A. 実行時に描かれる図 ----
# フェンス: 字下げ0〜3、引用（>）・リストの中、``` か ~~~ の3つ以上。閉じは同じ記号で同じ長さ以上（CommonMark）。
FENCE_OPEN = re.compile(r"^(?:\s*>\s?|\s*(?:[-*+]|\d+[.)])\s+)*\s{0,3}(`{3,}|~{3,})\s*([^\s`]*)")
COMMENT = re.compile(r"<!--.*?-->", re.S)
INLINE_CODE = re.compile(r"`+[^`\n]*`+")


def _code_mask(lines):
    """[(開始行, 終了行, 言語)] と、コードブロックの中の行の集合。"""
    blocks, inside, i, n = [], set(), 0, len(lines)
    while i < n:
        m = FENCE_OPEN.match(lines[i])
        if not m:
            i += 1
            continue
        mark, lang = m.group(1), m.group(2).lower()
        j = i + 1
        while j < n:
            c = FENCE_OPEN.match(lines[j])
            if c and c.group(1)[0] == mark[0] and len(c.group(1)) >= len(mark) and not c.group(2):
                break
            j += 1
        blocks.append((i, min(j, n - 1), lang))
        inside.update(range(i, min(j, n - 1) + 1))
        i = j + 1
    return blocks, inside


def _visible(text):
    """HTML コメントを空白に置き換える（行番号は保つ）。コメントの中の画像・例外印は数えない。"""
    return COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def diagram_violations(text, base_dir, exists=None):
    """[(行番号, 言語)]：静的画像の無い（または画像ファイルが実在しない・空の）図。
    exists: 文書のフォルダからの相対パスを受けて実在を返す関数（較正で過去のコミットを見るため）。"""
    def _exists(p):
        f = os.path.join(base_dir, p)
        return os.path.isfile(f) and os.path.getsize(f) > 0
    exists = exists or _exists
    raw = text.split("\n")
    vis = _visible(text).split("\n")
    blocks, inside = _code_mask(raw)
    out, last_end = [], -1
    for start, end, lang in blocks:
        if lang in DIAGRAM_LANGS:
            # 直前の図の終わりより後ろ・15行以内で、コードブロックの外・コメントの外の行だけを見る
            lo = max(last_end + 1, start - 15)
            prev = [vis[k] for k in range(lo, start) if k not in inside and vis[k].strip()]
            ok = any(RENDER_OK.search(raw[k]) for k in range(lo, start) if k not in inside)
            if not ok:
                for ln in prev:
                    for im in IMG.finditer(INLINE_CODE.sub("", ln)):
                        src = (im.group(1) or im.group(2) or "").strip()
                        if src.startswith(("http://", "https://")):
                            ok = True  # 外部の画像（GitHub の user-attachments 等）
                        elif src and exists(src.split("#")[0].split("?")[0]):
                            ok = True
            if not ok:
                out.append((start + 1, lang))
            last_end = end
    return out


# ---- B. 見出しの番号と表の順位 ----
RANK_HEAD = re.compile(r"順位|ランク|^rank|^no\.?$|^#$|番号|^位$|^№$", re.I)


def _num(cell):
    """「1」「**1**」「1位」「#1」「1.」「①」「第1位」「No.1」→ 1。番号でなければ None。"""
    s = unicodedata.normalize("NFKC", cell).strip().strip("*_ ")
    m = re.fullmatch(r"(?:第|no\.?\s*|#)?(\d{1,3})\s*(?:位|\.|、|\)|）)?(?:\s*[(（][^)）]*[)）])?", s, re.I)
    return int(m.group(1)) if m else None


def _rank_tables(text):
    if nd is None:
        return []
    out = []
    lines = text.split("\n")
    for start, head, rows, _ok, _sig in nd.md_tables(text):
        if not head:
            continue
        col = next((c for c, h in enumerate(head[:2]) if RANK_HEAD.search(_norm_head(h))), None)
        if col is None:
            continue
        if any(NUMBERING_OK.search(lines[x]) for x in range(max(0, start - 4), start - 1)):
            continue
        ranked = []
        for r in rows:
            if len(r) <= col:
                continue
            n = _num(r[col])
            if n is None:
                continue
            others = [c for x, c in enumerate(r[:col + 4]) if x != col]
            key = next((c for c in others if len(_norm(c)) >= 2 and _num(c) is None
                        and not re.fullmatch(r"[\d.,%\s*]+", c)), None)
            if key:
                ranked.append((n, _keys(key)))
        if len(ranked) >= 3:
            out.append((start, ranked))
    return out


def _norm_head(h):
    return unicodedata.normalize("NFKC", h).strip().strip("*_ ").lower()


def _keys(cell):
    ks = nd._cell_keys(cell)
    if not ks:
        v = _norm(re.sub(r"\*", "", cell))
        if len(v) >= 2:
            ks = {v}
    return ks


HEADING_NUM = re.compile(
    r"^#{1,6}\s+\**(?:第\s*(\d{1,3})\s*位|no\.?\s*(\d{1,3})|【(\d{1,3})】|(\d{1,3})\s*位|(\d{1,3})\s*(?:[.．](?!\d)|[:：)）、]))\**\s*[:：]?\s*(.+?)\s*$",
    re.I)


def numbering_violations(text):
    """[(見出しの行番号, 見出しの番号, 表の行番号, 表の順位, 見出し)]。
    見出しの番号が表の順位を表している文書だけを見る＝対応した見出しを番号順に並べたとき、表の順位も
    ほぼ同じ順に並ぶ（順序の一致が8割以上）。章立て・時系列など別の並びで付けた番号は食い違いとみなさない。
    同点を同じ順位にした表（1,1,1,4）と連番の見出し（1,2,3,4）は、並びは一致して番号が食い違う＝違反。"""
    tables = _rank_tables(text)
    if not tables:
        return []
    heads = []
    _blocks, inside = _code_mask(text.split("\n"))
    for i, ln in enumerate(unicodedata.normalize("NFKC", text).split("\n")):
        if i in inside:
            continue
        m = HEADING_NUM.match(ln)
        # 「## 2. 〇〇」は章の番号であることが多い（2026-10-05 較正: 章見出しが表の行に似て誤検知した 4/18 件）。
        # 順位の見出しとして読むのは ### 以下か、「第N位」「N位」の明示があるときだけ。
        if m and not (ln.startswith("###") or m.group(1) or m.group(4)):
            m = None
        if m:
            num = int(next(g for g in m.groups()[:5] if g))
            title = re.sub(r"[｜|].*$", "", m.group(6))
            title = re.sub(r"[（(](やり方|詳細|解説)[）)]\s*$", "", title)
            heads.append((i + 1, num, title, _keys(title)))
    out = []
    for tstart, ranked in tables:
        matched = []
        for hl, hn, title, hk in heads:
            if not hk:
                continue
            scores = sorted(((nd._match_score(hk, rk), rank) for rank, rk in ranked), key=lambda x: -x[0])
            if scores and scores[0][0] > 0 and (len(scores) < 2 or scores[0][0] > scores[1][0]
                                                 or scores[0][1] == scores[1][1]):
                matched.append((hl, hn, scores[0][1], title))
        if len(matched) < 3:
            continue
        pairs = sorted((hn, rank) for _hl, hn, rank, _t in matched)
        conc = tot = 0
        for a in range(len(pairs)):
            for b in range(a + 1, len(pairs)):
                if pairs[a][0] == pairs[b][0]:
                    continue
                tot += 1
                conc += pairs[a][1] <= pairs[b][1]
        if not tot or conc < 0.8 * tot:
            continue
        for hl, hn, rank, title in matched:
            if hn != rank:
                out.append((hl, hn, tstart, rank, title))
    return out


# ---- C. 番号列の連番（2026-10-12 追加） ----
# WHY: 2026-10-05 依頼者「採点した全51行動の表（太字の15行が上位15）の No. ずれ」。表の順位が 1,2,3,3,3,7,…
#   と同点を同じ順位にしていたため、太字の上位15行の最後が「12」になり、見出しの「15.」と食い違った。
#   見出しが無くても、番号列の重複・飛びはそれだけで読み手を迷わせる（「上位15」の15行目がどれか分からない）。
# 不変条件: 1列目か2列目が番号の列（順位・No.・#・ランク）で、値が上から増える（または減る）並びの表は、
#   隣の行との差がちょうど1（重複も飛びもない連番）。値が並び替わっている列（ID）は見ない。
def _seq_num(cell):
    """番号の列のセル → 数。「3位タイ」「=3」「T3」「3（同点）」も 3。「16位以下」「計」「-」は None（その行は飛ばす）。"""
    n = _num(cell)
    if n is not None:
        return n
    s = unicodedata.normalize("NFKC", cell).strip().strip("*_ ")
    m = re.fullmatch(r"(?:[=T]\s*)?(\d{1,3})\s*位?\s*(?:タイ|tie|同率|同点|=)?\s*(?:[(（][^)）]*[)）])?", s, re.I)
    return int(m.group(1)) if m else None


def sequence_violations(text):
    """[(表の行番号, 列名, [(表内の行, 前の値, この値)], 表の crc32)]：番号列の重複・飛び。
    数として読める行だけで判定する（「計」「-」「16位以下」の行は飛ばす。2026-10-12 Fable 攻撃検証: 1行でも
    数でない行があると列ごと捨てていて、合計行のある表で0件だった）。
    「#」「No.」の列で同じ番号が続くのは行のまとまり（1,1,2,2,3,3）なので違反にしない。違反は
    ①「順位」の列の重複・飛び ②どの列でも、同じ番号が k 行続いた後に k だけ飛ぶ形（1,2,2,4＝同点を同じ順位にした並び）。"""
    if nd is None:
        return []
    lines = text.split("\n")
    out = []
    for start, head, rows, _ok, sig in nd.md_tables(text):
        if not head:
            continue
        col = next((c for c, h in enumerate(head[:2]) if SEQ_HEAD.search(_norm_head(h))), None)
        if col is None:
            continue
        if any(NUMBERING_OK.search(lines[x]) for x in range(max(0, start - 4), start - 1)):
            continue
        cells = [(k + 1, r[col]) for k, r in enumerate(rows) if len(r) > col and r[col].strip()]
        nums = [(k, _seq_num(c)) for k, c in cells]
        nums = [(k, v) for k, v in nums if v is not None]
        if len(nums) < 3 or len(nums) < 0.5 * len(cells):
            continue  # 大半が番号でない列（「1-2」「A」）は連番の列とみなさない
        vals = [v for _k, v in nums]
        up = all(b >= a for a, b in zip(vals, vals[1:]))
        down = all(b <= a for a, b in zip(vals, vals[1:]))
        if not (up or down) or vals[0] == vals[-1]:
            continue  # 並び替えた表の ID 列・全部同じ値の列は見ない
        # 飛び（2 の次が 4）だけを数えるのは「順位」の列だけ。「#」「No.」は行の ID として本文から参照され（「1・6・9行」）、
        # 削った行の番号を詰めないのが正しいことがある（2026-10-12 較正: book_briefs の # 列・記事番号 001… の飛び 5件は灰色）。
        rank_col = bool(RANK_ONLY.search(_norm_head(head[col])))
        # 上位N＋下位N の抜粋表（1,2,3,49,50,51）は、行数より大きい番号が出る＝間を省いた表なので飛びは見ない（重複だけ）。
        excerpt = max(vals) > len(nums) and min(vals) >= 1
        # 「#」で同じ番号が2つ以上の組で出る列は行のまとまり（1,1,2,2,4,4＝群を削った）なので、同点で飛ぶ形も見ない。
        grouped = sum(1 for v in set(vals) if vals.count(v) > 1) >= 2
        bad, run = [], 1
        for i in range(1, len(nums)):
            a, b = vals[i - 1], vals[i]
            if b == a:
                run += 1
                if rank_col:
                    bad.append((nums[i][0], a, b))
                continue
            if abs(b - a) != 1 and not excerpt and (rank_col or (not grouped and run > 1 and abs(b - a) == run)):
                bad.append((nums[i][0], a, b))
            run = 1
        if bad:
            out.append((start, head[col].strip("* "), bad, sig))
    return out

SEQ_HEAD = RANK_HEAD
RANK_ONLY = re.compile(r"順位|ランク|^rank|^位$", re.I)


# ---- G. 印刷で右端の列が切れる表（2026-10-20 追加） ----
# WHY: 2026-10-20 依頼者「生きている原稿の一覧の表で、印刷しようとすると『重要メッセージ』の列が途中から欠けて
#   読めません。列幅が広すぎるという間違いを犯しています…今後も起きないように、すべてのリポジトリで」。
#   Soulful-Content の _meta/REVIEW_REQUIRED_FILES_20260918.md は、見出しに &numsp;（改行できない数字幅の空白）を
#   18・13・30 個足して列幅を広げていた。GitHub の表は display:block・max-width:100% で、画面では横スクロールに
#   なるが、印刷では本文幅（GitHub の印刷用表示で 595px）を超えた分が切り取られる。直した版（4・2・14 個）も
#   実描画で最小幅 604px で、まだ切れた（39ad4e4 で 0・0・8 個＝528px）。
# 不変条件: 表の最小幅（列ごとに「改行できない並び」の最大幅＋左右の余白 26px、を足したもの）が PRINT_WIDTH 以下。
#   改行できない並び: 半角空白で区切った英数字の語・URL・&numsp; や &#8288; でつないだ文字列。全角文字の前後は
#   改行できる（ただし 、。」）・ などの前と 「（ の後は不可）。リンクは表示文字列、<br> は改行として数える。
# 推定の誤差（2026-10-20 較正。GitHub の印刷用表示で表を width:1px にした実描画の幅と比べた 18表）:
#   推定/実描画 = 258/259・537/528・188/189・180/171・119/120・216/213・349/354・332/345・284/287（Soulful-Content 9表）、
#   668/618・657/652・616/592・664/668・1156/1124・886/901・933/906・764/770・815/780（5リポの印刷幅超え候補から抽出 9表）。
#   誤差は −3.8%〜+8.1%。推定 616・実描画 592 の誤検出が1件あるので、迷う表は width-ok で理由を書いて通す。
# 自分が書いたファイルの範囲（2026-10-20 Fable 攻撃検証で確かめた残る穴）:
#   ・サブエージェント（Agent ツール）が生成してコミットしたものは transcript に出ないので知らせるだけ。
#   ・スクリプトで生成してまだコミットしていない .md は知らせるだけ（未コミットの変更を数えると、並行する別セッションの
#     書きかけで止めた。2026-10-20 実運用）。Claude がそのターンで git commit すれば止まる。
#   ・HTML の <table>・引用（>）の中の表は数えない。表の中身が1字でも変われば「触れた表」として止める。
# 発火率（2026-10-20, tests/calibrate_report_render_guard.py。48リポ・直近30日・各最大50コミット＝2,266コミット）:
#   G で止めるコミット 58/2,266（2.56%。fixture を除く）。うち作業台帳（tasks.md・FILE_INDEX.md 等。印刷して
#   読むものではない）だけで止まるものが 11件 → WIDTH_SKIP_NAMES で外し 47/2,266（2.07%）。残りは調査レポート・
#   計画書・要レビュー一覧などで、推定は 595px 超え＝実描画でも切れる側（較正の誤差は最大 +8.1%）。
WIDTH_SKIP_NAMES = ("tasks.md", "file_index.md", "index.md", "changelog.md", "claude.md", "agents.md")
PRINT_WIDTH = float(os.environ.get("REPORT_PRINT_WIDTH", "595"))
WIDTH_OK = re.compile(r"<!--\s*width-ok\s*[:：]\s*(.{10,}?)\s*-->")
_W_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_W_BR = re.compile(r"<br\s*/?>", re.I)
_W_TAG = re.compile(r"</?(?:br|b|i|u|s|em|strong|code|kbd|sub|sup|span|a|img|details|summary|small|mark|del|ins|p|div)\b[^<>]*>", re.I)
_W_AUTOLINK = re.compile(r"<((?:https?|ftp|mailto):[^<>\s]+)>", re.I)
_W_GLUE = "\u2060\u2007\xa0\u202f\ufeff"  # 語結合子・数字幅の空白・改行しない空白（前後で改行させない）
_W_NO_START = "、。」』）】，．・！？"  # この文字の前では改行しない（行頭禁則）
_W_NO_END = "「『（【"  # この文字の後では改行しない（行末禁則）


def _char_w(ch, bold=False):
    """GitHub の表のセル（16px）での1文字の幅の近似（px）。"""
    if ch in ("\u2060", "\u200b", "\ufeff"):
        return 0.0
    if ch == "\u2007":
        return 8.9
    if ch in ("\xa0", "\u202f"):
        return 4.4
    if ch in ("\u2002", "\u2003"):  # &ensp; / &emsp;（2026-10-20 Fable 実測: 100個並べて折れない）
        return 8.0 if ch == "\u2002" else 16.0
    if ch == "\xad":
        return 0.0
    if unicodedata.east_asian_width(ch) == "H":  # 半角カナ
        return 8.0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 16.0
    w = 8.8 if ch.isdigit() else 9.6 if ch.isupper() else 8.2 if ch.isalpha() else 5.0
    return w * (1.06 if bold else 1.0)


def _wide_ch(ch):
    return unicodedata.east_asian_width(ch) in ("W", "F", "H")  # 前後で改行できる文字（全角・半角カナ）


def _unbreakable_runs(cell):
    """セルの中の改行できない並びのリスト。"""
    out = []
    for line in _W_BR.split(cell):
        s = _W_LINK.sub(lambda m: m.group(1), line)
        s = _W_AUTOLINK.sub(lambda m: m.group(1), s)
        s = _W_TAG.sub("", s).replace("**", "").replace("__", "").replace("`", "")
        s = html.unescape(s)
        cur, prev = "", ""
        for i, ch in enumerate(s):
            if ch in (" ", "\t", "\u3000"):
                out.append(cur)
                cur, prev = "", ch
                continue
            if (cur and prev not in _W_GLUE and ch not in _W_GLUE and (_wide_ch(ch) or _wide_ch(prev))
                    and ch not in _W_NO_START and prev not in _W_NO_END):
                out.append(cur)
                cur = ""
            cur += ch
            if ch in "-\u2013\u2014\xad" and i + 1 < len(s):  # ハイフン・ダッシュ・ソフトハイフンの後は改行できる
                out.append(cur)
                cur = ""
            prev = ch
        out.append(cur)
    return [x for x in out if x]


def _show(run):
    """メッセージ用: 不可視の文字を書いたときの形（&numsp;×N 等）に戻す。"""
    run = run.replace("\u2060", "").replace("\ufeff", "").replace("\xad", "")
    for ch, name in (("\u2007", "&numsp;"), ("\xa0", "&nbsp;"), ("\u202f", "&#8239;"), ("\u2002", "&ensp;"),
                     ("\u2003", "&emsp;")):
        run = re.sub(re.escape(ch) + "+", lambda m: "%s×%d" % (name, len(m.group(0))), run)
    return run


def table_min_width(head, rows):
    """(表の最小幅の推定 px, [(列名, 列の最小幅, その列で一番長い改行できない並び)])。"""
    ncol = max([len(head)] + [len(r) for r in rows])
    cols = [(0.0, "")] * ncol
    for bold, row in [(True, head)] + [(False, r) for r in rows]:
        for c, cell in enumerate(row[:ncol]):
            for run in _unbreakable_runs(cell):
                w = sum(_char_w(ch, bold) for ch in run)
                if w > cols[c][0]:
                    cols[c] = (w, run)
    total = sum(w for w, _r in cols) + 26 * ncol + (ncol + 1)  # 左右の余白 13px×2 と罫線 1px
    names = [html.unescape(_W_TAG.sub("", h)).replace("\u2060", "").replace("\u2007", "").strip("* ") for h in head]
    names += [""] * (ncol - len(names))
    return total, [(names[c], w + 26, _show(r)) for c, (w, r) in enumerate(cols)]


def wide_tables(text):
    """[(表の行番号, 最小幅の推定, [(列名, 列幅, 並び)…幅の広い順], 表の crc32)]：印刷幅を超える表。"""
    if nd is None:
        return []
    lines = text.split("\n")
    out = []
    for start, head, rows, _ok, sig in nd.md_tables(text):
        if not head:
            continue
        if any(WIDTH_OK.search(lines[x]) for x in range(max(0, start - 4), start - 1)):
            continue
        total, cols = table_min_width(head, rows)
        if total > PRINT_WIDTH:
            out.append((start, total, sorted(cols, key=lambda x: -x[1]), sig))
    return out


# ---- H. 折り返されないコードブロックの中の文章（2026-10-29 追加） ----
# WHY: 2026-10-29 依頼者「添付のように途切れてるのって直せないですか？改行はしないで、最大の横幅が1ページ内に
#   収まるようにしてほしい…再発防止もすべてのリポジトリで。途切れないようにするルールのはず」。Claude が
#   Soulful-Content tasks.md（6fce8f1）に、note に貼る紹介文（日本語の段落）を ```text で囲んで保存した。GitHub の
#   コードブロックは white-space:pre で折り返さず、画面では右が切れて横スクロール、印刷では切り取られる。G（表の幅）は
#   表しか見ず、しかも作業台帳を外していたので、どちらの道でも止まらなかった。
# 不変条件: コードブロック（図・プログラムの言語を除く）の行のうち、全角を CODE_PROSE_MIN 字以上含む行（＝文章）の表示幅
#   （等幅 13.6px: 全角 13.6px・半角 8.2px・タブ 4 桁＋左右の余白 32px）が PRINT_WIDTH 以下。
#   半角だけの行（コマンド・URL・コード）は数えない: 改行すると意味が変わり、横スクロールで読むのが普通のため。
#   直し方: 文章は ``` で囲まず通常の段落にする（画面幅で折り返す）。行内の改行を保つなら行末に \ を付ける。
# 較正（2026-10-29, tests/calibrate_report_render_guard.py。48リポ・直近30日・各最大50コミット＝2,280コミット）:
#   H で止めるコミット 31/2,280（1.36%）。中身は note の紹介文（元事象）・LLM に渡すプロンプト・記入欄の様式・
#   日本語名の tree・枠線の図で、どれも GitHub で右が切れる側（目視）。HEAD の負債（触れなければ知らせるだけ）は
#   348/2,520 本（13.8%）。赤緑: tests/test_h_code_width.py は旧版（H なし）で 6 FAIL・新版で 0 FAIL。
# 推定の誤差（2026-11-02 実描画で較正。C08 撤回・再設計の宿題「推定だけで実測していない」）:
#   48リポの .md のコードブロックから文章の行（推定 300〜1,100px）を無作為に 300 行抜き、headless Chromium
#   （ms-playwright chromium-1243・Windows）で GitHub と同じ pre の CSS（ui-monospace…Consolas・85%＝13.6px・
#   左右 16px）に描いて幅を測った。推定/実描画 = 最小 0.979・中央 1.034・95% 点 1.072・最大 1.084。
#   最小二乗の当てはめ: 全角 13.61px（推定 13.6 と一致）・半角 7.49px（Consolas。推定 8.2 は macOS の SF Mono
#   13.6×0.6＝8.16 に合わせた値で、Windows では 9% 広め）。595px での判定の食い違い: 推定は超え・実描画は収まる
#   12/300 行、推定は収まる・実描画は超える 0/300 行（見逃しなし）。
#   判断: 元事象（2026-10-29）は推定の誤差ではなく「コードブロックを見る検査が無かった」ことが原因だったので、
#   推定式は据え置く（半角を 7.49 に下げると macOS・Linux の閲覧で見逃す側に倒れる）。Stop/PostToolUse での実描画は
#   Chromium の起動に 1〜3 秒かかり Web 版には Chromium が無いため入れない。推定 595〜645px（＋8.4% 以内）は
#   Windows の実描画では収まることがある、と知った上で直すかブロック直前の <!-- width-ok: 理由 --> で通す。
#   再測定: scratchpad の cal_h.py 相当（行を抜く→pre に描く→getBoundingClientRect().width と推定を比べる）。
CODE_PAD = 32.0
# プログラムの言語のブロックは数えない（2026-10-29 較正: BTC_backtest の python の日本語コメント行。直すと
#   コードの書き方の問題になり、文章を枠に入れた問題ではない）。図のソースを畳んだ ```mermaid-src 等も数えない
#   （render_diagrams.py が <details> に畳む形。画像が別にある）。数えるのは言語なし・text・markdown・未知の言語。
CODE_LANGS = frozenset((
    "python py python3 ipython pycon bash sh shell zsh console shell-session powershell ps1 pwsh bat cmd batch "
    "javascript js jsx typescript ts tsx json jsonc json5 yaml yml toml ini cfg conf xml html css scss sql "
    "r go rust rs java kotlin swift c cpp c++ cs csharp ruby rb php perl lua dockerfile makefile diff patch "
    "regex graphql vba vb gas apps-script dax m excel latex tex math").split())
# 全角（と半角カナ）が何字あれば文章の行とみなすか。初版の 10 は、英単語・パス混じりの日本語の技術文（全角9字・
#   推定 1,611px）を見逃した（2026-10-29 Fable 攻撃検証）→ 3。
CODE_PROSE_MIN = int(os.environ.get("REPORT_CODE_PROSE_MIN", "3"))


def _code_char_w(ch):
    """GitHub のコードブロック（等幅 13.6px）での1文字の幅（px）。"""
    if ch in ("⁠", "​", "﻿", "\xad"):
        return 0.0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 13.6
    return 8.2


_LIST_ITEM = re.compile(r"^\s{0,3}(?:[-*+]|\d+[.)])\s")
_PRE_OPEN = re.compile(r"<pre\b", re.I)
_PRE_CLOSE = re.compile(r"</pre\s*>", re.I)


def _lang_key(lang):
    """```python:main.py・```{r}・```js,linenos のような書き方から言語名だけを取る（2026-10-29 Fable 攻撃検証）。"""
    return re.split(r"[:{},\s]", lang.strip("{}") + " ")[0]


def _code_blocks(text):
    """[(開始行 0 始まり, 中身の行のリスト, 指紋, 全行)]。図の言語は除く（描画されるので枠にならない）。
    フェンス（``` ~~~）に加えて、字下げ4つのコードブロックと <pre> も数える（どちらも折り返さない。
    2026-10-29 Fable 攻撃検証で見逃し）。"""
    lines = _visible(text).split("\n")
    blocks, inside = _code_mask(lines)
    out = []
    for s, e, lang in blocks:
        key = _lang_key(lang)
        if key in DIAGRAM_LANGS or key.split("-")[0] in DIAGRAM_LANGS:
            continue
        body = lines[s + 1:e] if e > s and FENCE_OPEN.match(lines[e]) else lines[s + 1:e + 1]
        out.append((s, body, "code:" + "\n".join(x.rstrip() for x in body), lines, key in CODE_LANGS))
    n, i = len(lines), 0
    while i < n:
        ln = lines[i]
        if i in inside:
            i += 1
            continue
        if _PRE_OPEN.search(ln):
            j = i
            while j < n and not _PRE_CLOSE.search(lines[j]):
                j += 1
            body = lines[i:min(j, n - 1) + 1]
            out.append((max(i - 1, 0), body, "pre:" + "\n".join(x.rstrip() for x in body), lines, False))
            i = j + 1
            continue
        exp = ln.expandtabs(4)
        if ln.strip() and len(exp) - len(exp.lstrip(" ")) >= 4 and (i == 0 or not lines[i - 1].strip()):
            prev = next((lines[k] for k in range(i - 1, -1, -1) if lines[k].strip()), "")
            pexp = prev.expandtabs(4)
            if not _LIST_ITEM.match(prev) and len(pexp) - len(pexp.lstrip(" ")) < 4:
                j = i
                while j + 1 < n and j + 1 not in inside and (
                        not lines[j + 1].strip() or lines[j + 1].expandtabs(4).startswith("    ")):
                    j += 1
                while j > i and not lines[j].strip():
                    j -= 1
                body = lines[i:j + 1]
                out.append((i - 1, body, "indent:" + "\n".join(x.rstrip() for x in body), lines, False))
                i = j + 1
                continue
        i += 1
    return out


def wide_code_blocks(text):
    """[(行, 最大幅px, [("コードブロック", 幅, 最長行)], 指紋, "code", 幅を超えた行数)]。"""
    out, raw = [], text.split("\n")  # 例外印はコメントなので、コメントを消す前の行で探す
    for s, body, sig, _lines, is_code in _code_blocks(text):
        if any(WIDTH_OK.search(raw[x]) for x in range(max(0, s - 4), s)):  # G と同じく4行前まで
            continue
        over, worst = 0, None
        for k, ln in enumerate(body):
            wide_n = sum(1 for c in ln if unicodedata.east_asian_width(c) in ("W", "F", "H"))
            if wide_n < CODE_PROSE_MIN:
                continue
            # プログラムの言語のブロックは、行の文字（空白以外）の半分以上が全角の行だけを文章とみなす。日本語コメント付きの
            # コード行は数えず、```python で囲んだ文章は数える（2026-10-29 Fable 攻撃検証: 言語名だけで外すと素通し）
            if is_code and wide_n * 2 < len(ln.replace(" ", "").replace("\t", "")):
                continue
            w = sum(_code_char_w(c) for c in ln.expandtabs(4)) + CODE_PAD
            if w > PRINT_WIDTH:
                over += 1
                if worst is None or w > worst[1]:
                    worst = (s + 2 + k, w, ln.strip())
        if worst:
            out.append((worst[0], int(round(worst[1])), [("コードブロック", int(round(worst[1])), worst[2])], sig,
                        "code", over))
    return out


# ---- I. 本を挙げる行に、その本の実物ページへのリンクが無い（2026-12-20 追加・同日 第2版） ----
# WHY: 2026-12-20 依頼者「それから、リンクになってない。このように本がリンクになっていないことは、修正と再発防止をして。」
#   （deep-research 273722e outputs/VISION_LONG_TERM_GOAL_DISCOVERY_20261218.md「## 9. 名著の評価」の表。「書名」列の
#   8セルが「成功するには…（講談社 2015）」の平文で、下の「外した有名書: 『…』／『…』」の行もリンクが無かった）。
# クラス: レポート（.md）で本・書籍を挙げる表の行や一覧の項目に、読者がその本の実物ページ（出版社・書店・図書館の書誌）へ
#   1クリックで行けるリンクが無い。
# 「効くリンク」: [表示](http…)・<http…>・裸の http…・<a href="http…">・定義のある [表示][id]。ただし ①ホストが
#   example.* / localhost / *.test 等でない ②パスかクエリがある（https://出版社/ のトップは不可）③同じ表・同じ一覧で
#   前の行に使った URL でない ④表示文字があるなら書名に掛かる（「夜と霧（[みすず書房](…) 2002）」の出版社だけのリンクは不可）。
#   #見出し へのリンク・[6] のような出典番号・相対パスはリンクに数えない。
# 不変条件（固有の書名・文字列ではなく形で検査する）:
#   I1. 本の表: ①列名に 書名・書籍・図書・本・book 等の語を含む（括弧の中は見ない。「書名（出版社・年）」「著者・書名」
#       「推薦図書」「Books」も入る）、②著者・出版社・訳者・author・publisher の列がある表（列名に関係なく本の一覧）、
#       ③本の節でタイトル・題名・作品・名称・title の列。その書名の列のセルに、書名の数（『』か ／ で区切った数）だけの
#       効くリンクが無い行。同じ行の「リンク・URL・書誌・購入」列に効くリンクがあればよい。出典の節の中でも見る。
#   I2. 本の節の表で、書名の列が無いのに『…』を含む行に、『…』の数だけの効くリンクが無い行。
#   I3. 本を挙げる行（表以外）: ①箇条書きか「ラベル: 」の段落で先頭60字以内に『…』（その前に「。」が無い）、②本の節の
#       箇条書きで先頭が **太字** か「…」の句で、同じ行に年・出版社・著/訳/編がある、③本の節の「…書…: A（…）／B（…）」の
#       段落（『』なし）、④本の節の ### 以下の見出しで（著者・出版社・年）を持つもの（見出しか次の段落にリンク）、
#       ⑤箇条書きで先頭が *英語の題* で年がある。書名の数だけの効くリンクが無い行。
#   本の節: 見出し（H1 も含む。太字だけの段落 **…** も見出しとして扱う）に 名著・良書・書籍・図書・読書・読み物・入門書・
#     古典・一冊・ブックリスト・〜本・Reading・Books 等を含む節とその下位の節（「見本」「図書館」は除く）。
#   出典の節: H2 以下の見出しの全体が 出典・参考文献・注・References 等の語だけ（「名著の評価（出典つき）」は出典の節でない。
#     H1 は数えない）。出典の節では I1 だけを見る（学術文献の書式で DOI・URL を別に持つため、一覧の行は見ない）。
#   『…』の数は括弧（）と「」の外のものだけ数える（「邦訳『…』」の別名・引用の中の二重かぎ括弧は本でない）。
#   例外: 対象の表・行の直前の行（空行1つまで）に <!-- booklink-ok: 「依頼者の発言の引用」 --> を書いたときだけ、その1表・
#     1行を見ない（引用の無い理由・節や文書の単位の印は効かない。2026-12-20 Fable 攻撃検証: H1 直後の1行で全部通った）。
#   置き場: リポ直下の _reference・benchmark・raw・transcripts・fixtures・vendor の下（他人の文章の写し）は見ない。
#     outputs/raw/ のような下位のフォルダは見る。
# 止める場所: Stop（このターンで自分が書いた文書の、ターン開始時点の版に無い行）と、git commit の直前（--commit-gate。
#   commit するリポの作業ツリーの .md（変更・未追跡・ステージした版）の、HEAD の版に無い行。書いた人が誰でも効く）。
# 第3版（2026-12-20 Fable 再検証）: 飾りの無い一覧「1. 題（著者、出版社 年）」・【題】・「**題** — 著者」・本の節の地の文の
#   『題』（出版社 年）、2行以上が「題（出版社 年）」の形の列（見出し・列名に関係なく）も本とみなす。リンク先は検索結果・
#   短縮 URL・トップページ・Wikipedia・GitHub 等を認めず、リンクの文字は書名の半分以上を覆う。booklink-ok の引用は
#   transcript の依頼者の発言（サブエージェントなら親のセッション）に実在する文字列だけ効く。
# 較正・攻撃検証の記録は CHANGELOG 2026-12-20 と tests/test_booklink.py。
# 残る穴: リンク先が本のページか・実在するか・書名と一致するかは見ない（書誌 API は 2026-12-20 に国立国会図書館
#   OpenSearch・Google Books とも初回の問い合わせで 429）。散文の地の文で挙げる書名、本の節の外で年・出版社の無い
#   「まず『…』を読む」の項目は見ない。
BOOK_HEAD = re.compile(
    r"名著|良書|書籍|図書(?!館)|読書|読み物|入門書|古典|本棚|一冊|文献案内|ブック(?:リスト|ガイド)|(?:必読|推薦|関連|参考|紹介)書"
    r"|(?<![日基資脚根見手標台写正原拠\d０-９一二三四五六七八九十何数])本(?=$|[\s（(）)：:、。・/／!！?？]|の(?:評価|紹介|一覧|リスト|選び方|比較)"
    r"|\d|[一二三四五六七八九十]|[冊選])|\d+\s*冊|\bbooks?\b|reading|bookshelf", re.I)
CITE_WORDS = re.compile(
    r"^(?:出典|出典一覧|出典と注|参考文献|引用文献|文献|文献一覧|文献リスト|脚注|注釈|注|references?|sources?|bibliography|"
    r"citations?|works\s+cited|notes?)$", re.I)
_BK_HNUM = re.compile(r"^(?:§\s*)?(?:付録\s*)?[0-9０-９A-Za-z]+(?:[.\-－][0-9０-９]+)*[.．)）]?\s+|^第\s*\d+\s*[章節]\s*")
TITLE_COL_WORD = re.compile(r"書名|書籍|図書(?!館)|著書|書目|必読書|推薦書|参考書|名著|^本$|本の(?:題名|タイトル|名前)|おすすめ本|推薦本|"
                            r"読む本|一冊|^冊$|\bbooks?\b", re.I)
TITLE_COL_BOOK = re.compile(r"^(?:タイトル|題名|題|作品名?|名称|名前|title|work|文献|資料|古典)$", re.I)
AUTHOR_COL = re.compile(r"著者|作者|編者|訳者|翻訳|出版社|版元|書いた人|筆者|author|publisher|translator", re.I)
# 論文・規格の表（掲載誌・DOI・研究デザインの列がある）は、列名に「書名」等が無ければ本の一覧とみなさない（2026-12-20 第2版の較正）
PAPER_COL = re.compile(r"雑誌|掲載|journal|pmid|doi|研究|デザイン|対象|^n$|n数|効果量|サンプル|会議|venue|規格|標準|"
                       r"被引用|引用数|エビデンス|evidence|^tier$|citations?|cited|ジャーナル|(?<!日)誌|cebm", re.I)  # 第4版の較正: 論文の選別表（被引用・エビデンスレベル）
# 論文・記事を挙げる行（本でない）: 誌名・巻号・DOI
PAPER_LINE = re.compile(r"\b(?:review|journal|proceedings|conference|vol\.|pp\.|doi|arxiv|pmid)\b|誌|論文|学会|紀要", re.I)
# 『書名』の直後が助詞＝文の中で本に触れている（「『種の起源』と同年」「本書『…』は、」）。本を挙げる項目ではない
_BK_PARTICLE = re.compile(r"^(?:は|が|を|に|と|の|で|も|など|へ|や|から|より|という|って|だ|です|では)")
NOT_BOOK_COL = re.compile(r"論文|研究|paper|study|記事|article|動画|video|番組|講座|ツール|tool|製品|商品|アプリ|サイト", re.I)
LINK_COL = re.compile(r"リンク|url|書誌|購入|link|ページ", re.I)
BOOKLINK_OK = re.compile(r"<!--\s*booklink-ok\s*[:：]\s*(.*?)\s*-->")
_BK_QUOTE = re.compile(r"「[^」]{4,}」|“[^”]{4,}”|\"[^\"]{4,}\"")
_BK_TITLE = re.compile(r"『[^』\n]{1,80}』")
_BK_MDLINK = re.compile(r"\[((?:[^\[\]]|\[[^\]]*\])*)\]\(\s*<?([^)\s>]*)>?(?:\s+\"[^\"]*\")?\s*\)")
_BK_AHREF = re.compile(r"<a\b[^>]*\bhref\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a\s*>", re.I | re.S)
_BK_AUTOLINK = re.compile(r"<(https?://[^<>\s]+)>", re.I)
_BK_BARE = re.compile(r"(?<![(<\"'=\[])\bhttps?://[^\s<>()\]|）]+", re.I)
_BK_REFLINK = re.compile(r"\[((?:[^\[\]]|\[[^\]]*\])+)\]\s?\[([^\]]*)\]")
_BK_REFDEF = re.compile(r"^\s{0,3}\[([^\]]+)\]:\s*<?(\S+?)>?(?:\s|$)", re.M)
_BK_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_BK_PSEUDO = re.compile(r"^\s{0,3}(?:\*\*|__)([^*_\n]{2,60})(?:\*\*|__)\s*(?:[（(][^）)\n]{0,40}[）)])?\s*[:：]?\s*$")
_BK_EMPTY = re.compile(r"^[\s\-–—・―ー*_~`]*$")
_BK_ITEM = re.compile(r"^\s*(?:>\s*)*(?:[-*+]|\d+[.)])\s+")
_BK_LABEL = re.compile(r"^\s*(?:>\s*)*[*_]*([^『:：。、\n]{1,15})[*_]*\s*[:：]\s*")
_BK_ITALIC = re.compile(r"(?<![*\w])[*_](?![*_\s])[^*_\n]{3,120}?(?<![\s*_])[*_](?![*\w])")
_BK_YEAR = re.compile(r"(?<![\d\-/.])(?:1[5-9]|20)\d{2}(?!\d|[\-/.]\d|年\d{1,2}月)")  # 2026-12-14 のような日付は年に数えない
_BK_PUB = re.compile(r"書房|出版|書店|新書|文庫|新社|(?<=[一-龯ァ-ヴーA-Za-z々][一-龯ァ-ヴーA-Za-z々])(?<![本支自他会入神弊御貴当各全同我商公])社(?=[ 、,，）)]|$)|プレス|ブックス|\bpress\b|\bbooks\b|publishing"
                     r"|(?:(?<![顕名原拙大])著|(?<![英和意直通])訳|(?<![再短長前後続新改])編)(?=[ 、,，）)]|$)|監訳|編著", re.I)
_BK_HEADPHRASE = re.compile(r"^(?:\*\*|__)([^*_\n]{1,80})(?:\*\*|__)|^「([^」\n]{1,80})」|^『([^』\n]{1,80})』|^【([^】\n]{1,80})】")
# 第3版（2026-12-20 Fable 再検証の重大3）: 本の節の項目は、書名の後ろの（…）か区切りの後に著者名らしい語があれば本の行。
#   著者名らしい語 = カタカナ2字以上（・＝区切り可）／英字の人名／「…著・訳・編・監修・ほか・他」で終わる12字以内
_BK_NAME = re.compile(r"^(?:[A-Z](?:[a-zA-Z.'\-]+|\.)(?:[ ,]+(?:[A-Z][a-zA-Z.'\-]*|et al\.?|&|and))*|"
                      r"(?:[A-Z][.・]\s?)*[ァ-ヴー]{2,}(?:[・=＝ ][ァ-ヴー]{1,})*(?:\s?(?:他|ほか|著|訳|編))?|.{1,12}?(?:著|訳|編|監修|ほか|他))$")
# 書名＋（…）の形：（）の中に出版社・年・著者名らしい語
_BK_TITLE_PAREN = re.compile(r"^([^（(。、\n]{1,70}?)\s*[（(]([^）)\n]{1,80})[）)]")
# 第4版: 括弧の無い「題　著者著　出版社」（全角空白か2つ以上の空白で区切り、著者の欄が 著・訳・編 で終わる）
_BK_SPACED = re.compile(r"^([^\s。、][^。\n]{0,60}?)\s+(?:[／/]\s+)?(\S{1,24}?(?:著|訳|編|監修|編著|監訳))(?:(?:\s+|[、,])(.*))?$")
# 第4版（独立レビュー S1）: 出典の番号 [B5] [12] [P4]（リンクの [2](url) は除く）で始まる文献の1件
_BK_CITE_MARK = re.compile(r"(?:^|(?<=\s))\[([A-Za-z]{0,3}\d{1,4}[a-z]?)\](?!\()\s*")
_BK_STRONG = re.compile(r"ISBN|\b(?:Handbook|Manual|Textbook|Companion|Encyclopedia)\b|\bed(?:s)?\.|\bPress\b|\bBooks\b|\bPublishing\b|\bPublishers?\b|\b(?:Knopf|Penguin|Random House|HarperCollins|Harper|Simon & Schuster|Wiley|Jossey-Bass|Routledge|Guilford|Norton|Little,? Brown|Crown|Viking|Doubleday|Hachette|Macmillan|St\.? Martin's|Bantam|Scribner|Portfolio|Riverhead|McGraw-Hill|Pearson|O'Reilly|Houghton Mifflin|Grand Central|Avery|Hay House|Free Press)\b|邦訳|『[^』]{1,80}』", re.I)
_BK_EN_TITLE = re.compile(r"(?:[A-Z][\w'’\-]*[\s:,]+){1,}(?:[A-Za-z][\w'’\-]*)")
_BK_LABEL_WORDS = re.compile(r"^(?:参考|出典|備考|注|例|補足|根拠|理由|方法|手順|対象|期間|費用|ポイント|目的|結果|所要時間|"
                             r"読む順番|順番|時間|担当|役割|場所|日時|締切|予算)\s*(?:[:：]|$)")
# 書名＋（…）の後ろ：無いか、区切り（— : ／ |）で説明が続く。「、」・助詞で文が続くなら文の中の語（「執筆年（1513年）、…」）
_BK_AFTER_OK = re.compile(r"^\s*(?:$|[—–\-―:：／/｜|]|\*\*\s*$)")
# 第3版（重大4・中2）: リンク先として認めない URL。短縮 URL（行き先が見えない）、検索・結果の一覧、本のページでない場所
_BK_SHORT_HOST = re.compile(r"(?:^|\.)(?:bit\.ly|amzn\.to|amzn\.asia|a\.co|t\.co|goo\.gl|g\.co|tinyurl\.com|ow\.ly|is\.gd|buff\.ly|"
                            r"lnkd\.in|x\.gd|rebrand\.ly|cutt\.ly|shorturl\.at|t\.ly|bitly\.com|tiny\.cc|s\.id|v\.gd)$", re.I)
_BK_OFF_HOST = re.compile(r"(?:^|\.)(?:wikipedia\.org|wikimedia\.org|wikidata\.org|github\.com|gitlab\.com|youtube\.com|youtu\.be|"
                          r"twitter\.com|x\.com|facebook\.com|instagram\.com|bing\.com|duckduckgo\.com|search\.yahoo\.co\.jp|"
                          r"search\.yahoo\.com|scholar\.google\.[a-z.]+|(?:www\.)?google\.[a-z.]+)$", re.I)
_BK_SEARCH_PATH = re.compile(r"(?:^|/)(?:s|search|searches|find|results?|query|kensaku|sch|websearch|search\.\w+)(?:/|$)", re.I)
_BK_SEARCH_QUERY = re.compile(r"(?:^\?|&)(?:q|k|kw|keywords?|query|search|searchword|field-keywords|word|words|any|title)=", re.I)
_BK_BAD_HOST = re.compile(r"(?:^|\.)(?:example\.(?:com|org|net|jp)|localhost|127\.0\.0\.1|[^.]+\.(?:test|example|invalid|local))$", re.I)
BOOK_SKIP_DIRS = frozenset(("_reference", "benchmark", "benchmarks", "raw", "transcripts", "transcript", "fixtures", "vendor"))
BK_HEAD_POS = 60  # 項目の先頭からこの字数以内に『』がある＝その本を挙げる項目
BOOK_SKIP_NAMES = frozenset(("file_index.md", "report_index.md", "hook_manifest.md", "readme.md", "memory.md"))


def _bk_norm(s):
    return re.sub(r"[\s*_`『』「」]+", "", unicodedata.normalize("NFKC", s or "")).lower()


def _bk_url_ok(u):
    m = re.match(r"^https?://([^/?#\s]+)([^?#\s]*)(\?[^#\s]*)?", u or "", re.I)
    if not m:
        return False
    host = m.group(1).split("@")[-1].split(":")[0]
    if not host or "." not in host or _BK_BAD_HOST.search(host) or _BK_SHORT_HOST.search(host):
        return False
    if _BK_OFF_HOST.search(host) and not re.match(r"books\.google\.", host, re.I):
        return False
    path = m.group(2).strip("/")
    # 第3版: トップページ＋ダミーのクエリ（/?n=1）・検索の結果（/s?k=・/search?q=）は本のページでない
    if not path or _BK_SEARCH_PATH.search("/" + path) or _BK_SEARCH_QUERY.search(m.group(3) or ""):
        return False
    # 第4版: ランキング・お知らせ・特集・画像ファイルは本のページでない
    if re.search(r"(?:^|/)(?:gp/bestsellers|bestsellers?|rankings?|news|topics|information|info|campaigns?|events?|"
                 r"press(?:release)?|features?|special|blog|magazine)(?:/|$)|\.(?:jpe?g|png|gif|webp|svg|bmp)$", path, re.I):
        return False
    return True


def _bk_links(s, refdefs):
    """[(表示文字, URL)]：s の中の効く形のリンク（URL の良し悪しはまだ見ない）。表示文字が無い（裸の URL）なら None。"""
    out, rest = [], s
    for m in _BK_AHREF.finditer(rest):
        out.append((re.sub(r"<[^>]+>", "", m.group(2)), m.group(1)))
    rest = _BK_AHREF.sub(" ", rest)
    rest = re.sub(r"!\[(?:[^\[\]]|\[[^\]]*\])*\]\([^)]*\)", " ", rest)  # 第4版: 画像 ![題](表紙.jpg) はリンクでない
    for m in _BK_MDLINK.finditer(rest):
        out.append((m.group(1), m.group(2)))
    rest = _BK_MDLINK.sub(lambda m: m.group(1), rest)
    for m in _BK_REFLINK.finditer(rest):
        u = refdefs.get((m.group(2) or m.group(1)).strip().lower())
        if u:
            out.append((m.group(1), u))
    for m in _BK_AUTOLINK.finditer(rest):
        out.append((None, m.group(1)))
    rest = _BK_AUTOLINK.sub(" ", rest)
    for m in _BK_BARE.finditer(rest):
        out.append((None, m.group(0)))
    return out


def _bk_plain(s):
    """リンクを表示文字に、HTML の a を中身に置き換え、強調の記号を外した文字列。"""
    s = _BK_AHREF.sub(lambda m: m.group(2), s)
    s = _BK_MDLINK.sub(lambda m: m.group(1), s)
    return re.sub(r"[*_`]+", "", unicodedata.normalize("NFKC", s))


def _bk_titles_in(s):
    """括弧（）() とかぎ括弧「」の外にある『…』の中身の並び。"""
    out, depth = [], 0
    for m in re.finditer(r"[（(「]|[）)」]|『[^』\n]{1,80}』", s):
        t = m.group(0)
        if t in "（(「":
            depth += 1
        elif t in "）)」":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(t[1:-1])
    return out


def _bk_cell_titles(cell):
    """書名の列のセルの書名の並び：『』があればその中身、無ければ ／ / ; で区切り、括弧の前まで。"""
    cell = _BK_MDLINK.sub(lambda m: " " if _BK_GENERIC_LT.match(_bk_plain(m.group(1)).strip()) else m.group(0), cell)
    plain = _BK_BARE.sub(" ", _BK_AUTOLINK.sub(" ", _bk_plain(cell)))  # URL の / で書名を割らない
    t = _bk_titles_in(plain)
    if t:
        return t
    segs = [re.split(r"[（(]", x, maxsplit=1)[0].strip() for x in re.split(r"\s*[／/;；]\s*", plain)]
    return [x for x in segs if _bk_norm(x)]


_BK_GENERIC_LT = re.compile(r"^(?:書誌|書誌情報|書誌ページ|リンク|link|購入|購入ページ|詳細|出版社|版元|公式|amazon|honto|楽天ブックス|"
                            r"紀伊國屋|hanmoto|版元ドットコム|ndl|cinii|url|ページ|page|→|↗|🔗)$", re.I)


def _bk_count(titles, links, used):
    """書名のうち、効くリンクが掛かっている数。links は [(表示文字, URL)]、used は既に使った URL の集合（更新する）。"""
    n, left = 0, [_bk_norm(re.sub(r"^\s*(?:\[\d+\]\s*)+", "", t)) for t in titles]
    for txt, url in links:
        key = re.split(r"[#?]", url, maxsplit=1)[0].rstrip("/")
        if not _bk_url_ok(url) or key in used:
            continue
        if txt is not None and _BK_GENERIC_LT.match(_bk_plain(txt).strip()):
            txt = None  # [書誌](URL) は裸の URL と同じ
        if txt is None:  # 裸の URL・<http…>: 1冊ぶん
            hit = 0 if left else None
        else:
            k = _bk_norm(txt)
            # 第3版（中3）: 書名の1字だけのリンクは不可。リンクの文字が書名の半分以上を覆うか、書名を含む
            hit = next((i for i, t in enumerate(left) if k and t and (t in k or (k in t and 2 * len(k) >= len(t)))), None)
        if hit is None:
            continue
        used.add(key)
        left.pop(hit)
        n += 1
    return n


def _bk_cite_head(title):
    t = _BK_HNUM.sub("", unicodedata.normalize("NFKC", title).strip())
    t = re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", t).strip(" 　:：")
    return bool(CITE_WORDS.match(t))


# 第3版（中1）: booklink-ok の引用は、依頼者の発言（transcript の user の文）に実際にある文字列でなければ効かない。
#   サブエージェントの transcript の user は親の Claude が書いた依頼文なので、親のセッションの transcript を読む。
#   transcript が読めない・引用が見つからない＝印は効かない（安全側）。
_BK_TRANSCRIPT = [None, None]  # [パス, 読んだ発言の並び（遅延）]


def bk_set_transcript(path):
    _BK_TRANSCRIPT[0], _BK_TRANSCRIPT[1] = path, None


def _bk_qnorm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


def _bk_requester_texts():
    if _BK_TRANSCRIPT[1] is not None:
        return _BK_TRANSCRIPT[1]
    out, p = [], _BK_TRANSCRIPT[0]
    if p:
        m = re.match(r"^(.*)[\\/]subagents[\\/][^\\/]+$", p)
        if m:
            p = m.group(1) + ".jsonl"
        try:
            with io.open(p, encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    if '"user"' not in ln:
                        continue
                    try:
                        o = json.loads(ln)
                    except Exception:
                        continue
                    if o.get("type") != "user" or o.get("isMeta") or o.get("isCompactSummary") or o.get("toolUseResult") is not None:
                        continue
                    c = (o.get("message") or {}).get("content")
                    parts = [c] if isinstance(c, str) else [b.get("text") or "" for b in (c or [])
                                                             if isinstance(b, dict) and b.get("type") == "text"]
                    for t in parts:
                        # 第4版: system-reminder・task-notification（サブエージェントの戻り）・agent からのメッセージ・
                        # スラッシュコマンドの出力・フックの差し戻し・中断の印は依頼者の発言でない
                        t = re.sub(r"<(system-reminder|task-notification|agent-message|teammate-message|command-name|"
                                   r"command-message|command-args|local-command-stdout|local-command-stderr|"
                                   r"bash-stdout|bash-stderr|user-prompt-submit-hook)\b[^>]*>.*?</\1>", " ", t, flags=re.S)
                        lt = t.lstrip()
                        if (not lt or lt.startswith("<") or lt.startswith("This session is being continued")
                                or lt.startswith("[Request interrupted") or re.match(r"(?:Stop|PreToolUse|PostToolUse)[^\n]{0,40}hook", lt)
                                or "The coordinator sent a message" in lt):
                            continue
                        out.append(_bk_qnorm(t))
        except Exception:
            out = []
    _BK_TRANSCRIPT[1] = out
    return out


# 第4版（中1）: 引用は「リンクを付けなくてよい」と言った発言でなければ効かない（苦情「リンクになってない」・「お願いします」は不可）
_BK_PERMIT = re.compile(r"(?:リンク|URL|url|書誌)[^。\n]{0,12}(?:不要|いらない|要らない|付けない|つけない|貼らない|なくて(?:よい|いい)|"
                        r"無くて(?:よい|いい)|なしで|無しで|省いて|省略|外して|やめて)|no\s+links?|without\s+links?", re.I)


def _bk_quote_ok(s):
    texts = None
    for q in _BK_QUOTE.finditer(s or ""):
        k = _bk_qnorm(q.group(0)[1:-1])
        if len(k) < 4 or not _BK_PERMIT.search(k):
            continue
        texts = _bk_requester_texts() if texts is None else texts
        if any(k in t for t in texts):
            return True
    return False


BOOKREVIEW_OK = re.compile(r"<!--\s*booklink-review\s*[:：]\s*(.{4,}?)\s*-->")


def _bk_review_ok(raw, i):
    """REVIEW（本か決められない）の行・表の直前（空行1つまで）に <!-- booklink-review: 本でない理由 --> があるか。"""
    for k in (i - 1, i - 2):
        if k < 0 or (k == i - 2 and raw[i - 1].strip()):
            break
        if BOOKREVIEW_OK.search(raw[k]):
            return True
        if raw[k].strip():
            break
    return False


def _bk_ok_at(raw, i):
    """行 i（0始まり）の直前（空行1つまで）に、依頼者の発言を引用した booklink-ok があるか。"""
    for k in (i - 1, i - 2):
        if k < 0:
            break
        if k == i - 2 and raw[i - 1].strip():
            break
        m = BOOKLINK_OK.search(raw[k])
        if m:
            return _bk_quote_ok(m.group(1))
        if raw[k].strip():
            break
    return False


def _bk_html_tables(vis, inside):
    """[(開始行0始まり, 終わりの行, 見出しセル, [行のセル])]：HTML の <table>。"""
    out = []
    for m in re.finditer(r"<table\b.*?</table\s*>", vis, re.I | re.S):
        s0 = vis.count("\n", 0, m.start())
        if s0 in inside:
            continue
        rows = []
        for tr in re.finditer(r"<tr\b[^>]*>(.*?)</tr\s*>", m.group(0), re.I | re.S):
            rows.append([c.strip() for c in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]\s*>", tr.group(1), re.I | re.S)])
        if len(rows) >= 2:
            out.append((s0, s0 + m.group(0).count("\n"), rows[0], rows[1:]))
    return out


def _bk_meta(x):
    """（…）の中身が本の手がかり（出版社・年・著者名らしい語）か。日付・時刻は年に数えない。"""
    x = unicodedata.normalize("NFKC", x or "").strip()
    if _BK_PUB.search(x):
        return True
    if _BK_YEAR.search(x) and not re.search(r"\d{4}-\d{1,2}|JST|\d{1,2}:\d{2}", x):
        return True
    return bool(_BK_NAME.match(re.split(r"[、,，/;；]", x)[0].strip()))


def _bk_meta_after(pl, t):
    """文の中の『t』の直後が（出版社・年・著者）＝その本を挙げている。"""
    after = pl.split("『" + t + "』", 1)[-1].lstrip()
    m = re.match(r"[（(]([^）)\n]{1,80})[）)]", after)
    # 「『…』（徳間書店）の題で出た」のように（）の後ろが助詞なら文の中で触れているだけ
    return bool(m and _bk_meta(m.group(1)) and not _BK_PARTICLE.match(after[m.end():].lstrip()))


_BK_PAPER_ROW = re.compile(r"\bet al\b|\bRCT\b|\breview\b|meta-?analys|\bMA\b|\bSR\b|\bcohort\b|\btrial\b|被引用|\bdoi\b|\bPMID\b|"
                           r"メタ分析|系統的レビュー|ランダム化", re.I)
_BK_FIELD = re.compile(r"^\s*(?:\*\*)?([^:：（(]{1,20}?)(?:\*\*)?\s*[:：]")
_BK_FIELD_WORD = re.compile(r"者|社|元|版|年|訳|参照|url|種類|入手|価格|定価|シリーズ|isbn|asin|出典|形式|ページ|リンク|部数|使い道|用途", re.I)


def _bk_field_label(head):
    """「著者: …」「原題: …」「標準入手可能版: …」は1冊の本の属性の行（本を挙げる行でない）。副題の「題：副題」と分ける（第4版の較正）。"""
    m = _BK_FIELD.match(head or "")
    return bool(m and _BK_FIELD_WORD.search(m.group(1)))


def _bk_cell_book_shape(cell, book):
    """表のセルが「書名（出版社 年）」か『書名』の形か（第3版・重大4: 見出し・列名に関係なく本の表とみなす手がかり）。"""
    pl = re.sub(r"^[^\w『「(（\[]{1,4}", "", _BK_BARE.sub(" ", _bk_plain(cell)).strip())
    if not pl or "。" in pl:
        return False
    # 『題』だけ／『題』（出版社 年）／『題』／『題』 のセル。『題』の後ろに説明が続くセル（「🔥『…』自己完結レポート ― …」）は本の一覧でない
    if re.match(r"^『[^』]{1,80}』\s*(?:$|[（(][^）)]*[）)]\s*$|[／/]\s*『)", pl):
        return True
    m = _BK_TITLE_PAREN.match(pl)
    trail = len(re.sub(r"[\W_]", "", pl[m.end():])) if m else 99  # ★・※ だけの後ろは語でない
    # 後ろに語が続くセル（「…（みすず書房 2002）を読む」）は出版社があるときだけ。著者らしい語だけでは「役（デビルズアドボケイト）を置く」を拾う（第4版の較正）
    if m and ((trail <= 6 and _BK_PUB.search(unicodedata.normalize("NFKC", m.group(2))))
              or (trail == 0 and book and _bk_meta(m.group(2)))):
        return True
    m = re.match(r"^(.{1,60}?)\s+[—–―]\s+(.{1,40})$", pl)  # 題 — 出版社 年
    return bool(m and _BK_PUB.search(unicodedata.normalize("NFKC", m.group(2))))


def _bk_sig(line, seen):
    k = unicodedata.normalize("NFKC", line).strip()
    seen[k] = seen.get(k, 0) + 1
    return "bk:%s#%d" % (k, seen[k])


def book_link_violations(text):
    """[(行番号, 0, [(種別, 0, 行の抜粋)], 行の指紋, "book")]：本を挙げる行にリンクが無い（I1〜I3）。
    wide（G/H）と同じ枠に入れ、classify の「このターンで中身が変わった行だけ止める」をそのまま使う。
    行の指紋は「行の文字列＋同じ文字列の何回目か」（既存の違反行を別の表へ複製した行も新しい行として止める）。"""
    if nd is None:
        return []
    vis = _visible(text)
    raw = text.split("\n")
    lines = vis.split("\n")
    _blocks, inside = _code_mask(raw)
    if raw and raw[0].strip() == "---":  # YAML の front matter（title: 等）は本文でない
        end = next((k for k in range(1, min(len(raw), 80)) if raw[k].strip() in ("---", "...")), None)
        if end:
            inside = set(inside) | set(range(0, end + 1))
    refdefs = {m.group(1).strip().lower(): m.group(2) for m in _BK_REFDEF.finditer(vis)}
    ctx, stack = [], []
    for i, ln in enumerate(lines):
        m = None if i in inside else _BK_HEADING.match(ln)
        p = None if (m or i in inside) else _BK_PSEUDO.match(ln)
        if m or p:
            lvl = len(m.group(1)) if m else 7
            title = _W_LINK.sub(r"\1", m.group(2) if m else p.group(1))
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            is_book = bool(BOOK_HEAD.search(title))
            stack.append((lvl, is_book, (not is_book) and lvl >= 2 and _bk_cite_head(title)))
        # 一番近い「本」か「出典」の見出しが決める（出典の下の「推薦図書」は本の節、本の下の「出典」は出典の節）
        book = cite = False
        for s in reversed(stack):
            if s[1] or s[2]:
                book, cite = s[1], s[2]
                break
        ctx.append((book, cite))

    out, table_lines, seen = [], set(), {}

    def add(li, kind, excerpt, tag="book"):
        out.append((li + 1, 0, [(kind, 0, excerpt.strip())], _bk_sig(raw[li] if li < len(raw) else excerpt, seen), tag))

    def do_table(s0, head, rows, row_line):
        book, cite = ctx[s0] if s0 < len(ctx) else (False, False)
        if _bk_ok_at(raw, s0):
            return
        hn = [_bk_plain(re.sub(r"<[^>]+>", "", h)).strip() for h in head]
        core = [re.split(r"[（(]", h, maxsplit=1)[0].strip() for h in hn]
        has_author = any(AUTHOR_COL.search(h) for h in core) and not any(PAPER_COL.search(h) for h in core)
        # 著者の列だけの表は論文の一覧のことが多い（2026-12-20 第2版の較正）。形で本の一覧とみなすのは、本の節か出版社の列があるとき
        has_author = has_author and (book or any(re.search(r"出版社|版元|publisher|著者|author", h, re.I) for h in core))
        # 第4版の較正: 行の3分の1以上が「et al.」・RCT・review 等の論文の行なら論文の表（列名に「書名」等があるときを除く）
        if not any(TITLE_COL_WORD.search(h) for h in core):
            prow = sum(1 for cells in rows if _BK_PAPER_ROW.search(" ".join(_bk_plain(c) for c in cells)))
            if prow >= max(2, len(rows) / 3.0):
                has_author, book = False, False
        tcols = [c for c, h in enumerate(core) if h and not NOT_BOOK_COL.search(h) and not AUTHOR_COL.fullmatch(h or "-")
                 and (TITLE_COL_WORD.search(h)
                      # 第4版の較正: 本の節の外の「タイトル」の列は記事・動画・論文の題が大半（1,640行増えた）。著者・出版社の列がある表だけ
                      or ((book or has_author) and (re.search(r"タイトル|題名|^title$|^titles$", h, re.I) or TITLE_COL_BOOK.match(h))))]
        if not tcols and has_author and not any(NOT_BOOK_COL.search(h) for h in core):
            # 著者・出版社の列がある表は、列名に関係なく本の一覧。書名の列＝著者・年・数の列でない最初の列
            for c, h in enumerate(core):
                if _bk_norm(AUTHOR_COL.sub("", h)).strip("/・／,、&") and not re.search(r"順位|^no\.?$|^#$|年|評価|点|根拠|役割|向いて|理由|備考|メモ", h, re.I):
                    tcols = [c]
                    break
        shape_col = False
        if not tcols and not any(PAPER_COL.search(h) or NOT_BOOK_COL.search(h) for h in core):
            # 第3版（重大4）: 2行以上が「題（出版社 年）」か『題』の形の列は、見出し・列名に関係なく書名の列
            for c, h in enumerate(core):
                if LINK_COL.search(h) or re.search(r"順位|^no\.?$|^#$|評価|点数|根拠|理由|備考|メモ", h, re.I):
                    continue
                if sum(1 for cells in rows if c < len(cells) and _bk_cell_book_shape(cells[c], book)) >= 2:
                    tcols, shape_col = [c], True  # 形で見つけた列は、その形のセルの行だけを見る
                    break
        lcols = [c for c, h in enumerate(core) if LINK_COL.search(h)]
        used, review_done = set(), [False]
        for r, cells in enumerate(rows):
            li = row_line(r)
            for c in tcols:
                cell = cells[c] if c < len(cells) else ""
                if _BK_EMPTY.match(_bk_plain(cell)) or re.match(r"^[\d\s.,%冊件位]*(?:[(（].*)?$", _bk_plain(cell)):
                    continue
                if shape_col and not _bk_cell_book_shape(cell, book):
                    continue
                titles = _bk_cell_titles(cell)
                if not titles:
                    continue
                got = _bk_count(titles, _bk_links(cell, refdefs), used)
                if got < len(titles):  # 同じ行のリンクの列に効くリンクがあれば、その数だけ足す
                    for lc in lcols:
                        lk = [(None, u) for _t, u in _bk_links(cells[lc] if lc < len(cells) else "", refdefs)]
                        got += _bk_count(titles[got:], lk, used)
                if got < len(titles) and not _bk_ok_at(raw, li):
                    add(li, "書名の列「%s」" % hn[c][:10], _bk_plain(cell))
                    break
            else:
                if book and not cite and not tcols and not review_done[0] and len(rows) >= 2 and not lcols \
                        and not any(_bk_links(" ".join(c), refdefs) for c in rows) and not any(_bk_titles_in(_bk_plain(" ".join(c))) for c in rows):
                    review_done[0] = True
                    if not _bk_review_ok(raw, s0):
                        add(s0, "REVIEW: 本の節の表で書名の列を決められない（列「%s」）" % " / ".join(hn)[:30], " | ".join(head),
                            tag="bookreview")
                if book and not cite and not tcols:
                    src = " | ".join(cells)
                    pl = _bk_plain(src)
                    titles = [t for t in _bk_titles_in(pl)
                              if not _BK_PARTICLE.match(pl.split("『" + t + "』", 1)[-1].lstrip())]
                    if titles and _bk_count(titles, _bk_links(src, refdefs), used) < len(titles) and not _bk_ok_at(raw, li):
                        add(li, "本の節の表の『』", lines[li] if li < len(lines) else src)

    for start, head, rows, _dup, _sig in nd.md_tables(text):
        s0 = start - 1
        table_lines.update(range(s0, s0 + 2 + len(rows)))
        do_table(s0, head, rows, lambda r, s0=s0: s0 + 2 + r)
    for s0, e0, head, rows in _bk_html_tables(vis, inside):
        table_lines.update(range(s0, e0 + 1))
        do_table(s0, head, rows, lambda r, s0=s0: s0)

    used_list = set()
    for i, ln in enumerate(lines):
        if i in inside or i in table_lines or not ln.strip():
            continue
        book, cite = ctx[i]
        # 第4版（独立レビュー S1）: 出典の番号 [B5] で始まる文献の1件ずつ。URL が無く、本の印があれば本の行（出典の節でも）
        marks = list(_BK_CITE_MARK.finditer(ln)) if not _BK_HEADING.match(ln) else []
        if marks and re.fullmatch(r"\s*(?:>\s*)?(?:[-*+]|\d+[.)])?\s*(?:\*\*)?\s*", ln[:marks[0].start()]):  # 行の頭の番号だけ（本文の [91] は除く）
            nb, nr = 0, 0
            for j, mk in enumerate(marks):
                ent = ln[mk.end():marks[j + 1].start() if j + 1 < len(marks) else len(ln)]
                if any(_bk_url_ok(u) for _t, u in _bk_links(ent, refdefs)) or re.search(r"https?://", ent):
                    continue  # リンク先が本のページでない出典（プレスリリース・官公庁）は表・箇条書きの規則で見る
                pe = _bk_plain(ent)
                if PAPER_LINE.search(pe) or re.search(r"PMID|doi\.org|\bdoi\b|arXiv|\d+\s*[巻号]|メタ分析|系統的レビュー|ランダム化|"
                                                      r"\bRCT\b|\bcohort\b|\btrial\b|\bet al\.|\(\d+\)\s*[:,]\s*\d+", ent, re.I):
                    continue
                strong = bool(_BK_STRONG.search(pe) or _BK_PUB.search(pe))
                weak = bool(_BK_YEAR.search(pe) and (_BK_EN_TITLE.search(pe) or re.search(r"[一-龯ぁ-んァ-ヴ]{4,}", pe)))
                if strong or (book and weak):
                    nb += 1
                elif cite and weak:
                    nr += 1
            if nb and not _bk_ok_at(raw, i):
                add(i, "出典の番号つきの本（%d冊）" % nb, ln)
            elif nr and not _bk_ok_at(raw, i) and not _bk_review_ok(raw, i):
                add(i, "REVIEW: 出典の番号つきの文献で本か論文か決められない（%d件・URL なし）" % nr, ln, tag="bookreview")
            continue
        if cite:
            continue
        hm = _BK_HEADING.match(ln)
        if hm:
            # ④ 本の節の ### 以下の見出しで（著者・出版社・年）を持つ＝見出しで本を挙げる。見出しか次の段落にリンク
            body = hm.group(2)
            par = re.findall(r"[（(]([^）)]*)[）)]", unicodedata.normalize("NFKC", body))
            meta = any(_BK_PUB.search(x) or (_BK_YEAR.search(x) and re.search(r"[、,]", x)
                       and not re.search(r"\d{4}-\d{1,2}|JST|追加|実測|更新|改訂|版", x)) for x in par)
            if book and len(hm.group(1)) >= 3 and meta:
                nxt = next((lines[k] for k in range(i + 1, min(len(lines), i + 4)) if lines[k].strip()), "")
                t = [re.split(r"[（(]", _bk_plain(body), maxsplit=1)[0]]
                lk = _bk_links(body, refdefs) + [(None, u) for _x, u in _bk_links(nxt, refdefs)]
                if _bk_count(t, lk, used_list) < 1 and not _bk_ok_at(raw, i):
                    add(i, "本の節の見出しの書名", _bk_plain(body))
            continue
        item, label = _BK_ITEM.match(ln), _BK_LABEL.match(ln)
        m = item or label
        if not m and book and not PAPER_LINE.search(ln) and not ln.lstrip().startswith("|"):
            # 第4版（重大2）: 本の節の段落で、先頭が書名の句か「題（著者・出版社・年）」で始まる＝見出し代わりに本を挙げる段落
            pr = ln.strip()
            hp0 = _BK_HEADPHRASE.match(pr)
            tp0 = None if hp0 else _BK_TITLE_PAREN.match(_bk_plain(pr))
            t0 = None
            if hp0:
                after0 = _bk_plain(pr[hp0.end():]).strip()
                mm = re.match(r"^[（(]([^）)\n]{1,80})[）)]", after0)
                if mm and _bk_meta(mm.group(1)) and not _BK_PARTICLE.match(after0[mm.end():].lstrip()):
                    t0 = _bk_plain(next(x for x in hp0.groups() if x)).strip()  # 2027-01-01: [書名](URL) の句は書名だけにして照合する
            elif tp0 and _bk_meta(tp0.group(2)) and _BK_AFTER_OK.match(_bk_plain(pr)[tp0.end():]) \
                    and not _BK_LABEL_WORDS.match(tp0.group(1).strip()) and (_BK_PUB.search(tp0.group(2)) or _BK_YEAR.search(tp0.group(2))):
                t0 = tp0.group(1).strip()
            if t0 and _bk_count([t0], _bk_links(ln, refdefs), used_list) < 1 and not _bk_ok_at(raw, i):
                add(i, "本の節の段落で挙げた本", ln)
                continue
        if not m:
            # 第3版（重大3）: 本の節の地の文で『書名』（出版社 年）の形で挙げた本
            if book and not PAPER_LINE.search(ln):
                pl = _bk_plain(ln)
                titles = [t for t in _bk_titles_in(pl) if _bk_meta_after(pl, t)]
                if titles and _bk_count(titles, _bk_links(ln, refdefs), used_list) < len(titles) and not _bk_ok_at(raw, i):
                    add(i, "本の節の文で挙げた本（%d冊）" % len(titles), ln)
            continue
        rest_raw = ln[m.end():]
        rest = _bk_plain(rest_raw)
        titles = []
        k = rest.find("『")
        if PAPER_LINE.search(rest):
            continue
        if k < 0 and _bk_field_label(rest):  # 第4版の較正: 「著者: …」「対象ASIN: …」は1冊の本の属性の行（『』のある「出典: 『…』」は見る）
            continue
        if 0 <= k <= BK_HEAD_POS and "。" not in rest[:k] and (book or _BK_YEAR.search(rest) or _BK_PUB.search(rest)
                                                              or re.search(r"原典|出典|引用元|参考", ln[:m.end()] + rest[:max(k, 0)])):
            titles = _bk_titles_in(rest)  # 「」（）の中の『』だけなら本を挙げる行でない
            end = rest.find("』", k)
            if end >= 0 and _BK_PARTICLE.match(rest[end + 1:].lstrip()):
                titles = []
            if re.search(r"[はがも][、,]", rest[:k]):  # 「訳者の…さんは、ラブレー『…』」は文の中で触れている
                titles = []
        elif book and item:
            hp = _BK_HEADPHRASE.match(rest_raw.strip())
            after = rest_raw.strip()[hp.end():].lstrip() if hp else ""
            # 「**著者名**: 解説」は解説の行（2026-12-20 較正: 欠陥版の「**バーネット他**: …」）。書名の句の直後は（・—・行末
            # 第3版（重大3）: 年・出版社が無くても、書名の句の直後（— ・（ の後）が著者名らしい語なら本の行
            who, tail = "", ""
            if hp:
                wm = re.match(r"^[—–\-―ー\s　]*[（(]?\s*([^（()）、,，。:：/／]*)\s*[）)]?(.*)$", _bk_plain(after))
                who, tail = (wm.group(1).strip(), wm.group(2)) if wm else ("", "")
            name_ok = bool(who and _BK_NAME.match(who) and not _BK_PARTICLE.match(tail.lstrip()) and not tail.lstrip().startswith("、"))
            if hp and "。" not in hp.group(0) and not after[:1] in (":", "：") and (
                    _BK_YEAR.search(rest) or _BK_PUB.search(rest) or name_ok):
                titles = [_bk_plain(next(x for x in hp.groups() if x)).strip()]  # 2027-01-01: [書名](URL) の句は書名だけにして照合する
            else:
                it = _BK_ITALIC.search(_W_LINK.sub("", unicodedata.normalize("NFKC", rest_raw).replace("**", "")))
                tp = _BK_TITLE_PAREN.match(rest.strip())
                if it and it.start() <= BK_HEAD_POS and _BK_YEAR.search(rest):
                    titles = [it.group(0)[1:-1]]
                elif not hp and not tp and _BK_SPACED.match(rest.strip()):
                    # 第4版（重大2）: 括弧なし「1. 夜と霧　フランクル著　みすず書房」
                    titles = [_BK_SPACED.match(rest.strip()).group(1).strip()]
                elif (not hp and tp and _bk_meta(tp.group(2)) and _bk_norm(tp.group(1)) and _BK_AFTER_OK.match(rest.strip()[tp.end():])
                      and not _BK_LABEL_WORDS.match(tp.group(1).strip()) and not _bk_field_label(tp.group(1))):
                    # 第3版（重大3）: 飾りの無い「1. 夜と霧（フランクル、みすず書房 2002）」
                    titles = [tp.group(1).strip()]
        elif item and not book:
            tp = _BK_TITLE_PAREN.match(rest.strip())
            # 第4版の較正: 本の節の外は（出版社と年）の両方があり、後ろに説明が続かないときだけ（「**場面**（早川書房の作品紹介）: …」を拾わない）
            if (tp and _BK_PUB.search(unicodedata.normalize("NFKC", tp.group(2))) and _BK_YEAR.search(tp.group(2))
                    and not rest.strip()[tp.end():].strip(" 　—–-") and not _bk_field_label(tp.group(1))
                    and not _BK_LABEL_WORDS.match(tp.group(1).strip()) and not PAPER_LINE.search(rest)):
                titles = [tp.group(1).strip()]
        elif book and label and not item and re.search(r"書|本|著", label.group(1)) and "/" in rest:
            titles = [x for x in (re.split(r"[（(]", s, maxsplit=1)[0].strip() for s in rest.split("/")) if _bk_norm(x)]
        if not titles:
            continue
        if _bk_count(titles, _bk_links(rest_raw, refdefs), used_list) < len(titles) and not _bk_ok_at(raw, i):
            add(i, "本を挙げる行（%d冊）" % len(titles), ln)
    return sorted(out)


def book_on_path(name):
    """リポ直下の写し・素材の置き場（BOOK_SKIP_DIRS）の下と、索引・台帳（*INDEX*.md・tasks.md 等）でなければ検査する。"""
    parts = [x for x in re.split(r"[\\/]", (name or "").lower()) if x and x != "."]
    # 第4版（中2）: 名前の一部の「index」では外さない（BOOK_INDEX_….md も見る）。決まった索引・台帳の名前だけ外す
    if parts and (parts[-1] in WIDTH_SKIP_NAMES or parts[-1] in BOOK_SKIP_NAMES):
        return False
    return not (len(parts) > 1 and parts[0] in BOOK_SKIP_DIRS)


def new_book_violations(text, base, name=""):
    """base（比べる版・None＝新しい文書）に無い行の違反だけ。commit の検査で使う。"""
    if not book_on_path(name):
        return []
    cur = book_link_violations(text)
    if base is None:
        return cur
    old = {v[3] for v in book_link_violations(base)}
    return [v for v in cur if v[3] not in old]


def findings(text, base_dir, exists=None):
    return diagram_violations(text, base_dir, exists), numbering_violations(text)


# ---- D. 「触れた箇所は全数検査」（2026-10-12 改訂） ----
# WHY: 初版は「違反の数が HEAD より増えたターン」だけを止めた。①ターンの中でコミットすると HEAD が今の版になり、
#   比べる相手が自分自身になって絶対に増えない（実例: deep-research ea33aa2・581b50d はどちらもターン内でコミット）。
#   ②表を統合して作り直したターン（581b50d）でも、番号の食い違いが 8→8 で増えないので知らせるだけだった
#   （依頼者はその版を見て「No. ずれ」と指摘した）。
# 不変条件: 比べる相手はターン開始時点の版（nd.base_text）。このターンで中身が変わった表・図（内容の指紋が
#   開始時点の版に無いもの）に違反があれば、数が増えていなくても止める。触れていない古い違反は知らせるだけ。
def _diagram_blocks(text):
    raw = text.split("\n")
    blocks, _inside = _code_mask(raw)
    return {s + 1: "\n".join(x.strip() for x in raw[s:e + 1]).strip() for s, e, lang in blocks if lang in DIAGRAM_LANGS}


def classify(text, base, base_dir, exists=None, base_exists=None, name=""):
    """(止める (dia, num, seq, wide), 知らせるだけ (同))。base は開始時点の版（None＝新しい文書）。
    wide（G. 印刷幅を超える表）は数の増減を見ず、このターンで中身が変わった表だけを止める。"""
    dia, num = findings(text, base_dir, exists)
    seq = sequence_violations(text)
    wide = [] if os.path.basename(name).lower() in WIDTH_SKIP_NAMES else wide_tables(text)
    wide = wide + wide_code_blocks(text)  # H は作業台帳も見る（画面でも右が切れる）
    book_on = book_on_path(name)
    wide = wide + (book_link_violations(text) if book_on else [])  # I は G/H と同じ枠（行の指紋で「触れた行」を判定）
    if base is None:
        return (dia, num, seq, wide), ([], [], [], [])
    base_sigs = ({t[4] for t in nd.md_tables(base)} | {b[2] for b in _code_blocks(base)}
                 | ({v[3] for v in book_link_violations(base)} if book_on else set()))
    wide_blk = [v for v in wide if v[3] not in base_sigs]
    wide_wrn = [v for v in wide if v[3] in base_sigs]
    bd, bn = findings(base, base_dir, base_exists or exists)
    bs = sequence_violations(base)
    if len(dia) > len(bd) or len(num) > len(bn) or len(seq) > len(bs):
        return (dia, num, seq, wide_blk), ([], [], [], wide_wrn)
    sig_at = {t[0]: t[4] for t in nd.md_tables(text)}
    base_dias = set(_diagram_blocks(base).values())
    cur_dias = _diagram_blocks(text)
    base_lines = set(x.strip() for x in unicodedata.normalize("NFKC", base).split("\n"))
    lines = unicodedata.normalize("NFKC", text).split("\n")
    blk, wrn = ([], [], [], wide_blk), ([], [], [], wide_wrn)
    for v in dia:
        (blk if cur_dias.get(v[0]) not in base_dias else wrn)[0].append(v)
    for v in num:
        touched = sig_at.get(v[2]) not in base_sigs or lines[v[0] - 1].strip() not in base_lines
        (blk if touched else wrn)[1].append(v)
    for v in seq:
        (blk if v[3] not in base_sigs else wrn)[2].append(v)
    return blk, wrn


# ---- E. 1つの報告を2本の文書に分けた（2026-10-12 追加） ----
# WHY: 2026-10-06 依頼者「なんでこの2つ分けてんの？どっちを読めばいいの？1つにまとまってる方が助かる」
#   （Soulful-Content aadbcba: PALEO_BENCHMARK_ANALYSIS_20261001.md と PALEO_TITLE_LIST_20261001.md を同じターンで
#   同じフォルダに新規作成。f9924ec で一覧を付録 A に統合）。2026-09-07 にも「2本、わざわざ2つ読まないと
#   分からないのは…1本にして」。
# 不変条件: 1ターンで、同じフォルダに、同じ日付（ファイル名の YYYYMMDD）と同じ主題の接頭辞（最初の区切りまで）を
#   持つ新しい .md を2本以上作らない（付録・一覧は本体の文書の付録にする）。
DATE_TOKEN = re.compile(r"(?<!\d)(20\d{2})-?(\d{2})-?(\d{2})(?!\d)")
DATE_PREFIX = re.compile(r"^(?:\d{1,5}_)?(20\d{2})-?(\d{2})(?:-?(\d{2}))?(?!\d)")


def split_reports(new_rels):
    """[(フォルダ, [ファイル名…])]：同じフォルダ・同じ日付・同じ接頭辞の新しい .md が2本以上。"""
    groups = {}
    for rel in new_rels:
        d, b = os.path.split(rel.replace("\\", "/"))
        stem, ext = os.path.splitext(b)
        if ext.lower() not in (".md", ".markdown") or DATE_PREFIX.match(b):
            continue
        m = DATE_TOKEN.search(stem)
        if not m:
            continue
        prefix = re.split(r"[_\-\s.]", stem, maxsplit=1)[0].lower()
        if not prefix or prefix.isdigit():
            continue
        groups.setdefault((d, "".join(m.groups()), prefix), []).append(b)
    return [(d, sorted(v)) for (d, _dt, _p), v in sorted(groups.items()) if len(v) >= 2]


# ---- F. 日付で始まるファイル名の一覧が古い順に見える（2026-10-12 追加） ----
# WHY: 2026-10-07 依頼者「GitHub のフォルダ内で、古い記事が一番上になっているのは不都合…新しい記事から」
#   （Soulful-Content 8669766 / 7933908: articles/ に「YYYY-MM-DD_<key>_<題>.md」を600本・232本。GitHub は
#   ファイル名の昇順で並べるので、日付で始まる名前は必ず古い順になる。9e1da5f で「0001_<新しい順の番号>_」に改名）。
# 不変条件: 1ターンで1つのフォルダに、日付で始まる名前の新しいファイルを DATE_BATCH 本以上作るなら、
#   名前の昇順＝新しい順になるようにする（新しい順の番号を先頭に付ける、など）。
DATE_BATCH = 5


def oldest_first_batches(new_rels):
    """[(フォルダ, 本数, 先頭に来る名前)]：名前の昇順が古い順になる、日付入りの新しいファイルが DATE_BATCH 本以上。"""
    groups = {}
    for rel in new_rels:
        d, b = os.path.split(rel.replace("\\", "/"))
        m = DATE_PREFIX.match(b)
        if m:
            groups.setdefault(d, []).append((b, "".join(x or "00" for x in m.groups())))
    out = []
    for d, v in sorted(groups.items()):
        if len(v) < DATE_BATCH:
            continue
        v.sort()
        dates = [x[1] for x in v]
        if dates[0] < dates[-1]:  # 名前の昇順の先頭が一番古い＝GitHub で古い順に見える
            out.append((d, len(v), v[0][0]))
    return out


def _fmt(path, dia, num, seq=(), wide=()):
    lines = []
    for ln, lang in dia[:6]:
        lines.append("  - %s:%d  ```%s の図に静的画像が無い（印刷・PDF・note では空の枠になる）" % (path, ln, lang))
    for hl, hn, tl, rank, title in num[:6]:
        lines.append("  - %s:%d  見出し「%d. %s」と %d行目の表の順位 %d が食い違う" % (path, hl, hn, title[:30], tl, rank))
    for tl, col, bad, _sig in list(seq)[:6]:
        lines.append("  - %s:%d  表の「%s」列が連番でない（%s）" % (path, tl, col, "、".join(
            "%d の次が %d" % (a, b) for _k, a, b in bad[:4]) + (" ほか%d箇所" % (len(bad) - 4) if len(bad) > 4 else "")))
    for v in list(wide)[:6]:
        tl, total, cols = v[:3]
        if len(v) > 4 and v[4] == "bookreview":
            lines.append("  - %s:%d  %s: 「%s」（本なら書名に書誌ページのリンク。本でなければ直前に "
                         "<!-- booklink-review: 本でない理由 --> を書く。この印の付いた箇所は最終チェックの別モデルが読む）"
                         % (path, tl, cols[0][0], cols[0][2][:60]))
            continue
        if len(v) > 4 and v[4] == "book":
            lines.append("  - %s:%d  本を挙げる行に、その本の実物ページ（出版社・書店・図書館の書誌）へのリンクが無い"
                         "（%s）: 「%s」" % (path, tl, cols[0][0], cols[0][2][:60] + ("…" if len(cols[0][2]) > 60 else "")))
            continue
        if len(v) > 4 and v[4] == "code":
            lines.append("  - %s:%d  コードブロックの中の文章 %d行が本文幅 %dpx を超える（最長 約%dpx。折り返されず、画面では"
                         "右が切れ、印刷では切り取られる）。例: 「%s」" % (
                             path, tl, v[5], PRINT_WIDTH, total, cols[0][2][:40] + "…"))
            continue
        lines.append("  - %s:%d  表の最小幅が約 %dpx で、印刷の本文幅 %dpx を超える（右端の列が印刷で切れる）。広い列: %s" % (
            path, tl, total, PRINT_WIDTH, "、".join("「%s」%dpx（改行できない並び「%s」）" % (
                n[:12], w, r[:40] + ("…" if len(r) > 40 else "")) for n, w, r in cols[:3])))
    more = len(dia) + len(num) + len(seq) + len(wide) - len(lines)
    if more > 0:
        lines.append("  ほか %d 件" % more)
    return "\n".join(lines)


RESOLVE = (
    "解消法:\n"
    "  図 → python .claude/hooks/render_diagrams.py <文書.md>（グローバルなら ~/.claude/hooks/render_diagrams.py）。"
    "Mermaid を figures/ に SVG で描き出し、図の直前に画像を差し込み、元の図は <details> に畳む。"
    "できた SVG もコミットする。\n"
    "  番号 → 表の順位・No. を上から 1,2,3… の連番にし、見出しの番号と揃える（同点は表の並び順で決め、"
    "その決め方を表の前に1文で書く）。\n"
    "  表の幅 → 見出しの &numsp;・&nbsp;・&#8288; の水増しをやめる、長い URL は [短い表示名](URL) にする、"
    "英語の長い語・型番は <br> や空白で割る、列を減らすか表を2つに分ける。最小幅の推定は印刷の本文幅 595px 以下に。\n"
    "  本当に意図した違いなら、図・表の直前の行に <!-- render-ok: 理由 --> / <!-- numbering-ok: 理由 --> / "
    "<!-- width-ok: 理由 -->（10字以上）。\n"
    "  本のリンク → 書名を [『書名』](出版社・書店・図書館の書誌の URL) にする（書名の列のセルに1冊ずつ。出版社名だけ・"
    "トップページ・同じ URL の使い回し・出典番号 [6]・#見出し は数えない）。URL は実際に開いて確かめたものだけ。\n"
    "  コードブロックの文章 → 文章は ``` で囲まず通常の段落にする（画面幅で折り返す。手で改行を足さない）。"
    "行内の改行を保つなら行末に \\ を付ける。箇条は - にする。コピー用の原稿もコードブロックにしない。")


TIME_BUDGET = float(os.environ.get("REPORT_RENDER_TIME_BUDGET", "20"))
# 時間の上限（秒）。settings.json の Stop フックは timeout 無し＝既定 60 秒で殺され、殺されると何も出ない
# （2026-10-12 Fable 攻撃検証: 日付名の新規600本をターン内でコミットすると 94秒で無言）。超えたら残りは
# 「未検査」と知らせる（黙って通さない）。


def _key(p):
    return os.path.normcase(os.path.abspath(p))


def _dirty(root):
    """作業ツリーで未コミットの文書（変更・未追跡）の相対パス（/ 区切り）。取れなければ空＝全部コミット済み扱い。"""
    out = set()
    try:
        ents = (nd._git(root, ["-c", "core.quotepath=false", "status", "--porcelain", "-z", "-uall"]) or "").split("\0")
    except Exception:
        return out
    i = 0
    while i < len(ents):
        e = ents[i]
        i += 1
        if len(e) < 4:
            continue
        if e[0] in "RC":
            i += 1
        out.add(e[3:].replace("\\", "/"))
    return out


def _authored(full, authored):
    """このターンで Claude 自身が書いた（と transcript から言える）ファイルか。止めるのはこれだけ。
    transcript が読めないときは空集合＝何も止めず知らせるだけ（安全側の警告）。"""
    return _key(full) in authored


_GIT_COMMIT = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(?:&\s*)?[\"']?(?:\S*[/\\])?git(?:\.exe)?[\"']?"
                         r"(?:\s+(?:-[Cc]\s+\S+|--?[A-Za-z][\w-]*(?:=\S+)?))*\s+commit(?:\s|$)")


def _runs_git_commit(cmd):
    """シェルのコマンドが git commit を実行するか（区切り ; && || | 改行 ごとに、先頭の語が git でサブコマンドが
    commit のとき）。echo "git commit"・grep "git commit"・git log --grep commit・git commit-tree は数えない
    （2026-10-20 Fable 攻撃検証: 文字列に含むだけで他人のターン内コミットを自分のものにして止めた）。"""
    for seg in re.split(r"[;\n|]|&&|\|\|", cmd):
        if _GIT_COMMIT.match(seg.strip()):
            return True
    return False


def on_stop(ev):
    if ev.get("stop_hook_active") or nd is None:
        return
    bk_set_transcript(ev.get("transcript_path"))  # booklink-ok の引用を依頼者の発言と照合する
    deadline = time.time() + TIME_BUDGET
    since, calls = (None, [])
    if ev.get("transcript_path"):
        since, calls = nd.read_turn(ev["transcript_path"])
        since, _how = nd.turn_start(ev["transcript_path"], since)  # 時刻が取れなくても HEAD 比較（無言）に戻さない
    cwd = ev.get("cwd") or os.getcwd()
    try:
        paths = set(nd._touched_files(calls, cwd))
    except Exception:
        paths = set()
    roots = []
    for p in [cwd] + sorted(paths):
        r = nd._git_root(p)
        if r and os.path.normcase(os.path.abspath(r)) not in [os.path.normcase(os.path.abspath(x)) for x in roots]:
            roots.append(r)  # c:\ と C:\ の違いで同じリポを2回検査し、同じ違反を2回出していた（2026-10-20 実運用）
    # 書き込み系ツールの file_path（文字列だけ）とシェルの書き込み先（> >> tee sed -i cp/mv の宛先 等）。読んだだけは含めない
    written = nd.written_paths(calls, cwd)
    authored = {_key(p) for p in written}
    # スクリプトで生成した文書も自分が書いたものに数える（2026-10-20 追加）。WHY: 印刷で列が切れた要レビュー一覧の表は
    #   Claude が build_review_table.py を直して実行し、生成した .md をターン内でコミットしていた。transcript には
    #   .md のパスが出ないので、旧版は「自分で書いていない」として知らせるだけになる（依頼者の元事象を止められない）。
    #   このターンで Claude が git commit を実行したなら、ターン内の手元のコミットで変わったファイルを数える
    #   （git commit を実行していないターン＝定期ジョブ・別セッションのコミットでは使わない）。
    #   「ターン開始以降に更新した未コミットの変更」も数えた初版は、配布直後の実運用で、同じ作業ツリーで並行する
    #   別セッションが書きかけの未追跡ファイル（Soulful-Content の nt-102 の book_brief）で止めた → 外した。
    #   その代わり、スクリプトで生成してまだコミットしていない .md は知らせるだけ（コミットしたターンで止まる）。
    ran_commit = any(n in ("Bash", "PowerShell") and isinstance(i, dict) and isinstance(i.get("command"), str)
                     and _runs_git_commit(i["command"]) for n, i in calls or [])
    block, warn, split, order, unchecked, foreign = [], [], [], [], [], []
    for root in roots:
        if time.time() > deadline:
            unchecked.append((root, "全部"))
            continue
        changed = [r for r in nd.changed_files(root, since) or [] if not nd.is_fixture(r)]  # fixture は欠陥版を置く場所
        if ev.get("transcript_path") and since is not None and ran_commit:
            authored |= nd.local_commit_paths(root, since)
        bl = nd.Baseline(root, since)  # ターン開始時点の版（ls-tree・diff -M・cat-file --batch の各1回）
        if since is not None:
            new = [r for r in changed if bl.is_new(r)]  # git mv したものは旧パスがあるので新規にしない
            split += [(os.path.join(root, d), v) for d, v in split_reports(new)]
            order += [(os.path.join(root, d), n, first) for d, n, first in oldest_first_batches(new)]
        texts = {}
        for rel in changed:
            if os.path.splitext(rel)[1].lower() not in (".md", ".markdown"):
                continue
            try:
                with io.open(os.path.join(root, rel), encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except Exception:
                continue
            if "```" in text or "~~~" in text or "|" in text or "『" in text:
                texts[rel] = text
        bases = bl.texts(sorted(texts)) if texts else {}
        dirty = _dirty(root) if texts else set()
        left = sorted(texts)
        while left and time.time() <= deadline:
            rel = left.pop(0)
            full = os.path.join(root, rel)
            (bd, bn, bs, bw), (wd, wn, ws, ww) = classify(texts[rel], bases.get(rel), os.path.dirname(full), name=rel)
            if not _authored(full, authored):
                # このターンで Claude 自身が書いていないファイル（git pull・別セッションのコミット・checkout で入った）は
                # 止めない（2026-10-12 Fable 再検証: README しか触っていないのに pull で入った欠陥で止めた）。
                # 知らせるのも件数と例3本の1行だけ（2026-10-20 依頼者指摘: pull で入った book_briefs 等の既存違反が
                # 1本ずつ数十行並んで画面を埋めた。このセッションでは直さない文書の詳細は、読み手の時間を使うだけ）。
                # 1行に畳むのは、コミット済みで入ってきた文書だけ。未コミット（作業ツリーの変更・未追跡）の文書は pull 由来では
                # ありえず、transcript から書き込み先を取れない自分のスクリプト生成・変数パスの heredoc でありうるので、
                # 従来どおり詳細を出す（2026-10-20 Fable 攻撃検証: 自分で生成した .md が「自分で書いていない」と誤説明された）。
                # transcript が無いときも従来どおり詳細（安全側）。
                if not (wd or wn or ws or ww or bd or bn or bs or bw):
                    continue
                if ev.get("transcript_path") and rel.replace("\\", "/") not in dirty:
                    foreign.append(full)
                    continue
                wd, wn, ws, ww = wd + bd, wn + bn, ws + bs, ww + bw
                bd, bn, bs, bw = [], [], [], []
            if bd or bn or bs or bw:
                block.append(_fmt(full, bd, bn, bs, bw))
            if wd or wn or ws or ww:
                warn.append(_fmt(full, wd, wn, ws, ww))
        if left:
            unchecked.append((root, "%d本" % len(left)))
    notes = []
    if foreign:
        notes.append("このターンにコミット済みで入ってきた文書（pull・別セッションのコミット・checkout）で、transcript から"
                     "自分の書き込みと確認できなかった%d本に、印刷の違反がある。止めない（例: %s%s）。" % (
                         len(foreign), "、".join(os.path.basename(f) for f in foreign[:3]),
                         " ほか%d本" % (len(foreign) - 3) if len(foreign) > 3 else ""))
    if unchecked:
        msg = ("report_render_guard: %g秒を超えたので一部の文書を検査していない（%s）。図・番号・連番の違反が無いことは"
               "確認できていない。" % (TIME_BUDGET, "、".join("%s 未検査 %s" % u for u in unchecked)))
        sys.stderr.buffer.write((msg + "\n").encode("utf-8"))
        sys.stderr.buffer.flush()
        notes.append(msg)
    if split:
        notes.append("このターンで、同じフォルダに同じ日付・同じ主題の新しい文書を2本以上作った。読み手はどちらを読めば"
                     "よいか迷う（2026-10-06 依頼者「なんでこの2つ分けてんの？1つにまとまってる方が助かる」）。"
                     "一覧・付録は本体の文書の付録にして1本にする:\n" + "\n".join(
                         "  - %s: %s" % (d, "、".join(v[:4])) for d, v in split[:6]))
    if order:
        notes.append("このターンで作った、日付で始まる名前のファイルは GitHub では名前の昇順＝古い順に並ぶ"
                     "（2026-10-07 依頼者「古い記事が一番上になっているのは不都合…新しい記事から」）。"
                     "新しい順の番号（0001_ が最新）を先頭に付けるなど、名前の昇順が新しい順になるようにする:\n" + "\n".join(
                         "  - %s: %d本（先頭は %s）" % (d, n, first) for d, n, first in order[:6]))
    if block:
        _record_firing("report_render_guard", ev)
        parts = [
            "【見る場所で壊れるレポート】このターンで作成・変更した図・表に、印刷・PDF で消える図、"
            "見出しと表で食い違う番号、連番になっていない番号の列、印刷で右端が切れる幅の表、"
            "折り返されずに右が切れるコードブロックの中の文章、または本の実物ページへのリンクが無い書名がある"
            "（2026-10-05 依頼者指摘: 印刷用で §3 の図が空、全51行動の表の No. ずれ／2026-10-20: 印刷で"
            "「重要メッセージ」の列が途中から欠けて読めない／2026-10-29: コードブロックに入れた紹介文が右で途切れた／"
            "2026-12-20: 「それから、リンクになってない。このように本がリンクになっていないことは、修正と再発防止をして。」）。\n" + "\n".join(block) + "\n" + RESOLVE]
        if notes:
            parts.append("（あわせて）" + "\n".join(notes))
        _emit({"decision": "block", "reason": "\n".join(parts)})
    elif warn or notes:
        if notes:
            _record_firing("report_render_guard_warn", ev)
        msg = []
        if warn:
            msg.append("このターンで変わった文書に、印刷で消える図・番号の食い違い・連番崩れ・印刷幅を超える表・リンクの無い書名がある。"
                       "前からある違反か、transcript から自分の書き込みと確認できない未コミットの文書なので止めない。\n" + "\n".join(warn[:5])
                       + ("\n  ほか %d 本" % (len(warn) - 5) if len(warn) > 5 else ""))
        msg += notes
        _log_warn("report_render_guard", "\n".join(msg), ev)



# ---- I の commit 時の検査（--commit-gate・PreToolUse Bash|PowerShell。2026-12-20 第2版） ----
# WHY: Stop の検査は「このターンで Claude 自身が書いた」文書しか止めない。依頼者の本体レポートはサブエージェントや
#   スクリプトが書くことがあり（2026-12-20 Fable 攻撃検証 中2: SubagentStop の登録0）、その経路では止まらなかった。
#   commit の直前なら、書いた人が誰でも、ステージした版を HEAD の版と比べられる（cite_gate と同じ系統）。
# 不変条件（第2版。第3版で下のとおり作業ツリーの全部に広げた）: git commit でステージされる .md の I の違反のうち、HEAD の版に無い行の
#   違反があれば commit を止める（終了コード 2・stderr）。触れていない既存の違反は止めない。
# 第3版（2026-12-20 Fable 再検証の重大1・2・中4）:
#   ・同じコマンドの中の git add → git commit（PreToolUse の時点ではまだステージされていない）・bash -c・python から・
#     git の別名でも止めるため、ステージした版ではなく作業ツリーの全部（変更・追加・未追跡の .md と、ステージした版）を
#     HEAD の版と比べる。誰が書いた行でも、HEAD に無い行の違反があれば止める。
#   ・commit 先のリポ: cd / Set-Location / pushd / git -C / --git-dir / --work-tree の行き先（引用符・空白・Git Bash の
#     /c/… ・同じコマンドの中の変数 R=…; $R を解く）。見つからなければコマンドの中の絶対パスと cwd のリポ。
#     git commit を実行するのにリポが分からなければ止める（黙って通さない）。
#   ・git core.hooksPath の pre-commit は採らない: 51 リポのうち Soulful-Content が既に core.hooksPath=.githooks を使っており
#     一律に設定すると壊す・.git/config は版管理されず配布を確かめられない（2026-12-20 実測）。
_CG_WORD = re.compile(r"\bcommit\b", re.I)
_CG_TOK = re.compile(r"(?:[^\s\"']+|\"[^\"]*\"|'[^']*')+")
_CG_ASSIGN = re.compile(r"(?:^|[;&|\s(])(?:export\s+|set\s+)?\$?(?:env:)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s;&|]+)")
_CG_DIRCMD = re.compile(r"^(?:cd|Set-Location|sl|pushd|chdir|-C|--git-dir|--work-tree|-LiteralPath|-Path)$", re.I)


def _cg_git(root, *a):
    import subprocess
    try:
        p = subprocess.run(["git", "-C", root, "-c", "core.quotepath=false"] + list(a), capture_output=True, timeout=20)
    except Exception:
        return None
    return p.stdout.decode("utf-8", "replace") if p.returncode == 0 else None


def _cg_path(tok, cwd):
    t = os.path.expanduser(tok.strip().strip("\"'").rstrip(")"))
    t = re.sub(r"^\$(?:HOME|\{HOME\}|env:USERPROFILE)", os.path.expanduser("~").replace("\\", "/"), t, flags=re.I)
    m = re.match(r"^/([a-zA-Z])(/.*)?$", t)
    if m and not os.path.exists(t):
        t = m.group(1).upper() + ":" + (m.group(2) or "/")
    if not t or t.startswith("-"):
        return None
    return t if os.path.isabs(t) else os.path.join(cwd, t)


def _cg_root(p):
    if not p:
        return None
    d = p.rstrip("/\\")
    if os.path.basename(d).lower() == ".git":
        d = os.path.dirname(d)
    for _ in range(3):
        if os.path.isdir(d):
            break
        d = os.path.dirname(d)
    if not os.path.isdir(d):
        return None
    r = (_cg_git(d, "rev-parse", "--show-toplevel") or "").strip()
    return os.path.normcase(os.path.abspath(r)) if r else None


def _cg_root_exact(p):
    """p（実在するフォルダ）を含むリポの根。p が無ければ None（親へさかのぼって別のリポを当てない。第4版・重大1）。"""
    if not p or "$" in p or not os.path.isdir(p):
        return None
    d = p.rstrip("/\\")
    if os.path.basename(d).lower() == ".git":
        d = os.path.dirname(d)
    r = (_cg_git(d, "rev-parse", "--show-toplevel") or "").strip()
    return os.path.normcase(os.path.abspath(r)) if r else None


_CG_SEG = re.compile(r"&&|\|\||;|\n|\|(?!\|)|\bdo\b|\bthen\b|\belse\b|\bdone\b|\bfi\b")
_CG_FOR = re.compile(r"\bfor\s+([A-Za-z_]\w*)\s+in\s+([^;\n]*?)\s*;?\s*do\b")
_CG_PSFOR = re.compile(r"foreach\s*\(\s*\$([A-Za-z_]\w*)\s+in\s+([^)]*)\)", re.I)


def cg_targets(cmd, cwd):
    """(実行するか: "strict"|"loose"|None, [commit 先のリポの根], [解けなかった行き先]) 。
    第4版（重大1）: コマンドを左から区切りごとにたどり、cd のたびに「今いる場所」を更新して相対パスを解く。
    commit を実行する区切りごとに、その時点の場所（git -C / --git-dir / --work-tree があればそれ）を行き先にする。
    for v in A B; do … "$v" … のループの変数は、並べた値（*/ は今いる場所で展開）に置き換えて全部を見る。"""
    import glob as _glob
    vars_ = {}
    for m in _CG_ASSIGN.finditer(cmd):
        vars_[m.group(1)] = m.group(2).strip("\"'")
    loops = {}
    for m in list(_CG_FOR.finditer(cmd)) + list(_CG_PSFOR.finditer(cmd)):
        loops[m.group(1)] = [x.strip("\"'") for x in re.split(r"[\s,]+", m.group(2).strip()) if x.strip("\"'")]

    def sub(x):
        return re.sub(r"\$\{?(?:env:)?([A-Za-z_][A-Za-z0-9_]*)\}?", lambda m: vars_.get(m.group(1), m.group(0)), x)

    cur, roots, unresolved, kind = cwd, [], [], None
    flat_all = re.sub(r"[\"'()]", " ", sub(cmd))
    aliases = None

    def is_commit(seg_flat, here):
        nonlocal aliases
        if _runs_git_commit(seg_flat):
            return "strict"
        if aliases is None:
            aliases = set()
            for ln in (_cg_git(here if os.path.isdir(here) else cwd, "config", "--get-regexp", r"^alias\.") or "").splitlines():
                k, _sp, v = ln.partition(" ")
                if re.match(r"^\s*!?\s*(?:git\s+)?commit\b", v):
                    aliases.add(k.split(".", 1)[-1])
        if any(re.search(r"\bgit(?:\.exe)?\s+(?:-\S+\s+)*" + re.escape(al) + r"(?:\s|$)", seg_flat) for al in aliases):
            return "strict"
        if _CG_WORD.search(seg_flat) and re.search(r"\bgit\b|subprocess|gitpython|pygit2|dulwich", seg_flat, re.I):
            return "loose"
        return None

    def resolve(tok, here):
        if "$(" in tok:
            if re.search(r"\$\(\s*git\s+rev-parse\s+--show-toplevel\s*\)", tok):
                return _cg_root_exact(here)
            return None
        return _cg_path(tok, here)

    def expand(tok):
        m = re.search(r"\$\{?([A-Za-z_]\w*)\}?", tok)
        if m and m.group(1) in loops:
            out = []
            for v in loops[m.group(1)]:
                if any(ch in v for ch in "*?["):
                    out += [x for x in _glob.glob(os.path.join(cur, v))]
                else:
                    out.append(tok.replace(m.group(0), v))
            return out
        return [tok]

    text = sub(cmd)
    text = re.sub(r"\bbash\s+-c\s+|\bsh\s+-c\s+", " ; ", text)
    for seg in _CG_SEG.split(text):
        seg = seg.strip().lstrip("(").strip()
        if not seg:
            continue
        toks = [re.sub(r"[\"']", "", m.group(0)) for m in _CG_TOK.finditer(seg)]
        if not toks:
            continue
        head = toks[0].rstrip(")")
        if re.match(r"^(?:cd|Set-Location|sl|pushd|chdir)$", head, re.I):
            args = [t for t in toks[1:] if not re.match(r"^-(?:LiteralPath|Path)$", t, re.I)]
            if args:
                a0 = args[0] if "$(" in args[0] else args[0].rstrip(")")
                nxt = resolve(a0, cur)
                cur = nxt if nxt else "$UNRESOLVED"
            continue
        if head.lower() == "popd":
            cur = cwd
            continue
        segf = re.sub(r"[\"'()]", " ", seg)
        k = is_commit(segf, cur)
        if not k:
            continue
        kind = "strict" if "strict" in (kind, k) else k
        dest = None
        for i2, t in enumerate(toks):
            kv = re.match(r"^--(?:git-dir|work-tree)=(.+)$", t)
            if kv:
                dest = kv.group(1)
            elif t == "-C" and i2 + 1 < len(toks):
                dest = toks[i2 + 1]
        cands = expand(dest) if dest else [cur]
        for c in cands:
            p = resolve(c, cur) if c != cur else (None if cur == "$UNRESOLVED" else cur)
            r = _cg_root_exact(p) if p else None
            if r:
                if r not in roots:
                    roots.append(r)
            else:
                unresolved.append(c)
    if kind is None and _CG_WORD.search(flat_all) and re.search(r"\bgit\b|subprocess", flat_all, re.I):
        kind = "loose"
        r = _cg_root_exact(cwd)
        if r:
            roots.append(r)
    return kind, roots, unresolved


def _cg_changed_md(root):
    """[(今の名前, HEAD での名前, 未追跡か)]：作業ツリーで HEAD と違う .md。名前の変更は元の名前の HEAD の版と比べる（第4版・中5）。"""
    out = _cg_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if out is None:
        return []
    names, parts, k = [], out.split("\0"), 0
    while k < len(parts):
        e = parts[k]
        k += 1
        if len(e) < 4:
            continue
        st, rel, orig = e[:2], e[3:], None
        if "R" in st or "C" in st:
            orig = parts[k] if k < len(parts) else None
            k += 1
        if st.strip() in ("D", "DD") or st[0] == "D" and st[1] in " D":
            continue
        if os.path.splitext(rel)[1].lower() in (".md", ".markdown"):
            names.append((rel, orig or rel, st == "??"))
    return names


def _bk_session_text(path):
    """依頼者のセッションの transcript（親と、同じセッションのサブエージェント全部）の生の文字列。未追跡の文書を
    このセッションが書いたかを見るのに使う。読めなければ None。"""
    if not path:
        return None
    m = re.match(r"^(.*)[\\/]subagents[\\/][^\\/]+$", path)
    main = (m.group(1) + ".jsonl") if m else path
    sess = main[:-6] if main.endswith(".jsonl") else main
    files = [main] + sorted(__import__("glob").glob(os.path.join(sess, "subagents", "*.jsonl")))
    buf = []
    for f in files[:60]:
        try:
            with io.open(f, encoding="utf-8", errors="replace") as fh:
                buf.append(fh.read())
        except Exception:
            pass
    return "\n".join(buf) if buf else None


def commit_gate(ev):
    ti = ev.get("tool_input") or {}
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(cmd, str) or not _CG_WORD.search(cmd) and not re.search(r"\bgit\b", cmd):
        return 0
    cwd = ev.get("cwd") or os.getcwd()
    kind, roots, unresolved = cg_targets(cmd, cwd)
    if not kind:
        return 0
    bk_set_transcript(ev.get("transcript_path"))
    if unresolved and kind == "strict":
        # 同じコマンドで作る空のリポの初回 commit（--allow-empty で git add も無い）だけは見る文書が無い
        fresh = re.search(r"\bgit\b[^;&|\n]*\binit\b", cmd) and re.search(r"--allow-empty\b", cmd) and not re.search(r"\bgit\s+add\b|\.(?:md|markdown)\b", cmd)
        if not fresh:
            msg = ("report_render_guard（commit 時）: git commit の行き先のリポが分からないので止めた（%s）。本を挙げる行のリンクの"
                   "検査を黙って飛ばさないため。git -C <リポの絶対パス> commit … の形で、実在するリポを指して実行し直す。"
                   % "、".join(sorted(set(unresolved)))[:200])
            sys.stderr.buffer.write((msg + "\n").encode("utf-8"))
            return 2
    sess = None
    bad, warn, t0 = [], [], time.time()
    for root in roots:
        for rel, orig, untracked in sorted(_cg_changed_md(root)):
            if (nd is not None and nd.is_fixture(rel)) or not book_on_path(rel) or time.time() - t0 > 40:
                continue
            old = _cg_git(root, "show", "HEAD:" + orig)
            texts = []
            try:
                full = os.path.join(root, rel)
                if os.path.isfile(full) and os.path.getsize(full) < 3000000:
                    with io.open(full, encoding="utf-8", errors="replace") as fh:
                        texts.append(fh.read())
            except Exception:
                pass
            staged = _cg_git(root, "show", ":" + rel)
            if staged is not None and staged not in texts:
                texts.append(staged)
            v = []
            for text in texts:
                v = [x for x in new_book_violations(text, old, rel) if x[4] == "book"]  # REVIEW は commit を止めない
                if v:
                    break
            if not v:
                continue
            if untracked and staged is None:
                # 第4版（中5）: ステージされていない未追跡の文書は、このセッション（親とサブエージェント）が書いたものだけ止める。
                # 別のセッションの書きかけは知らせるだけ（stop_warn.log）
                if sess is None:
                    sess = _bk_session_text(ev.get("transcript_path")) or ""
                base = os.path.basename(rel)
                # 同じコマンドの git add -A / git add . / git add <その文書かフォルダ> で入るなら止める
                adds = " ".join(re.findall(r"\bgit\b[^;&|\n]*?\badd\b([^;&|\n]*)", cmd))
                added = bool(re.search(r"(?:^|\s)(?:-A|--all|\.|\*|:/)(?:\s|$)", adds)) or any(
                    seg and (rel.startswith(seg.strip("./\\\"'")) or base == os.path.basename(seg.strip("\"'")))
                    for seg in re.findall(r"[^\s]+", adds) if not seg.startswith("-"))
                if not added and not (sess and (base in sess or rel in sess)):
                    warn.append(_fmt(os.path.join(root, rel), [], [], [], v))
                    continue
            bad.append(_fmt(os.path.join(root, rel), [], [], [], v))
    if warn:
        _log_warn("report_render_guard_commit_gate_untracked", "\n".join(warn), ev)
    if not bad:
        return 0
    _record_firing("report_render_guard_commit_gate", ev)
    msg = ("report_render_guard（commit 時）: commit するリポの .md（ステージ前・未追跡も含む）に、本を挙げているのにその本の"
           "実物ページ（出版社・書店・図書館の書誌）へのリンクが無い行がある（2026-12-20 依頼者「それから、リンクになってない。"
           "このように本がリンクになっていないことは、修正と再発防止をして。」）。書いたのが誰でも、HEAD に無い行は止める。\n"
           + "\n".join(bad[:8]) + "\n"
           "直し方: 書名を [『書名』](書誌の URL) にする（1冊ずつ・実際に開いて確かめた本のページ。検索結果・短縮 URL・"
           "トップページは不可）。依頼者がリンクを付けないと言った場合だけ、その表・行の直前に "
           "<!-- booklink-ok: 「依頼者の発言をそのまま引用」 -->（transcript の依頼者の発言と照合する）。")
    sys.stderr.buffer.write((msg + "\n").encode("utf-8"))
    sys.stderr.buffer.flush()
    return 2


def _log_warn(name, text, ev):
    """止めない警告を ~/.claude/logs/stop_warn.log に残す（画面には出さない）。
    WHY（2026-11-04 依頼者「大量のStop says:、ユーザーに知らせる意味あんのか？」）: systemMessage は
    依頼者の画面にだけ出て、モデルには届かない。止めない警告は依頼者がすることが無く、直す側にも届かないまま
    Stop のたびに並んでいた（直近3日で report_render_guard 143回・near_duplicate_guard 78回）。直させたい違反は
    block で返す（モデルに届く）。止めない警告が増えていないかは、このログの行数で確かめる。
    STOP_WARN_LOG でログの場所を変えられる（テスト用）。"""
    try:
        p = os.environ.get("STOP_WARN_LOG") or os.path.join(os.path.expanduser("~"), ".claude", "logs", "stop_warn.log")
        if not os.path.isdir(os.path.dirname(p)):
            os.makedirs(os.path.dirname(p))
        with io.open(p, "a", encoding="utf-8") as f:
            f.write(u"%s\t%s\t%s\t%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), ev.get("session_id") or "", name,
                                            text.replace("\n", " / ")))
    except Exception:
        pass


def _emit(obj):
    sys.stdout.buffer.write(json.dumps(obj).encode("utf-8"))
    sys.stdout.buffer.flush()


def main():
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    if "--commit-gate" in sys.argv[1:]:
        try:
            rc = commit_gate(ev)
        except Exception as e:  # 黙って通さない
            sys.stderr.buffer.write(("report_render_guard --commit-gate: %r\n" % (e,)).encode("utf-8"))
            rc = 0
        sys.exit(rc)
    try:
        on_stop(ev)
    except Exception as e:  # 黙って通さない: 壊れたことは見える形で知らせる
        sys.stderr.buffer.write(("report_render_guard: %r\n" % (e,)).encode("utf-8"))


if __name__ == "__main__":
    if "--commit-gate" in sys.argv[1:]:
        main()
    try:  # one block per hook per human instruction (stop_once.py, 2026-11-22)
        import stop_once
        stop_once.install("report_render_guard")
    except Exception:
        pass
    main()
