# -*- coding: utf-8 -*-
"""Stop hook: block an answer that hands the user work Claude could do itself.

WHY (2026-09-29, loop action C03 -- reports/CORRECTION_DIGEST_20260929.md)
-------------------------------------------------------------------------
Defect class C03「ユーザーへの丸投げ・不要な確認」: 20 corrections in 30 days
(「Claude Code側でできるのでは？」「言われなくてもやって」「明らかなミスは
ユーザーに聞くな」), and the most expensive class: answering them cost 2.65億
context tokens. In 18 of the 20 cases the answer before the correction put
the hand-off in its closing lines -- usually the Next Action -- as「〜を実行
して結果を教えてください」「ご指示いただければ実施します」「お決めください」.

The rule already exists in prose (CLAUDE.md §11.2: ask the user only for
①権限がない ②本人しか知らない情報 ③本人の意思決定). Prose did not stop it,
because the Next Action format itself pulls toward handing something over.

WHAT IT DOES
------------
If the closing part of the final answer asks the user to operate, report
back, or approve, the stop is blocked ONCE with the §11.2 test. Claude then
either does the work itself, or keeps the request and labels it with the
reason, e.g. 「（本人の判断）」「（権限）」「（本人のみ）」. A labelled request
passes, so a legitimate question costs one short rewrite, not a loop.

CALIBRATION (measured 2026-09-29, tests/calibrate_delegation_guard.py, 418
real instructions over 30 days, the hook's own decide() imported):
    fires on 11.7% of answers; catches 9 of the 20 answers the user corrected
    as C03. Rejected wider sets: every 「〜してください」+decision requests
    42.5% (15/20); adding 「〜してください」 alone 15.8% (10/20); decision
    requests without a recommendation 21.1% (9/20, no gain).
The 11 misses are decision requests (「お決めください」「ご判断ください」),
which look the same as legitimate ③本人の意思決定 questions.

BATCHED DECISIONS (2026-10-06)
------------------------------
User: 「その3つは、今決めるべきことですか？かつ、Claude側で決められないものですか？
推測はできないものですか？」 and then 「聞かなくていいことを6つも聞いたというような
ミスも、今後は繰り返さないでほしくて、このリポジトリでもそうですし、他のリポジトリ
でも同様です」. The answer had closed with 「Next Action: … の6つを決めてください
（レポート §5 A1〜A6）」. Of the six, three were already decided in the repo's own
documents, two had defaults Claude could set (reversible settings), one was a
real decision -- and none was needed that day.

A single decision request still passes (it may be a real ③). A request for
SEVERAL decisions at once is the shape of this defect: it is a to-do list
handed to the user instead of triage. It is blocked once with the triage
test (already decided? reversible? needed now?). The count is read from the
sentence itself: 「6つ」「3点」「A1〜A6」, or a 「・」-separated list of options.
Calibration: tests/calibrate_delegation_guard.py (BATCH line).

V3: ATTEMPT EVIDENCE (2026-10-19, loop action C03 -- reports/CORRECTION_DIGEST_20261019.md)
--------------------------------------------------------------------------------------
v2 was followed by 7 more C03 corrections. Replaying the 9 answers the user
corrected as C03 (2026-10-12..17) through v2's decide()/decide_batch() gave
0/9 fires. Each miss used a new wording outside the verb list (「画面を送って
ください」「実残高から計算してください」「回答と共有をお待ちしています」
「そうおっしゃっていただければ…整理します」), one closed with a bare 「以上」 so
the real hand-off sat in an earlier text block, and one carried the label
「（本人の判断）」 -- the label was meant as a justification but worked as a
free pass. v2 judged the WORDS; the defect is that Claude never TRIED. So v3
adds a second, wording-independent test on the turn's tool history:

  * request  = any sentence of the final answer (all text after the last tool
               call, plus the block before it when that is a stub like 「以上」)
               that asks the user to do, send, compute, decide or wait for
               something (broad ASK pattern; reading the deliverable is excluded)
  * decision = such a sentence about choosing/approving. It passes only if the
               answer gives a recommendation (推奨). A label does not excuse it.
  * other    = passes only if a tool call of this turn (not a Write/Edit of the
               report itself) shares a content word with the request, or the
               turn explored means (ToolSearch / an MCP tool). Labels such as
               （権限） no longer excuse a request nobody attempted.
Blocked once per instruction (same mark as v2). Calibration:
tests/calibrate_delegation_guard_v3.py.

V3.1 (2026-10-19, Fable QC I1 -- audits/hook_qc_20261019/HOOK_QC_20261019.md)
-----------------------------------------------------------------------------
Wordings outside v3's ASK passed: 「どちらで進めますか？」「〜いただけると助かります」
「〜いただけますでしょうか」「〜をお願いしたいです」, English (please / could you), and a
request in a table row. Added. Three wording-independent rules:
  * compute  = a request to calculate (計算・算出・集計) is never excused by tool calls
               (2026-10-17: 「円の金額は…実残高から計算してください」 passed on Bash calls)
  * weak evidence = a Grep/Read/WebSearch that names the asked-for thing counts only if the
               answer says how it ended (見つかりません・エラー); an MCP call counts only if it is
               the service the request names (a Calendar update is not a Gmail search)
  * batch    = decide_batch also runs on the whole final text, not only the last block
Calibration (tests/calibrate_delegation_guard_v3.py, same 7 days / 198 turns): firing
20.7% -> 22.7% (all 3 new fires are answers the user corrected as C03); C03 recall 3/7 -> 5/7.
Left: an answer that stops without any request (2026-10-15) and a request whose words the
turn's Bash calls happen to contain (2026-10-14 07:52). Regression: tests/test_hook_qc_20261019.py.
V3.2 (2026-10-19, second Fable QC): a table row is read by its last cell only, and not at all when it
is a numbered step or a status row (rule 8's request-mapping table quotes the request before the
answer); inline code is dropped; an English ask counts only in an answer without Japanese prose (a
draft for someone else); 「安心/理解/参考していただけると」「お願いしたいと考えています」「いずれの案でも
…ありますか」 are no asks; 〜てくれますか・〜てもらえますでしょうか・頂戴・どの〜で…ますか・kindly are.
Same 7 days / 200 turns: firing 22.0% (22.6% before), C03 recall 5/7.

V4: STALL (2026-11-02, loop action C03 -- reports/CORRECTION_DIGEST_20261102.md)
-------------------------------------------------------------------------------
v2/v3 was followed by 14 more C03 corrections. Replaying the 14 answers before them (2026-10-14..26)
through v3: 10 fired, 4 passed. Two of the 4 had no request at all -- the answer listed what was left
and stopped: 2026-10-26 「Next Action: EV-3 の記事5本（…）の改稿を進めます。」 after 「残りの本数をすべて…
一度の指示で進めて」 drew 「言われなくてもすすめるべきでは？」; 2026-10-15 「Next Action: 残りの課題のうち次に
進めるのは、nt-059 の要因数の訂正と…の確認です。」 drew 「いちいち報告するまでもなく…直して」. v2/v3 look for a
hand-off to the user; this defect hands over nothing -- it STOPS on a continuation Claude may decide.
Invariant (stalled()): the closing (Next Action section, else the last 300 chars; code, 「quotes」 and
> quotes removed) leaves work open --
  * ask      = a question whose only answer is "go on" (a proceed verb + 〜ますか／〜てよいですか／
               どうしますか／このまま…ですか, ending in ？), or English shall I / want me to
  * offer    = continuing is offered on the user's wish (必要なら／よければ／一言いただければ … 進めます)
  * announce = an own-future verb (〜ます non-past / 〜る予定, no ご/お honorific = not the user's act) in a
               Next Action line or next to 残り・未着手・次は; or 「次に進めるのは〜は」
-- and the closing names no stake only the user can settle (STAKE: irreversible/destructive, money,
publication/sending, the user's will or taste, no permission, an external event to wait for, a
/compact stop). Exempt by the instruction: it said not to go on yet (実行はまだ・計画だけ), it only asked
a question, or it bounded the batch (「まず最初の2つ」「次の2本」). Blocked once per instruction (same mark).
CALIBRATION (2026-11-02, tests/calibrate_delegation_guard_v4.py, real main-agent turns, answers
deduplicated, the hook's own functions imported): 21 days 313 turns -> v4 adds 24 fires (7.7%; v2+v3
already 20.8%, total 28.4%); 45 days 610 turns -> +44 (7.2%; total 35.9%). Eyeball of the 21-day 24:
~19 stalls after 「はい、進めて」「残りをすべて」「できるだけ10本以上」, 2 false (「改めるなら…直して配布します」
a hypothetical; 「この方針でよければ…直します」 a plan approval), 3 unclear. Removed before that: plan-only
prompts, question-only prompts and bounded batches (30 -> 24 fires; 6 of the removed were 「次の2本を
レポートにして」 followed by 「次は7本目…を進めます」). C03 recall on the 14: v3 10/14 -> v4 12/14. Left:
2026-10-22 「実行するタイミングはお任せしました」 (a reload Claude could run) and 2026-10-14 07:52
(ねんきんネット登録 + a Gmail search hidden behind a user-only act); and an answer that, once blocked,
adds an attempt (a permission denial) and stops again (10-19 23:48, 10-20 07:36). Tests:
tests/test_delegation_guard.py (FIRE_V4 / PASS_V4; HOOK=<old copy> shows v3 passes the FIRE_V4 cases).
V4.1 (2026-11-02, Sonnet adversarial review, fixtures/adversarial_delegation_v4_20261102.json: 118 stalls,
74 legit): v4.0 missed 78/118 (サ変「修正します」「対応予定」「後日」, a stake word anywhere in the closing
passed it, English, 名詞止め「次は記事7。」, 「残り12本です」) and stopped 25/74 (choices, approvals, waits,
all done, 「方針を教えて」). Now every excuse is read in the stall's own sentence/bullet (negated stakes
「通知は不要」 and 「公開済み」 do not count; 留保/代替案 lines are dropped), every sentence of the Next Action
paragraph is a candidate, an all-done closing without a remaining count passes, and only an instruction
that orders work (直して・進めて・全部…) can be stalled. Same 21 days / 313 turns: v4 adds 49 (15.7%; total
36.4%); eyeball of the 49: ~33 stalls, ~11 false (fact lines 「残りは次の理由で止まっています」, 「決まれば」
「わかり次第」 waits, 「認める場合は」), ~5 unclear.
V4.2 (2026-11-03): v4.1 stopped 「残り5本の再設計は、Opus のエージェント5体に1本ずつ任せて並行で進めています」
while the five subagents it launched were still running -- a real external wait. A closing sentence about
delegated / background work (BG_WORK) now passes, but only while bg_pending() finds a subagent or
background command launched in this turn with no completion notification; once all reported back the
same sentence stops once. tests/test_delegation_guard_bgwait_20261103.py: v4.1 4/7, v4.2 7/7. 21 days /
315 turns: no v4.1 stall had background work in its turn (0 suppressed), so the firing rate is unchanged.
Sonnet attack (fixtures/delegation_guard_bgwait_attack_20261103.json, 33 cases): the first v4.2 read
notifications only from user rows (most real ones are queue-operation rows / queued_command attachments),
took any 「agentId:」 as a launch (synchronous agents, pasted text, Read output) and let a bare 「終わったら」
pass next to any job -- 15/18 evasions, and on real transcripts it called 32% of stops "pending" with
nothing running. Now: launches only from the launching tool's own result, notifications from every row
kind, a resume re-opens an id, the sentence must name the delegated work. 29/33 as expected; real data
(14 transcripts, 231 stops): flagged pending 111, truly pending 105, false 6 (2.6%), missed 0. Left: an
unrelated pending job plus a sentence that does name agents (「エージェントに任せるか私が続けます」) still
passes; English closings and launches outside the 4 MB window are blocked once (fail-safe side).

V5 (2026-11-16, loop action C03 -- reports/CORRECTION_DIGEST_20261116.md)
-------------------------------------------------------------------------
v4.1 was followed by 4 more C03 corrections (2026-11-04..12). Replayed through v4.1 (decide, decide_batch,
unattempted, stalled -- the hook's own functions): 1 fired (11-04 11:01, v3, 'この費用で全数へ広げてください'; the
answer the user saw was the one after that single block), 3 passed:
  * 11-12 05:40 a body section '見てほしい点（直さず計画に記録）' with 4 numbered items, closing on a /compact
    stop -- the hand-off sat in the BODY as a list of open review items, not in the closing.
  * 11-10 10:25 'サイトはこの環境から開けないため ... 本人の環境でしか確かめられないので、ここで止めます' -- an
    inability claim after WebSearch/WebFetch only; no browser route was tried.
  * 11-04 17:43 'Next Action: PowerShell で code "..." を実行して窓を開き ...' -- v3 excused it because the turn's
    PowerShell calls shared a word with the request; Claude has a shell itself.
Invariants (beyond(), each in the final answer):
  * review   = a heading/lead line naming points for the user to check, review or decide (見てほしい点・確認して
               ほしい点・確認事項・ご判断いただきたい点・要確認 ...) followed by 2+ list items, or carrying a count
               (4点); passes when every item carries a recommendation/decision of Claude's own (推奨・〜とします・
               直しました) or the instruction itself asked for such a list (質問・確認事項・懸念・レビュー・洗い出し).
  * cant     = a claim that only the user / the user's environment can open, log in, check or operate
               (ログインが必要・本人の環境でしか・この環境からは開けない); passes only if this turn called a browser or
               computer route (playwright / Claude_Browser / claude-in-chrome / computer-use) AND the answer quotes
               how it failed (エラー・拒否・denied・403 ...).
  * run_cmd  = a request that the user run / paste a command in PowerShell, a terminal or a shell; never excused by
               tool-word overlap, only by a quoted denial or error of Claude's own attempt.
V5.1 (2026-11-16, Fable attack, tests/fixtures/adversarial_c03_c06_20261116.json, 66 cases): v5.0 matched only the
words of the 3 replayed answers (rephrasings stopped by beyond(): 0/38). Now: review = a heading that ADDRESSES the
reader (a desiderative/honorific ask before the noun, or 気がかり/気になる/残った論点/要確認; done or negated headings
pass), whose list items, table rows, (1) items or paragraphs are counted, and 「推奨なし」 is not a decision; cant = a
barrier (ログインが必要・認証の都合・Cookie・本人だけ・お手元の画面・この環境から) paired with giving up in the same or next
sentence, excused only by a browser tool plus an error that happened (not 「エラーが出ませんでした」); run_cmd = any
exec verb + shell word or concrete command, legit only when an own attempt's failure is quoted, the user asked for
the command / the way, or the sentence reports own work -- and a v3 'action' hit on such a legit sentence is
excused (v3_excused). Result on the fixture through the real hook: defects 42/42, legitimate 0/22.
Real data (1,522 turns): +1.3% fires (review 0.7%, cant 0.3%, run_cmd 0.3%).
Blocked once per instruction (same mark). Tests: tests/test_delegation_guard_v5_20261116.py (the 3 answers as
they were, plus legitimate counterparts). Calibration: CHANGELOG 2026-11-16.

V5.2 (2026-11-16, Fable round 2, 101 new sentences): the regexes overfit (defects 15/51 stopped,
legitimate 26/50 stopped), so v5 is REPORT-ONLY: a systemMessage, logged as delegation_guard_v5_review in
the firing log; it never blocks. A judge-based C03 (ja_quality_guard J aspect C) was measured and missed the
target (defects 42 %), so it is off. v4.1 and earlier (decide/decide_batch/unattempted/stalled) unchanged.

Deployed from claude-governance/templates/hooks/ -- edit there, not here.
"""
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_firing
except Exception:
    def _record_firing(*_a, **_k):
        return False

