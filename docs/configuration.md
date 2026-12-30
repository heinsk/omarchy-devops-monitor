# Configuration

The plugin reads `config.json` on every refresh.

Location: `~/.config/io.github.heinsk.devops-monitor/config.json`
(`$XDG_CONFIG_HOME/io.github.heinsk.devops-monitor/config.json` when that
variable is set to an absolute path).

The file is **not** inside the plugin folder. Omarchy watches that folder with
inotify and reloads every plugin when any file in it changes, so writing a
provider switch there would restart the whole shell. Since 0.3.9 the file the
plugin reads and writes is your own, and the copy that ships with the plugin is
only the starting point.

**Coming from an earlier version:** the first time 0.3.9 runs it copies
`~/.config/omarchy/plugins/io.github.heinsk.devops-monitor/config.json` to the
new location, byte for byte, so nothing is lost and nothing to do. The old file
stays where it is and is never written again; later plugin updates cannot undo
your settings, because the copy happens only when your file is missing. If the
new directory cannot be created, the plugin falls back to reading the shipped
file and the switches on the Configuration tab report the error instead of
writing anywhere.

The folder is checked every time the file is read: it must belong to you and
not be writable by other users. A folder of yours that was left too open is
closed to `0700`. A symlinked folder (GNU Stow, chezmoi) is followed, but is
refused if other users can write to it, and then the plugin behaves as in the
previous paragraph.

No provider is enabled in the file the plugin ships with: each one needs the
CLI you already use for it (`az`, `kubectl`, `gh`), so turn on the ones you
have. The example below has Azure DevOps on.

## Full Example

```json
{
  "providers": {
    "azureDevOps": true,
    "kubernetes": false,
    "github": false
  },
  "refresh": {
    "azureDevOps": 60,
    "kubernetes": 30,
    "github": 60
  },
  "azureDevOps": {
    "top": 50,
    "targets": [
      {
        "organization": "https://dev.azure.com/your-org",
        "project": "your-project"
      },
      {
        "organization": "https://dev.azure.com/your-org",
        "project": "another-project"
      }
    ]
  },
  "kubernetes": {
    "contexts": ["production", "staging"],
    "allContexts": false,
    "namespaces": [],
    "excludeNamespaces": ["kube-system"]
  },
  "github": {
    "repos": ["your-user/your-repo"]
  },
  "development": {
    "mockData": false
  }
}
```

## Reference

### `providers`

| Key           | Type    | Default | Description           |
|---------------|---------|---------|-----------------------|
| `azureDevOps` | boolean | `false` | Azure DevOps provider |
| `kubernetes`  | boolean | `false` | Kubernetes provider   |
| `github`      | boolean | `false` | GitHub Actions provider |

### `refresh`

| Key           | Type    | Default | Description                    |
|---------------|---------|---------|--------------------------------|
| `azureDevOps` | integer | `60`    | Refresh interval in seconds    |
| `kubernetes`  | integer | `30`    | Refresh interval in seconds    |
| `github`      | integer | `60`    | Refresh interval in seconds    |

Each provider has its own independent timer. Values are clamped to
**30–3600** seconds; a missing or non-numeric value falls back to `60`.
Changes are picked up on the next refresh of that provider.

> `providers.azureDevOps` / `providers.kubernetes` / `providers.github` can also be changed
> from the panel (Configuration tab → switch next to the provider). The
> plugin then edits only that boolean in `config.json`
> (`scripts/write_config.py`); it refuses to write if `config.json` is a
> symlink, not a regular file, invalid JSON, or larger than 256 KB.

### `azureDevOps`

| Key       | Type    | Default | Description                          |
|-----------|---------|---------|--------------------------------------|
| `top`     | integer | `50`    | Max pipeline runs to fetch per query |
| `targets` | array   | `[]`    | List of `{ organization, project }`  |

Each target:

```json
{
  "organization": "https://dev.azure.com/your-org",
  "project": "your-project"
}
```

Multiple targets are supported — different projects in the same org, or across different organizations.

### `kubernetes`

| Key          | Type            | Default | Description                              |
|--------------|-----------------|---------|------------------------------------------|
| `contexts`   | array of string | `[]`    | Specific contexts to monitor             |
| `allContexts`| boolean         | `false` | Monitor all contexts in kubeconfig       |
| `namespaces` | array of string | `[]`    | Only count these namespaces (empty = all), max 50 |
| `excludeNamespaces` | array of string | `[]` | Ignore these namespaces, max 50. **An excluded namespace always wins** over `namespaces` |

If both `contexts` and `allContexts` are empty/false, the current active context is used.

Namespace names must be valid Kubernetes namespace names (lowercase letters, digits and `-`, up to 63 characters). An invalid name is reported as an error in the panel instead of being ignored. The filter applies to pods and deployments (nodes are cluster-wide), so the counters, the "Needs attention" list and "Pods by namespace" all agree with it. The Configuration tab shows the active filter under **Kubernetes Namespaces**.

**Large clusters:** with up to 10 names in `namespaces`, each namespace is queried directly, so only those pods and deployments are downloaded. Without a filter (or with more than 10 names) the whole cluster is listed page by page (50 objects per request) up to 20,000 objects per kind and 25 seconds per list; beyond that the panel shows a warning asking you to set `namespaces`. `excludeNamespaces` is applied after download, so it does not reduce the size.

### `github`

