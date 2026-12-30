# Setup Guide

## 1. Install the plugin

```bash
omarchy plugin add https://github.com/heinsk/omarchy-devops-monitor.git --enable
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
copies your old file across. The **Edit config.json** button on the Configuration
tab opens it in your editor. Saving the file applies the change at once (the
panel reads it again; no restart and no waiting for the next refresh).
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

Skip this step if you do not watch Azure Pipelines. The plugin reads the sign-in
you already have in the `az` CLI; it never asks for or stores a token.

**1. Install**

```bash
yay -S azure-cli
az extension add --name azure-devops
```

**2. Sign in**

```bash
az login --allow-no-subscriptions
```

Always add `--allow-no-subscriptions`: without it `az login` fails with
`No subscriptions found` and saves nothing if your account has no subscriptions.

Two variants of the same command:

- Several directories, or the error `AADSTS50076`: add `--tenant TENANT_ID`. Your
  ID is under Organization settings, Microsoft Entra, in Azure DevOps.
- No browser on this machine: add `--use-device-code`.

**3. Check**

```bash
python3 ~/.config/omarchy/plugins/io.github.heinsk.devops-monitor/scripts/azure_devops.py \
  --target https://dev.azure.com/YOUR_ORG YOUR_PROJECT
```

This is exactly what the panel runs. `"status": "healthy"` or `"warning"` means it
works; an `"error"` says what is missing.

**Problems**

| Message | Fix |
|---------|-----|
| `az CLI not found` | `yay -S azure-cli` |
| `az devops extension not installed` | `az extension add --name azure-devops` |
| `Not signed in to Azure DevOps` | Step 2 |
| `AADSTS50076` | Step 2, with `--tenant TENANT_ID` |
| Empty pipeline list | Check the organization and project names in `config.json` |

## 4. Connect Kubernetes (optional)

Works with any cluster that `kubectl` can reach: cloud, on-premises or a local
one on your machine. The plugin reads your kubeconfig and never stores credentials.

**1. Install kubectl**

```bash
sudo pacman -S kubectl
```

**2. Have a cluster in your kubeconfig**

```bash
kubectl config get-contexts
```

Each line is a cluster you can monitor; the `NAME` column is the exact string to
use in `contexts` below. A cloud or company cluster gets into this list with the
"get credentials" command of its provider.

**No cluster to try it on?** Make a local one with `kind`, which runs it inside
Docker. Run the blocks one at a time and stop at the first error.

a. Docker must work for your user. Check it:

```bash
docker info
```

It must print a `Server:` section. If it says `permission denied` on
`/var/run/docker.sock`, or cannot connect, fix that first (members of the
`docker` group can control the machine, so only do this on a computer that is yours):

```bash
sudo pacman -S docker
sudo systemctl enable --now docker
sudo usermod -aG docker $USER
```

then log out and back in (or run `newgrp docker`) and check `docker info` again.

b. Create the cluster. The context is called `kind-demo`:

```bash
sudo pacman -S kind
kind create cluster --name demo
kubectl config get-contexts              # kind-demo must be listed
```

c. Add something to look at: a healthy namespace, a pod that cannot pull its
image and one that keeps crashing.

```bash
kubectl create namespace demo-ok
kubectl -n demo-ok create deployment web --image=nginx --replicas=2
kubectl create namespace demo-broken
kubectl -n demo-broken create deployment bad --image=nginx:does-not-exist
kubectl -n demo-broken run crash --image=busybox -- sh -c "exit 1"
```

Remove everything later with `kind delete cluster --name demo`. To see the panel
without any cluster, use mock data (section 7).

**3. Enable it** in `config.json`:

```json
{
  "providers": { "kubernetes": true },
  "kubernetes": { "contexts": ["kind-demo"] }
}
```

- `contexts`: the names to monitor, as many as you want.
- `allContexts: true` monitors every context in your kubeconfig and overrides `contexts`.
- With neither, the plugin uses `kubectl config current-context`.

**4. Check**

```bash
python3 ~/.config/omarchy/plugins/io.github.heinsk.devops-monitor/scripts/kubernetes.py \
  --context kind-demo
