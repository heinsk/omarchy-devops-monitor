# Setup Guide

## 1. Install the plugin

```bash
omarchy plugin add https://github.com/YOUR_USER/devops-monitor.git --enable
```

Or copy manually:

```bash
cp -a ~/path/to/devops-monitor ~/.config/omarchy/plugins/io.github.heinsk.devops-monitor
omarchy plugin enable io.github.heinsk.devops-monitor
omarchy-restart-shell
```

## 2. Configure

Create or edit `~/.config/io.github.heinsk.devops-monitor/config.json` (not the
copy inside the plugin folder: Omarchy reloads every plugin when that folder
changes). Upgrading from an earlier version needs no step — the first run
copies your old file across.
Nothing is enabled after installing, so turn on only the providers whose CLI you
have; the steps below cover each one:

```json
{
  "providers": {
    "azureDevOps": true,
    "kubernetes": false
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
  "development": {
    "mockData": false
  }
}
```

## 3. Connect Azure DevOps (optional)

No provider is on after installing: turn on the ones you use. Skip this step
if you do not watch Azure Pipelines.

The plugin reads Azure DevOps through the Azure CLI (`az pipelines ...`). **You do
not need an Azure subscription**, but you must sign in the way described below.
The plugin never asks for, stores or prints a password or token.

### Install Azure CLI

```bash
yay -S azure-cli
az extension add --name azure-devops
```

### Sign in

```bash
az login --allow-no-subscriptions
```

Why the flag: without it, `az login` ends with `No subscriptions found` for an
account that has no Azure subscription and **saves no session at all** (it is
the Azure CLI that stops there, not the plugin). With the flag it saves a
tenant-level session for every directory that signed in, and the Azure DevOps
extension tries each of them against your organization.

- Your account belongs to several directories (tenants), or `az login` fails with
  `AADSTS50076` (a directory that requires multi-factor authentication): sign in
  to the directory that owns your Azure DevOps organization.

  ```bash
  az login --allow-no-subscriptions --tenant TENANT_ID
  ```

  `TENANT_ID` is that directory's ID. In Azure DevOps open Organization settings,
  then Microsoft Entra: the page names the directory your organization is connected
  to and shows its **Tenant Id**. (If the page does not exist, the organization is
  not connected to a directory.)
  Without `--tenant`, `az login` goes through every directory of the account and
  the ones that ask for extra authentication fail.
- No browser on this machine: add `--use-device-code`.

### Personal access token (limited)

`az devops login --organization https://dev.azure.com/YOUR_ORG` (token created at
dev.azure.com, User settings, Personal access tokens, read-only scopes) is the way for guest
users of an organization, but it only works with the plugin in one case. The
extension keeps the token in the desktop keyring when there is one, and in the file
`~/.azure/azuredevops/personalAccessTokens` only when the keyring cannot be used.
The plugin runs `az` with its own minimal environment (`HOME`, `PATH`,
`AZURE_CONFIG_DIR=~/.azure`) and does not pass your desktop session, so it can read
the file but not the keyring, and it does not read `AZURE_DEVOPS_EXT_PAT`. If that
file does not exist after `az devops login`, the plugin cannot see your token.

### Verify

Run exactly what the plugin runs, with the environment the plugin gives `az`:

```bash
env -i HOME="$HOME" PATH=/usr/local/bin:/usr/bin:/bin AZURE_CONFIG_DIR="$HOME/.azure" \
  az pipelines runs list --org https://dev.azure.com/YOUR_ORG --project YOUR_PROJECT --top 1
```

If this prints a pipeline run (or an empty list), the plugin can read it too. If it
says `Before you can run Azure DevOps commands...`, sign in again as above.

### Test

```bash
python3 ~/.config/omarchy/plugins/io.github.heinsk.devops-monitor/scripts/azure_devops.py \
  --target https://dev.azure.com/your-org your-project
```

### Troubleshooting

| Symptom | Fix |
|---------|-----|
| `az CLI not found` | `yay -S azure-cli` |
| `az devops extension not installed` | `az extension add --name azure-devops` |
| `Not signed in to Azure DevOps` | `az login --allow-no-subscriptions` (see Sign in). The panel shows the commands with a Copy button |
| `az login` ends with `No subscriptions found` | Add `--allow-no-subscriptions` |
| `AADSTS50076` / multi-factor authentication required | `az login --allow-no-subscriptions --tenant TENANT_ID` |
| Empty pipeline list | Verify org/project names; run the command from "Verify" manually |
| Status shows "Unknown" | Azure DevOps API quirk — the script checks both `status` and `result` fields automatically |

