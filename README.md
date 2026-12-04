# DevOps Monitor

![DevOps Monitor](preview.png)

An [Omarchy](https://omarchy.org/) bar plugin that gives you a single, always-visible status view of your delivery stack: **Azure DevOps** pipelines and releases, **Kubernetes** cluster health and **GitHub Actions** workflows, without leaving your desktop.

| Provider | What it shows | Needs |
|----------|---------------|-------|
| **Azure DevOps** | Latest run of each pipeline (status, previous run, duration, branch) and the state of each release | `az` CLI + `azure-devops` extension, signed in with `az login` |
| **Kubernetes** *(optional)* | Health of each context: nodes, pods and deployments ready; what is failing (pod, reason, restarts); pods per namespace, with an optional namespace filter | `kubectl` + kubeconfig |
| **GitHub Actions** *(optional)* | Latest run of each workflow of the repositories you list (status, previous run, duration, branch) | GitHub CLI (`gh`) signed in with `gh auth login` |

Each provider can be turned on or off independently, has its own refresh timer and never stores credentials. When a provider cannot work, the panel says what to do next (with a Copy button for the command). Optional desktop notifications tell you when something starts failing, and you can silence them per provider.

## Why DevOps Monitor?

When you are working across multiple terminals, editors, and browser tabs, switching to the Azure DevOps portal, GitHub or `k9s` just to check if a pipeline passed breaks your flow. DevOps Monitor puts that information in the Omarchy bar — always visible, one click away.

It is not a replacement for Azure DevOps, GitHub or `k9s`. It is a status layer that tells you at a glance whether everything is green so you can stay focused, or whether something needs your attention so you can go investigate with the right tool.

**What it answers:**
- Did my last pipeline or workflow run pass or fail, and on which branch?
- Is the previous run history consistent?
- Did my last release succeed?
- How long did each pipeline take?
- Is my Kubernetes cluster healthy, and if not, which pod, node or deployment is the problem?
- Did the latest run of each GitHub Actions workflow pass?
- Did something just start failing? (optional desktop alerts, so you do not have to keep the panel open)

**What it does not do:**
- It does not let you trigger or cancel pipelines, workflows or releases.
- It does not replace the Azure DevOps or GitHub web interfaces for detailed logs.
- It does not replace `k9s` for cluster management.

---

## Bar Widget

The plugin icon in the bar shows an overall status mark that combines every enabled provider:

| Display | Meaning |
|---------|---------|
| `󰓋 +` | All providers healthy |
| `󰓋 !` | Warning — at least one pipeline or workflow failed, or a provider is offline |
| `󰓋 x` | Critical failure |

When there are problems, the mark also carries their count (for example `󰓋 ! 7`: failed pipelines, releases and workflows plus Kubernetes items that need attention). The tooltip lists the count per provider and says which providers are silenced.

- **Left-click** — open the DevOps Monitor panel
- **Right-click / Middle-click** — refresh immediately

---

## Panel

The panel has three tabs: **Status** (live data of every enabled provider, one card per provider), **Configuration** (provider switches, Azure DevOps targets, Kubernetes contexts and namespaces, GitHub repositories, desktop notifications and refresh intervals) and **About** (a summary of what the plugin does, its version and requirements, and a small pixel animation of a monitored pipeline: a demo drawing, not live data, that only runs while the tab is open).

```
DevOps Monitor                          16:41  ↺ Refresh

Azure DevOps                        [Silence ▾]  16:41 ↻
  omarchylabs

    PIPELINES
    Name                  Status       Last  Time   Link
    CI — Build & Test     ✓ Success    ✓     8m     ↗
      main
    ▾ Deploy — Production ✕ Failed     ✓     5m     ⧉ ↗
      release/1.4
      ✕ Test            4m
        ▌ Process completed with exit code 1.   ⧉

    RELEASES
    Name          Status       Last  Time   Link
    DEMO RELEASE  ✕ Failed     ✕     6m     ⧉ ↗
    Release-2

Kubernetes                          [Silence ▾]  16:41 ↻
  Cluster       Status     Nodes   Pods    Deployments
  production    ⚠ Warning  7/8     44/47   12/13
    NEEDS ATTENTION
    ✕ node  ip-10-0-3-17  NotReady · MemoryPressure
    ✕ pod   payments-api-7d9f8b-x2k4q  payments  CrashLoopBackOff ↻ 23
    ⚠ pod   worker-5c6d4-lm9tz         jobs      ImagePullBackOff
    › PODS BY NAMESPACE  6 namespaces              ⚠ 3 with issues

GitHub Actions                      [Silence ▾]  16:41 ↻
  my-org/web-app
    Name          Status       Last  Time   Link
    CI            ✓ Success    ✓     2m     ⧉ ↗
      main
```

Status values are drawn as icons (see [Status icons](#status-icons)); the text above is only a sketch.

### Columns

Pipelines, releases and GitHub workflows share the same columns:

| Column | Description |
|--------|-------------|
| **Name** | Pipeline, release or workflow name. Pipelines show the **branch** of the run below the name, in smaller text (workflows show `branch · event`); for releases the specific release name (e.g. Release-2) is shown there instead. |
| **Status** | Current run status: `✓ Success`, `● Running`, `✕ Failed`, `○ Unknown` |
| **Last** | Previous run status as a symbol — lets you spot a pattern (e.g. failed twice in a row) |
| **Time** | Duration of the current run in minutes |
| **Link** | Two icons: **Copy URL** (puts the run's link on the clipboard, with a "Copied" confirmation) and **Open link** (opens it in the browser). Copy URL needs `wl-copy`; without it the icon turns amber and says "No wl-copy". |

### Jobs, tasks and errors

Click the name of a pipeline, release or workflow (the ▸ chevron) to expand it. The panel then lists its **jobs** (release **stages**) and their **tasks** with status and duration. A task that failed is highlighted and its **error message** is shown under it, with a Copy icon.

- **Azure DevOps pipelines** and **GitHub workflows**: the details are read only when you expand the row (one extra read-only request, `scripts/job_detail.py`), not on every refresh. Opening a row again asks again, so a running job moves on.
- **Azure DevOps releases**: the stages and the tasks that need attention come with the normal refresh from the release the plugin already reads, so expanding costs nothing.
- Error messages come from the service: the build timeline `issues` (Azure DevOps) and the failure annotations of the job (GitHub). They are only as good as what each step reports. All text is cleaned and bounded, and shown as plain text.
- GitHub needs read access to Actions and Checks for private repositories (your `gh auth login` session normally has it).

### Collapse and expand providers

Click the header of a provider card (Azure DevOps, Kubernetes, GitHub Actions) to collapse it or open it again; the ▾ / ▸ triangle shows the state. A collapsed card keeps a **one-line summary**, for example `● Warning  2 repos  ◔ 1 running  ✖ 1 failed`, plus its Silence control and refresh icon. If the provider could not read anything, the summary says why (for example the notice title or the error text). **Collapse all** and **Expand all** appear above the cards when two or more providers are on.

- Collapsing only hides the card. The data keeps refreshing and desktop alerts keep working.
- The state is kept while the panel is running and is **not saved**: after Omarchy restarts or the plugin reloads, every card starts open. This is on purpose: saving it would mean writing the settings file on every click.

Kubernetes clusters use their own columns: **Cluster**, **Status** (`Healthy` / `Warning` / `Offline`), **Nodes**, **Pods** and **Deployments** ready.

### Kubernetes details

- **Needs attention** appears under a cluster when something is not healthy. It names the node, pod or deployment, its namespace, the reason (`CrashLoopBackOff`, `ImagePullBackOff`, `OOMKilled`, `Evicted`, `Pending`, `NotReady`, a node under memory/disk pressure, ...) and the restart count. Failed items are red, items that are not ready yet are yellow.
- **Pods by namespace** is collapsed by default and shows how many namespaces have problems. Click it to see only the namespaces with problems; **Show all** opens the full list (problems first) in a fixed-height area with its own scroll, so a cluster with dozens of namespaces never makes the panel grow.
- To watch only some namespaces, set `kubernetes.namespaces` (include) and/or `kubernetes.excludeNamespaces` (exclude; wins over include) with **Edit settings** on the Configuration tab (or in `config.json`). The Configuration tab shows the active filter.

### Notices: what to do next

When a provider cannot work, its card shows a short notice instead of a bare error: a CLI that is missing (amber), a failed read such as an unreachable cluster (red) or nothing configured yet (blue). Each notice lists the steps, and a **Copy** button puts the command on the clipboard (the plugin never runs it). The blue notice has a link that opens `config.json`. Install commands are deliberately not shown. Details in [`docs/providers.md`](docs/providers.md#notices).

### Desktop notifications

Optional and **off by default**. Turn them on with the **Desktop alerts** switch on the Configuration tab (it writes `notifications.enabled`), or in `config.json`.

- You are notified only when something **changes to a failing state**: a failed pipeline, release or workflow, a Kubernetes item in a failed state, or a cluster that stops answering. The first reading after the shell starts is only a starting point and never notifies; what is still failing does not notify again.
- At most `maxPerHour` notifications (default 5) per provider and hour; extra problems arrive as one "N new problems" summary. `onRecovery` also announces when a failing item is healthy again, and `branches` limits alerts to some branches (`"main"`, `"release/*"`).
- **Silence** (chip in each provider's header): 1 hour, until 08:00 or indefinitely. A silenced provider keeps refreshing and still counts on the bar; problems that appear while silenced are not announced afterwards. Silences survive restarting the shell.
- Needs `notify-send`; without it the feature is disabled and the Configuration tab says why.

All options are in [`docs/configuration.md`](docs/configuration.md#notifications).

### Release status

Release status is derived from the **environment (stage) status**, not the top-level release status. The Azure DevOps API keeps releases as `active` even when a stage is rejected. The plugin fetches the full release detail and checks each stage — if any stage is `rejected` or `failed`, the release shows `✕ Failed`.

### Scrolling

The panel scrolls vertically when there are more pipelines than fit in the visible area. Use the mouse wheel or touchpad to scroll.

### Status icons

Each pipeline, workflow and cluster state has its own drawn icon (check, cross, spinning ring, warning triangle, ...); see [`docs/setup.md`](docs/setup.md) for the full list.

### Refresh

Each provider refreshes on its own timer, set by `refresh.azureDevOps` / `refresh.kubernetes` / `refresh.github` in `config.json` (seconds; default 60, minimum 30, maximum 3600). Click the refresh icon (↻) next to a provider's name on the **Status** tab to refresh only that provider; right-click the bar icon to refresh all of them. The icon spins while refreshing and the header shows `Refreshing...`. The time next to each icon is that provider's last refresh. A provider that is disabled is hidden from the Status tab.

### Enable / disable providers

On the **Configuration** tab, use the switch next to a provider to enable or disable it. The choice is saved to `providers.<name>` in `config.json` (only that one value is changed). If `config.json` is a symlink the panel will not write to it and shows an error instead — edit the file manually in that case.

### Edit settings

On the **Configuration** tab, **Edit settings** lets you change, without opening a file:

- the **Azure DevOps targets** (organization URL + project),
- the **GitHub repositories** (`owner/repo`),
- the **Kubernetes contexts** (click the ones `kubectl` lists, or tick *Use all contexts*) and the **included / excluded namespaces** (type one and press Enter),
- **Use mock data** (`development.mockData`; the Configuration tab always shows whether it is On or Off in its **Development** card): the providers show the sample data of the `mock/` folder and never call `az`, `kubectl` or `gh`. Useful to try the panel; turn it off to see your real services.

How it works:

- One row per item: **+ Add** adds a row and **×** removes it. You can type or paste (Ctrl+V, Shift+Insert or middle click); a paste that is too long, empty or not one plain line is refused and the box says why.
- You edit a **draft**. The form checks the shape of what you typed; **Review & save** sends the draft to the same checks the providers use, so a saved value is never rejected later, and the problem is shown under the box.
- **Review & save** shows the exact lines of `config.json` that will change. Nothing is written until you press **Save**, and then the file is written **once**. The previous content is kept as `config.json.bak`.
- Everything else in `config.json` (refresh intervals, notifications, `development`, your own keys) is kept as it is. The file is re-saved with standard formatting (2-space JSON).
- The panel refuses to write (and says why) when `config.json` is a symlink, is not valid JSON, is larger than 256 KB or is not a regular file; edit it by hand in that case.
- Refresh intervals, `development.mockError` and the other advanced options are not editable from the panel yet.
- Testing the connection to a service is not part of this version.

---

## Installation

```bash
omarchy plugin add https://github.com/heinsk/omarchy-devops-monitor.git --enable
```

Or manually:

```bash
cp -a devops-monitor ~/.config/omarchy/plugins/io.github.heinsk.devops-monitor
omarchy plugin enable io.github.heinsk.devops-monitor
omarchy-restart-shell
```

---

## Configuration

`~/.config/io.github.heinsk.devops-monitor/config.json` (or `$XDG_CONFIG_HOME/io.github.heinsk.devops-monitor/config.json` when `XDG_CONFIG_HOME` is an absolute path)

Since **0.3.8** the settings live in your own config folder, not in the plugin folder. The **Configuration** tab shows the exact path and **Open config.json in terminal** opens it. Silences stay in `~/.local/state/io.github.heinsk.devops-monitor/state.json`.

**Migration (automatic, once):** the first time 0.3.8 runs and the file above does not exist, it is created as a byte-for-byte **copy** of the `config.json` of the plugin folder (or a minimal file with every provider off when there is none). The old file is never changed or deleted, and **after that it is ignored**: edit the new one. If the old file is not valid JSON it is not copied and the panel says so. If the config folder cannot be created, the panel shows an error instead of reading the old file.

If an update of the plugin replaced your old `config.json` before 0.3.8 ran, there is nothing to copy: set your targets again with **Edit settings**.

Why a separate folder: Omarchy reloads a plugin whenever a file inside its folder changes, so every save from the panel would have reloaded it. The file in your config folder is not inside the plugin folder, so saving is not expected to reload the plugin (not yet confirmed on every Omarchy version; if you see a reload when saving, please open an issue).

```json
{
  "providers": {
    "azureDevOps": true,
    "kubernetes": false,
    "github": false
  },
  "azureDevOps": {
    "top": 50,
    "targets": [
      {
        "organization": "https://dev.azure.com/your-org",
        "project": "your-project"
      }
    ]
  },
  "kubernetes": {
    "contexts": ["production"],
    "namespaces": [],
    "excludeNamespaces": ["kube-system"]
  },
  "github": {
    "repos": ["your-user/your-repo"]
  },
  "refresh": {
    "azureDevOps": 60,
    "kubernetes": 30,
    "github": 60
  },
  "notifications": {
    "enabled": false,
    "providers": ["azureDevOps", "kubernetes", "github"],
    "onRecovery": false,
    "branches": [],
    "maxPerHour": 5
  },
  "development": {
    "mockData": false
  }
}
```

Multiple projects and organizations are supported — add more entries to `targets`.

---

## Requirements

### Azure DevOps

The plugin reads your existing Azure CLI session: it needs the Azure CLI (`az`) with its `azure-devops` extension, and you must be signed in with `az login`. It never stores credentials. Installation and sign-in steps are in [`docs/setup.md`](docs/setup.md#3-connect-azure-devops).

### Kubernetes (optional)

Needs `kubectl` installed and a configured kubeconfig; the plugin only reads the contexts you list. See [`docs/setup.md`](docs/setup.md#4-connect-kubernetes-optional).

### GitHub Actions (optional)

Uses the official GitHub CLI (`gh`) that you already have logged in; no token is stored by the plugin. Install `github-cli` with your package manager, run `gh auth login`, list the repositories to monitor in `github.repos` (up to 20, `"owner/repo"`) and turn on `providers.github` from the Configuration tab. The panel shows the latest run of every workflow of each repository, and the Configuration tab lists each repository with an "open in browser" icon (same as the Azure DevOps targets). See [`docs/setup.md`](docs/setup.md) for the step-by-step guide.

### Optional tools

- `notify-send` (package `libnotify`) — desktop alerts. Without it the alerts are disabled and the Configuration tab says so.
- `wl-copy` and `wl-paste` (package `wl-clipboard`) and `timeout` (coreutils) — `wl-copy` for the Copy buttons (setup notices, the Copy URL icon and the error messages; without it the button shows "No wl-copy"); `wl-paste` and `timeout` for pasting into the settings editor (without them a paste says "Paste is not available"; typing still works).

---

## Development

Enable mock data to develop without real infrastructure:

```json
{ "development": { "mockData": true } }
```

Test scripts directly:

```bash
python3 scripts/azure_devops.py --mock | python3 -m json.tool
python3 scripts/kubernetes.py   --mock | python3 -m json.tool
python3 scripts/github_actions.py --mock | python3 -m json.tool
```

`development.mockError` previews the "what to do next" notices without the real tools (see [`docs/providers.md`](docs/providers.md#notices)).

Omarchy reloads a plugin whenever a file inside its folder changes, and the notifier treats the first reading after a reload as a starting point. To try notifications with mock data, keep the mock file outside the plugin folder and link it (see [`docs/configuration.md`](docs/configuration.md#notifications)).

Run the automated tests (plain Python, no packages to install; the same command runs in CI):

```bash
python3 tests/run_all.py
```

They cover the three provider scripts with test doubles for `az`, `kubectl` and `gh`, the notices, the silence state file and the text/link hardening. A checklist for trying the plugin against real clusters is in [`docs/testing.md`](docs/testing.md).

---

## Docs

| File | Description |
|------|-------------|
| [`docs/setup.md`](docs/setup.md) | Full setup guide including Kubernetes and GitHub Actions |
| [`docs/configuration.md`](docs/configuration.md) | All configuration options |
| [`docs/providers.md`](docs/providers.md) | Data shapes and provider details |
| [`docs/architecture.md`](docs/architecture.md) | How the plugin works internally |
| [`docs/testing.md`](docs/testing.md) | Automated tests, CI and the real-cluster checklist |

---

## Security

- No credentials are stored by the plugin.
- Authentication delegates entirely to existing CLI sessions (`az`, `kubectl`, `gh`).
- All subprocess output is treated as untrusted input.
- Cluster data is read in bounded pieces: Kubernetes lists are fetched page by page (`kubectl get --raw`, 50 objects per request), each page is size-capped, every object is reduced to a few short fields as soon as it arrives, and the `kubectl` process runs with a 1 GiB memory limit. A cluster with huge annotations cannot make the plugin (or `kubectl`) exhaust memory.
- Links are opened in the browser only after two checks (the script and the panel): HTTPS, a real Azure DevOps host or `github.com`, no user information (`https://dev.azure.com:443@evil.com/` is refused), no spaces or control characters. Names and messages from the services are reduced to printable text (no control, zero-width or bidirectional-override characters) before they are shown or sent in a notification.
- Desktop alerts are opt-in (`notifications.enabled`), are sent with `notify-send` as an argument array (no shell) and their text is cleaned first. Silences are the only thing the plugin stores outside its config: a small private file (`state.json`, mode 0600, in a 0700 folder) in `$XDG_STATE_HOME`; it holds provider names and times only. Pasting into the settings editor does not use Qt's own paste (it reads the whole clipboard before a box can apply its limit). `scripts/clipboard_read.py` reads one plain line with `wl-paste` through `timeout`, in its own session, for at most 2 seconds and a few bytes more than the box allows, kills everything it started when it ends (also when it is told to stop), and refuses text that is too long or is not one plain line instead of cutting or cleaning it. Copy buttons (setup commands, run links, error messages) put text on the clipboard with `wl-copy` and nothing in the panel runs the copied text; a link is copied only if it passes the same check as the Open link icon. Job details are read on demand with GET-only requests (`scripts/job_detail.py`).
- Scripts run with your user permissions — review the code before installing.

---

## Remove

```bash
omarchy plugin remove io.github.heinsk.devops-monitor
```

If you silenced notifications, the plugin also left one small private file, which you can delete: `~/.local/state/io.github.heinsk.devops-monitor/` (or the same folder under `$XDG_STATE_HOME`).

---

## License

MIT
