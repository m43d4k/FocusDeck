#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FocusDeck — slot-based app focuser for macOS (stdlib only)

Usage:
  focusdeck.py [--start | --no-start] [--profile NAME]
               <1..12 | list [--gui] | --focus-bundle BUNDLE_ID | --dump-visible>

Config (apps.toml):
  [settings]                 # profile, start_policy ("never" / "always")
  [profiles.<name>.settings] # max_slots
  [profiles.<name>.slots]    # slot-number -> alias
  [app_ids]                  # alias -> bundle id

Python:
  3.11+: standard 'tomllib'
  3.9/3.10: bundled 'vendor/tomli' (no pip)

Env (optional):
  FOCUSDECK_REOPEN_DELAY   — delay (sec) inserted between activate and reopen (default: 0.12)
  FOCUSDECK_OSA_TIMEOUT    — AppleScript timeout for --dump-visible (1.0..30.0, default: 6.0)
  FOCUSDECK_FOCUS_TIMEOUT  — AppleScript timeout base for focus (activate/reopen). Actual timeout is
                             FOCUSDECK_FOCUS_TIMEOUT + FOCUSDECK_REOPEN_DELAY (1.0..30.0, default: 1.8)
  FOCUSDECK_DEBUG          — 1/true/yes to enable debug logs
  FOCUSDECK_CFG/FOCUSCFG   — config path (apps.toml); FOCUSDECK_CFG takes precedence
