# -*- coding: utf-8 -*-
"""Close the tabs that Playwright's extension mode left behind in the user's real Chrome.

WHY (2027-01-01, user: 「ブラウザを操作した後、タブを開きっぱなしにしているという問題が頻発しています（今現在もそうです）」)
  browser_tab_guard is a Stop hook: it only runs when a turn ends normally. A `claude -p` child that is killed
  (or a session whose connection drops) never reaches Stop, and the extension leaves every tab open when the
  connection ends. Measured over the 14 days before this file: 68 turns of killed/failed `claude -p` children left
  tabs, against 2 turns of interactive sessions; 49 tabs were open when this was written.
  The earlier cleaner (Soulful-Content scripts/close_leftover_tabs.py) closed something in 1 of 46 logged runs: 22 timed
  out (cause not established; a leave dialog and a busy CPU slow the listing from 1 s to 19 s), 13 were skipped as in use,
  10 could not close, because
  UI Automation's control view hides the tabs that do not fit in the tab strip, and pressing a narrow tab's close
  button has no effect. Nobody saw the failures: they only went to a log.

WHEN IT RUNS
  - SessionStart (all repos + global): starts one sweep in the background, at most every THROTTLE_MIN minutes.
  - Soulful-Content scripts/note_schedule.py (every 30 minutes) and its launchers, right after a child ends.
  - By hand: python ~/.claude/hooks/browser_tab_sweep.py --list | --dry-run | --sweep --force

WHAT IT CLOSES: only tabs whose name carries a "Playwright · <client>" tab group, and only when
  1. blank tabs: no Playwright extension process has a live connection (so nobody can be using them)
     pages, or any tab while a connection is live: no transcript shows a browser operation in the last IDLE_MIN minutes
  2. the user is not working in Chrome (in front + input within 2 minutes)
  3. for tabs that are not blank: no session of the last KEEP_H hours said it keeps a tab open
  A page that asks 「このサイトを離れますか？」 is left open and reported, except the pages in SAFE_LEAVE, which only
  the note automation opens and which hold nothing that is not saved already.
  Chrome does not ask for a page that has stopped responding: it just closes it (measured 2027-01-01: page blocked -> closed,
  same page not blocked -> asked and kept). So while the CPU is at LOAD_MAX % or more, pages not in SAFE_LEAVE wait for the next
  sweep, except the ones a launcher's own child opened (before=...). A page that hangs by itself on a calm PC is not covered.

WHAT HAPPENS WHEN IT FAILS: the tabs are counted again after closing. If tabs that should be closed are still there
  FAIL_LIMIT times in a row, or leftovers stay LONG_H hours for whatever reason (in use, kept, skipped), the next SessionStart puts that in the session's context, so it is not silent.

CALIBRATION (measured 2027-01-01): see tests/test_browser_tab_sweep.py and tests/live_browser_tab_sweep.py.
Fail-open: any error -> exit 0. Windows only (elsewhere it does nothing).
"""
import glob
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from firing_log import record as _record_firing
except Exception:
    def _record_firing(*_a, **_k):
        return False

NAME = "browser_tab_sweep"
IDLE_MIN, KEEP_H, THROTTLE_MIN, FAIL_LIMIT, LONG_H, BUDGET_S = 30, 12, 10, 2, 3, 80
LOAD_MAX = 90
LIST_S = 90
SAFE_LEAVE = r"^公開設定 \| note"
# The group must be the last part of the name: a page titled "... playwright · GitHub" in the user's own group is not ours.
MARK = re.compile(r" - (?:Playwright · \S+ グループの一部|Part of (?:group )?Playwright · \S+(?: group)?)(?: - [^-]*){0,2}$")
SHELL_USE = re.compile(r"\bbrowser_(?:navigate|tabs|click|run_code\w*|evaluate|snapshot|type|file_upload|press_key)\b\s+['\"{]")
KEEP = re.compile(r"(?:タブ|ページ|画面)[^。\n]{0,40}(?:開いたまま|閉じずに|残して(?:い|お|あ)|残しました)")
STATE = os.path.join(os.path.expanduser("~"), ".claude", "state", NAME + "_run")