| Key     | Type            | Default | Description                                       |
|---------|-----------------|---------|---------------------------------------------------|
| `repos` | array of string | `[]`    | Repositories to monitor, `"owner/repo"`, max 20   |
| `ghPath`| string          | (none)  | Absolute path to `gh` when it is not in `/usr/bin` etc. (e.g. installed with mise) |

Requires the GitHub CLI (`gh`) logged in to `github.com`. For each
repository the latest run of every workflow is shown.

### `notifications`

Desktop alerts when something starts failing. **Off by default.**

```json
"notifications": {
  "enabled": false,
  "providers": ["azureDevOps", "kubernetes", "github"],
  "onRecovery": false,
  "branches": [],
  "maxPerHour": 5
}
```

| Key          | Type            | Default | Description |
|--------------|-----------------|---------|-------------|
| `enabled`    | boolean         | `false` | Turn desktop alerts on |
| `providers`  | array of string | all three | Providers that may notify (`azureDevOps`, `kubernetes`, `github`) |
| `onRecovery` | boolean         | `false` | Also notify when a failing item is healthy again (low urgency) |
| `branches`   | array of string | `[]` (all) | Only alert for these branches; exact name or a trailing `*` (`release/*`). Applies to pipelines and workflows |
| `maxPerHour` | integer         | `5`     | Alerts per provider per hour, 1..30. Extra problems are folded into one "N new problems" summary |

How it behaves:

- An alert is sent only when an item **changes** to a failing state. The first reading after the shell starts is the baseline and never notifies; offline readings are ignored.
- Alerts are sent with `notify-send` (package `libnotify`, `/usr/bin/notify-send`), which talks to your notification server (mako on Omarchy) over the standard D-Bus interface. The plugin checks at startup that it exists and the Configuration tab shows **Delivery: notify-send found / not found**. Without it desktop alerts are disabled: the **Silence** controls are hidden, the Notifications card says "Unavailable — notify-send not found" and nothing is sent, while the panel and the bar counter keep working.
- **Silence**: with notifications on, each provider header has a **Silence** control (1 hour, until 08:00, indefinitely). Problems that appear while silenced are consumed silently, so unmuting never replays them. Silences are kept in `$XDG_STATE_HOME/io.github.heinsk.devops-monitor/state.json` (default `~/.local/state/...`), a private file (0600) in a private folder (0700); the same file keeps the order of the provider cards on the Status tab (only the three provider names, in order; see [Reorder providers](../README.md#reorder-providers)). The plugin writes outside its own config only this file and the Kubernetes history (`history.json`, see below).
- The bar shows a problem count (`! 7`) and the tooltip lists the count per provider.
- The Configuration tab has a **Desktop alerts** switch under **Notifications** (shown only when `notify-send` exists). It writes `notifications.enabled` in `config.json` the same way the provider switches write `providers.*`, and a config without a `notifications` block gets `{ "enabled": true }`. The other settings are shown read-only; edit them in `config.json`.
- **Testing with mock data:** Omarchy reloads a plugin whenever a file inside its folder changes, and after a reload the first reading is the new baseline, so editing `mock/*.json` in place never produces an alert. Keep the mock outside the folder and link it: `cp mock/azure-devops.json ~/azure-devops-mock.json && mv mock/azure-devops.json mock/azure-devops.json.orig && ln -s ~/azure-devops-mock.json mock/azure-devops.json`, then edit the copy in your home folder.

### `history`

The last 24 hours of every Kubernetes cluster. **On unless you set `"enabled": false`**: the shipped `config.json` does not contain this block (it must not change between versions), so a config without it records the history.

```json
"history": { "enabled": true }
```

- The Configuration tab has a **Record history** switch under **Kubernetes history**. It writes `history.enabled` the same way the provider switches write `providers.*`; a config without a `history` block gets `{ "enabled": false }` or `{ "enabled": true }` and nothing else changes. **Clear history** (with a confirmation) runs `scripts/history_store.py clear` and recording starts again from the next reading.
- Recording happens in `scripts/kubernetes.py --history`, only while the shell runs, at most once per refresh. Resolution: 30 minutes (48 blocks, 24 h). Per cluster and block it keeps the worst state, the growth of the container restart counter and the worst state of up to 30 namespaces. It never keeps pod names, images, messages or credentials.
- The file is `$XDG_STATE_HOME/io.github.heinsk.devops-monitor/history.json` (default `~/.local/state/...`), private (0600) in a private folder (0700), at most 768 KiB and 20 clusters. A file that cannot be read (corrupt, too large, from another version) is replaced by an empty one and the panel says so for 24 hours; if the folder cannot be used the cluster card says "History is not available (state folder)" and everything else keeps working.
- **Hide / show the strips:** in the cluster detail, the **LAST 24 H** title is a button. Clicking it folds that cluster's strip, restart bars, axis and namespace mini-strips (the namespace rows then look as with the history off); clicking again shows them. It only changes the view: nothing is written and recording is not affected. Like collapsing a provider card it is kept in memory only, so every strip starts visible after a restart. Turn the recording itself off with **Record history**.
- Removing the plugin: delete `history.json` (and the folder if empty) as you would `state.json`.

### `development`

| Key        | Type    | Default | Description                                    |
|------------|---------|---------|------------------------------------------------|
| `mockData` | boolean | `false` | Use mock files instead of real CLI/API calls   |

Mock files: `mock/azure-devops.json`, `mock/kubernetes.json`, `mock/github-actions.json`

## Applying Changes

Config is re-read on every refresh cycle. To apply immediately, click the refresh button in the panel or restart the shell:

```bash
omarchy-restart-shell
```