"""
from __future__ import annotations

import os, re, sys, time, shutil, subprocess, pathlib
from typing import Dict, Any, List, Tuple, Optional

# --- TOML loader (tomllib 3.11+ / fallback to vendored tomli for 3.9/3.10) ---
try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:
    vendor_dir = pathlib.Path(__file__).with_name("vendor")
    if vendor_dir.exists():
        sys.path.insert(0, str(vendor_dir))  # enable vendor/tomli
    try:
        import tomli as tomllib  # vendored or user-installed tomli (e.g., 2.2.1)
    except ModuleNotFoundError:
        sys.exit("TOML reader not found. Bundle vendor/tomli or run on Python 3.11+ (tomllib).")

# ===== Constants ==============================================================
MAX_HARD = 12  # maximum slots
DEBUG = str(os.environ.get("FOCUSDECK_DEBUG", "")).lower() in ("1", "true", "yes")
RUNNING_TIMEOUT = 3.0  # seconds for is_running_by_bundle() — simple, fixed

def dlog(msg: str):
    """Debug logger (enabled with FOCUSDECK_DEBUG=1/true/yes)."""
    if DEBUG:
        print(f"[debug] {msg}", file=sys.stderr)

# ===== Config / Profile Handling =============================================
def load_config() -> tuple[Dict[str, Any], pathlib.Path]:
    """Load config from paths in priority order. Returns (config dict, path)."""
    cands: List[pathlib.Path] = []
    for env in ("FOCUSDECK_CFG", "FOCUSCFG"):
        p = os.environ.get(env)
        if p:
            cands.append(pathlib.Path(p))
    cands.append(pathlib.Path.home() / ".config" / "focus-deck" / "apps.toml")
    cands.append(pathlib.Path(__file__).with_name("apps.toml"))
    for p in cands:
        if p.exists():
            with p.open("rb") as f:
                return tomllib.load(f), p
    sys.exit("Config not found. Set $FOCUSDECK_CFG or create ~/.config/focus-deck/apps.toml")

def pick_profile_name(cfg: Dict[str, Any], cli_profile: Optional[str]) -> str:
    """Choose profile: CLI arg > settings.profile > 'default'."""
    if cli_profile:
        return cli_profile
    settings = cfg.get("settings") or {}
    prof = str(settings.get("profile", "") or "").strip()
    return prof if prof else "default"

def get_slots_table(cfg: Dict[str, Any], profile: str) -> Dict[str, Any]:
    """Get the slots mapping for the given profile (no legacy fallback)."""
    profiles = cfg.get("profiles") or {}
    if profile in profiles and isinstance(profiles[profile], dict):
        t = profiles[profile].get("slots")
        if isinstance(t, dict):
            return t
    return {}

def get_max_slots(cfg: Dict[str, Any], profile: str) -> int:
    """
    Determine max slots with priority:
      1) [profiles.<profile>.settings].max_slots
      2) [profiles.<profile>].max_slots
      3) [settings].max_slots
      4) max key in profile's slots (minimum 4)
    """
    MAX = MAX_HARD
    profiles = cfg.get("profiles") or {}
    psec = profiles.get(profile) if isinstance(profiles, dict) else None
    if isinstance(psec, dict):
        pset = psec.get("settings")
        if isinstance(pset, dict):
            v = pset.get("max_slots")
            if isinstance(v, int):
                return max(1, min(MAX, v))
        v = psec.get("max_slots")
        if isinstance(v, int):
            return max(1, min(MAX, v))
    settings = cfg.get("settings") or {}
    v = settings.get("max_slots")
    if isinstance(v, int):
        return max(1, min(MAX, v))
    slots = get_slots_table(cfg, profile) or {}
    nums = []
    for k in slots.keys():
        try:
            i = int(k)
            if 1 <= i <= MAX:
                nums.append(i)
        except Exception:
            pass
    return max(4, max(nums) if nums else 4)

def get_start_policy(cfg: Dict[str, Any]) -> str:
    """
    Global start policy: "always" / "never"
    - Use settings.start_policy if set
    - Else, settings.start_if_absent (bool) → "always"/"never"
    - Default: "never"
    """
    settings = cfg.get("settings") or {}
    pol = str(settings.get("start_policy", "")).lower().strip()
    if pol in ("always", "never"):
        return pol
    if isinstance(settings.get("start_if_absent"), bool):
        return "always" if settings["start_if_absent"] else "never"
    return "never"

# ===== Validation (alias / bundle ID) ========================================
ALIAS_RE  = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_-]*$')  # e.g., browser, code_editor, music-player
# e.g., com.company.AppName, jp.naver.line.mac, app.zen-browser.zen
BUNDLE_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]*\.)+[A-Za-z0-9][A-Za-z0-9-]*$')

# ===== App Pool (alias → bundle ID) ==========================================
def get_app_pool(cfg: Dict[str, Any], cfg_path: pathlib.Path) -> Dict[str, str]:
    """Load and validate [app_ids] pool. Exits on any invalid entry."""
    pool = cfg.get("app_ids")
    if not isinstance(pool, dict) or not pool:
        sys.exit(f"[config] [app_ids] not found or empty in {cfg_path}. Define your alias→bundle-id pool.")
    fixed: Dict[str, str] = {}
    for alias, raw in pool.items():
        if not isinstance(alias, str) or not ALIAS_RE.fullmatch(alias):
            sys.exit(
                f"[config] invalid alias name '{alias}' under [app_ids] in {cfg_path} "
                f"(allowed: [A-Za-z0-9_][A-Za-z0-9_-]*)"
            )
        if not isinstance(raw, str):
            sys.exit(f"[config] [app_ids.{alias}] must be a bundle id string in {cfg_path}")
        bid = raw.strip()
        if not BUNDLE_RE.fullmatch(bid):
            sys.exit(
                f"[config] [app_ids.{alias}] invalid bundle id '{raw}' in {cfg_path} "
                f"(example: com.apple.Safari)"
            )
        fixed[alias] = bid
    return fixed

# ===== AppleScript Execution (with timeout) ==================================
def osa_exec(snippet: str, *, via_stdin: bool = False, check: bool = True, timeout: Optional[float] = None) -> subprocess.CompletedProcess:
    """Execute AppleScript snippet with optional stdin and timeout."""
    try:
        if via_stdin:
            return subprocess.run(["osascript", "-"], input=snippet, text=True, check=check, capture_output=True, timeout=timeout)
        return subprocess.run(["osascript", "-e", snippet], text=True, check=check, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(e.cmd, 124, stdout="", stderr="osascript timeout")

# ===== Timeouts (unified helper) =============================================
def _timeout_for(purpose: str) -> float:
    """
    Return timeout seconds for a purpose ('dump' or 'focus'), clamped to 1.0..30.0.
    - dump : env FOCUSDECK_OSA_TIMEOUT   (default 6.0)
    - focus: env FOCUSDECK_FOCUS_TIMEOUT (default 1.8)
    """
    if purpose == "dump":
        env, default = "FOCUSDECK_OSA_TIMEOUT", 6.0
    elif purpose == "focus":
        env, default = "FOCUSDECK_FOCUS_TIMEOUT", 1.8
    else:
        env, default = "", 5.0  # not used

    try:
        v = float(os.environ.get(env, str(default))) if env else default
    except ValueError:
        v = default
    return max(1.0, min(30.0, v))

# ===== Focus: activate + (delay) + reopen ====================================
def is_running_by_bundle(bundle_id: str) -> bool:
    """Check if app with bundle ID is running via System Events (simple, fixed timeout)."""
    bid = bundle_id.replace('"', '\\"')
    script = f'''
    try
        tell application "System Events"
            set matches to (every process whose bundle identifier is "{bid}")
            return ((count of matches) > 0)
        end tell
    on error
        return false
    end try
    '''
    r = osa_exec(script, via_stdin=True, check=False, timeout=RUNNING_TIMEOUT)
    return r.returncode == 0 and "true" in (r.stdout or "").strip().lower()

def activate_and_reopen(bundle_id: str):
    """Activate app, wait (optional), then reopen (to ensure frontmost)."""
    bid = bundle_id.replace('"', '\\"')
    try:
        delay_s = max(0.0, float(os.environ.get("FOCUSDECK_REOPEN_DELAY", "0.12")))
    except ValueError:
        delay_s = 0.12
    delay_line = f"delay {delay_s:.3f}" if delay_s > 0 else ""
    script = f'''
    tell application id "{bid}" to activate
    {delay_line}
    try
        tell application id "{bid}" to reopen
    end try
    '''
    timeout = _timeout_for("focus") + delay_s
    osa_exec(script, via_stdin=True, timeout=timeout)

def bring_to_front(bundle_id: str, effective_start: bool, *, alias: str):
    """Bring app to front. Launch if not running and effective_start=True."""
    bid = (bundle_id or "").strip()
    if not bid:
        sys.exit(f"[config] empty bundle id for alias '{alias}'")
    running = is_running_by_bundle(bid)
    if not running and not effective_start:
        print(f"[skip] '{alias}' ({bid}) is not running (start policy prevents launching).")
        return
    if not running and effective_start:
        subprocess.run(["open", "-b", bid], check=True)
        for _ in range(60):
            time.sleep(0.1)
            if is_running_by_bundle(bid):
                break
    activate_and_reopen(bid)

# ===== List visible apps (read-only) =========================================
def get_visible_apps_via_system_events(timeout_s: float = 6.0) -> Tuple[List[Tuple[str, str]], Optional[str]]:
    """Get apps with visible (non-minimized) windows via System Events."""
    script = r'''
    set lines to {}
    try
        tell application "System Events"
            set procs to (every process whose background only is false)
            repeat with p in procs
                set pname to name of p
                set hasWin to false
                try
                    tell process pname
                        set wcount to (count of windows)
                        if wcount > 0 then
                            set allMin to true
                            repeat with w in windows
                                try
                                    set isMin to value of attribute "AXMinimized" of w
                                on error
                                    set isMin to false
                                end try
                                if isMin is false then
                                    set allMin to false
                                    exit repeat
                                end if
                            end repeat
                            if allMin is false then set hasWin to true
                        end if
                    end tell
                on error
                    set hasWin to false
                end try
                if hasWin then
                    try
                        set bid to bundle identifier of p
                    on error
                        set bid to ""
                    end try
                    set end of lines to (pname & tab & bid)
                end if
            end repeat
        end tell
        set AppleScript's text item delimiters to linefeed
        return lines as text
    on error errMsg number errNum
        return "ERROR://" & errNum & "::" & errMsg
    end try
    '''
    r = osa_exec(script, via_stdin=True, check=False, timeout=timeout_s)
    out = (r.stdout or "").strip()
    if r.returncode != 0 or out.startswith("ERROR://"):
        reason = out if out.startswith("ERROR://" ) else (r.stderr or "osascript failed/timeout")
        return [], reason
    rows: List[Tuple[str, str]] = []
    for ln in out.splitlines():
        if not ln.strip():
            continue
        name, *rest = ln.split("\t")
        bid = rest[0].strip() if rest else ""
        rows.append((name.strip(), bid))
    rows.sort(key=lambda x: (x[1] == "", x[0].lower()))
    dlog(f"system-events: apps={len(rows)} (timeout={timeout_s}s)")
    return rows, None

# ===== lsappinfo parsing (heuristic filtering) ===============================
_DENY_NAMES = {
    "Dock","Dock Extra","DockHelper","WindowManager","SystemUIServer","Notification Center",
    "Spotlight","Control Center","Wallpaper","Universal Control","UserNotificationCenter",
    "loginwindow","storeuid","nsattributedstringagent","CoreServicesUIAgent","TextInputMenuAgent",
    "TextInputSwitcher","Shortcuts Events","siriactionsd","universalaccessd","ViewBridgeAuxiliary",
    "AirPlay Screen Mirroring","Single Sign-On","Wi-Fi","VPN (System Settings)","printtool",
    "BetterTouchToolAppleScriptRunner","BTTRelaunch","QuickLookUIService","Open and Save Panel Service",
}
_HELPER_NAME_FRAG = [
    "Helper","Web Content","Graphics and Media","GPU","Networking","Renderer","Plugin",
    "Isolated Web Content","Socket Process","RDD Process","UIService","XPC","Agent","Service",
    "Daemon","Notification","Extension","Privileged Content","Utility Process","ViewService",
    "SandboxBroker","Open and Save Panel",
    # safer: filter plugin-container by *name*, not by bundle id fragment
    "plugin-container","plugincontainer","plugin container",
]
_HELPER_BID_FRAG = [
    ".helper",".webkit.",".xpc",".agent",".gpu",".networking",".webcontent",".ui",".extension",
]
_APPLE_ALLOW = {"com.apple.finder","com.apple.Safari","com.apple.Preview","com.apple.TextEdit","com.apple.ActivityMonitor","com.apple.mail"}

def is_probably_helper(name: str, bid: str) -> bool:
    """Heuristic to filter out system/helper processes."""
    if name in _DENY_NAMES:
        return True
    if " (System Settings)" in name:
        return True
    ln, lb = name.lower(), (bid or "").lower()
    if any(f.lower() in ln for f in _HELPER_NAME_FRAG): return True
    if any(f in lb for f in _HELPER_BID_FRAG): return True
    if lb.startswith("com.apple.") and lb not in _APPLE_ALLOW: return True
    return False

def lsappinfo_path() -> Optional[str]:
    """Get path to lsappinfo binary."""
    p = shutil.which("lsappinfo") or "/usr/bin/lsappinfo"
    return p if pathlib.Path(p).exists() else None

def get_visible_apps_via_lsappinfo_parse() -> List[Tuple[str, str]]:
    """Parse `lsappinfo list` output to get visible apps (heuristic filtering)."""
    lp = lsappinfo_path()
    if not lp:
        return []
    cp = subprocess.run([lp, "list"], text=True, capture_output=True)
    if cp.returncode != 0:
        return []
    items: List[Tuple[str, str]] = []
    seen = set()
    cur_name: Optional[str] = None
    cur_bid: str = ""
    hdr_re = re.compile(r'^\s*\d+\)\s*"([^"]+)"\s+[A-Z]+:[^:]+:')  # 1) "App" ASN:...:
    tot = filt = 0
    for raw in cp.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        mh = hdr_re.match(line)
        if mh:
            if cur_name:
                tot += 1
                if not is_probably_helper(cur_name, cur_bid):
                    key = (cur_name, cur_bid)
                    if key not in seen:
                        seen.add(key); items.append(key)
                else:
                    filt += 1
            cur_name = mh.group(1); cur_bid = ""
            continue
        if cur_name:
            mb = re.search(r'bundleID\s*=\s*"([^"]+)"', line, re.I)
            if mb:
                cur_bid = mb.group(1).strip()
    if cur_name:
        tot += 1
        if not is_probably_helper(cur_name, cur_bid):
            key = (cur_name, cur_bid)
            if key not in seen:
                seen.add(key); items.append(key)
        else:
            filt += 1
    items.sort(key=lambda x: (x[1] == "", x[0].lower()))
    dlog(f"lsappinfo-parse: candidates={tot}, filtered={filt}, apps={len(items)}")
    return items

# ===== --dump-visible output =================================================
def dump_visible_apps_txt(out_path: pathlib.Path) -> tuple[int, Optional[str]]:
    """Write visible apps list to TSV file. System Events first, fallback to lsappinfo."""
    t_s = _timeout_for("dump")
    items, err = get_visible_apps_via_system_events(timeout_s=t_s)
    warn = None
    if items:
        dlog("path=SystemEvents")
    else:
        items = get_visible_apps_via_lsappinfo_parse()
        if items:
            warn = ("[note] Used fallback (lsappinfo list parse with strict filters). "
                    "Allow your terminal to control 'System Events' for higher accuracy.")
            dlog("path=lsappinfo")
        else:
            warn = f"[error] Could not detect visible-window apps (System Events: {err or 'unknown'})."
            dlog("path=none")
    lines = ["Name\tBundleID"]
    lines += [f"{n}\t{b}" for n, b in items]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(items), warn

# ===== Cheatsheet (slot assignments only) ====================================
def build_cheatsheet_lines(slots: Dict[str, Any], max_slots: int) -> List[str]:
    """Build list of slot number and assigned alias."""
    return [f"{i} {slots.get(str(i)) or '(empty)'}" for i in range(1, max_slots + 1)]

def show_cheatsheet_gui(lines: List[str], title: str = "FocusDeck"):
    """Show slot assignments in GUI dialog (with Copy button)."""
    esc = lambda s: s.replace('"', '\\"')
    joined = '" & return & "'.join(esc(x) for x in lines)
    script = f'''
    set theText to "{joined}"
    set dlg to display dialog theText with title "{esc(title)}" buttons {{"Copy","Close"}} default button "Close"
    if button returned of dlg is "Copy" then
        set the clipboard to theText
    end if
    '''
    osa_exec(script, via_stdin=True)  # No timeout (user closes)

# ===== Entry Point ===========================================================
def main():
    # --dump-visible (no config needed)
    if len(sys.argv) >= 2 and sys.argv[1] == "--dump-visible":
        out = pathlib.Path(__file__).resolve().parent / "focusdeck_visible.txt"
        try:
            n, warn = dump_visible_apps_txt(out)
            print(f"[ok] wrote {n} app row(s) to {out}")
            if warn: print(warn)
        except Exception as e:
            print(f"[error] failed to write {out}: {e}", file=sys.stderr)
            sys.exit(1)
        return

    # Parse global args
    args = sys.argv[1:]
    force: Optional[str] = None
    profile_cli: Optional[str] = None
    i = 0
    focus_bundle: Optional[str] = None
    while i < len(args):
        a = args[i]
        if a in ("--start", "--no-start"):
            force = "always" if a == "--start" else "never"
            args.pop(i); continue
        if a == "--profile" and i + 1 < len(args):
            profile_cli = args[i+1]; del args[i:i+2]; continue
        if a == "--focus-bundle":
            if i + 1 >= len(args):
                sys.exit("usage: focusdeck.py --focus-bundle <BUNDLE_ID> [--start|--no-start]")
            focus_bundle = args[i+1]; del args[i:i+2]; continue
        i += 1

    # --focus-bundle (no config needed)
    if focus_bundle:
        bid = focus_bundle.strip()
        if not bid or "." not in bid:
            sys.exit(f"[args] invalid bundle id: '{focus_bundle}'. Example: com.apple.Safari")
        effective_start = (force == "always") if force else False
        running = is_running_by_bundle(bid)
        if not running and not effective_start:
            print(f"[skip] '{bid}' is not running (use --start to launch).")
            return
        if not running and effective_start:
            subprocess.run(["open", "-b", bid], check=True)
            for _ in range(60):
                time.sleep(0.1)
                if is_running_by_bundle(bid): break
        activate_and_reopen(bid)
        return

    # Slot-based operation requires config
    cfg, cfg_path = load_config()
    profile = pick_profile_name(cfg, profile_cli)
    slots_tbl = get_slots_table(cfg, profile)
    if not slots_tbl:
        sys.exit(f"[config] slots not found for profile '{profile}'. Define [profiles.{profile}.slots] in {cfg_path}")

    max_slots = get_max_slots(cfg, profile)
    policy = get_start_policy(cfg)  # "always" / "never"

    if not args:
        exe = pathlib.Path(__file__).name
        sys.exit(f"usage: {exe} [--start|--no-start] [--profile NAME] <1..{max_slots}|list [--gui]> | --dump-visible | --focus-bundle <BUNDLE>")

    if args[0].lower() == "list":
        gui = (len(args) >= 2 and args[1] == "--gui")
        lines = build_cheatsheet_lines(slots_tbl, max_slots)
        if gui: show_cheatsheet_gui(lines)
        else:
            for ln in lines: print(ln)
        return

    # Handle numeric slot
    try:
        idx = int(args[0])
    except ValueError:
        exe = pathlib.Path(__file__).name
        sys.exit(f"usage: {exe} [--start|--no-start] [--profile NAME] <1..{max_slots}|list [--gui]> | --dump-visible | --focus-bundle <BUNDLE>")
    if not (1 <= idx <= max_slots):
        sys.exit(f"slot must be 1..{max_slots} for profile '{profile}' (configurable).")
    alias = (slots_tbl or {}).get(str(idx))
    if not alias:
        sys.exit(f"[config] slot {idx} is empty in profile '{profile}' ([profiles.{profile}.slots]) of {cfg_path}")

    pool = get_app_pool(cfg, cfg_path)
    bid = pool.get(alias)
    if not isinstance(bid, str):
        sys.exit(f"[config] alias '{alias}' not found under [app_ids] in {cfg_path}")
    bid = bid.strip()

    effective_start = (force == "always") if force else (policy == "always")
    bring_to_front(bid, effective_start, alias=alias)

if __name__ == "__main__":
    main()