# What a launcher tells its child to run last (browser_run_code_unsafe). browser_tabs close never returns on a page that asks
# 「このサイトを離れますか？」; going to about:blank first, with the question accepted, does (measured 2027-01-01). Closes every tab of the connection.
CLOSE_ALL = ("async (page) => { const ps = page.context().pages(); let n = 0; "
             "for (const p of ps) { p.on('dialog', d => d.accept().catch(() => {})); await p.goto('about:blank', { timeout: 10000 }).catch(() => {}); } "
             "for (const p of ps.reverse()) { n++; await Promise.race([p.close().catch(() => {}), new Promise(r => setTimeout(r, 5000))]); } return 'closed ' + n; }")

PS = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$sw=[Diagnostics.Stopwatch]::StartNew();function Stage($n){[Console]::Error.WriteLine("stage {0:n0}s {1}" -f $sw.Elapsed.TotalSeconds,$n)} # the last one tells where a timeout hung
Stage 'load assemblies'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type @'
using System;using System.Text;using System.Collections.Generic;using System.Runtime.InteropServices;
public static class U{[StructLayout(LayoutKind.Sequential)]public struct L{public uint s;public uint t;}
public delegate bool D(IntPtr h,IntPtr l);
[DllImport("user32.dll")]public static extern bool GetLastInputInfo(ref L l);
[DllImport("user32.dll")]public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll",CharSet=CharSet.Unicode)]public static extern int GetClassName(IntPtr h,StringBuilder s,int n);
[DllImport("user32.dll")]public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
[DllImport("user32.dll")]public static extern bool EnumWindows(D d,IntPtr l);
[DllImport("user32.dll",CharSet=CharSet.Unicode)]public static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
[DllImport("user32.dll")]public static extern bool IsWindowVisible(IntPtr h);
public static uint Idle(){L l=new L();l.s=8;GetLastInputInfo(ref l);return ((uint)Environment.TickCount-l.t)/1000;}
[DllImport("user32.dll")]public static extern IntPtr SendMessageTimeout(IntPtr h,uint m,IntPtr w,IntPtr l,uint f,uint t,out IntPtr r);
// WM_APPCOMMAND / APPCOMMAND_CLOSE: Chrome closes the selected tab. Pressing the tab's own close button through UI Automation does nothing when the tabs are narrow (measured 2027-01-01).
public static IntPtr CloseSelected(IntPtr h){IntPtr r;return SendMessageTimeout(h,0x319,h,(IntPtr)(31<<16),2,5000,out r);}
public static uint FgPid(){uint p;GetWindowThreadProcessId(GetForegroundWindow(),out p);return p;}
public static List<long> Titled(string a,string b){var r=new List<long>();EnumWindows((h,l)=>{if(IsWindowVisible(h)){var s=new StringBuilder(300);GetWindowText(h,s,300);var t=s.ToString();if(t==a||t==b)r.Add(h.ToInt64());}return true;},IntPtr.Zero);return r;}}
'@
$A=[System.Windows.Automation.AutomationElement];$P=[System.Windows.Automation.PropertyCondition]
$R=[System.Windows.Automation.TreeWalker]::RawViewWalker
$SI=[System.Windows.Automation.SelectionItemPattern]::Pattern;$IV=[System.Windows.Automation.InvokePattern]::Pattern
$ids=@($env:BTS_IDS -split ',' | ?{$_});$safe=$env:BTS_SAFE
function Busy([int]$s){ $f=Get-Process -Id ([U]::FgPid()) -ErrorAction SilentlyContinue; ($f -and $f.ProcessName -eq 'chrome' -and [U]::Idle() -lt $s) }
function Conn { try{ $pp=@(Get-CimInstance Win32_Process -Filter "Name='node.exe'" -ErrorAction Stop|?{$_.CommandLine -match 'playwright' -and $_.CommandLine -match '--extension'}|%{$_.ProcessId}); if(!$pp.Count){return 0}
  @(Get-NetTCPConnection -State Established -ErrorAction Stop|?{$pp -contains $_.OwningProcess}).Count }catch{-1} }
