# Architecture

## Overview

```
                         Omarchy Shell
                              |
                    BarWidget.qml (entry point)
                              |
                    +---------+---------+
                    |                   |
               Service.qml         Panel.qml
               (headless)          (popup UI)
                    |
            reads config.json
                    |
              Python scripts
                    |
        az CLI / kubectl / gh
```

## Key Rules

1. **Three files at the root, the views in `ui/`.** `BarWidget.qml` (the manifest's entry point), `Service.qml` (which reads its own folder as the plugin directory, so it has to stay) and `Notifier.qml`, which belongs to the service. Everything the panel draws is in `ui/`, which `BarWidget.qml` pulls in with `import "ui"`. Any name below without a folder is a file in `ui/`.

2. **`BarWidget.qml` is the sole entry point.** It instantiates `Service` and loads `ui/Panel.qml` via a `Loader`. The manifest declares only `bar-widget`.

3. **`Service.qml` owns all data fetching.** It reads `config.json` on startup (through `scripts/read_config.py`, from the person's own config directory — see the file layout below), builds subprocess arguments, and runs the Python scripts. The UI only reads properties.

4. **Python scripts, not shell scripts.** All CLI interaction happens in `scripts/azure_devops.py`, `scripts/kubernetes.py` and `scripts/github_actions.py`.

5. **No credentials stored.** Scripts delegate to existing `az`, `kubectl` and `gh` CLI sessions.

## Components

### `BarWidget.qml`

- Omarchy bar entry point — extends `BarWidget` from `qs.Ui`
- Displays pipeline icon with status dot: healthy `+`, warning `!`, critical `x`
- Instantiates `Service` as a child
- Loads `ui/Panel.qml` via a `Loader`
- Right-click or middle-click triggers manual refresh

### `Service.qml`

- Headless `Item` — no UI
- On startup: reads `config.json` via `scripts/read_config.py`, then runs Python scripts
- One refresh timer and watchdog per provider (`refresh.<provider>` seconds, clamped 30–3600); every provider refresh re-reads config first
- Exposes: `overallStatus`, `lastUpdated`, `refreshing`, `azureDevOps`, `kubernetes`, `github`, per-provider `azureRefreshing` / `kubernetesRefreshing` / `githubRefreshing` / `azureLastUpdated` / `kubernetesLastUpdated` / `githubLastUpdated`
- Functions: `refresh()` (all), `refreshProvider(name)`, `setProviderEnabled(name, bool)` (persists `providers.<name>` via `scripts/write_config.py`, then refreshes that provider), `setProviderOrder(list)` (the card order, saved with `scripts/state_store.py order`); a `FileView` watches `config.json` and, 0.4 s after a save, refreshes everything. It is only a signal: it never loads the file (`preload: false`), it watches only a location `scripts/config_path.py` approved (exit code 0), and the content is read by `scripts/read_config.py` alone, with its owner, folder and size checks. Changes during or just after the plugin's own switch writes are ignored
- Uses `Process` + `StdioCollector` from `Quickshell.Io`

### `Panel.qml`

- Extends `Panel` from `qs.Ui` with `KeyboardPanel`
- Header: title, timestamp (`HH:mm`), refresh button
- Azure DevOps section groups projects and their pipelines
- Pipelines and releases use `RunTable.qml`: Name | Status | Last | Time | Link (Copy URL + Open link); rows with details can be expanded
- `ScrollView` handles overflow
- `Qt.openUrlExternally()` opens pipeline URLs in the browser

### `scripts/azure_devops.py`

- Accepts `--target ORG PROJECT` (repeatable for multiple projects)
- Calls `az pipelines runs list` and `az pipelines release list`
- Groups by pipeline name, returns current + last status per pipeline, plus the branch of the latest run (`sourceBranch`, shortened)
- Checks both `status` and `result` fields (Azure DevOps API quirk — completed runs use `result`)
- Supports `--mock`

### `scripts/job_detail.py`

- Reads the jobs, tasks and error messages of ONE run, only when the panel asks (a row was expanded). Read-only
- `--azure-build ORG PROJECT BUILD_ID`: `az devops invoke --area build --resource timeline` (the same call used for running pipelines); error messages come from each record's `issues`
- `--github-run OWNER/REPO RUN_ID`: `gh api repos/OWNER/REPO/actions/runs/RUN_ID/jobs`, and for failed jobs (at most 5) `gh api repos/OWNER/REPO/check-runs/JOB_ID/annotations` for the failure messages (GET requests only)
- Arguments are validated again, no shell, absolute paths, output and time capped, every text printable and bounded. `--mock azure|github ID` reads `mock/job-detail.json`
- Azure DevOps **releases** are not read here: `azure_devops.py` adds `stages` (name, status and the tasks that need attention, with their messages) to each release from the release it already reads, within a budget of 60 tasks per target

### `scripts/kubernetes.py`

- Reads nodes, pods and deployments per context with `kubectl get --raw`, one page of 50 objects at a time (size-capped, slimmed on arrival, `kubectl` memory-limited; see `scripts/kubernetes.py`)
- Builds the list of things needing attention (not-ready nodes, pods and deployments, with the reason) and a per-namespace breakdown, capped at 20 issues / 50 namespaces per cluster
- Supports `--context`, `--all-contexts`, `--namespace=NAME`, `--exclude-namespace=NAME` (validated, max 50 each; exclusion wins) and `--mock`
- Adds the cluster's total container restarts (`restarts`), left out when the pod list could not be read
- With `--history` it also records the reading and adds each cluster's last 24 hours (see below); without it nothing is written. With `--mock --history` it shows a fixed demo history and writes nothing

### `scripts/history_store.py`

- Keeps how each Kubernetes cluster and namespace has been over the last 24 hours, in `history.json` next to `state.json`
- Time is cut into 30-minute slots (48 kept). A slot stores, per cluster, the worst state seen and the container restarts counted in it, and per namespace the worst state seen. A missing slot means "no data" (the shell was not running), which is not the same as a failure
- Restarts are the growth of the cluster's counter between two readings; with no reading in the last 15 minutes there is no baseline, and a counter that went down (pods deleted) counts as zero
- Never stored: pod names, annotations, error messages, credentials. Namespace names are, and are checked against Kubernetes' naming rule when written and when read
- Same safety rules as the silences (private folder and file, no symlinks, lock, atomic rename), a 768 KiB cap, and every value validated on the way back in. A file that is corrupt, too big or of another version is replaced by an empty history and the panel says so
- An unchanged file is rewritten at most every 5 minutes. A problem with the history becomes a short message in the cluster's view; it never stops the rest of the data
- `history_store.py clear` deletes the recorded history

### `scripts/github_actions.py`

- Accepts `--repo OWNER/REPO` (repeatable, max 20, validated against a strict pattern) plus `--mock` / `--mock-error`
- Finds `gh` in the trusted `PATH`, then a few per-user locations (`~/.local/bin`, mise), or uses `github.ghPath`; the file must be owned by you or root, and neither it nor any folder above it may be writable by group or others
- Runs `gh run list --repo OWNER/REPO --json ...` per repository (no shell, absolute path, trusted `PATH`, output and time limits)
- Groups runs by workflow, keeps the latest run and the previous finished result; only `https://github.com/` links are kept
- `cancelled` / `skipped` runs are not counted as failures
- Checks `gh auth status` only after a repository fails, to say "Not logged in"

### `StatusIcon.qml` / `StatusBadge.qml`

- `StatusIcon` draws a state as a Canvas icon (one shape per state): success, failed, running, warning, pending (waiting its turn), cancelled, skipped, unknown, and none. `StatusBadge` is the icon plus an optional text label, used by every table

### `BranchLabel.qml`

- Drawn git-branch icon plus the branch name, shown under each Azure DevOps pipeline name (hidden when there is no branch)

### `LinkIcon.qml`

- Drawn "open in browser" icon for the Link column; emits `clicked()` (the panel validates the URL before opening it)

### `AboutTab.qml` / `PixelMonitor.qml`

- The third tab of the panel. `AboutTab` is static text (summary, capability cards, version, requirements) plus a Copy / Open link for the repository (opened through the panel's `github.com` check)
- `PixelMonitor` is a 144 x 40 pixel `Canvas`, drawn at a whole-number scale: a crate travels commit -> build -> test -> deploy; run #1 succeeds, run #2 fails its tests (18 s loop). It is a demo, not live data. Its 100 ms timer runs only while the About tab is shown (`running`) and the panel is open; stopped, it draws one still frame

### `CopyIcon.qml`

- Drawn "copy" icon for the Link column and for error messages. Copies its `text` with `/usr/bin/wl-copy -- TEXT` (argument array, no shell) and shows "Copied" or "No wl-copy". The caller only gives it text that already passed the same checks as the Open link icon (`isTrustedAzureUrl` / `isTrustedGithubUrl`), or an error message that was cleaned

### `RunTable.qml` / `RunRow.qml` / `RunHeader.qml` / `JobDetail.qml` / `ErrorMessage.qml`

- `RunTable` draws a titled table of pipelines, releases or workflows (one `RunRow` each, under a `RunHeader`); `WorkflowTable` uses it too
- A row with details has a chevron; clicking the name emits `toggleDetail(openKey)`. `Panel.qml` keeps which rows are open (`detailOpen`) because the lists are rebuilt on every refresh
- `JobDetail` shows the jobs (release stages) and tasks of the open row. Each job opens and closes on its own: a job that failed starts open, the rest start closed, and `toggleGroup(key, open)` travels up to `Panel.jobOpen` (kept there, like `detailOpen`, because a refresh rebuilds the lists). A job and a step each carry a `url` built by the backend (Azure: `_build/results?buildId=…&view=logs&j=…&t=…`, GitHub: the API's own job page plus `#step:N:1`), and the link icon emits `openUrl`, which the table passes to the same checked opener the row link uses; the failing task is highlighted and `ErrorMessage` shows its message with a Copy icon. Everything is plain text, cleaned and bounded again in QML
- For pipelines and workflows the table emits `detailRequested(key, spec, force)` and `Service.loadJobDetail()` answers in `Service.jobDetails[key]` (`loading` / `done` / `error`): one request at a time, a queue of at most 10, a 90 s watchdog and a cache of at most 40 entries. Releases need no request: their stages come with the refresh
- A run that has ended is asked for once and then kept; one still running is asked for again each time the row is opened. Closing a row emits `detailCancelled(key)` and `Service.cancelJobDetail()` drops its request when it has not started, so a row nobody looks at does not hold the ones behind it. A request refused because the queue is full says so on the row instead of leaving it on the spinner

### `CollapseChevron.qml` / `ProviderSummary.qml` / `CollapseAllBar.qml`

- Each provider card header has a click area (`azureHeaderToggle`, `k8sHeaderToggle`, `githubHeaderToggle`) and a `CollapseChevron`. The Silence control and the refresh icon sit above that area, so they do not toggle the card
- `Panel.qml` keeps which cards are collapsed (`collapsed`, with `toggleCollapsed(name)` and `setAllCollapsed(value)`) in memory only. It is deliberately not written to `config.json`: a click is not worth a file write, and the panel starts every card open. Only the three provider names are accepted
- A collapsed card hides its notice and its tables / clusters (they stay loaded, so refresh, alerts and open rows are untouched) and shows `ProviderSummary` in the header
- `ProviderSummary` reads the data the provider already produced (nothing is fetched): status, number of projects / repos / clusters and run counts (Azure DevOps, GitHub) or failed / warning issues (Kubernetes). Numbers are bounded and strings cleaned again; for an offline provider it shows the notice title or the error text. It is clipped to the room left by the Silence control
- `CollapseAllBar` has the two pills and only emits `collapseAll()` / `expandAll()`

### `ConfigEditButton.qml`

- The **Edit config.json** button; it only reports the click, and `Panel.qml` opens the file through the Omarchy launcher (`openConfigFile`). Filled and first on the Configuration tab while no provider is enabled, outlined at the end of the tab otherwise

### `HistoryStrip.qml` / `MiniStrip.qml` / `HistoryBlock.qml` / `ActionButton.qml`

- Draw the `history` object of a cluster (see `docs/providers.md`): `HistoryStrip` is the 48-block strip with the restart bars, axis, hover tooltip and the one-line states (collecting, file replaced, error); `MiniStrip` is the 24-block strip of a namespace row; `HistoryBlock` is one block (an outlined block means no data). They only read data and never write anything. The `LAST 24 H` title of `HistoryStrip` is a button (`historyTitleToggle`) that only emits `hiddenToggled`; `Panel.qml` keeps which clusters are hidden (`historyHidden`, `setHistoryHidden`) in memory, like `collapsed`, and `K8sClusterDetail` passes it down and stops giving its namespace rows their mini-strip while it is on. `ActionButton` is the small button of the Kubernetes history card (Clear history, with a confirmation in `Panel.qml`).
- `Service.qml` owns `historyEnabled` (on unless `history.enabled === false`), `setHistoryEnabled()` (through `write_config.py history true|false`) and `clearHistory()` (`history_store.py clear`).

### `K8sClusterDetail.qml` / `K8sIssueRow.qml` / `NamespaceRow.qml`

- Shown under each cluster's counters: **Needs attention** (one `K8sIssueRow` per issue) and a collapsible **Pods by namespace** (one `NamespaceRow` per namespace)
- Collapsed by default with a one-line summary; open shows only the namespaces with problems (at most 8); **Show all** opens the full list in a fixed-height area with its own scroll, so a cluster with dozens of namespaces never makes the card grow
- The open / show-all state is kept by `Panel.qml` (`k8sView`) because the cluster list is rebuilt on every refresh

### `ProviderNotice.qml`

- The "what to do next" card shown when a provider cannot work: a missing CLI (amber), a failed read (red) or nothing configured yet (blue). It also replaces the plain warning of a cluster whose API server does not answer
- Driven by the optional `notice` object that the provider scripts send next to the error (built by `scripts/provider_notice.py`, fixed text only); without one it shows the plain error line, so a new provider needs no extra markup
- Commands are only displayed and copied to the clipboard (`wl-copy`, argument array, no shell); nothing in the panel runs them. All text is plain and bounded again in QML

### `Notifier.qml` / `SilenceControl.qml` / `scripts/state_store.py`

- `Notifier` compares each provider reading with the previous one and sends a desktop alert (`notify-send`, argument array, no shell) only for items that turned failing. It applies the first-reading baseline, the branch filter, the per-provider hourly limit with a summary, and optional recovery alerts. Text is cleaned and escaped before it is sent
- `Service.qml` owns the notifier, the silence state and the problem counter used by the bar (`barMark`, `barTooltip`)
- `SilenceControl` is the inline "Silence" chip row in each provider header
- The Configuration tab's **Desktop alerts** switch calls `Service.setNotificationsEnabled()`, which runs `scripts/write_config.py notifications <true|false>` (only `notifications.enabled` can be changed)
- `scripts/state_store.py` reads and writes the silences and the card order in a private state file (0700 folder, 0600 file, no symlinks, file lock, atomic rename, 16 KiB cap). `read` always succeeds and returns `{"mute": ..., "order": [...]}`; `order` is always the three provider names, each once (unknown or repeated names are dropped, missing ones appended in the default order). `order <p> <p> <p>` rejects anything but the three names, and a silence write and an order write each keep the other's data

### `DragHandle.qml` / `DropSlot.qml` (reordering the provider cards)

- The three provider cards sit in an `Item` (`providerStack`) instead of a `Column`, because a `Column` cannot reorder its children: each card's `y` is the height of the visible cards before it in `Service.providerOrder`. Cards of a switched-off provider are not visible, take no room and keep their place in the order
- `DragHandle` (six dots in each header) is a plain `MouseArea`, not a pointer handler, so the press never reaches the collapse click underneath and the scrolling panel cannot steal it (`preventStealing`). It only reports how far the pointer moved, in window pixels (the card moves with the pointer, so item coordinates would drift)
- While dragging, the card keeps its slot (`DropSlot`, a dashed outline) and follows the pointer, clamped to the stack; the other cards stay still and fade. The card is dropped before the first other card whose middle its leading edge has crossed; nothing is saved while dragging
- Drop: `Service.setProviderOrder(list)` cleans the list to the three known names, shows it at once and saves it with `state_store.py order`. Esc (`abortDrag`) or a drop far to the side cancels. A failed save sets `orderError`, shown as one line under the cards; a late startup read cannot undo an order chosen meanwhile (`_orderChosen`)

### `NamespaceChips.qml`

- Label plus wrapping "chips", used by the Configuration tab to show the Kubernetes namespace filter (included / excluded)

### `WorkflowTable.qml`

- Per-repository table used by the GitHub Actions card: Name | Status | Last | Time | Link, with `branch · event` under each workflow (the list itself is a `RunTable`)

## Data Flow

```
Component.onCompleted
  -> python3 scripts/config_path.py      (where the config lives)
  -> python3 scripts/read_config.py
  -> parse targets
  -> python3 scripts/azure_devops.py --target ORG PROJECT
  -> az pipelines runs list
  -> JSON stdout
  -> Service.azureDevOps updated
  -> Panel reads via property binding
  -> Timer fires every 60s -> repeat
```

## File Structure

```
io.github.heinsk.devops-monitor/
|-- manifest.json
|-- BarWidget.qml        <- bar entry point
|-- Service.qml          <- data and state
|-- Notifier.qml         <- desktop alerts (built by the service)
|-- config.json          <- shipped defaults; the starting point only
|-- ui/
|   |-- Panel.qml        <- popup UI
|   |-- RunTable.qml, RunRow.qml, WorkflowTable.qml, JobDetail.qml  <- pipelines, jobs and steps
|   |-- K8sClusterDetail.qml, K8sIssueRow.qml, NamespaceRow.qml, NamespaceChips.qml  <- Kubernetes detail views
|   |-- HistoryStrip.qml, MiniStrip.qml, HistoryBlock.qml, ActionButton.qml           <- Kubernetes history
|   |-- ConfigEditButton.qml                                                       <- Edit config.json
|   +-- ...              <- the rest of the components
|-- tests/               <- test doubles and Python tests (see docs/testing.md)
|-- scripts/
|   |-- config_path.py   <- where config.json lives, and the one-time copy out
|   |-- read_config.py   <- hardened reader
|   |-- write_config.py  <- hardened single-boolean writer
|   |-- state_store.py   <- silences and card order
|   |-- history_store.py <- 24-hour Kubernetes history
|   |-- azure_devops.py  <- Azure DevOps CLI wrapper
|   |-- kubernetes.py    <- kubectl wrapper
|   |-- github_actions.py <- gh wrapper
|   +-- job_detail.py    <- jobs and steps of one run
+-- mock/
    |-- azure-devops.json
    |-- kubernetes.json
    |-- kubernetes-history.json <- demo history for mock mode
    +-- github-actions.json
```

The files the plugin writes are all **outside** this folder, because
Omarchy watches it with inotify and reloads every plugin when anything in it
changes:

```
~/.config/io.github.heinsk.devops-monitor/config.json   <- the configuration
~/.local/state/io.github.heinsk.devops-monitor/state.json <- silences and card order
~/.local/state/io.github.heinsk.devops-monitor/history.json <- Kubernetes history (24 h)
```

`scripts/config_path.py` owns the first path. It honours `$XDG_CONFIG_HOME`
when absolute, creates the folder 0700 and the file 0600, checks on every call that the
folder is yours and closed to other users, and copies the
plugin's shipped `config.json` across once, written whole to a temporary file
and published with a hard link (which fails if the file exists) —
which both migrates a plugin configured before 0.3.9 and seeds a fresh install,
and cannot overwrite the person's settings on a later plugin update. Run with
no arguments it prints the path, which is how `Service.configPath` (and the
Configuration tab) knows what to show and what to open.