## 4. Connect Kubernetes (optional)

### Requirements

- `kubectl`, configured with the cluster(s) you want to monitor (`~/.kube/config`)

### Install kubectl

`kubectl` is in Arch's official `extra` repository (unlike `azure-cli`, it doesn't need the AUR):

```bash
sudo pacman -S kubectl
```

Verify the install:

```bash
kubectl version --client
```

If you'd rather track upstream releases directly, the AUR package works too:

```bash
yay -S kubectl-bin
```

If your cluster isn't already in your kubeconfig, add it next. For example, for AKS clusters:

```bash
az aks get-credentials --resource-group YOUR-RG --name YOUR-CLUSTER
```

### Verify

```bash
kubectl config get-contexts
```

Confirm the context name(s) you want to monitor appear in this list — that's the exact string to use in `contexts` below.

### Enable in config

```json
{
  "providers": {
    "kubernetes": true
  },
  "kubernetes": {
    "contexts": ["production"],
    "allContexts": false
  }
}
```

- `contexts`: specific context names to monitor (from `kubectl config get-contexts`). Supports multiple.
- `allContexts`: set to `true` to monitor every context in your kubeconfig — this overrides `contexts` when enabled.
- If both `contexts` is empty and `allContexts` is `false`, the plugin falls back to whatever `kubectl config current-context` reports.

Example monitoring multiple contexts explicitly:

```json
"kubernetes": {
  "contexts": ["production", "staging"],
  "allContexts": false
}
```

### Test

```bash
python3 ~/.config/omarchy/plugins/io.github.heinsk.devops-monitor/scripts/kubernetes.py \
  --context production
```

This prints the same normalized JSON the panel consumes — node/pod/deployment ready-vs-total counts per cluster.

### What's shown

Once enabled, the panel's **Status** tab adds a **Kubernetes** section below Azure DevOps, listing each monitored cluster with its health (`Healthy` / `Warning` / `Offline`) and Nodes/Pods/Deployments ready counts. When something is not healthy, a **Needs attention** list names it (the node, pod or deployment, its namespace, the reason such as `CrashLoopBackOff` or `ImagePullBackOff`, and the restart count). **Pods by namespace** is collapsed by default; click it to see the namespaces with problems, and **Show all** to scroll through every namespace (problems first). To watch only some namespaces, set `kubernetes.namespaces` and/or `kubernetes.excludeNamespaces` (see [configuration](configuration.md)). The **Configuration** tab shows which contexts are configured under **Kubernetes Contexts** and the filter under **Kubernetes Namespaces**. If the provider itself fails (see Troubleshooting below), a red error banner appears in place of the cluster list instead of failing silently.

### Troubleshooting

| Symptom | Fix |
|---------|-----|
| `kubectl not found — install kubectl` | Install `kubectl` and ensure it's on `/usr/local/bin`, `/usr/bin`, or `/bin` |
| `No active kubectl context — run: kubectl config use-context <name>` | Set a context with `kubectl config use-context <name>`, or configure `contexts`/`allContexts` explicitly |
| `Invalid namespace name — must be a Kubernetes namespace (...)` | Fix the entry in `kubernetes.namespaces` / `excludeNamespaces`: lowercase letters, digits and `-`, up to 63 characters |
| `More than 20000 pods — list the namespaces to watch in kubernetes.namespaces` (or `One page of pods was larger than 16 MB`, `took longer than 25 s`) | The cluster is very large. Set `kubernetes.namespaces` to the namespaces you care about (up to 10 are queried one by one, which keeps each response small) |
| `kubectl ran out of memory` | `kubectl` hit the 1 GiB memory limit the plugin sets for it (for example a very heavy credential plugin). Set `kubernetes.namespaces`, or run `kubectl get --raw "/api/v1/nodes?limit=1" --context YOUR-CONTEXT` to check that the context works on its own |
| A warning line under the cluster with a `kubectl` error (e.g. `forbidden`) | That query failed (no permission, timeout, ...). The cluster is shown as `Warning`, never as an empty healthy list. Fix the permission, or restrict `kubernetes.namespaces` to namespaces you can read |
| `Cannot reach the cluster API server (host:port) — is the cluster running?` | `kubectl` could not connect to the cluster (a stopped k3d / kind / minikube cluster, VPN down, wrong kubeconfig). The cluster shows `Offline` with `—/—` counters and this one line; start the cluster or fix the connection and refresh |
| `The cluster rejected the credentials — log in again (kubectl or your cloud CLI)` | The login expired. Sign in again (e.g. `az aks get-credentials`, `aws eks update-kubeconfig`, your SSO command) |
| `Too many contexts configured (...) — max is 20` | Reduce the `contexts` list, or don't combine a huge list with `allContexts: true` |
| Cluster shows `Offline` | The kubectl command for that context failed or timed out (20s) — check the error text in the panel's banner, or run the **Test** command above for the exact kubectl error |
| Cluster shows `Warning` | One or more nodes/pods/deployments aren't ready — this reflects real cluster state, not a plugin issue |