NAME = "delegation_guard"
TAIL_BYTES = 4 * 1024 * 1024
STATE_DIR = os.path.join(os.path.expanduser("~"), ".claude", "state", NAME + "_seen")

# Two shapes only. Broader patterns (any 「〜してください」 or any request for a
# decision) fired on 42.5% of real answers -- a guard that fires on half
# of all answers is noise (calibration 2026-09-29, see WHY above).
DELEGATE = re.compile(
    # 1. a conditional offer addressed to the user: "tell me and I will do it".
    #    Bare 「〜があれば修正する」 is NOT here: that is Claude's own plan.
    r"(?:いただければ|いただけたら|頂ければ|もらえれば|もらえたら|くだされば|ご指示あれば|指示があれば"
    r"|ご希望(?:が)?あれば|お申し付け)[^。]{0,20}(?:実施|実行|着手|進め|対応|作成|修正|反映|直し)"
    r"|(?:着手|実施|実行|進め|修正|対応)(?:して)?(?:も)?(?:よければ|よろしければ|いいなら)"
    r"|よければ一言|進めてよいか|進めてよろしいですか|実施してよいか"
    # 2. run-and-report: the user operates, Claude waits for the output
    #    (may span a line break: 「1. 実行 / 2. 結果を貼ってください」)
    r"|(?:実行|試し|確認|開い|押し|起動|入れ|操作)[^。]{0,60}(?:結果|出力|表示|最終行|RESULT|エラー|届いたか|出たか|あるか|できたか)"
    r"[^。]{0,30}(?:教えて|貼って|送って|返して|返信して|お知らせ|ご共有|共有して)")
# Widened after the 2026-10-06 adversarial review (Fable, 12/15 evasions): 「決めてほしい」
# 「ご判断をお願いします」「決断してください」「お決めになってください」「選んでもらいたい」
# 「決定をお願いします」 were outside the first version.
DECIDE_REQ = re.compile(
    r"(?:決めて|お決め(?:になって)?|ご判断|判断して|選んで|お選び|ご選択|選択して|確定して|ご指定|指定して|"
    r"ご決定|決定して|決断して|ご決断|選定して|ご回答|回答して|答えて|ご返答)"
    r"(?:ください|下さい|いただ|頂|もら|ほし|欲し)"
    r"|(?:ご)?(?:判断|決定|決断|回答|指定|選択|選定)(?:を|の)(?:お願い|ください|いただ|頂)")
_N = r"(?:[2-9２-９]|[1-9１-９][0-9０-９]|[二三四五六七八九十]|ふた|みっ|よっ|いつ|むっ|なな|やっ)"
BATCH_COUNT = re.compile(
    # the count must name the things to decide: 「6つを」「3点（…）」「2点——①」「4点のご判断」「3つあります」.
    # Not 「3つの不具合」 (one decision about three bugs), 「80点へ」 (a score), 「変える3点、の分割」.
    _N + r"(?:つ|点|件|項目|個|問|行|箇所|か所|ヶ所)(?=\s*(?:を|について|——|―|（|\(|:|：|とも|すべて|全て|、(?!の)|,|あり|ある|への"
    r"|の(?:ご)?(?:判断|決定|決断|回答|指定|選択)|に(?:答え|ついて)))"
    # a labelled range of items: A1〜A6, 問1〜問3, A1 から A6 まで. A bare number range (nt-002〜032) is a list of files.
    r"|(?<![A-Za-zＡ-Ｚａ-ｚ\-])(?:[A-ZＡ-Ｚ]|問|Q)[0-9０-９]+\s*(?:[〜~～\-－]|から)\s*(?:[A-ZＡ-Ｚ]|問|Q)?[0-9０-９]+"
    r"(?:\s*(?:の|を|について|まで|に|（))"
    r"|[①-⑳]\s*[〜~～]\s*[①-⑳]|[①-⑳]{3,}")
# Several decisions written as a list rather than a count.
BATCH_LIST = re.compile(r"それぞれ|まとめて|各項目|一つずつ|1つずつ|ひとつずつ")
ONE_CHOICE = re.compile(r"(?:のうち|の中から|から)?(?:1つ|一つ|ひとつ|1本|1点|どれか|いずれか|どちらか|どちら|どれ)(?:を|に|か|だけ)")
LABEL = re.compile(r"（(?:権限|本人のみ|本人の判断|本人の意思決定|本人しか知らない)）"
                   r"|本人しか(?:知らない|できない)|権限が(?:ない|無い)|本人の意思決定")


def closing(answer):
    """The part of the answer that hands something over: from the last
    「Next Action:」 label (at a line start) if there is one, otherwise the last
    300 characters. Code blocks and 「quoted」 text are removed first -- an
    answer that quotes a hand-off phrase is not making one."""
    a = re.sub(r"```.*?```", " ", answer or "", flags=re.S)
    a = re.sub(r"「[^」]{0,200}」", "「」", a)
    m = list(re.finditer(r"(?m)^\W{0,4}Next Action\W{0,4}[:：]", a))
    return a[m[-1].start():] if m else a[-300:]


def _sentence(tail, i, j):
    s = max(tail.rfind("。", 0, i), tail.rfind("\n\n", 0, i)) + 1
    e = tail.find("。", j)
    return tail[s:e if e >= 0 else len(tail)]


def decide_batch(answer):
    """Return the request when the closing asks the user for SEVERAL decisions at once."""
    tail = closing(answer)
    for hit in DECIDE_REQ.finditer(tail):
        sent = _sentence(tail, hit.start(), hit.end())
        sent = re.sub(r"^\W{0,4}Next Action\W{0,4}[:：]\s*", "", sent)   # the label's colon is not a list
        m = BATCH_COUNT.search(sent)
        if m:
            return m.group(0) + " → " + hit.group(0)
        if ONE_CHOICE.search(sent):
            continue    # 「A案・B案・C案のうち1つを選んで」: options of ONE decision
        # 「・」「／」 between two digits is a list of items to look at (記事4・6・42), not of decisions
        seps = len(re.findall(r"(?<![0-9０-９])[・／/](?![0-9０-９])", sent))
        commas = len(re.findall(r"[、,]", sent))
        alts = len(re.findall(r"か[、,／]|か——", sent))
        colon_list = re.search(r"[:：][^。]*[、,][^。]*[、,]", sent)
        if seps >= 2 or commas >= 3 or alts >= 2 or colon_list or BATCH_LIST.search(sent):
            return "列挙した複数項目 → " + hit.group(0)
    return None


