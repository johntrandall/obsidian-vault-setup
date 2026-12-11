# obsidian-vault-setup

Make any folder an Obsidian vault, with your chosen plugins already installed, using only Obsidian's
own surfaces. One command for people (Finder button, hotkey, terminal) and for AI agents. macOS.

**The model:** every new vault gets your whole plugin **roster** installed. The vault's **profile**
decides which plugins start switched on. After that you only toggle plugins on and off in
Settings → Community plugins; you never install anything by hand.

**Why "only Obsidian's own surfaces":** a script that copies a template `.obsidian/` folder or edits
`obsidian.json` writes behind a running app's back, and AI agents in particular should not do that. This
tool drives the running app through the official `obsidian` CLI (Obsidian ≥ 1.12), so Obsidian and each
plugin write their own files.

## Use

| Who | How | What happens |
|---|---|---|
| You, in Finder | **Open in Obsidian** button in the Finder toolbar | Runs `setup --no-sync` on the window's git repo root (or the folder) and opens it: makes it a vault if it is not one, brings it to the defaults, writes its left-out lists. Starts Obsidian if needed. |
| Anyone | `obsidian-vault-setup setup <folder> --no-sync` | **The one way to make or repair a vault** (see [Setup](#setup)): register, defaults (never over a value set by hand), left-out lists, record. Idempotent: a second run changes nothing and says so. |
| You, keyboard | A hotkey, e.g. Hammerspoon (see [Hotkey](#hotkey)) | Same, for the selected folder or the front window. |
| You or an agent | `obsidian-open-vault [<folder>]` | Same, from a terminal. |
| You, clicking a link | `obsidian-vault-setup://open?path=<url-encoded absolute path>` | Same, from anything that can open a URL: a terminal status line, a launcher, a note. The Finder button app is the handler. `obsidian-vault-setup url <folder>` prints the link. Paths outside your home folder are refused. |
| You or an agent | `obsidian-new-vault [<folder>] --profile <p>` | Create a vault (does not look for the git root). |
| Agent | `obsidian-vault-setup apply <vault> --profile <p> [--roster]` | Bring an existing vault to a profile. Idempotent; never switches off what someone switched on. |
| Anyone | `obsidian-vault-setup scan` | Read-only: every registered vault, its plugins, and its [pre-flight](#pre-flight) findings. |
| Anyone | `obsidian-vault-setup doctor [<folder>]` | Probe the CLI and every undocumented API; with a folder, pre-flight it (exit 1 on findings). Run this first when something fails. |
| Agent | `obsidian-vault-setup forget <folder>` | Unregister a closed vault (files untouched). |

Log for the Finder button and hotkey: `~/Library/Logs/obsidian-vault-setup.log`.

## Setup

`obsidian-vault-setup setup <folder> --no-sync` is loop 1 of obsidian-vault-lifecycle's design D2 (`~/dev/obsidian-vault-lifecycle/dev-docs/design/05-three-loops.md`, sections 2 and 3), without the push to LiveSync, which a later version adds. Agents, the terminal and the Finder button run the same command. It holds the vault's lock (one writer per vault) and runs:

1. **Vault.** Registers the folder with Obsidian when it is not a vault yet. A registered vault whose window is closed or not in front stops the run unless `--open` is given (setup leaves windows as it finds them).
2. **Defaults.** `apply`'s work for the profile (`watchbill-system` for a watchbill home, else `core-only`, or `--profile`), with the whole roster installed, under the **last-written rule**: each managed setting is read from its file (a plugin's `data.json`, a core plugin's `<id>.json`), the value about to be written is recorded, written, and read back. A value equal to what the tool last wrote, or absent, gets the default; a value equal to the default is adopted; anything else was set by hand and is kept, and reported once. Switching a plugin of the profile on is such a setting too: one the tool switched on that a person switched off stays off, and with no memory (a first run, a lost record, no records folder) a plugin that is installed and off stays off; only a plugin the run itself installs is switched on. A plugin switched on only to save its settings is announced on the record first, and a cut-off run's next run switches it back off before anything else. `--adopt-defaults` writes the defaults over everything. A snippet is switched on only when this run wrote it.
3. **Left-out lists.** Computes what the vault leaves out of LiveSync from the rules under `sync_filter:` in the config (A the default list, B every path git ignores, C large files, D by type, E never left out by size or type, F the vault's own `.vault-sync.yaml`, G undecided: left out and listed with size and rule), and the settings omit list. Entries are only ever added: every entry the tool wrote, recorded for the join, or finds in LiveSync's own list stays, and an entry leaves only when the config retires it (matched exactly) or when John's include is confirmed on the record. Rule B is an allow-list and fails closed: a file may sync only when git lists it as tracked, or untracked and not ignored (`git ls-files --cached --others --exclude-standard`, names compared in composed form, NFC), so any answer git gets wrong leaves a file out and never lets one in. Git runs with every `GIT_*` variable removed. The run stops before any list is written (exit 2) when git exits non-zero, writes anything to stderr (a warning counts), answers for another repository than the one whose `.git` is nearest above the vault, or ignores the vault's folder or a folder above it (the message names the ignore file and line). A folder outside any repository is read the same way with a throwaway git folder when it holds a `.gitignore`. Git's answer is read as bytes and split on NUL only. A symbolic link is judged by its own name and never followed: one that git does not list is left out with everything beneath it, and a tracked link syncs. On a volume that ignores case, a name that differs from git's only in case counts as listed when the volume resolves both names to the same file. Rule B writes its own entry for every path git keeps out, whatever else covers it. LiveSync removes every space and line feed from its list before splitting it, and reads a piece starting `!!` as inverted, so every entry setup writes encodes a space as `\x20` and a line feed, carriage return and tab as `\n`, `\r`, `\t`, and escapes a leading `!`; an inverted pattern anywhere stops the run. Before the list is written anywhere, node checks the exact string with a model of LiveSync's own parsing (strip, split on `|[]|`, inversion, RegExp with flag i unless the vault sets case-sensitive names), against every file path git keeps out; a path left uncovered, an inverted pattern, any non-zero exit or unusable answer from node, or no node, stops the run. The tests compare the model with the functions cut from a real LiveSync bundle. Obsidian rewrites a name before LiveSync sees it (its `normalizePath`: U+00A0 and U+202F become a space, backslashes and repeated slashes one slash, then NFC), so an entry built from a name on disk spells out only ASCII letters, digits, `.`, `-`, `_` and `/`; every other run of characters becomes `[^/]+`, or `.*` when it holds a backslash. Such a widened entry may match a few more paths than its own: each is listed on the record (`filter_widened`) with the path it stands for, and any file git keeps that it also catches is listed too (`filter_also_left_out`, and "also left out by a widened entry" in the printout). The final check judges every path both as it is on disk and as Obsidian names it. Patterns from the vault's own file are never widened. Python's regular expressions never decide that a path is covered. Written through LiveSync's own settings call when LiveSync is loaded and its version is one setup has driven; otherwise recorded for the join.
4. **Sync.** Not built in this version: without `--no-sync` the command says so and exits 2 after stage 3.
5. **Record.** What was done, into the vault's record in obsidian-vault-lifecycle's home (`$OBSIDIAN_VAULT_SETUP_RECORDS`, else `$VAULT_LIFECYCLE_HOME/vaults`, else `~/dev/obsidian-vault-lifecycle/vaults`), committed with plain git when that folder is a repository. With no records folder it prints what it would have recorded.

The vault's own file, `.vault-sync.yaml` beside `.gitignore`, holds John's choices only (`version: 1`, `extra`, `code`, `include`, `leave_out`). It is read as untrusted: a symbolic link, a file that does not parse, an unknown key or a missing version stops the vault (exit 2, the reason on the record); an `include` counts only when the record holds John's confirmed decision. Exit codes: 0 done, 1 done with hand-offs, 2 stopped.

## Configuration

Profiles, the roster, per-plugin settings and a banned list live in one YAML file, first found of:

1. `$OBSIDIAN_VAULT_SETUP_CONFIG`
2. `$XDG_CONFIG_HOME/obsidian-vault-setup/config.yaml` (default `~/.config/obsidian-vault-setup/config.yaml`)

Start from [`config.example.yaml`](config.example.yaml), which documents every field:

```bash
obsidian-vault-setup init-config     # copies the example into place; never overwrites
```

Then set your name in `track-changes.settings.localAuthorName`, prune the roster, and add profiles.

`core_settings` holds settings of Obsidian's own core plugins that every vault should get, keyed by core
plugin id and the option name Obsidian stores in `.obsidian/<id>.json`. The example switches on the Quick
switcher's "Show all file types", which Obsidian ships off and which hides `.base` files from Cmd+O. A profile
may add its own `core_settings` block.

`always_on` lists community plugins switched on in every vault, whatever its profile: preferences of yours
rather than of a kind of vault. The example puts **Window Title** there, so every window reads
`<vault> · <note>` instead of Obsidian's `<note> - <vault> - Obsidian 1.x` (what the macOS Window menu, the
Dock and the task switcher show). `apply` adds it to an existing vault; `new` and `open` include it.

A plugin's `settings:` are saved through its own `settings` object + `saveSettings()` (the sample-plugin
convention). A plugin that keeps no such pair names its own save call in `settings_save`, a JavaScript snippet
run inside the app with `p` (the loaded plugin) and `s` (the settings) in scope, returning `'OK …'`; Window
Title's is `p.setTemplate(s.template); p.flushSave()`.

`excluded_files` lists what every vault keeps out of search, graph, the quick switcher and link suggestions (Obsidian's Settings → Files and links → Excluded files): build output and caches. A bare name (`node_modules`) means a folder of that name at any depth; an entry with a `/` is a vault-relative path prefix; `/…/` is a regular expression passed as written. The vault's existing entries are kept, so a run adds and never removes. A profile may add its own list. The example excludes `node_modules`, `.venv`, `dist`, `build`, `__pycache__`, `.pytest_cache` and `working-logs`.

`snippets` lists the CSS snippets every vault gets (a profile may add its own `snippets:` list). An entry is a name or `{name, file, enabled}`: `file` is relative to the config file's folder (default `snippets/<name>.css`), `enabled` defaults to true. The tool writes `.obsidian/snippets/<name>.css` once through Obsidian's own file adapter, never over an existing snippet of that name (that one is yours), asks Obsidian to re-read its snippet list, and switches it on with the CLI's `snippet:enable`. The example ships `wide`: a note with `cssclasses: wide` uses the whole pane and its code blocks never wrap.

`brat_auto_update` (default true) keeps BRAT switched on, with its update-at-startup setting on, in every vault that has a plugin installed through BRAT (`install: brat`), so GitHub-only plugins such as a Track Changes fork update themselves when the vault opens. Before 0.1.12 the tool switched BRAT off after an install, so those plugins stayed at the version they were installed with. `false` restores that behaviour. The trade: a bad release reaches every vault on its next open, so a BRAT-installed plugin needs a release gate of its own.

On a watchbill system's home, after the plugins are in and the vault is in front, the tool asks watchbill to write the card-lane dropdown (`watchbill decisions dropdown <system>`, watchbill ≥ 0.10.84: the Custom Selectors selector for `_human_verdict` with watchbill's own lanes; one `OK …` or `SKIP …` line, reported as done or hand-off). The lanes are watchbill's vocabulary, so this tool never writes that selector itself (0.1.14).

`open` and `new` pick a profile when none is named: `watchbill-system` (0.1.13; `review-repo` when the config has no such profile) for a folder that is a registered watchbill system's home (`watchbill systems find <folder>` names it, or it holds `dev-docs/substantive/`), since every watchbill system is reviewed with Track Changes; `core-only` otherwise. `--profile` always wins. (0.1.12; a system's vault had come up on core-only with Track Changes installed and off.)

`bookmark_bases: true` bookmarks every Obsidian Base (`*.base`) in the vault through `obsidian bookmark`, titled `Base · <name>`, keeping bookmarks that already exist; it runs on every `new`, `open` and `apply`, so a Base created later is bookmarked on the next pass. A profile may set its own `bookmark_bases`.
The config file can be a symlink, e.g. into a repo where you keep it under version control.

## Install

```bash
brew tap johntrandall/tap
brew install obsidian-vault-setup
```

Then, once:

```bash
obsidian-vault-setup init-config            # writes ~/.config/obsidian-vault-setup/config.yaml from the example
$EDITOR ~/.config/obsidian-vault-setup/config.yaml
obsidian-vault-setup install-finder-button  # builds ~/Applications/Open in Obsidian.app
obsidian-vault-setup doctor
```

Command-drag **Open in Obsidian** from `~/Applications` into a Finder window's toolbar. On its first click,
macOS asks to let it control Finder; click OK.

Without Homebrew: `git clone https://github.com/johntrandall/obsidian-vault-setup.git && ./obsidian-vault-setup/install.sh`
(needs `python3` with PyYAML).

Requirements: macOS, Obsidian ≥ 1.12 with **Settings → General → Command line interface** switched on,
and Obsidian running (the tool drives the running app).

### Hotkey

Any launcher can call `obsidian-vault-setup open --launch --notify <folder>`. With Hammerspoon, a module
that asks Finder for the selected folder and runs that command via `hs.task`, bound with
`hs.hotkey.bind({"cmd","alt"}, "O", …)`, gives the same behaviour as the toolbar button.

### Clickable link

`install-finder-button` registers the `obsidian-vault-setup://` URL scheme on the button app (it writes
`CFBundleURLTypes` into the app's Info.plist and runs `lsregister`). A click on
`obsidian-vault-setup://open?path=%2FUsers%2Fme%2Fdev%2Fproject` then does what the button does for that
folder: open its vault, or create one. The handler accepts only `open?path=` with an existing directory
under your home folder, so a crafted link cannot point the tool elsewhere. Unlike `obsidian://open?path=`,
which Obsidian answers with "Vault not found" for any folder that is not already a registered vault, this
link works for every project. `obsidian-vault-setup url <folder>` prints it; `url --decode <link>` prints
the folder a link resolves to (nothing and exit 1 when refused), which is what the handler calls. A relative path (`dev/project`, or `~/dev/project`) is taken under your home folder: the short form the link-bridge `/vault-setup` page forwards.

## Pre-flight

Two things in a folder make Obsidian fail to load it as a vault, or index what it should not: a directory the
current user cannot read (Obsidian aborts the whole vault with `EACCES: permission denied, scandir …`), and a
symlink whose target is outside the vault (Obsidian follows it; a committed `working-logs -> /tmp` walked
`/private/tmp` into a root-owned folder, 2026-10-26). `new`, `open` and `apply` walk the folder first and print
one `WARN:` line per finding, then carry on; the walk is capped at 15 s (a monorepo vault takes minutes) and says
so when it stops early. `doctor <folder>` does the full walk and exits 1 on findings; `scan` reports every
registered vault's findings. Read-only; it fixes nothing. The fix is in the repository: make the directory
readable, or replace the symlink with a real (ignored) directory.

## Tests

`python3 -m pytest tests/` — the link builder and decoder, the `url` CLI, the `core_settings` merge, the
`always_on` list and the `settings_save` hook code, the `excluded_files` compiler and merge, the pre-flight walk
(unreadable directory, symlink out of the vault, `.git` skipped, time budget), and (on macOS) that
`install-finder-button` builds an applet declaring the scheme. Nothing in the suite talks to Obsidian.


## How each step is done

| Step | Surface | Documented? |
|---|---|---|
| Register + open a new vault | `electron.ipcRenderer.sendSync('vault-open', path, false)` via `obsidian eval` | **No**: `vault-open-ipc` |
| Open an existing vault | `open -a Obsidian <folder>` (Obsidian opens the registered vault containing it) | macOS standard |
| Restricted mode off | `obsidian plugins:restrict off` | Yes |
| Install a plugin | `obsidian plugin:install id=<id>` (no `enable`, returns before the download lands; polled) | Yes |
| GitHub-only plugin (`install: brat`) | BRAT `betaPlugins.addPlugin()` via `obsidian eval`; a copy of the same id that BRAT does not list (the community-directory build) is replaced (`forceReinstall`) and, if loaded, reloaded with `plugin:disable` + `plugin:enable`, since a loaded plugin keeps running the old build until then | **No**: `brat-addplugin` |
| Plugin settings | the plugin's own `settings` + `saveSettings()` via `obsidian eval` | **No**: `plugin-settings` |
| Plugin settings, plugin without `saveSettings` | the save call the config names in `settings_save` (Window Title: `setTemplate` + `flushSave`) via `obsidian eval` | **No**: `plugin-settings-hook` |
| Bookmark the vault's Bases | `obsidian bookmark file=<path>.base title="Base · <name>"` for each `*.base` (text contains `views:`) not already in `.obsidian/bookmarks.json` (read only) | Yes |
| Core-plugin settings | `app.internalPlugins.getPluginById(id).instance.options` + `saveData(options)` via `obsidian eval` | **No**: `core-plugin-settings` |
| Excluded files | `app.vault.getConfig('userIgnoreFilters')` + `app.vault.setConfig(…)` via `obsidian eval` (adds what is missing) | **No**: `excluded-files` |
| Enable / disable | `obsidian plugin:enable` / `plugin:disable` | Yes |
| Identity check | `obsidian plugin id=<id>` → author must match the manifest | Yes |
| Unregister | `electron.ipcRenderer.sendSync('vault-remove', path)` via `obsidian eval` | **No**: `vault-remove-ipc` |

## Undocumented APIs

Convention: `undocumented-api-usage` skill. Each id below has a `UNDOCUMENTED-API(<id>)` comment at its
call site in `bin/obsidian-vault-setup`; `doctor` probes all but `brat-addplugin` without changing anything.

| Id | Call | Found in | Verified on | Breaks as | Fallback | Confidence |
|---|---|---|---|---|---|---|
| `vault-open-ipc` | `ipcRenderer.sendSync('vault-open', path, false)` → `true` | `obsidian-1.14.4.asar`, main process `ipcMain.on("vault-open", …)`; the vault switcher's "Open folder as vault" sends it | app 1.14.4, 2026-10-13 | eval error, or not `true`; vault missing from `obsidian vaults` | Vault switcher → Open folder as vault, then `apply` | Verified (5 vaults) |
| `vault-remove-ipc` | `ipcRenderer.sendSync('vault-remove', path)` → `true` | same file, `ipcMain.on("vault-remove", …)`; refuses (`false`) while the vault is open | app 1.14.4, 2026-10-13 | `false` while open; error | Vault switcher → ••• → Remove from list | Verified (4 vaults) |
| `plugin-settings` | `app.plugins.plugins[id].settings` + `await saveSettings()` | Obsidian sample-plugin convention, not a public contract | Track Changes 2.2.0, 2026-10-13 | `NOT LOADED` / `NO saveSettings`; value reverts after reload | Settings → Community plugins → plugin | Verified (survives disable/enable) |
| `plugin-settings-hook` | the per-plugin snippet in the config's `settings_save`, run with `p` = loaded plugin, `s` = settings; Window Title 0.1.1: `p.setTemplate(s.template); p.flushSave()` → `data.json` `{version:1, template}` | the plugin's own `main.ts` (`setTemplate`, `flushSave`, `SettingsStore`) | Window Title 0.1.1 on app 1.14.4, 2026-10-19 | TypeError (method renamed) or a return that is not `OK …` → HAND-OFF line | Settings → Community plugins → Window Title → Template | Verified (template saved, title updated in both windows) |
| `core-plugin-settings` | `app.internalPlugins.getPluginById(id)`: `instance.options` + `await saveData(options)` → `.obsidian/<id>.json` | `obsidian-1.14.4.asar`, `InternalPlugin.saveData(e){ vault.writeConfigJson(this.instance.id, e) }`; what the Settings pane calls | app 1.14.4, 2026-10-19 | `NO CORE PLUGIN` / `NO saveData`; `.obsidian/<id>.json` unchanged (note: `saveData()` without the argument writes nothing) | Settings → the core plugin's pane | Verified (`switcher.showAllFileTypes`, 5 vaults) |
| `excluded-files` | `app.vault.getConfig('userIgnoreFilters')` (array or null) + `app.vault.setConfig('userIgnoreFilters', list)` → `.obsidian/app.json`, fires `config-changed`, `app.metadataCache.userIgnoreFilters` follows | `obsidian-1.14.4.asar`: what the Excluded files dialog (Settings → Files and links) saves | app 1.14.4, 2026-10-26 | `NO setConfig`; `.obsidian/app.json` without `userIgnoreFilters`; `isUserIgnored()` false for a listed folder | Settings → Files and links → Excluded files → Manage | Verified (throwaway vault: 7 entries written by Obsidian, cache followed, `isUserIgnored` true at any depth, idempotent re-run added 0) |
| `brat-addplugin` | `betaPlugins.addPlugin(repo, false, false, false, '', forceReinstall, enableAfterInstall)`; `forceReinstall` true when replacing a directory copy | BRAT 2.2.0 `main.js` | BRAT 2.2.0, 2026-10-13; replace + reload on app 1.15.0, 2026-10-26 | `BRAT not loaded`, TypeError, plugin never lands, manifest version unchanged after 90 s | `obsidian://brat?plugin=<owner/repo>`, click Add Plugin | Verified (1 plugin; replacing a directory build Verified 2026-10-26) |
| `snippets-adapter` | `app.vault.adapter.exists/mkdir/write` on `.obsidian/snippets/<name>.css` (only when absent) and `app.customCss.requestLoadSnippets()`, then the CLI's `snippet:enable name=<name>` | the adapter every plugin uses for config-dir files; `requestLoadSnippets` is what the Appearance pane calls | app 1.15.x, 2026-10-29 (0.1.12 rollout) | TypeError on `requestLoadSnippets`, or the snippet missing from Settings → Appearance → CSS snippets | copy the `.css` into `.obsidian/snippets/` and switch it on in Settings → Appearance | see CHANGELOG 0.1.12 |

Verified app version is pinned in the code as `VERIFIED_APP_VERSION`; `doctor` warns when it differs.

## Gotchas (Verified 2026-10-13)

- **The CLI prints nothing, exit 0, when the working directory is inside a registered vault that is not
  open.** Without `vault=`, it targets the vault containing the cwd. If a parent folder (say `~/dev`) is
  itself registered as a vault, `obsidian help` run anywhere below it is silent. The tool runs the CLI from `/`.
- **`vault=<name>` is not honoured either (Observed 2026-10-20, app 1.14.4, run from `/`):** `eval`, `plugins:enabled` and `plugin id=` all answered for the frontmost window whatever vault was named. Bring the target to the front first (`open -a Obsidian <folder>`, or the `vault-open` IPC for a closed vault) and confirm `app.vault.getName()` before writing. `plugin id=` also reports the directory's version, not the installed manifest.
- **Calls that name no vault are unreliable even from `/`:** they target the active window, and were observed
  to hang for over a minute and return nothing. The tool sends every vault-agnostic call (`vaults`, `version`,
  the registration `eval`) through a named vault that is open and answers within 8 s (fixed in v0.1.1).
- Because `vault=` is not honoured by `eval`, every `eval` the tool sends is wrapped in a check of `app.vault.getName()` and answers `WRONG VAULT <name>` (filed as a hand-off, nothing written) when another window is in front, e.g. because the person switched vaults mid-run (v0.1.11).
- The CLI exits 0 on errors (`Vault not found.`), so the tool reads the text.
- Plugin ids are not unique: the directory's `bases-kanban` and `show-hidden-files` are different plugins
  from the ones published under those ids earlier. Every install is checked against the config's `expected_author`.
- `obsidian://open?path=` cannot register a folder ("vault not found"); since 1.13 every URI also asks
  for confirmation.
- Obsidian has no machine-wide plugin install. Every vault holds its own copy.

## Provenance

Written 2026-10-13 with Claude Code. Supersedes the author's earlier scripts that copied a template
`.obsidian/` and edited `obsidian.json` directly.