## 4b. Connect GitHub Actions (optional)

The GitHub provider shows the **latest run of each workflow** of the
repositories you list. It only reads run status through the official
GitHub CLI (`gh`); the plugin never stores or asks for a token.

### Install gh

```bash
sudo pacman -S github-cli
```

### Log in

```bash
gh auth login
gh auth status
```

`gh` keeps its own credentials (keyring or `~/.config/gh`). The plugin
forwards only what `gh` needs to find them (`HOME`, `XDG_CONFIG_HOME`,
`GH_CONFIG_DIR`, `GH_TOKEN` / `GITHUB_TOKEN` if you exported them, and
the session bus for keyring access). Only `github.com` is used.

### gh installed somewhere else (mise, Homebrew, ...)

The panel runs with a minimal `PATH`, so besides `/usr/local/bin`,
`/usr/bin` and `/bin` the plugin only looks in these places inside your home:
`~/.local/bin/gh` and mise's `~/.local/share/mise/installs/gh/latest/*/bin/gh`.
If `command -v gh` prints a path somewhere else, set it explicitly:

```json
"github": { "ghPath": "/home/you/.local/share/mise/installs/gh/latest/gh_2.102.0_linux_amd64/bin/gh" }
```

`ghPath` must be an absolute path to an executable you own (or root owns) that
neither your group nor anyone else can write to, in folders that only you or
root can change; otherwise the panel says so instead of running it. Pin a path without a version number when your
installer offers one, so upgrades do not break it.

### Enable in config

```json
"providers": { "github": true },
"github": {
  "repos": ["your-user/your-repo", "your-org/another-repo"]
}
```

- `repos`: explicit list of `owner/repo` entries, **maximum 20**. Entries
  that are not valid repository names make the provider show an error in
  the panel and nothing is passed to `gh`.
- You can also turn the provider on from the Configuration tab; the
  switch edits only `providers.github` in `config.json`.

### Test

```bash
python3 ~/.config/omarchy/plugins/io.github.heinsk.devops-monitor/scripts/github_actions.py \
  --repo your-user/your-repo
```

This prints the normalized JSON the panel consumes. Use `--mock` to see
the sample data without `gh`.

### What's shown