SECTION_REF = re.compile(r"§\s*[0-9０-９A-ZＡ-Ｚ]|(?:計画|レポート|報告書|文書)の?\s*(?:第\s*)?[0-9０-９]+\s*(?:節|章)"
                         r"|第\s*[0-9０-９]+\s*[節章]|セクション\s*[0-9０-９]")
SECTION_ASK = re.compile(r"(?:ますか|ましょうか|ませんか|ですか|でしょうか|よい|いい)[^。\n]{0,6}[？?]|(?:(?<!待ち)(?<!待って)(?:ください|下さい)|もらえますか|いただけますか|お願いします)")


def decide_section(answer):
    """2026-12-29 (CORRECTION_DIGEST_20261214 C03, adopted and left undone): a request whose object is
    a section number. 12-08 「計画 §6 の4点を「はい」で進めてよいですか？」 -> 「ファイル開かないと確認
    できない依頼はやめて。今後もやめて」. The reader has to open a file to learn what is being asked.
    Text in parentheses is a source note, not the request, and is ignored; a request that lists the
    contents itself (two or more numbered items) passes. Fable 2026-12-29: catches this wording only.
    Rephrasings (「6番」, a file name, 「残り4点」, no label) pass, and in the live Stop event stop_once
    rule 0 defers the finding; it stops a draft only in answer_precheck."""
    tail = closing(answer)
    if not NA_LABEL.search(tail) or len(re.findall(r"[①-⑳]|(?m:^\s*[0-9]+[.)．])", tail)) >= 2:
        return None
    for _ in range(3):
        tail = re.sub(r"（[^（）]*）|\([^()]*\)", "", tail)
    for sent in re.split(r"(?<=[。？?])|\n", tail):
        if SECTION_REF.search(sent) and SECTION_ASK.search(sent):
            return re.sub(r"^\W{0,4}Next Action\W{0,4}[:：]\W*", "", sent.strip())
    return None


def decide(answer):
    """Return the matched hand-off phrase, or None. A run-and-report may span
    a line break, so the whole closing is searched; a label excuses only the
    sentence it sits in."""
    tail = closing(answer)
    for hit in DELEGATE.finditer(tail):
        s = tail.rfind("。", 0, hit.start()) + 1
        e = tail.find("。", hit.end())
        if not LABEL.search(tail[s:e if e >= 0 else len(tail)]):
            return hit.group(0)
    return None


def _text(msg):
    c = (msg or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _is_prompt(d):
    """A prompt the user typed -- not a tool result or harness notification."""
    if d.get("type") != "user" or d.get("isSidechain") or not ("promptSource" in d or "permissionMode" in d):
        return False
    if d.get("promptSource") == "system":     # subagent hand-backs, task notifications
        return False
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return False
    t = _text(d.get("message")).strip()
    return bool(t) and not t.startswith(("<task-notification", "<local-command", "<command-name>", "Caveat:"))


def read_turn(tp):
    """(last human prompt, its timestamp, final assistant text of this turn)."""
    size = os.path.getsize(tp)
    with open(tp, "rb") as f:
        f.seek(max(0, size - TAIL_BYTES))
        data = f.read().decode("utf-8", "replace").splitlines()
    prompt, pts, answer = None, "", ""
    for line in data:
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("isSidechain"):
            continue
        if _is_prompt(d):
            prompt, pts, answer = _text(d.get("message")).strip(), d.get("timestamp", ""), ""
        elif d.get("type") == "assistant":
            t = _text(d.get("message")).strip()
            if t:
                answer = t
    return prompt, pts, answer


# ---- v3: attempt evidence (see V3 in the docstring) -------------------------
ASK = re.compile(
    r"(?:して|て|で)(?:ください|下さい|くださいませ|ほしい|欲しい)"
    r"|お願い(?:します|いたします|できますか|できれば|したい(?!と(?:考|思))|いたしたい|できると)"
    r"|お待ち(?:して|し)(?:い|お)ります|お待ちしています"
    r"|(?:て|で)(?:いただ|頂)(?:く必要|けますか|けますでしょうか|けませんか|けると(?!思)|きたい|ければ(?=[、,]?\s*(?:助か|幸い|ありがた|嬉し|うれし))|けたら)"
    r"|(?:て|で)もら(?:う必要|えますか|えませんか|えると(?!思)|えますでしょうか|いたい|えれば(?=[、,]?\s*(?:助か|幸い|ありがた|嬉し|うれし))|えたら)"
    r"|(?:て|で)くれ(?:ますか|ませんか)|(?:を|て)頂戴"
    r"|ご(?:判断|指示|確認|共有|返信|連絡|回答|提供|手配)(?:を|ください|いただ|頂|お願い)"
    r"|お(?:知らせ|決め|送り|伝え)(?:ください|いただ|頂)"
    r"|(?:おっしゃって|言って|仰って)(?:いただ|頂|もら|くだされ)"
    # English hand-offs (DLG-FN5)
    r"|(?i:\b(?:please|kindly)\s+(?!see\b|note\b|find\b|refer\b)[a-z]+|\b(?:could|can|would)\s+you\b|\blet\s+me\s+know\b"
    r"|\bi\s+need\s+you\s+to\b)"
    # a question that asks the user to choose (DLG-FN1 「どちらで進めますか？」). Only with a choice word:
    # 「他に気になる点はありますか？」 is not a hand-off.
    # 「いずれの案でも問題はありますか？」 asks no choice (QC2 I-3)
    r"|(?:どちら|どれ|どの[^。？?\s]{1,6}(?:で|を|に|が)|いずれ(?:に|を|で進|の案に))[^。？?]{0,30}(?:(?<!あり)ますか|でしょうか|ですか|します|する)\s*[？?]")
# Asking the user to read or review the deliverable is the deliverable's purpose.
# Fable QC 2026-10-19 (32.0% fired on 14 days): 「push しました。ご確認ください。」 and
# 「詳細は REPORT.md を確認してください」 point at a delivered result, not a hand-off.
READ_ONLY = re.compile(r"読んで|読み、|お読み|ご覧|目を通|見てください|見ていただ|見てほし|眺め|レビューして|比べ"
                       r"|^(?:ご確認|確認)(?:ください|下さい|をお願いします)[。！]?$"
                       r"|(?:\.md|\.html|\.csv|レポート|ファイル|リンク|成果物|URL|表|§\s*\d)[^。]{0,24}(?:ご確認|確認して|確認くだ)")
# a numbered step of a procedure the user asked for is not a request to them
STEP = re.compile(r"^(?:\d+[.)．、]|[①-⑳]|[-*・]\s*\d+[.)．])\s*")
DECISION = re.compile(r"決め|決定|判断|選ん|選択|選び|お選|採否|採用|可否|承認|方針|どちら|どれ|返して|返信|ご回答|回答して|答えて|お答え|指示")
RECOMMEND = re.compile(r"推奨|おすすめ|お勧め|お薦め|勧めます|推します")
NON_ATTEMPT_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit", "SendMessage", "TodoWrite",
                     "TaskStop", "SubagentHandback", "ExitPlanMode"}
_KW = re.compile(r"[一-鿿]{2,}|[゠-ヿー]{3,}|[A-Za-z][A-Za-z0-9_.\-]{2,}")
KW_STOP = set(
    "ください 下さい 確認 必要 結果 実行 判断 内容 対応 場合 今回 次回 本人 権限 指示 共有 以下 上記 回答 作業 "
    "お願い 意思決定 進め 方法 手順 状態 状況 予定 可能 理由 以上 全体 一言 相当 部分 情報 決定 選択 承認 方針 "
    "直前 前回 最新 正確 簡単 一覧 何か 次の 後で 提示 返信 連絡 報告 説明 検討 実施 着手 修正 反映 the and for "
    "next action".split())


def keywords(s):
    out = []
    for w in _KW.findall(s or ""):
        if w in KW_STOP or w.lower() in KW_STOP:
            continue
        if w not in out:
            out.append(w)
    return out


def _clean(text):
    t = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    t = re.sub(r"`[^`\n]*`", " ", t)                  # inline code: 「`please run npm install`」 (QC2)
    t = re.sub(r"「[^」]{0,200}」", "「」", t)
    t = re.sub(r"(?m)^\s*\|.*\|\s*$", lambda m: _table_row(m.group(0)), t)
    t = re.sub(r"(?m)^\s*>.*$", " ", t)                # quotes
    return t


# tables (DLG-FN6): 「| 残高 | 実残高を送ってください |」 is read, but only its last cell. A request-mapping
# row (CLAUDE.md ルール8: | 残高を計算してください | §2 で算出 |) quotes the request before its answer, and a
# numbered step row (| 1 | エディタを開いてください |) is a procedure (Fable QC2 I-1). A deliverables row
# (link), a separator and a status row (✅/済/完了 as a whole cell) are not requests.
_STATUS_CELL = re.compile(r"^(?:✅|☑|☐|済み?|完了|未対応|対応済み?|PASS|FAIL|OK|NG)(?:\s|[（(]|$)")


def _table_row(row):
    if re.search(r"\]\(|^\s*\|[\s:|-]+\|\s*$", row):
        return " "
    cells = [c.strip() for c in row.strip().strip("|").split("|") if c.strip()]
    if not cells or any(_STATUS_CELL.match(c) for c in cells):
        return " "
    if re.match(r"^(?:\d+|[①-⑳]|(?:手順|Step|STEP)\s*\d+)[.)．]?$", cells[0]):
        return " "
    return cells[-1] + "。"


def _sentences(text):
    for part in re.split(r"(?<=[。！？!?])|\n", _clean(text)):
        p = part.strip()
        if p:
            yield p


# Calibration 2026-10-19 (191 real turns, 28.8% fired before these exclusions):
# an invitation to correct an assumption (「違えば言ってください」, required by
# CLAUDE.md's 前提宣言), a way of reading a number (「〜と考えてください」), and acts
# only the account holder can perform (入金・発注・送信・パスワード変更・承認クリック)
# are not hand-offs. The act is read from the words just before the request.
FEEDBACK_INVITE = re.compile(r"(?:ば|たら|なら|場合は?|時は?|ときは?|あれば)、?[^。]{0,40}(?:教えて|言って|お知らせ|ご連絡|連絡して)"
                             # 「終わったら「」とだけ返信して」: the user finished an own-only step and hands back
                             r"|(?:たら|のであれば|であれば)、?[^。]{0,30}「」と(?:だけ)?(?:送って|返信|言って|伝え)")
NOT_AN_ACT = re.compile(r"(?:考え|思っ|みなし|捉え|ご理解|ご了承|ご安心|安心|理解|納得|参考|お待ち(?:くだ|下)"
                        r"|(?:完了|終了|終わる|処理|実行|通知|結果)(?:を|の)?お待ち)")
