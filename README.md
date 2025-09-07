# FocusDeck

🌍 **Languages**: **English** | [Japanese](README-ja.md)

A macOS utility that brings applications to the front using numbered slots (1–12).
Designed to work with BetterTouchTool (BTT) or Karabiner-Elements—bind hotkeys to slots.
Switch profiles to update the hotkey–application mappings at once; no per-hotkey edits needed.

---

## ✨ Overview

- Assign applications (by bundle ID) to 1–12 slots and bring them to the front by number.
- Per profile, manage the slot→application assignment and the number of slots (up to 12).
- Control behavior when the target app is not running by a single global policy.
- Configuration is TOML (`apps.toml`).
- Show a cheat sheet of slot numbers and the applications they bring to the front (text or GUI).
- Output the names and bundle IDs of running applications to TSV.

---

## 📌 Requirements

- macOS
- Python 3.9+  
  - 3.11+ uses the standard library `tomllib`  
  - 3.9/3.10 use the bundled `vendor/tomli` (no pip needed)

---

## 🛠️ Configuration

- Configuration is managed in TOML (`apps.toml`).
- Place it in the same directory as `focusdeck.py`.
- Rename the bundled `apps-sample.toml` to `apps.toml`, then edit it.

### File structure

- `[settings]`
  - `profile` …… default profile name
  - `start_policy` …… behavior when the app is not running (`"never"` = do not launch / `"always"` = launch then bring to front)
- `[profiles.<name>.settings]`
  - `max_slots` …… number of slots used (1..12)
- `[profiles.<name>.slots]`
  - assign an alias to each slot number
- `[app_ids]`
  - list alias → **bundle ID** (shared across all profiles)

> [!NOTE]
> We recommend aliases use only letters, digits, `_`, and `-` (e.g., `browser`, `code_editor`, `music-player`).  
> Write bundle IDs exactly (e.g., `com.apple.Safari`).

### Example apps.toml

```toml
[settings]
profile = "work"        # default profile name
start_policy = "never"  # not-running behavior: "never"=do not launch / "always"=launch then bring to front

# work profile
[profiles.work.settings]
max_slots = 6           # number of slots (1..12)

[profiles.work.slots]   # slot number → alias
1 = "browser"
2 = "editor"
3 = "terminal"
4 = "mail"
5 = "music"
6 = "chat"

# home profile
[profiles.home.settings]
max_slots = 4

[profiles.home.slots]   # slot number → alias
1 = "browser"
2 = "music"
3 = "chat"
4 = "preview"

# alias → bundle ID (shared pool across profiles)
[app_ids]
browser  = "com.apple.Safari"
editor   = "com.microsoft.VSCode"
terminal = "com.googlecode.iterm2"
mail     = "com.readdle.smartemail-Mac"
music    = "com.spotify.client"
chat     = "com.hnc.Discord"
preview  = "com.apple.Preview"
```

---

## 🚀 Usage

```text
usage: focusdeck.py
  [--start | --no-start] [--profile NAME]
  <1..12 | list [--gui] | --dump-visible | --focus-bundle BUNDLE_ID>
```

### Bring to front by slot number
```bash
python3 focusdeck.py 1
```

### Bring to front with a specific profile
```bash
python3 focusdeck.py --profile work 2
```

### Cheat sheet (slot ↔ application)
Shows the default profile (switch with `--profile`).
```bash
python3 focusdeck.py list
python3 focusdeck.py list --gui
```

### Output running apps to TSV
Saves `Name` and `Bundle ID` to `./focusdeck_visible.txt`.
```bash
python3 focusdeck.py --dump-visible
```

### Temporarily change behavior when not running
```bash
python3 focusdeck.py --start 1     # launch then bring to front if not running
python3 focusdeck.py --no-start 1  # do nothing if not running
```

### Bring to front by bundle ID (no slots)
```bash
python3 focusdeck.py --focus-bundle com.apple.Safari
```

---

## Environment variables

| Name | Default | Description |
|---|---:|---|
| `FOCUSDECK_REOPEN_DELAY` | `0.12` | Delay (sec) after `activate` before `reopen`. `0` disables. |
| `FOCUSDECK_OSA_TIMEOUT`  | `6.0`  | AppleScript timeout (sec) for `--dump-visible`. Clamped to 1.0–30.0. |
| `FOCUSDECK_FOCUS_TIMEOUT` | `1.8` | Base AppleScript timeout (sec) for bringing to front (activate/reopen). Effective timeout = `FOCUSDECK_FOCUS_TIMEOUT + FOCUSDECK_REOPEN_DELAY`. Clamped to 1.0–30.0. |
| `FOCUSDECK_DEBUG`        | —      | Enable debug logs with `1` / `true` / `yes`. |
| `FOCUSDECK_CFG` / `FOCUSCFG` | —   | Path to `apps.toml`. `FOCUSDECK_CFG` takes precedence. |

> [!NOTE]
> Defaults usually work. Increase `FOCUSDECK_FOCUS_TIMEOUT` only if some apps time out when being brought to the front.

---

## Finding a bundle ID

```bash
mdls -name kMDItemCFBundleIdentifier -raw /Applications/Safari.app
# => com.apple.Safari
```

---

## Integration with external tools (BTT / Karabiner-Elements)

We recommend assigning the following to a trigger in BTT or Karabiner-Elements.

```bash
python3 /path/to/focusdeck.py <slot>   # e.g., 1..12
```

**Notes (only if needed)**
- Call with a specific profile: `python3 /path/to/focusdeck.py --profile work <slot>`
- Specify the config file location: `FOCUSDECK_CFG=/path/to/apps.toml python3 /path/to/focusdeck.py <slot>`

---

## License

Released under the [MIT License](LICENSE).