function Dialogs { @([U]::Titled('このサイトを離れますか？','Leave site?')) }
function Answer([string]$title){ $ok=($title -match $safe); $res=if($ok){'left'}else{'kept'}
  for($z=0;$z -lt 6 -and (Dialogs).Count;$z++){ foreach($d in Dialogs){ $n=if($ok){'このページを離れる','Leave'}else{'キャンセル','Cancel'}
    foreach($x in $n){ $b=$A::FromHandle([IntPtr]$d).FindFirst('Descendants',(New-Object $P($A::NameProperty,$x))); if($b){$b.GetCurrentPattern($IV).Invoke();Start-Sleep -Milliseconds 700;break} } } } # a second question can follow the first
  $res }
$tabs=@();$sel=@();Stage 'list windows'
foreach($w in $A::RootElement.FindAll('Children',(New-Object $P($A::ClassNameProperty,'Chrome_WidgetWin_1')))){
  if($w.Current.Name -notmatch 'Google Chrome$'){continue}; Stage 'read the tab strip'
  $t=$w.FindFirst('Descendants',(New-Object $P($A::ClassNameProperty,'Tab')));if(!$t){continue}
  $c=$R.GetFirstChild($R.GetParent($t))
  while($c){ if($c.Current.ClassName -eq 'Tab'){ $s=$false; try{$s=$c.GetCurrentPattern($SI).Current.IsSelected}catch{}
      $o=@{id=($c.GetRuntimeId() -join '.');name=$c.Current.Name;e=$c;sel=$s;w=$w.Current.NativeWindowHandle}; $tabs+=$o; if($s){$sel+=$o} }
    $c=$R.GetNextSibling($c) } }
if($ids.Count -eq 0){ Stage 'connections'
  $conn=Conn
  ConvertTo-Json @{conn=$conn;busy=(Busy 120);dialogs=(Dialogs).Count;tabs=@($tabs|%{@{id=$_.id;name=$_.name}})} -Compress -Depth 4; exit }
$res=@{};Stage 'dialogs'
for($q=0;$q -lt 60 -and (Dialogs).Count;$q++){ # opened before us, shown one after another: answer only when every tab with the title in front is ours
  $w=@(Get-Process chrome -ErrorAction SilentlyContinue|?{$_.MainWindowTitle -match 'Google Chrome$'})
  $m=if($w.Count -eq 1){$w[0].MainWindowTitle -replace ' - Google Chrome$',''}else{''}
  $same=@($tabs|?{$m -and $_.name.StartsWith($m)})
  if(!$same.Count -or @($same|?{$ids -notcontains $_.id}).Count){break}
  [void](Answer $m); Start-Sleep -Milliseconds 400 }
if((Dialogs).Count){ ConvertTo-Json @{stop='dialog'} -Compress; exit }
$stop='';$next=0;$late=$false
function Load { [int](Get-CimInstance Win32_Processor|Measure-Object LoadPercentage -Average).Average }
foreach($o in @($tabs|?{$_.name -notlike 'about:blank*'})+@($tabs|?{$_.name -like 'about:blank*'})){ if($ids -notcontains $o.id){continue}
  if($sw.Elapsed.TotalSeconds -gt [int]$env:BTS_BUDGET){$stop='budget';break}
  if(Busy 15){$stop='busy';break}
  if($env:BTS_IDLE -eq '1' -and $sw.Elapsed.TotalSeconds -gt $next -and ($next=$sw.Elapsed.TotalSeconds+10) -and (Conn) -ne 0){$stop='connected';break} # someone connected meanwhile: do not switch tabs under them
  if([int]$env:BTS_LOAD -lt 101 -and $o.name -notlike 'about:blank*' -and $o.name -notmatch $safe -and (Load) -ge [int]$env:BTS_LOAD){$res[$o.id]='CPU busy';$late=$true;continue} # a page that does not respond is closed without the question
  Stage 'close a tab'
  try{
    $p1=$o.e.GetCurrentPattern($SI); $p1.Select()
    for($i=0;$i -lt 20 -and !$p1.Current.IsSelected;$i++){ Start-Sleep -Milliseconds 50 }
    if(!$p1.Current.IsSelected -or $o.e.Current.Name -ne $o.name){$res[$o.id]='not selected';continue}
    [void][U]::CloseSelected([IntPtr]$o.w); $res[$o.id]='no effect'
    for($i=0;$i -lt 25;$i++){ Start-Sleep -Milliseconds 80; if((Dialogs).Count){ $res[$o.id]=Answer $o.name; break }; $g=$false; try{ $g=($null -eq $R.GetParent($o.e)) }catch{$g=$true}; if($g){$res[$o.id]='closed';break} }
  }catch{ $res[$o.id]='error '+$_.Exception.Message } }