```

This prints what the panel shows: nodes, pods and deployments ready out of total
per cluster.

### What's shown

The **Status** tab gets a **Kubernetes** card: one row per cluster (`Healthy` / `Warning` / `Offline`, with nodes, pods and deployments ready), a **Needs attention** list when something is not healthy, **Pods by namespace** (closed until you click it) and, with the history on, the last 24 hours of each cluster. The Configuration tab shows your contexts and the namespace filter. To watch only some namespaces, set `kubernetes.namespaces` or `kubernetes.excludeNamespaces` (see [configuration](configuration.md)). If the provider fails, a red banner says why instead of an empty list.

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
| `The cluster rejected the credentials — log in again (kubectl or your cloud CLI)` | The login expired. Sign in again with your provider's command or your SSO |
| `Too many contexts configured (...) — max is 20` | Reduce the `contexts` list, or don't combine a huge list with `allContexts: true` |
| Cluster shows `Offline` | The kubectl command for that context failed or timed out (20s) — check the error text in the panel's banner, or run the command from step 4 for the exact kubectl error |
| Cluster shows `Warning` | One or more nodes/pods/deployments aren't ready — this reflects real cluster state, not a plugin issue |

## 5. Connect GitHub Actions (optional)

Shows the latest run of each workflow of the repositories you list. It reads them
through the official GitHub CLI (`gh`); the plugin never asks for or stores a token.

**1. Install**

```bash
sudo pacman -S github-cli
```

**2. Sign in**

```bash
gh auth login
gh auth status
```

`gh` keeps its own credentials. The plugin gives it only what it needs to find them
(`HOME`, `XDG_CONFIG_HOME`, `GH_CONFIG_DIR`, `GH_TOKEN` / `GITHUB_TOKEN` if you
exported them, and the session bus for the keyring). Only `github.com` is used.

**3. Enable it** in `config.json` (up to 20 repositories, `owner/repo`):

```json
{
  "providers": { "github": true },
  "github": { "repos": ["your-user/your-repo", "your-org/another-repo"] }
}
```

You can also turn it on from the Configuration tab: the switch edits only `providers.github`.

**4. Check**

```bash
python3 ~/.config/omarchy/plugins/io.github.heinsk.devops-monitor/scripts/github_actions.py \
  --repo your-user/your-repo
```

This prints what the panel shows. Add `--mock` to see sample data without `gh`.

**`gh` installed somewhere else (mise, Homebrew)?** The panel runs with a minimal
`PATH`. Besides `/usr/local/bin`, `/usr/bin` and `/bin` it looks only at
`~/.local/bin/gh` and mise's `~/.local/share/mise/installs/gh/latest/*/bin/gh`. If
`command -v gh` prints another path, set it (without a version number in it if you
can, so upgrades do not break it):

```json
"github": { "ghPath": "/home/you/.local/bin/gh" }
```

`ghPath` must be an absolute path to an executable owned by you or root that
neither your group nor anyone else can write to, in folders only you or root can
change; otherwise the panel says so instead of running it.

**Problems**

| Message | Fix |
|---------|-----|
| `gh CLI not found — install github-cli` | Step 1, or set `github.ghPath` (above) |
| `github.ghPath is not a usable gh executable` | Use a path that meets the conditions above |
| `Not logged in to GitHub — run: gh auth login` | Step 2 |
| `Invalid repository ...` | Use the `owner/repo` form, for example `my-org/web-app` |
| `Too many repositories configured (...) — max is 20` | Shorten `github.repos` |
| `No repositories configured — add owner/repo entries under github.repos` | Add at least one repository |
| A repository shows `Offline` | `gh` failed for it (not found, no access, 30 s timeout); the panel shows the message |
| `JSON parse error in gh output (...)` | `gh` printed something unexpected; run `gh run list --repo OWNER/REPO --limit 5 --json databaseId,workflowName,status,conclusion,url` and `gh --version` and compare |

Cancelled and skipped runs are shown but never counted as failures. Only the 15
workflows with the most recent runs (out of each repository's last 30 runs) are shown.

## 6. Reload

```bash
omarchy-restart-shell
```

The bar shows the pipeline icon with a status dot. Click to open the panel.

## 7. Development with mock data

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

## Refresh and switches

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
- With `development.mockData` enabled all three providers run in mock mode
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