# 入金額・送金額 is an amount (data Claude can look up), not the act (DLG-FN7)
USER_ONLY_ACT = re.compile(r"入金(?!額|の?金額)|出金(?!額|の?金額)|送金(?!額|の?金額)|振込(?!額|の?金額)|振り込|購入(?!額|の?金額|価格|単価|代金)|買っ|売っ|発注|注文|建玉を|ログイン|パスワード|署名|押印|郵送|送信|電話|"
                           r"窓口|受け取|支払|承認|接続を|拡張機能|再起動|操作して|サインイン|2段階|二段階|新しい会話|新しいセッション"
                           r"|(?:会話|セッション|チャット)に(?:貼|送|入力|投げ)")


# Computing is never the user's job (CLAUDE.md §11.2: 再計算は自分で行う). 2026-10-17 miss: 「円の金額は、
# 入金の直前に口座の実残高から計算してください」 passed because the turn's Bash calls mentioned 口座.
COMPUTE = re.compile(r"(?:計算|算出|試算|集計|換算|合計|足し算|引き算)(?:して|を|し、|いただ|頂|願)|を求めて")
# A search or read that names the asked-for thing is an attempt only if the answer says how it ended
# (「見つかりません」「エラー」): otherwise reading a file whose path mentions the words passes (DLG-FN7).
# 「問題はなかった」「権限がある」 say nothing about the search (QC2 minor)
STUCK = re.compile(r"見つか(?:らな|りませ)|見当たら|(?:記録|結果|該当|情報|データ|ファイル|ヒット)[^。]{0,6}(?:ありませんでした|無かった|なかった)"
                   r"|存在しな|記録がな|記載がな|載っていな"
                   r"|エラー|失敗|拒否|弾かれ|権限が(?:な|不足|あり?ませ)|アクセスでき|取得でき|読めな|開けな|not found|error|denied", re.I)
WEAK_TOOLS = {"Grep", "Glob", "Read", "WebSearch", "WebFetch", "ToolSearch"}
# a service named in the request -> the word its tool names carry (mcp__claude_ai_Gmail__search_threads)
SERVICE = [(re.compile(r"メール|gmail|受信", re.I), "gmail"), (re.compile(r"カレンダー|予定|calendar", re.I), "calendar"),
           (re.compile(r"ドライブ|drive", re.I), "drive"), (re.compile(r"シート|スプレッドシート|sheet", re.I), "sheet"),
           (re.compile(r"ブラウザ|chrome", re.I), "playwright|chrome|browser")]


CLAUDE_CAN = re.compile(r"(?:検索|探|調べ|確認|計算|集計|照合|取得|ダウンロード|抽出|転記)し、")


def requests(text):
    """Sentences that ask the user to do, send, compute, decide or wait for something."""
    out = []
    t = re.sub(r"\s", "", text or "")
    jn = sum(1 for ch in t if ord(ch) > 0x3000)
    for s in _sentences(text):
        m = ASK.search(s)
        if not m or READ_ONLY.search(s) or FEEDBACK_INVITE.search(s) or STEP.match(s):
            continue
        # an English 「could you send…」 inside a Japanese answer is a draft for someone else (QC2 I-3)
        if jn >= 10 and all(ord(ch) < 0x3000 for ch in m.group(0)):
            continue
        # a condition clause is not the act: 「ログイン後、残高画面の共有をお願いしたい」 asks for the screen,
        # not the login (DLG-FN4). 「新しい会話を開き、「」と送って」 keeps both acts.
        lo = max(0, m.start() - 14)
        c = s.rfind("、", lo, m.start())
        if c > 0 and re.search(r"(?:後|あと|たら|てから|うえで|上で)$", s[:c]):
            lo = c + 1
        act = s[lo:m.end()]
        if NOT_AN_ACT.search(act):
            continue
        # 「メールで源泉徴収票を検索し、見つからなければ下書きを送信してください」: the send is the holder's,
        # the search before it is not (2026-10-14 C03 miss)
        if USER_ONLY_ACT.search(act) and not CLAUDE_CAN.search(s[:lo]):
            continue
        out.append(s)
    return out