foreach($o in $sel){ if($ids -notcontains $o.id){ try{$o.e.GetCurrentPattern($SI).Select()}catch{} } }
if($late -and !$stop){$stop='load'}
ConvertTo-Json @{stop=$stop;res=$res} -Compress
"""


def ps(ids=(), safe=SAFE_LEAVE, idle=False, load=101, retry=True):
    """Run the UI Automation part. A temporary file with a BOM: Japanese text breaks on stdin (measured 2026-12-30)."""
    fd, f = tempfile.mkstemp(suffix=".ps1")
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig") as h:
            h.write(PS)
        env = dict(os.environ, BTS_IDS=",".join(ids), BTS_SAFE=safe, BTS_BUDGET=str(BUDGET_S), BTS_IDLE="1" if idle else "0", BTS_LOAD=str(load))
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", f],
                           stdin=subprocess.DEVNULL, env=env, capture_output=True, timeout=BUDGET_S + 160 if ids else LIST_S, creationflags=0x08000000)
    except subprocess.TimeoutExpired as e:
        last = [x for x in (e.stderr or b"").decode("utf-8", "replace").splitlines() if x.startswith("stage ")][-1:]
        if not ids and retry:  # only reads, so it can be tried again
            _log("listing timed out after %d s at: %s; trying again" % (e.timeout, "".join(last)))
            return ps(ids, safe, idle, load, retry=False)
        raise RuntimeError("timed out after %d s at: %s" % (e.timeout, "".join(last)))
    finally:
        os.remove(f)
    out = r.stdout.decode("utf-8", "replace").strip()
    if not out:
        raise RuntimeError("no output from UI Automation: " + r.stderr.decode("utf-8", "replace").strip()[-300:])
    return json.loads(out)


def last_use(root=None, now=None):
    """(minutes since the last Playwright extension operation, sessions that said they keep a tab open)."""
    now = now or time.time()
    root = root or os.path.join(os.path.expanduser("~"), ".claude", "projects")
    newest, keep = 0.0, []
    for f in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        try:
            if now - os.path.getmtime(f) > KEEP_H * 3600:
                continue
            with io.open(f, "rb") as h:
                raw = h.read()
            if b"playwright-ext__" not in raw and b"browser_" not in raw:
                continue
            used, said = False, False
            for ln in raw.decode("utf-8", "replace").splitlines():
                if '"assistant"' not in ln:
                    continue
                try:
                    o = json.loads(ln)
                    ts = datetime.fromisoformat(o.get("timestamp", "").replace("Z", "+00:00")).timestamp()
                except Exception:
                    continue
                if now - ts > KEEP_H * 3600:
                    continue
                c = (o.get("message") or {}).get("content")
                for b in c if isinstance(c, list) else []:
                    if b.get("type") == "text":
                        said = said or (used and bool(KEEP.search(b["text"])))
                    elif b.get("type") == "tool_use":
                        cmd = re.sub(r"<<.*", "", str((b.get("input") or {}).get("command", "")), flags=re.S)  # a heredoc body is not an operation
                        if "playwright-ext__" in b.get("name", "") or SHELL_USE.search(cmd):
                            used, newest = True, max(newest, ts)
            if said:
                keep.append(os.path.basename(f)[:8])
        except OSError:
            continue
    return ((now - newest) / 60 if newest else 1e9), keep


def is_ours(name):
    return bool(MARK.search(name))


def is_blank(name):
    return name.startswith("about:blank")


def title(name):
    return re.sub(r" - (?:Playwright · .*グループの一部|Part of group .*)$", "", name)


def is_kept(t, st):
    return [t["id"], title(t["name"])] in st.get("kept", [])


def pick(tabs, conn, busy, use, before=None):
    """(tabs to close, reason for leaving some). `use` is called only when its answer matters.
    before: ids of the tabs that were there before a launcher started its child (see snapshot)."""
    mine = [t for t in tabs if is_ours(t["name"])]
    if not mine:
        return [], ""
    if busy:
        return [], "user is working in Chrome"
    if before is not None and conn == 0:
        new = [t for t in mine if t["id"] not in before]
        if new:  # opened while the child ran, and nobody is connected now: the child's. The rest waits for the next sweep
            return new, ""
    if conn == 0 and all(is_blank(t["name"]) for t in mine):
        return mine, ""
    idle, keep = use()
    if conn != 0 and idle >= 1e9:
        return [], "in use (live connection of a client that writes no transcript here)"
    blank = [t for t in mine if is_blank(t["name"])]
    if idle < IDLE_MIN:
        if conn != 0:
            return [], "in use (live connection, last operation %d min ago)" % idle
        return blank, "pages wait until %d min after the last operation (now %d): the user may be typing in one" % (IDLE_MIN, idle)
    if keep:
        return blank, "" if len(blank) == len(mine) else "a session said it keeps a tab open: " + ",".join(keep)
    return mine, ""


def _path(name):
    os.makedirs(STATE, exist_ok=True)
    return os.path.join(STATE, name)


def _log(msg):
    try:
        with io.open(_path("sweep.log"), "a", encoding="utf-8") as h:
            h.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def load_state():
    try:
        with io.open(_path("state.json"), encoding="utf-8") as h:
            return json.load(h)
    except Exception:
        return {}


def next_state(old, left, names):
    """Count the sweeps in a row that wanted to close tabs and could not."""
    return dict(old, t=time.time(), fails=old.get("fails", 0) + 1 if left else 0, left=left, names=names[:5])


def with_age(st, n, why, now=None):
    """Remember since when leftovers have been there (n = how many are there now), whatever the reason."""
    return dict(st, seen=n, why=why, since=(st.get("since") or now or time.time()) if n else 0)


def snapshot():
    """Ids of the tabs now open; a launcher takes it before its child and passes it to sweep(before=...) after. None if unreadable."""
    try:
        return {t["id"] for t in ps()["tabs"]} if os.name == "nt" else None
    except Exception:
        return None


def sweep(log=None, dry=False, force=False, safe=SAFE_LEAVE, only=None, before=None):
    """Close the leftovers. Returns the number closed (counted by reading the tab strip again)."""
    def say(m):
        _log(m)
        if log:
            log("残りタブ: " + m)
    if os.name != "nt":
        return 0
    lock = _path("lock")
    try:
        if os.path.exists(lock) and time.time() - os.path.getmtime(lock) > 600:
            os.remove(lock)
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
    except OSError:
        say("another sweep is running, or one was killed less than 10 minutes ago: left to the next sweep")
        return 0
    t0 = time.time()
    try:
        st = load_state()
        if not force and time.time() - st.get("t", 0) < THROTTLE_MIN * 60:
            return 0
        d = ps()
        tabs = [t for t in d["tabs"] if not only or only.lower() in t["name"].lower()]
        todo, why = pick(tabs, d["conn"], d["busy"], last_use, before)
        # A page that asked to stay loses its group when it was the last tab of it (measured 2027-01-01), so it is remembered by
        # id and title. It is only reported: not asked again every 30 minutes, and never closed once the group is gone.
        stray = [t for t in tabs if is_kept(t, st) and not is_ours(t["name"])]
        if why:
            say(why)
        if dry:
            for t in todo:
                say("would close: " + t["name"][:90])
            return 0
        left, after, stop = [], tabs, ""
        if not todo and not stray:
            # nothing wanted closing: a failure count must survive a skip, or "busy" once would hide a broken sweeper
            new = dict(st, t=time.time()) if any(is_ours(t["name"]) for t in tabs) else dict(next_state(st, 0, []), kept=[])
        else:
            go = [t["id"] for t in todo if not is_kept(t, st) or re.search(safe, t["name"])]
            r = ps(go, safe, idle=d["conn"] == 0, load=LOAD_MAX if before is None else 101) if go else {}
            stop, res = r.get("stop") or "", r.get("res") or {}
            after = [t for t in ps()["tabs"] if not only or only.lower() in t["name"].lower()]
            now_ids = {t["id"] for t in after}
            left = [t for t in todo + stray if t["id"] in now_ids]
            n = len(todo) + len(stray)
            say("closed %d / %d in %d s%s" % (n - len(left), n, time.time() - t0, " stop=" + stop if stop else ""))
            for t in left:
                say("still open (%s): %s" % (res.get(t["id"], "not reached"), t["name"][:90]))
            waiting = stop in ("busy", "budget", "connected", "load")  # the next sweep goes on; not a failure
            new = dict(st, t=time.time()) if left and waiting else next_state(st, len(left), [t["name"][:60] for t in left])
            new["kept"] = [[t["id"], title(t["name"])] for t in left if is_kept(t, st) or res.get(t["id"]) == "kept"]
        new = with_age(new, sum(is_ours(t["name"]) or is_kept(t, new) for t in after), why or stop)
        with io.open(_path("state.json"), "w", encoding="utf-8") as h:
            json.dump(new, h, ensure_ascii=False)
        return len(todo) + len(stray) - len(left)
    except Exception as e:
        say("failed after %d s: %r" % (time.time() - t0, e))
        st = load_state()  # read before the file is opened for writing
        with io.open(_path("state.json"), "w", encoding="utf-8") as h:
            json.dump(next_state(st, -1, [repr(e)[:200]]), h, ensure_ascii=False)
        return 0
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def warning(st, now=None):
    if st.get("fails", 0) < FAIL_LIMIT:
        h = ((now or time.time()) - st["since"]) / 3600 if st.get("since") else 0
        if h < LONG_H:
            return ""
        return ("【Chrome に残りタブ】Playwright のタブ %d 枚が %.1f 時間残っている（理由: %s）。使っていなければ "
                "python ~/.claude/hooks/browser_tab_sweep.py --dry-run で対象を見て閉じる。" % (st.get("seen", 0), h, st.get("why") or "不明"))
    what = "%d 枚" % st["left"] if st.get("left", 0) > 0 else "（枚数不明）"
    return ("【残りタブの自動掃除が失敗している】Playwright が Chrome に残したタブ %s を、%d 回続けて閉じられていない（%s）。"
            "ユーザーへの最初の報告で1行触れ、python ~/.claude/hooks/browser_tab_sweep.py --list で今の状態を確かめて直す。"
            "記録: ~/.claude/state/browser_tab_sweep_run/sweep.log" % (what, st["fails"], " / ".join(st.get("names", []))))


def spawn():
    """Start the sweep without a window and outside the hook's job, so it outlives the hook."""
    cmd = [sys.executable, os.path.abspath(__file__), "--sweep"]
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(cmd, creationflags=flags | 0x01000000, **kw)  # + CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen(cmd, creationflags=flags, **kw)


def hook():
    me = os.path.abspath(__file__)
    local = os.path.abspath(os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), ".claude", "hooks", os.path.basename(me)))
    if os.path.normcase(me) != os.path.normcase(local) and os.path.exists(local):
        return  # the repo copy does it
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except Exception:
        ev = {}
    if os.name != "nt":
        return
    st = load_state()
    w = warning(st)
    if w:
        _record_firing(NAME, ev)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": w}}, ensure_ascii=False))
    if time.time() - st.get("t", 0) >= THROTTLE_MIN * 60:
        _record_firing(NAME, ev)
        spawn()


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        if "--list" in sys.argv:
            d = ps()
            print("live connections %s, user in Chrome %s, leave dialogs %s, tabs %d, Playwright %d" % (
                d["conn"], d["busy"], d["dialogs"], len(d["tabs"]), sum(is_ours(t["name"]) for t in d["tabs"])))
        elif "--sweep" in sys.argv or "--dry-run" in sys.argv:
            by_hand = "--force" in sys.argv or "--dry-run" in sys.argv  # not isatty(): it is True for NUL on Windows
            sweep(log=print, dry="--dry-run" in sys.argv, force=by_hand)
        else:
            hook()
    except Exception:
        pass
    sys.exit(0)