The **Status** tab adds a **GitHub Actions** card with one table per
repository: workflow name, status of its latest run (`Success`,
`Failed`, `Running`, `Cancelled`, `Skipped`), the previous finished
result (Last), duration in minutes and a link to the run. The line under
each workflow shows `branch · event`. A repository with no runs yet shows "No workflow runs yet". Cancelled and skipped runs are
shown but are **not** counted as failures. Only the 15 workflows with the most recent runs (out of each
repository's last 30 runs) are shown.

### Troubleshooting

| Symptom | Fix |
|---------|-----|
| `gh CLI not found — install github-cli` | Install `github-cli`, or if you already have `gh` elsewhere (mise, Homebrew) set `github.ghPath` — see above |
| `github.ghPath is not a usable gh executable` | Use an absolute path to an executable you own, with no group or world write permission, in folders only you or root can change |
| `Not logged in to GitHub — run: gh auth login` | Run `gh auth login` for `github.com` |
| `Invalid repository ...` | Use the `owner/repo` form, e.g. `my-org/web-app` |
| `Too many repositories configured (...) — max is 20` | Shorten the `repos` list (the panel itself only passes the first 20) |
| `JSON parse error in gh output (... starts with: ...)` | `gh` printed something that is not the expected JSON; the start of its output is shown. Run `gh run list --repo OWNER/REPO --limit 5 --json databaseId,workflowName,status,conclusion,url` in a terminal and compare (also check `gh --version`) |
| A repository shows `Offline` | `gh` failed for it (not found, no access, timeout after 30 s); the message is shown in the panel |
| `No repositories configured — add owner/repo entries under github.repos in config.json` | Add at least one repository to `github.repos` |

## Per-provider refresh and enable/disable

- Each provider refreshes on its own timer: `refresh.azureDevOps` and
  `refresh.kubernetes` and `refresh.github` in `config.json` (seconds, clamped to 30–3600,
  default 60).
- On the **Status** tab each enabled provider has its own refresh icon
  (↻); disabled providers are hidden. Right-click the bar icon to refresh
  all.
- On the **Configuration** tab, the switch next to each provider enables
  or disables it and saves the choice to `providers.<name>` in
  `config.json`. The panel stays open while it does: the file is outside
  the folder Omarchy watches, so the switch does not reload the shell. If
  `config.json` is a symlink the panel refuses to write and shows an
  error; edit the file by hand instead.
- With `development.mockData` enabled both providers run in mock mode
  regardless of the switches.

## Provider icons (optional)

The Status tab shows a coloured text symbol before each provider's name
(`▶` for Azure DevOps, `◈` for Kubernetes, `◆` for GitHub Actions — characters that exist in the
main JetBrains Mono / DejaVu Sans Mono fonts, so no icon font is needed).
To show an image instead, put it in the plugin's `assets/` folder:

| Provider     | File (first one found is used)                     |
|--------------|----------------------------------------------------|
| Azure DevOps | `assets/azure-devops.svg`, then `assets/azure-devops.png` |
| Kubernetes   | `assets/kubernetes.svg`, then `assets/kubernetes.png`     |

- The plugin does **not** ship any third-party logo. Get the official
  artwork from the vendor (Microsoft / the Kubernetes project) and check
  its brand and licensing terms before committing it to a public repo.
- A square image works best; it is drawn at about 16 px, preserving
  aspect ratio.
- If a file is missing or can't be decoded, the text symbol is shown. Quickshell
  may log a harmless "Cannot open ... assets/..." line in that case.

## Status icons

Pipeline, workflow and cluster states are drawn as small icons (no icon
font required), each with its own shape so they do not rely on colour alone:

| State | Icon |
|-------|------|
| Success / Healthy | green disc with a check |
| Failed / Offline | red disc with a cross |
| Running | blue ring with a spinning arc (animates only while the panel is open) |
| Warning | amber triangle with `!` |
| Cancelled | grey ring with a slash |
| Skipped | grey ring with a chevron |
| Unknown | grey ring with a dot |

The **Status** column shows the icon plus its label; the **Last** column
(previous run) shows the icon only, or a dash when there is none. The
**Link** column shows two icons: **Copy URL** (two sheets; copies the run's
link with `wl-copy`, then shows a check and "Copied") and **Open link** (a box
with an arrow; opens it in the browser). Both highlight on hover and are
dimmed when the run has no link.

## 5. Reload

```bash
omarchy-restart-shell
```

The bar shows the pipeline icon with a status dot. Click to open the panel.

## 6. Development with mock data

```json
"development": { "mockData": true }
```

While this is on, the Configuration tab opens with a "DEMO MODE — MOCK DATA"
card: every provider answers from `mock/*.json`, so nothing the panel shows is
live. The card is gone as soon as `mockData` is back to `false`.

Test scripts directly:

```bash
python3 scripts/azure_devops.py --mock | python3 -m json.tool
python3 scripts/kubernetes.py   --mock | python3 -m json.tool
python3 scripts/github_actions.py --mock | python3 -m json.tool
```

### Simulating an error state in the panel

To see the panel's error banners (including the "missing dependency"
indicator) without uninstalling anything, add `mockError` under
`development`:

```json
"development": {
  "mockData": true,
  "mockError": {
    "azureDevOps": "missing-dependency",
    "kubernetes": "generic",
    "github": "missing-dependency"
  }
}
```

Both keys are optional and independent — set one, both, or neither.
Allowed values are `"missing-dependency"` (renders the amber "Install
<tool>" indicator) and `"generic"` (renders the regular red error
banner). Any other value is ignored and the provider runs in normal
mock mode. This only has an effect while `mockData` is `true`; it's
silently ignored otherwise.