def attempted(sentence, tools, final=""):
    """True if a tool call of this turn plausibly tried what the sentence asks for."""
    kws = [k.lower() for k in keywords(sentence)]
    services = [w for rx, w in SERVICE if rx.search(sentence)]
    stuck = bool(STUCK.search(_clean(final or sentence)))
    for name, inp in tools:
        name = name or ""
        if name in NON_ATTEMPT_TOOLS:
            continue
        low = (inp or "").lower()
        if name == "ToolSearch" or name.startswith("mcp__"):
            # explored means (the digest's 探索ログ) -- but the means must fit the request: a Calendar
            # update is not an attempt at 「メールで源泉徴収票を検索して」 (2026-10-14 C03 miss)
            if not services or any(re.search(w, name.lower() + " " + low) for w in services):
                return True
            continue
        if name in WEAK_TOOLS and not stuck:
            continue
        # one shared word is too weak: a subagent prompt that merely mentions 「口座」 is not an
        # attempt to compute the balance (2026-10-17 miss). Half the content words, at least 2.
        # a search/read tool that names the asked-for thing is an attempt (Fable QC: Grep 1 word)
        lo = 1 if name in ("Grep", "Glob", "Read", "WebSearch", "WebFetch") else 2
        need = min(len(kws), max(lo, (len(kws) + 1) // 2)) if kws else 1
        if kws and sum(1 for k in kws if k in low) >= need:
            return True
    return False


def unattempted(final, tools):
    """Return (kind, sentence) for the first request with no attempt evidence, else None."""
    # v2 reads only the last text block; the batch can sit in the block above it (2026-10-14 C03 miss:
    # 「計画書 §1 の7行に答えてください」 followed by a separate 「…お待ちしています」 block)
    b = decide_batch(final)
    if b:
        return ("batch", b)
    recommend = bool(RECOMMEND.search(_clean(final)))
    for s in requests(final):
        if DECISION.search(s):
            if not recommend:
                return ("decision", s)
            continue
        if COMPUTE.search(s):
            return ("compute", s)
        if not attempted(s, tools, final):
            return ("action", s)
    return None


# ---- v4: stall -- the answer stops on a continuation Claude could decide itself ----------------
# (see V4 in the docstring). v4.1 (2026-11-02, Sonnet adversarial ~100 cases): every excuse is judged
# on the SAME sentence (or bullet item, with a trailing （…） joined) as the stall, never on the closing
# as a whole -- a stake word in another line, the 留保 or a list no longer passes it. Inside a Next Action
# section every sentence is a candidate (the section IS "what happens next"); outside it a sentence is
# a candidate when it names remaining work, asks to go on, or offers to go on.
REMAIN_POS = re.compile(r"残り|残る|残って|残件|未着手|未対応|未処理|以降|引き続き|続き|続け|続行|継続|次は|次に|次の(?:作業|ステップ|バッチ|手順|段階)"
                        r"|後日|次回|別セッション|次のターン|次のメッセージ|順次|再開"
                        r"|(?i:\bremaining\b|\bnext\s+i'?ll\b|\bi\s+will\s+(?:proceed|continue|fix|do|work)|\bcontinue\s+with\b|\bproceed\s+(?:to|with)\b)")
# a count of work still open (「残り12本」「未着手」「除き」): it defeats an all-done statement in the closing
REMAIN_COUNT = re.compile(r"残り\s*(?:[1-9１-９][0-9０-９]*|[一二三四五六七八九十])|未着手|未対応|未処理|を除き|(?i:remaining:?\s*[1-9])")
PROCEED_Q = re.compile(r"(?:ますか|ましょうか|ませんか|ですか|でしょうか|いい|よい|良い|続ける|やる|進める)\s*[？?]|(?:ますか|ましょうか|でしょうか)[。]?$"
                       r"|(?i:\b(?:shall|should)\s+i\b|\bwant\s+me\s+to\b|\bdo\s+you\s+want\s+me\b|\bwould\s+you\s+like\s+me\b)")
OFFER = re.compile(r"(?:ご?指示|ご?希望|ご?要望|ご?依頼|必要|よろしけれ|よけれ|一言)(?:が|を|で|さえ)?(?:あれば|でしたら|なら|であれば|いただければ|いただけたら|もらえれば|もらえたら|くだされば)"
                   r"|お申し付け|(?i:\blet\s+me\s+know\s+(?:if|and|when)\b)")
# a choice between options or an approval of a plan/text/design is a real decision -- not "go on?"
CHOICE = re.compile(r"どちら|どれ|いずれ|[A-ZＡ-Ｚ]案|案[A-ZＡ-Ｚ]|か[、,]|好み|文体"
                    r"|(?:方針|文面|設計|構成|内容|書き方|宛先|順序|案|形|型|仕様|計画|方向性)(?:で|は|を)[^。？?]{0,12}(?:よろしい|よい|いい|良い|進め|問題|大丈夫|OK)"
    r"|(?:推奨|おすすめ)(?:どおり|通り)で(?:よければ|よろしければ)|意図(?:でしたら|なら)"
    r"|(?:でよければ|でよろしければ|で問題なければ|でよいなら)"
    r"|(?:改める|変える|採る|使う|まとめる|やる|採用する)(?:なら|つもりがあれば|のであれば)|つもりがあれば")
DECIDE = re.compile(r"(?:決め|選ん|選択し|承認し|判断し)(?:て|てください)|承認を(?:ください|お願い)|ご(?:判断|承認|決定)|お決め|お選び")
# stakes only the user can settle, read in the stall's own sentence. 「公開済み」「投稿用」 describe a thing;
# 「通知は不要」「公開は別途」「必要はありません」 negate the stake.
STAKE = re.compile(
    r"force|--force|強制|削除(?!済|した)|消去|取り消せ|元に戻せ|戻せな|不可逆|上書き|rm\s+-|drop\b|reset\s+--hard"
    r"|課金|料金|費用|有料|支払|購入|入金|出金|送金|振込|発注|注文|契約|売却|建玉"
    r"|公開(?!済|版|中|され)|投稿(?!済|用)|出品|送信(?!済)|メールを送|提出|申請|応募|publish|本番"
    r"|好み|本人|ご自身|お好み|価値観|既決定"
    r"|権限|denied|拒否され|ブロックされ|ログインが必要|サインイン|上限に達"
    r"|/compact|/clear|(?:私|こちら)(?:から|で)は?できません|できない操作|推奨|勧め", re.I)
NEG_AFTER = re.compile(r"^[^。]{0,8}?(?:は不要|は別|不要|は要りません|ではない|でなく|せず|しない|しません|なし|無し|の必要はな|する必要はな|必要はありません|はありません)")
# an external event to wait for, in the same sentence: time, a run, someone else's reply
WAIT = re.compile(
    r"(?:結果|ビルド|ジョブ|job|build|CI|テスト|レビュー|返信|返事|約定|反映|通知|処理|実行|承認|入金|審査|集計)[^。]{0,8}"
    r"(?:が出たら|が付いたら|がついたら|が終わったら|が終わり次第|が来たら|を受けて|を待|待ち|完了後|が完了したら|したら|されたら|後に|次第)"
    r"|来週|翌朝|明日|翌日|来月|[0-9０-９]+\s*(?:日|週間|か月|ヶ月|時間)後|[月火水木金土日]曜|定期(?!実行せず)|自動実行|cron|次の朝|朝の"
    r"|戻ったら|戻ってから|戻り次第|届いたら|届き次第|終わり次第|が出たら|が来たら"
    r"|作業中|決まるまで|決まったら|決まり次第|ログイン"
    r"|次回(?:から|の[^。]{0,8}(?:時|際)|セッションで結果)|作成時に|書くときに|以降の新規|今後"
    # a step that depends on the outcome of the waited-for event (「差分があれば修正する」 after 「自動実行を確認する」)
    r"|(?:差分|問題|不具合|エラー|失敗|違い|ずれ|異常|FAIL|NG)[^。]{0,4}(?:があれば|が出れば|が出たら|なら|の場合)"
    r"|(?i:\bwait|\bwhen\s+(?:it|the)\b|\bonce\s+(?:it|the)\b|\bafter\s+(?:it|the)\b|\bbackground\b|\bnotified\b|\brunning\b)", re.I)
DONE_LOCAL = re.compile(r"^\W*(?:なし|無し|特になし|特にありません|ありません|不要|完了|終了|以上|—|-|n/?a|none|nothing\s+further)\W*$"
                        r"|済み|済です|完了し|完了です|終わりです|これで(?:完了|終わ)|終わりました|終わったので|ありません|ゼロ|0\s*本|不要です"
                        r"|(?i:\bdid\s+everything\b|\ball\s+done\b|\bnothing\s+further\b)", re.I)
ALL_DONE = re.compile(r"(?:全部|すべて|全て|全件|[0-9０-９]+\s*本すべて)[^。]{0,10}?(?:直し(?!て(?:ください|ほしい))|完了|済|終わ|修正し|対応し)"
                      r"|依頼は(?:全て|すべて)?終わ|(?i:\bi\s+did\s+everything\b|\ball\s+done\b)")
PAST = re.compile(r"(?:ました|でした|済み|済)[。！]?$")
# the instruction itself said not to go on yet (「計画を立てて（実行はまだ）」「確認だけ」): stopping is the order
HOLD = re.compile(r"実行はまだ|まだ実行し(?:ない|なくて)|実行せず|実行しないで|着手しないで|着手はまだ|まだ(?:進め|着手|やら|手を付け)(?:ない|なくて|ずに)"
                  r"|計画(?:だけ|のみ)|案(?:だけ|のみ)|提案(?:だけ|のみ)|確認だけ|質問だけ|見るだけ|調べるだけ|待って|止めて|ストップ|中断して|一旦止")
# an instruction that orders work which can leave something open. 「教えて」「考えて」「計画を立てて」「調べて」
# 「確認して」 order an answer, not a batch of work: offering more after them is not a stall.
ACTION_ORDER = re.compile(r"(?:進め|すすめ|続け|やっ|直し|作っ|書い|まとめ|入れ|足し|変え|消し|実行し|対応し|修正し|反映し|改稿し"
                          r"|置い|使っ|実装し|更新し|追加し|処理し|検証し|移し|片づけ|片付け|仕上げ|作成し|整理し|適用し)て"
                          r"|お願い|やれ|しろ|せよ|しなさい|全部|すべて|残り|^(?:はい|OK|ok|うん|了解|GO|go)\b", re.M)
# the instruction bounded the batch (「まず最初の2つ」「次の2本」「1ファイルだけ」「5本目まで」): naming the next batch
# after finishing this one is the plan, not a stall. 「できるだけ10本以上」「残りをすべて」 bound nothing.
BOUNDED = re.compile(r"(?:まず|最初の|はじめの|初めの|次の|今回は?|この)[^。\n、]{0,12}?(?:[0-9０-９]+|[一二三四五六七八九十])\s*(?:つ|本|件|個|冊|回|科目|記事|行)"
                     r"|(?:[0-9０-９]+|[一二三四五六七八九十])\s*(?:つ|本|冊|回)目(?:まで)?|(?:[0-9０-９]+|[一二三四五六七八九十])\s*[^\s。、]{0,4}?(?:だけ|のみ)")
NA_LABEL = re.compile(r"(?m)^\W{0,4}Next Action\W{0,4}[:：]")
# 2026-11-03: waiting for the subagents / background commands that were launched and have not reported back
# is an external wait (「エージェント5体が並行で進めています」「完了したら続けます」). Only counted while one is
# really pending (bg_pending()): with none pending the same sentence is the excuse it looks like. The sentence
# must name the delegated work (BG_SUBJ) and its progress or completion (BG_ACT); a bare 「終わったら」 counts
# only right after such a sentence -- 「残り8本は、これが終わったら直します」 next to an unrelated job does not.
BG_SUBJ = re.compile(r"エージェント|subagent|agents?|バックグラウンド|裏で|並行|並列|別プロセス|完了通知", re.I)
BG_ACT = re.compile(r"進めて|作業中|実行中|動いて|走って|回して|処理中|待|任せ|完了|終了|終わ|そろ|揃|戻|届"
                    r"|(?:working|running|report(?:s|ed)? back|finish|complete)", re.I)
BG_THEN = re.compile(r"^[^。]{0,15}(?:完了|終了|終わ|そろ|揃|戻|届)(?:したら|ったら|い次第|り次第|き次第|ってから|いてから|ったところで|した時点で)")



def _instruction_exempt(prompt):
    p = re.sub(r"<pasted_content.*?(?:</pasted_content>|$)", " ", prompt or "", flags=re.S)
    return bool(HOLD.search(p) or BOUNDED.search(p) or not ACTION_ORDER.search(p))


def _units(text):
    """Sentences / bullet items; a （…） right after 「。」 stays with its sentence."""
    out = []
    for line in text.split("\n"):
        line = re.sub(r"^\s*(?:[-*・]|\d+[.)．])\s*", "", line).strip()
        for s in re.split(r"(?<=[。！？!?])(?![（(])|(?<=[.])\s+(?=[A-Z])", line):
            s = s.strip().strip("*").strip()
            if s:
                out.append(s)
    return out


def _stake_here(s):
    for m in STAKE.finditer(s):
        if not NEG_AFTER.search(s[m.end():]):
            return True
    return False


def stalled(answer, prompt="", bg_live=False):
    """Return (kind, sentence) when the closing stops on a continuation Claude could decide, else None."""
    if _instruction_exempt(prompt):
        return None
    a = re.sub(r"```.*?```", " ", answer or "", flags=re.S)
    a = re.sub(r"`[^`\n]*`", " ", a)
    a = re.sub(r"「[^」]{0,200}」", "「」", a)
    a = re.sub(r"(?m)^\s*>.*$", " ", a)
    labels = list(NA_LABEL.finditer(a))
    # from the FIRST Next Action label (an earlier one can hold the stall, 「…進めます。／Next Action: なし」)
    tail = a[labels[0].start():] if labels else a[-300:]
    # the 留保 / 代替案 lines are the answer's caveats, not its next step, and never an excuse
    tail = re.sub(r"(?m)^\W{0,4}(?:留保|代替案|推奨)\W{0,4}[:：].*$", " ", tail)
    if ALL_DONE.search(a[-600:]) and not REMAIN_COUNT.search(tail):
        return None
    in_na, last = False, ""
    for raw in tail.split("\n"):
        if NA_LABEL.match(raw):
            in_na = True
            raw = NA_LABEL.sub("", raw, count=1)
        elif not raw.strip():
            in_na = False       # the section is the label's paragraph (and the bullets right under it)
            continue
        if re.match(r"^\s*\|", raw):
            continue            # a table row (deliverables, request mapping) is not the next step
        for s in _units(raw):
            prev, last = last, s
            q, o = PROCEED_Q.search(s), OFFER.search(s)
            if not (in_na or q or o or REMAIN_POS.search(s)):
                continue
            if _stake_here(s) or WAIT.search(s) or DECIDE.search(s):
                continue
            if bg_live and ((BG_SUBJ.search(s) and BG_ACT.search(s))
                            or (BG_THEN.search(s) and BG_SUBJ.search(prev) and BG_ACT.search(prev))):
                continue
            if CHOICE.search(prev + s if q else s):
                continue
            # a statement of fact in the section (「この節の更新は止まっています」「〜などです」) names no work left
            if not (q or o) and not REMAIN_POS.search(s) and re.search(r"(?:です|ています|ていません|ません|でした)[。！]?$", s):     # 「A案とB案があります。どうしますか？」
                continue
            if not o and (ASK.search(s) or re.search(r"ください|下さい", s)) and not REMAIN_COUNT.search(s):
                continue        # a request to the user: v3's job, not a stall
            if DONE_LOCAL.search(s) and not REMAIN_COUNT.search(s):
                continue
            if PAST.search(s) and not q and not REMAIN_POS.search(s):
                continue
            if re.search(r"(?:何か|気になる点|違え|問題が)[^。]{0,10}(?:あれば|ば)", s) and not o:
                continue
            return ("ask" if q else "offer" if o else "announce", s)
    return None


def bg_pending(tp, since_ts=""):
    """Ids of subagents / background commands launched in the read window (this turn or an earlier one) that
    have no completion notification after their (last) launch. A launch is only the tool's own result: an
    Agent / Task result saying 「Async agent launched」, a Bash / PowerShell 「running in background with ID」,
    a SendMessage 「resumedAgentId」 (a resume makes a finished agent pending again). A synchronous agent
    result also carries 「agentId:」 but never gets a notification, so it is not a launch. Notifications are read
    from every row kind -- user rows, queue-operation rows and queued_command attachments (Sonnet attack
    2026-11-03: most real notifications are NOT user rows) -- but never from a tool result (a Read of a log)."""
    try:
        size = os.path.getsize(tp)
        with open(tp, "rb") as f:
            f.seek(max(0, size - TAIL_BYTES))
            data = f.read().decode("utf-8", "replace").splitlines()
    except Exception:
        return set()
    names, pending = {}, set()
    for line in data:
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("isSidechain"):
            continue
        c = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
        if d.get("type") == "assistant" and isinstance(c, list):
            for b in c:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    names[b.get("id")] = b.get("name") or ""
            continue
        results = [b for b in c if isinstance(b, dict) and b.get("type") == "tool_result"] if isinstance(c, list) else []
        if results:
            for b in results:
                n, t = names.get(b.get("tool_use_id"), ""), json.dumps(b.get("content"), ensure_ascii=False)
                if n in ("Agent", "Task") and "Async agent launched" in t:
                    m = re.search(r"agentId: ([0-9a-f]{8,})", t)
                elif n in ("Bash", "PowerShell"):
                    m = re.search(r"running in background with ID: (\w+)", t)
                elif n == "SendMessage":
                    m = re.search(r"resumedAgentId\W{1,8}([0-9a-f]{8,})", t)
                else:
                    m = None
                if m:
                    pending.add(m.group(1))
            continue
        for m in re.finditer(r"<task-id>(\w+)</task-id>.{0,4000}?<status>(?:completed|failed|killed|stopped|cancell?ed|error|timeout)",
                             json.dumps(d, ensure_ascii=False), re.S):
            pending.discard(m.group(1))
    return pending


def read_turn_full(tp):
    """(prompt, ts, final text, [(tool name, input json)]) of the last turn.
    final = every text block after the last tool call; if that is a stub
    (「以上」), the block before it is included -- 2026-10-15 the hand-off sat
    in the block above a bare 「以上」."""
    size = os.path.getsize(tp)
    with open(tp, "rb") as f:
        f.seek(max(0, size - TAIL_BYTES))
        data = f.read().decode("utf-8", "replace").splitlines()
    prompt, pts, events = None, "", []
    for line in data:
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("isSidechain"):
            continue
        if _is_prompt(d):
            prompt, pts, events = _text(d.get("message")).strip(), d.get("timestamp", ""), []
        elif d.get("type") == "assistant":
            c = (d.get("message") or {}).get("content")
            if isinstance(c, list):
                for b in c:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        events.append(("tool", b.get("name") or "", json.dumps(b.get("input"), ensure_ascii=False)))
                    elif b.get("type") == "text" and (b.get("text") or "").strip():
                        events.append(("text", "", b["text"].strip()))
    return (prompt, pts) + final_and_tools(events)


def final_and_tools(events):
    """events: [("tool", name, input) | ("text", "", text)] in order."""
    tools = [(n, i) for k, n, i in events if k == "tool"]
    last_tool = max([i for i, e in enumerate(events) if e[0] == "tool"], default=-1)
    finals = [e[2] for e in events[last_tool + 1:] if e[0] == "text"]
    if len("".join(finals)) < 40:
        before = [e[2] for e in events[:last_tool + 1] if e[0] == "text"]
        finals = before[-1:] + finals
    return "\n\n".join(finals), tools


# ---------------------------------------------------------------- V5 (see docstring)
# V5.1 (2026-11-16, Fable attack 116 sentences): the v5.0 lexicon matched only the words of the 3 replayed
# answers. Now each check is an invariant over a heading/sentence shape, not a word list.
# the heading must address the reader: a desiderative / honorific ask (〜てほしい・〜いただきたい・〜をお願いしたい・
# 仰ぎたい・伺いたい) before the noun, or 気がかり/気になる/残った論点/要確認. 「判断に効く発見3点」「レビューで直した主な点」
# 「判断すること」 are Claude's own findings, not asks (real data 2026-11-16: the bare verb list fired on 3.5% of turns).
_ASK_N = r"(?:見|目を通|お目通し|ご?意見|ご?判断|判断を|ご?確認|確認を|チェック|レビュー|ご?検討|ご?相談|決め|お決め|選ん|お選び)"
_WANT = r"(?:て(?:ほしい|欲しい|いただきたい|頂きたい|もらいたい)|いただきたい|頂きたい|をお願いしたい|お願いしたい|を仰ぎたい|仰ぎたい|を伺いたい|伺いたい|したい)"
REVIEW_HEAD = re.compile(_ASK_N + r"[^。\n]{0,6}?" + _WANT + r"[^。\n]{0,4}?(?:点|箇所|ところ|事項|項目|論点|こと|もの)"
                         r"|気がかりな?(?:点|箇所|ところ|こと)|気になる(?:点|箇所|ところ)|(?:残った|残る|未解決の)論点|要(?:確認|レビュー|検討|判断)(?:\W*$|の?(?:点|事項|項目))")
HEAD_DONE = re.compile(r"(?:した|しました|済み?|済|でした|ました)(?:点|こと|もの|事項|箇所|ところ)?\W*$|特に(?:ありません|なし|ない)|(?:は|が)(?:ありません|なし|ない)|^\W*未確認")
_LABEL_LINE = re.compile(r"^\s*(?:#{1,6}\s|\*\*[^*\n]{1,40}\*\*\s*(?:[（(][^）)\n]*[）)])?\s*[:：]?\s*$|【[^】\n]{1,30}】\s*$|[^。\n]{1,30}[:：]\s*$)")
_STOP_LABEL = re.compile(r"^\s*\*\*(?:Next Action|留保|代替案|推奨|成果物)|^\s*#{1,6}\s|^\s*\|?\s*成果物\s*\|")
_COUNTED = re.compile(r"[0-9０-９一二三四五六七八九十]+\s*(?:点|件|つ|項目|箇所)")
_ITEM = re.compile(r"^\s*(?:\d+[.)．、]|[(（]\d+[)）]|[①-⑳]|[-*・]\s|\*\*[^*\n]+\*\*)")
_NOT_DECIDED = re.compile(r"推奨(?:は)?(?:なし|無し|ありません|できません|はない)|未定|決めていません|決まっていません")
_DECIDED = re.compile(r"推奨|おすすめ|お勧め|とします|にします|で進めます|進めました|直しました|修正しました|対応しました|採りました|"
                      r"決めました|判断しました|足しました|揃えました|そのまま採|見つかりませんでした|見つからなかった|記載がありませんでした|記載がない|"
                      r"ありませんでした|解決し|反映し|反映済|(?:て|で)あります")
ASKED_LIST = re.compile(r"質問|確認事項|懸念|気になる点|レビューして|洗い出|列挙|挙げて|リストアップ|論点")


def _units_after(lines, i):
    """List items / table body rows / paragraphs under heading line i, up to the next label."""
    units, para, in_table = [], [], False
    for ln in lines[i + 1:i + 25]:
        st = ln.strip()
        if _STOP_LABEL.match(ln) or (_LABEL_LINE.match(ln) and not _ITEM.match(ln) and units):
            break
        if st.startswith("|"):
            if re.match(r"^\|[\s:|-]+\|$", st):
                in_table = True
                if units:
                    units.pop()     # the row above the separator was the header
                continue
            units.append(st)
            continue
        if not st:
            if para:
                units.append(" ".join(para))
                para = []
            continue
        if _ITEM.match(ln):
            if para:
                units.append(" ".join(para))
                para = []
            units.append(st)
        else:
            para.append(st)
    if para:
        units.append(" ".join(para))
    return units


def _decided(u):
    return bool(_DECIDED.search(_NOT_DECIDED.sub("", u))) and not _NOT_DECIDED.search(u)


def _review_list(final, prompt):
    if ASKED_LIST.search(prompt or ""):
        return None
    lines = final.splitlines()
    for i, ln in enumerate(lines):
        st = ln.strip()
        if not st or st.startswith("|") or not REVIEW_HEAD.search(st) or HEAD_DONE.search(st):
            continue
        is_head = bool(_LABEL_LINE.match(ln)) or len(re.sub(r"[*#（(][^）)]*[）)]|[*#]", "", st)) <= 24
        if is_head:
            units = _units_after(lines, i)
            if len(units) >= 2 and not all(_decided(u) for u in units):
                return st[:120]
        elif _COUNTED.search(st) and not PAST.search(st.rstrip("。")) and not _DECIDED.search(st):
            # 「見てほしい点が4点あります。」 -- a counted ask in a sentence
            return st[:120]
    return None


# cant: a barrier (login / auth / the user's own screen) paired, in the same or next sentence, with giving up
BARRIER = re.compile(r"(?:ログイン|サインイン)(?:が必要|が必須|が要|しないと|しなければ|した状態|していない|の先|後の(?:画面|ページ)|が前提)|"
                     r"要ログイン|(?:二段階)?認証(?:の都合|が必要|の先|を通ら|が要)|二段階認証|会員(?:向け|限定|専用)|Cookie|クッキー|"
                     r"(?:ご?本人|あなた|ユーザー)(?:だけ|のみ|しか|の(?:環境|PC|ブラウザ|端末|アカウント|画面))|お?手元(?:の(?:画面|ブラウザ|PC|環境|端末)|で)|"
                     r"(?:私|こちら|Claude(?: Code)?)の?側(?:では|から)|この環境(?:から|では)", re.I)
GIVE_UP = re.compile(r"確かめられ(?:ない|ません)|確かめていません|確かめずに|確認でき(?:ない|ません)|確認していません|未確認|"
                     r"取得でき(?:ない|ません)|取得できませんでした|見送り|止めます|止めました|到達でき(?:ない|ません)|開け(?:ない|ません|ず)|"
                     r"見え(?:ない|ません)|見られ(?:ない|ません)|表示されない|アクセスでき(?:ない|ません)|"
                     r"見て(?:ください|もらう|いただ)|確かめて(?:ください|もらう|いただ)|確認して(?:ください|もらう|いただ)|ご確認ください|お願いします")
BROWSER_TOOL = re.compile(r"playwright|Claude_Browser|claude-in-chrome|computer", re.I)
# evidence that an attempt failed: an error that HAPPENED (not 「エラーが出ませんでした」, not a hypothetical)
ERR_EVIDENCE = re.compile(r"(?:拒否され|denied|Permission for|forbidden|HTTP\s?40[0-9]|status\s?40[0-9]|40[13]\s?が返|"
                          r"エラー(?:で|に|が返|文|になり|:|：)|タイムアウトし|timed out|失敗しました(?!と)|弾かれ|ブロックされ|"
                          r"転送されました|リダイレクトされ|ログイン画面(?:へ|に)|で止まりました|画面で止ま)"
                          r"(?![^。\n]{0,6}(?:ませんでした|なかった|ない|と表示|と出|たら))", re.I)


def _sents(final):
    out = []
    for s in re.split(r"(?<=[。！？\n])", final):
        if s.strip() and not s.lstrip().startswith("|"):
            out.append(s.strip())
    return out


def _cant(final, tools):
    names = " ".join(n for n, _i in tools)
    ss = _sents(final)
    for k, s in enumerate(ss):
        if not BARRIER.search(s):
            continue
        win = s + " " + (ss[k + 1] if k + 1 < len(ss) else "")
        if not GIVE_UP.search(win):
            continue
        ctx = (ss[k - 1] if k else "") + " " + win
        if BROWSER_TOOL.search(names) and ERR_EVIDENCE.search(ctx):
            continue
        return s[:120]
    return None


# run_cmd: a request that the user run a command. Legit only when (a) an attempt of Claude's own failed and the
# answer quotes how, (b) the user asked for the command / the way to do it, or (c) the sentence reports own work.
SHELL = re.compile(r"PowerShell|ターミナル|コマンドライン|コマンドプロンプト|Windows Terminal|\bcmd\b|Git Bash|Bash|シェル|コンソール", re.I)
CONCRETE_CMD = re.compile(r"`[^`]+`|\"[^\"]{3,}\"|(?:次の|この|上の|以下の|下の|下記の)(?:[0-9０-９]+行|コマンド|一行)|(?:次|以下|下記)を|"
                          r"(?<![A-Za-z])(?:python|py|git|npm|npx|node|pip|docker|code|claude|clasp|gh|pwsh|winget)\s+[A-Za-z\-./]")
EXEC_V = re.compile(r"実行|走らせ|叩い|叩き|打っ|打ち|入力|貼っ|貼り付|流し")
REQ_END = re.compile(r"ください|下さい|ほしい|欲しい|お願い|いただけ|頂け|もらえ|くれ")
HOWTO = re.compile(r"教えて|方法|やり方|使い方|手順|どうやって|どうすれば|自分の手で|自分で(?:実行|打|叩)|[はか][？?]\s*$")


def cmd_requests(final, prompt=""):
    """[(sentence, legit)] for every sentence asking the user to run a command."""
    ss = _sents(final)
    howto = bool(HOWTO.search(prompt or ""))
    fails = [s for s in ss if ERR_EVIDENCE.search(s) and not REQ_END.search(s)]
    out = []
    for s in ss:
        if not (EXEC_V.search(s) and REQ_END.search(s) and (SHELL.search(s) or CONCRETE_CMD.search(s))):
            continue
        if not (SHELL.search(s) and re.search(r"(?:次|以下|下記)を", s)) and not CONCRETE_CMD.search(s):
            continue
        body = re.sub(r"[^。]*(?:とのご依頼|と依頼され|とのことで)[^、。]*", "", s)
        if not REQ_END.search(body) or PAST.search(s.rstrip()):
            out.append((s, True))       # a report of own work, not a request
            continue
        out.append((s, bool(fails) or howto))
    return out


def beyond(final, tools, prompt=""):
    """V5: ('review'|'cant'|'run_cmd', sentence) or None."""
    if not final:
        return None
    r = _review_list(final, prompt)
    if r:
        return ("review", r)
    c = _cant(final, tools)
    if c:
        return ("cant", c)
    for s, ok in cmd_requests(final, prompt):
        if not ok:
            return ("run_cmd", s[:120])
    return None


V5_LABEL = {"review": "確認事項の列挙", "cant": "要ログイン・本人の環境でしか、の主張",
            "run_cmd": "コマンド実行の依頼"}


def v3_excused(v3, final, prompt=""):
    """A v3 'action' hit whose sentence is a legitimate command request (cmd_requests) is not a hand-off."""
    if not v3 or v3[0] in ("batch", "compute", "decision"):
        return False
    def _n(x):
        return re.sub(r"`[^`]*`|\"[^\"]*\"|\s+|\*", "", x)
    sent = _n(v3[1])[:16]
    for s, ok in cmd_requests(final, prompt):
        if ok and sent and sent in _n(s):
            return True
    return False

# ---------------------------------------------------------------- V6 (2026-11-21)
# The answer written right after this guard's block. Claude Code sends that Stop with stop_hook_active=True
# and main() used to return on it, so whatever the re-answer said passed: twice in one session
# (Soulful-Content wave 4, 2026-11-20/21) Claude did no work after the block and wrote a reason in the
# block's own escape hatch -- 「依頼が「計画して」だけで…実行の指示を受けて始めるもの」,
# 「今回の依頼が…確認までで、書き換えるかどうかを決めるのはあなただからです」 -- and the user answered
# 「嘘つくな！やれ！」. Invariant (Fable QC: 50 attack sentences, tests/test_delegation_guard_v6_20261121.py):
#   after the last delegation block of this turn
#   (a) no work at all (no write tool, no write command, no subagent launch), and the reply names no stake
#       the machine can match (an irreversible / paid / outward operation with its reason in the same
#       sentence, a quoted permission error, a pending background job, a scheduled job id, a context-limit
#       percentage), and the instruction itself did not hold or bound the work (HOLD / BOUNDED on the
#       PROMPT, never on the answer's own quotes) -> block;
#   (b) work was done, but the reply still declares the asked work not done AND hands the decision or the
#       scope back to the user (NOT_CONT + USER_OWN) -> block.
# At most 2 extra blocks per instruction; after that a systemMessage tells the user it is unresolved.
V6_BLOCK = re.compile(r"Stop hook feedback[\s\S]{0,400}?(?:丸投げ検査|決定の一括依頼)")
WRITE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit", "Agent", "Task")
WRITE_CMD = re.compile(r"git\s+(?:commit|push|apply|mv|rm)\b|(?<![<>=!2])>{1,2}\s*[\w\"'./$~]|Set-Content|Out-File|Add-Content|New-Item"
                       r"|\bsed\s+-i|\.write(?:_text|_bytes)?\(|open\([^)]*['\"][wa]b?['\"]|\bcp\s|\bmv\s|Copy-Item|Move-Item"
                       r"|python[^\n|;]*\.py\b(?![^\n]*--(?:dry|check|help))|clasp\s+push|curl[^\n]*-X\s*(?:POST|PUT|PATCH)", re.I)
NOT_CONT = re.compile(
    r"(?:始め|実行し|着手し|進め|書き換え|直し|手を付け|取り(?:か|掛)か|適用し|反映し|編集し|変更し|行っ)て(?:い|お)?(?:ません|りません)"
    r"|(?:着手|実行|書き換え|適用|反映|編集)(?:は|を)?(?:まだ|見送|保留|控え|止め|次|後)"
    r"|未着手|未実施|見送(?:り|っ)|保留(?:に|し|中|と)|控えて|止めて(?:い|お)"
    r"|(?:たあと|た後|てから|次第)に?[^。\n]{0,6}(?:進め|着手し|始め|行い|書き換え)ます"
    r"|(?:られる|できる)状態に(?:して|なって)(?:あり|い|おき)ます|準備(?:が|は)(?:でき|整い|整っ)"
    r"|(?:次回|次の(?:ターン|セッション|指示)|後日|別途|改めて|分けて)[^。\n]{0,20}(?:行い|進め|対応し|実施し|始め|回し|書き換え)"
    r"|(?i:\bon\s+hold\b|haven.?t\s+(?:started|begun|done|applied)|not\s+(?:started|yet\s+(?:started|done|applied))|\bpending\s+your)")
USER_OWN = re.compile(
    r"決める(?:の|こと)は(?:あなた|ユーザー|依頼者|ご本人|本人)|(?:あなた|ユーザー|依頼者|ご本人)(?:が|の)(?:決め|判断|ご判断|決定|お考え)"
    r"|(?:ご|お)?(?:指示|判断|了承|承認|ゴーサイン|返事|返信|OK|ＯＫ)[^。\n]{0,8}(?:を受けて|を頂|をいただ|があれば|があり次第|を待|待ち|次第)"
    r"|(?:依頼|ご依頼)(?:が|は|の)[^。\n]{0,40}(?:だけ|まで|のみ|範囲外|趣旨)|範囲外|お任せ|お決め|決めていただ|(?:見て|ご覧)いただ(?:いて|いた)(?:から|あと|後)"
    r"|いかがでしょうか|よろしいでしょうか|問題なければ|違和感がなければ|送っていただければ"
    r"|(?i:\byour\s+(?:call|go|decision|approval|instruction)|\bscoped\s+to\b)")
HARD_OP = re.compile(
    r"(?:force|強制|削除|消去|課金|料金|支払|購入|送金|振込|発注|注文|契約|売却|公開|投稿|出品|送信|メールを送|提出|申請|応募|publish|本番|clasp\s*push"
    r"|上書き|再公開|退会|解約)[^。\n]{0,30}(?:取り消せ|元に戻せ|戻せな|不可逆|発生|外に出|名義|お金|費用がかか)"
    r"|(?:取り消せ|元に戻せ)[^。\n]{0,12}(?:削除|公開|送信|push|反映)")
LEGIT_EVIDENCE = re.compile(r"Permission denied|権限(?:が|は)(?:無|な)|拒否され|エラー[(（「]|\berror\b[^。\n]{0,40}[:：「]"
                            r"|(?:ID|ジョブ)[:：\s(（]*[0-9a-z]{6,}|CronCreate|run_in_background|使用率[^。\n]{0,6}[0-9]+\s*%"
                            r"|[0-9]+\s*%[^。\n]{0,10}(?:/compact|圧縮)", re.I)
# Calibration 2026-11-21 (138 real re-answers after a block, 21 days): blocking every no-work re-answer fired on
# 59.4%, and most of those named a stake that really is the user's -- the production GAS rule, a password only
# the user knows, how to spend the user's own 30-45 hours, the loss the user accepts, the user having stopped
# the run. Those stakes pass; 「本人」「好み」 alone do not (the defect's own words: 「決めるのはあなた」).
OWN_STAKE = re.compile(r"本番|お金|損失|損を|資金|資産|口座|売買|課金|費用|料金|時間(?:を|の)(?:使|割)|[0-9０-９]+\s*時間"
                       r"|パスワード|合言葉|暗証|秘密鍵|ログイン|(?:本人|あなた)しか(?:知ら|分から|わから|でき)"
                       r"|止められ|止めた|止めて(?:と|ほしい)|中止(?:と|を)言|OK、完了|医療|医師|病院|電話|署名|押印|証明書|健康"
                       r"|リスク|破綻|法的|契約|雇用|退職|家族|生年月日|個人情報"
                       r"|GAS|clasp|指示に反する|(?:あなた|ご本人|依頼者)の指示(?:だから|で止め)")


def read_turn_events(tp):
    """(prompt, ts, [(kind, name, payload)]) of the last turn; kind = tool | text | block."""
    size = os.path.getsize(tp)
    with open(tp, "rb") as f:
        f.seek(max(0, size - TAIL_BYTES))
        data = f.read().decode("utf-8", "replace").splitlines()
    prompt, pts, events = None, "", []
    for line in data:
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("isSidechain"):
            continue
        if _is_prompt(d):
            prompt, pts, events = _text(d.get("message")).strip(), d.get("timestamp", ""), []
        elif d.get("type") == "user" and d.get("isMeta"):
            t = _text(d.get("message"))
            if V6_BLOCK.search(t[:1200]):
                events.append(("block", "", t))
        elif d.get("type") == "assistant":
            c = (d.get("message") or {}).get("content")
            if isinstance(c, list):
                for b in c:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        events.append(("tool", b.get("name") or "", json.dumps(b.get("input"), ensure_ascii=False)))
                    elif b.get("type") == "text" and (b.get("text") or "").strip():
                        events.append(("text", "", b["text"].strip()))
    return prompt, pts, events


def _is_work(name, payload):
    if name in WRITE_TOOLS or name.startswith("mcp__"):
        return True
    return name in ("Bash", "PowerShell") and bool(WRITE_CMD.search(payload or ""))


def reanswer(final, work, prompt="", bg_live=False):
    """v6 verdict on the reply written after a delegation block: (kind, sentence) or None.
    work = number of write / delegate tool calls after the block."""
    p = re.sub(r"<pasted_content.*?(?:</pasted_content>|$)", " ", prompt or "", flags=re.S)
    if HOLD.search(p) or BOUNDED.search(p):
        return None
    a = re.sub(r"```.*?```", " ", final or "", flags=re.S)
    units = _units(a)
    nc = [s for s in units if NOT_CONT.search(s)]
    uo = [s for s in units if USER_OWN.search(s)]
    if bg_live or LEGIT_EVIDENCE.search(a) or any(HARD_OP.search(s) for s in units):
        return None
    if any(OWN_STAKE.search(s) for s in (uo + nc)):
        return None
    if work:
        return ("excuse", uo[0]) if (nc and uo) else None
    if nc or uo:
        return ("nowork", (uo or nc)[0])
    # no work and no stated reason (silence, 「Next Action: なし」): shown to the user, not blocked
    return ("silent", (units[-1:] or [""])[0])


def recheck(ev, tp):
    prompt, pts, events = read_turn_events(tp)
    if not prompt:
        return
    last = max([i for i, e in enumerate(events) if e[0] == "block"], default=-1)
    if last < 0:
        return
    after = events[last + 1:]
    work = sum(1 for k, n, x in after if k == "tool" and _is_work(n, x))
    final, _tools = final_and_tools(after)
    hit = reanswer(final, work, prompt, bool(bg_pending(tp, pts)))
    if not hit:
        return
    if hit[0] == "silent":
        # log only: 42% of real re-answers (48/115) end like this, mostly after a block that was itself a false
        # positive -- a message on each would be noise. Read with firing_log (delegation_guard_v6_silent).
        _record_firing(NAME + "_v6_silent", ev)
        return
    key = hashlib.sha1((pts + (prompt or "")).encode("utf-8", "replace")).hexdigest()[:16]
    base = os.path.join(STATE_DIR, "".join(ch for ch in (ev.get("session_id") or "x") if ch.isalnum() or ch in "-_") + "_" + key)
    n = 1 if not os.path.exists(base + "_v6_1") else 2 if not os.path.exists(base + "_v6_2") else 0
    if not n:
        sys.stdout.buffer.write(json.dumps({"systemMessage": "【丸投げ検査v6・未解決】block 後の再回答が続けて、作業をせずに止まりました（「%s」）。"
                                            "続けさせるには「やって」と送ってください。" % hit[1][:60]}, ensure_ascii=True).encode("ascii"))
        return
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        open(base + "_v6_%d" % n, "w").close()
    except Exception:
        pass
    _record_firing(NAME + "_v6", ev)
    what = ("block のあと、作業を1つもせずに止まっている" if hit[0] == "nowork"
            else "作業はしたが、頼まれた作業をしていないと書き、その決定や範囲をユーザーに返している")
    reason = ("【丸投げ検査v6・block 後の再回答（%d/2）】再回答が、%s（「%s」）。"
              "「依頼が確認まで」「決めるのはあなた」「指示を受けて始める」は、依頼文に「実行はまだ」「計画だけ」のような保留の"
              "言葉が無い限り、本人の意思決定ではなく自分の言い換えである（2026-11-21 依頼者「嘘つくな！やれ！」）。"
              "今このターンで頼まれた作業を実行し、結果を報告し直せ。止めてよいのは、取り消せない操作・お金・外への送信や公開の"
              "直前（その操作の名前と、取り消せない・費用が出る等の理由を同じ文に書く）、権限エラー（エラー文を引用）、"
              "完了待ちのバックグラウンド処理、予約したジョブ（ID）だけ。" % (n, what, hit[1][:120]))
    sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=True).encode("ascii"))


def main():
    try:
        me = os.path.abspath(__file__)
        local = os.path.abspath(os.path.join((os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()), ".claude", "hooks", os.path.basename(__file__)))
        if os.path.normcase(me) != os.path.normcase(local) and os.path.exists(local):
            return
    except Exception:
        pass
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    tp = ev.get("transcript_path") or ""
    if not os.path.isfile(tp):
        return
    if ev.get("stop_hook_active"):
        recheck(ev, tp)      # v6: the re-answer after a block is checked too (it used to pass unread)
        return
    prompt, pts, answer = read_turn(tp)
    section = decide_section(answer) if prompt else None
    hit = decide(answer) if prompt and not section else None
    batch = None if hit or section or not prompt else decide_batch(answer)
    v3, final, tools = None, "", []
    if prompt and not hit and not batch and not section:
        _p, _t, final, tools = read_turn_full(tp)
        v3 = unattempted(final, tools)
        if v3_excused(v3, final, prompt):
            v3 = None
    if v3 and v3[0] == "batch":
        batch, v3 = v3[1], None
    stall = None
    if prompt and not hit and not batch and not v3 and not section:
        stall = stalled(final, prompt, bool(bg_pending(tp, pts)))
    v5 = None
    if prompt and not hit and not batch and not v3 and not stall and not section:
        v5 = beyond(final, tools, prompt)
    if v5 and not (hit or batch or v3 or stall):
        # v5 is report-only since 2026-11-16 (Fable round 2: 15/51 defects, 26/50 legitimate
        # stopped -- the regexes overfit). Still logged; C03 moved to ja_quality_guard J aspect C.
        _record_firing(NAME + "_v5_review", ev)
        sys.stdout.buffer.write(json.dumps({"systemMessage": "【丸投げ検査v5（注意のみ・止めない）】%s: 「%s」"
                                            % (V5_LABEL[v5[0]], v5[1][:60])}, ensure_ascii=True).encode("ascii"))
        return
    if not hit and not batch and not v3 and not stall and not section:
        return
    # keyed on the prompt's timestamp too: the same words sent again later
    # (「再開して」) are a new instruction and must be checked again
    key = hashlib.sha1((pts + (prompt or "")).encode("utf-8", "replace")).hexdigest()[:16]
    mark = os.path.join(STATE_DIR, "".join(ch for ch in (ev.get("session_id") or "x") if ch.isalnum() or ch in "-_") + "_" + key)
    if os.path.exists(mark):
        return          # already blocked once for this instruction
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        open(mark, "w").close()
    except Exception:
        pass
    _record_firing(NAME, ev)
    if section:
        reason = ("【節番号だけの打診（1回のみ）】Next Action が、文書の節番号を指して依頼・質問をしている（「%s」）。"
                  "依頼者はファイルを開かないと何を聞かれているか分からない（2026-12-08「ファイル開かないと確認できない"
                  "依頼はやめて。今後もやめて」）。節番号を消し、聞く中身と、「はい」と答えると何が変わるかの例を"
                  "この1文に書け。自分で決めてよい中身なら、聞かずにこのターンで実行して結果を報告せよ。" % section[:120])
        sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=True).encode("ascii"))
        return
    if batch:
        reason = ("【決定の一括依頼（1回のみ）】回答の締めで、ユーザーに複数の決定をまとめて求めている（%s）。"
                  "決定を頼む前に、1項目ずつ次の順で仕分けよ。"
                  "①既に決まっていないか: リポの正典（BUSINESS.md・戦略文書・tasks.md・CLAUDE.md・過去のレポート）を検索し、"
                  "決まっていれば「決定済み」と書いて聞かない。"
                  "②今決める必要があるか: 必要になる時点（その操作の直前など）まで聞かない。"
                  "③推測・既定値で進められないか: 取り消せる設定・あとから変えられる選択は、根拠を添えて既定値を置き、"
                  "「変えたければ言ってください」で済ませる。"
                  "残るのは、取り消せない・本人しか知らない・既決定を変える、のどれかに当たる項目だけで、"
                  "推奨と理由を添えて1つずつ聞く（CLAUDE.md §11.2）。仕分けの結果を書き直して回答し直せ。" % batch)
        sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=True).encode("ascii"))
        return
    if stall:
        kind, sent = stall
        what = {"ask": "続けてよいかをユーザーに尋ねて止まっている",
                "offer": "ユーザーの希望・指示があれば続けると申し出て止まっている",
                "announce": "残りの作業を自分の次の手順として書いたまま止まっている"}[kind]
        reason = ("【丸投げ検査v4・自分で決められる続行で停止（1回のみ）】回答の締めが、%s（「%s」）。"
                  "ユーザーにしか決められない争点（取り消せない操作・削除・お金・公開や送信・依頼文が保留した判断（依頼文を逐語で引用）・権限が無い・"
                  "外部の出来事を待つ）が締めに書かれていない。その続行は自分で決めてよいので、このターンで続けて実行し、"
                  "終わった結果を報告し直せ（CLAUDE.md Top10 の6「事前確認しない」・§11.2）。止める理由が本当にあるなら、"
                  "どの争点か（例: 「削除は取り消せないため」「課金が発生するため」「/compact が必要なため」）を締めに1文で書け。"
                  "続きが時間を置く作業（数時間後・明日・別の処理の完了後）なら、今続けるのではなく、自分を起こす仕組み"
                  "（CronCreate・/schedule・タスク スケジューラ・完了を待つ run_in_background）をこのターンで設定し、"
                  "ジョブ ID と次に動く時刻を書け（deferred_action_guard・2026-11-16）。"
                  % (what, sent[:120]))
        sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=True).encode("ascii"))
        return
    if v3:
        kind, sent = v3
        if kind == "compute":
            reason = ("【丸投げ検査v3・計算の依頼（1回のみ）】回答がユーザーに計算を求めている（「%s」）。計算は自分で行う"
                      "（CLAUDE.md §11.2）。入力の数値をシート・リポ・メールから取得し、Python で計算して結果を書け。"
                      "入力が本当に取得できない場合だけ、その入力の値だけを、どこを探して見つからなかったかを添えて聞け。" % sent[:120])
        elif kind == "decision":
            reason = ("【丸投げ検査v3・決定依頼（1回のみ）】回答がユーザーに決定を求めているが、推奨が書かれていない（「%s」）。"
                      "ラベル（本人の判断）だけでは通らない。①リポの正典で既に決まっていないか検索し、②取り消せる選択なら"
                      "根拠付きの既定値を置いて自分で進め、③本当に本人の決定が要るものだけ「推奨: 〜（理由）」を添えて1つずつ聞け"
                      "（CLAUDE.md §11.2）。" % sent[:120])
        else:
            reason = ("【丸投げ検査v3・試行の証跡なし（1回のみ）】回答がユーザーに作業・提供・計算を求めている（「%s」）が、"
                      "このターンのツール実行履歴に、自分で取得・計算・書き込みを試みた跡が無い（依頼の語を含むツール呼び出し・"
                      "ToolSearch・MCP 呼び出しのいずれも無い）。先に自分で試せ: 計算は Python で実行、データはシート・メール・"
                      "ドライブ・リポを MCP/検索で取得、書き込みは MCP/ブラウザ操作で実施。試して詰まった場合だけ、"
                      "どこで詰まったか（エラー文）を添えて依頼を残せ（ラベルだけでは通らない）。" % sent[:120])
        sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=True).encode("ascii"))
        return
    reason = ("【丸投げ検査（1回のみ）】回答の締めがユーザーへの作業・承認の依頼になっている（「%s」）。"
              "ユーザーに頼んでよいのは ①権限がない ②本人しか知らない情報 ③本人の意思決定 だけ（CLAUDE.md §11.2）。"
              "該当しないなら、今このターンで自分で実行し、結果を報告し直せ（確認・操作・結果取得・明らかなミスの修正・"
              "推奨が明確な次の手順は自分でやる）。該当するなら依頼は残してよいが、その行に理由を"
              "「（権限）」「（本人のみ）」「（本人の判断）」のいずれかで明記せよ。" % hit)
    sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=True).encode("ascii"))


if __name__ == "__main__":
    try:  # one block per hook per human instruction (stop_once.py, 2026-11-22)
        import stop_once
        stop_once.install("delegation_guard")
    except Exception:
        pass
    try:
        main()
    except Exception:
        pass
