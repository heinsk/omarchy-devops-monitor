"""Every property and handler set on one of the plugin's own components must exist.

QML accepts an unknown name only at load time: "Cannot assign to non-existent
property" aborts the whole file, so one wrong handler in Panel.qml takes the
panel with it and the bar icon stops doing anything. These checks read the
components rather than the running shell, so they catch it before a release.
"""
import json
import re
from support import *

UI = REPO / "ui"

QML = sorted(list(REPO.glob("*.qml")) + list(UI.glob("*.qml")))
OWN = {p.stem: p for p in QML}

# Members every Item-derived component has. A component of ours whose own root
# type comes from QtQuick or from the shell is checked against this list only,
# which is why it has to hold the names a plugin file actually uses.
BUILTIN = set("""
id objectName parent children data states transitions
x y z width height implicitWidth implicitHeight childrenRect
anchors baselineOffset clip enabled focus activeFocus visible opacity
rotation scale transformOrigin transform smooth antialiasing layer
spacing padding topPadding leftPadding rightPadding bottomPadding
model delegate sourceComponent source active asynchronous
onCompleted onDestruction onLoaded onStatusChanged onClicked onPressed
onReleased onEntered onExited onWheel onVisibleChanged onWidthChanged
onHeightChanged onXChanged onYChanged onOpacityChanged onEnabledChanged
onFocusChanged onActiveFocusChanged onParentChanged onImplicitWidthChanged
onImplicitHeightChanged onCurrentIndexChanged onCountChanged onTextChanged
""".split())


def declared(stem, seen=None):
    """Names a component of ours answers to: its own, plus its base's if we own it."""
    seen = seen or set()
    if stem in seen or stem not in OWN:
        return set()
    seen.add(stem)
    text = OWN[stem].read_text()
    names = set()
    for m in re.finditer(r"^\s*(?:required\s+)?(?:readonly\s+)?(?:default\s+)?property\s+"
                         r"(?:alias\s+|[\w<>.]+\s+)(\w+)", text, re.M):
        names.add(m.group(1))
        names.add("on" + m.group(1)[0].upper() + m.group(1)[1:] + "Changed")
    for m in re.finditer(r"^\s*signal\s+(\w+)", text, re.M):
        names.add(m.group(1))
        names.add("on" + m.group(1)[0].upper() + m.group(1)[1:])
    for m in re.finditer(r"^\s*function\s+(\w+)", text, re.M):
        names.add(m.group(1))
    base = re.search(r"^(\w+)\s*\{", text, re.M)
    if base:
        names |= declared(base.group(1), seen)
    return names


def assignments(text, brace):
    """Names assigned directly inside the block whose opening brace is at `brace`."""
    out, depth, i = [], 0, brace
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return out
        elif depth == 1 and text[i] == "\n":
            m = re.match(r"[ \t]*(\w+)\s*:(?!:)", text[i + 1:])
            if m:
                out.append(m.group(1))
        i += 1
    return out


bad = []
blocks = 0
for path in QML:
    text = path.read_text()
    # A component is used on its own line, or as a value: `delegate: RunTable {`.
    for m in re.finditer(r"(?:^[ \t]*|:[ \t]*)([A-Z]\w*)\s*\{", text, re.M):
        stem = m.group(1)
        if stem not in OWN or path.stem == stem:
            continue
        blocks += 1
        known = declared(stem) | BUILTIN
        for name in assignments(text, text.index("{", m.start())):
            if name not in known:
                line = text[:m.start()].count("\n") + 1
                bad.append("%s:%d %s has no '%s'" % (path.name, line, stem, name))

check("every property set on one of our components exists (%d uses checked)" % blocks,
      not bad, "\n      " + "\n      ".join(bad))

# The one that got away: WorkflowTable forwards RunTable's signals, so a row
# closed under it has to reach the service like any other.
wt = (UI / "WorkflowTable.qml").read_text()
check("WorkflowTable forwards every signal RunTable emits",
      all(("signal " + s) in wt and ("on" + s[0].upper() + s[1:]) in wt
          for s in ("openUrl", "toggleDetail", "detailRequested", "detailCancelled")))


# Names QQuickItem already owns (Qt 6.12). Declaring one of them again in a
# component that is an Item shadows the real thing: qmllint reports
# "already exists in base type", and which one a binding reads is then a
# question of where it is written.
ITEM_MEMBERS = set("""
activeFocus activeFocusOnTab anchors antialiasing baseline baselineOffset bottom
children childrenRect clip containmentMask data enabled focus focusPolicy height
horizontalCenter implicitHeight implicitWidth layer left objectName opacity palette
parent resources right rotation scale smooth state states top transform
transformOrigin transformOriginPoint transitions verticalCenter visible
visibleChildren width x y z
childAt contains ensurePolished forceActiveFocus grabToImage mapFromGlobal
mapFromItem mapToGlobal mapToItem nextItemInFocusChain update
""".split())

shadowed = []
for path in QML:
    text = path.read_text()
    base = re.search(r"^(\w+)\s*\{", text, re.M)
    if not base or base.group(1) == "QtObject":
        continue                       # not an Item: nothing of Item's to shadow
    for m in re.finditer(r"^\s*(?:readonly\s+)?property\s+(?:alias\s+|[\w<>.]+\s+)(\w+)|"
                         r"^\s*function\s+(\w+)", text, re.M):
        name = m.group(1) or m.group(2)
        if name in ITEM_MEMBERS:
            shadowed.append("%s:%d declares '%s'" % (path.name, text[:m.start()].count("\n") + 1, name))

check("nothing of ours shadows a name QQuickItem already has",
      not shadowed, "\n      " + "\n      ".join(shadowed))

# BarWidget hands the panel what it needs. A name it gets wrong, or a property
# the panel declares readonly, fails silently at run time ("Cannot assign to
# read-only property"), and the panel is left without it.
widget = (REPO / "BarWidget.qml").read_text()
panel = (UI / "Panel.qml").read_text()
writable = set(re.findall(r"^\s*property\s+(?:alias\s+|[\w<>.]+\s+)(\w+)", panel, re.M))
readonly = set(re.findall(r"^\s*readonly\s+property\s+(?:alias\s+|[\w<>.]+\s+)(\w+)", panel, re.M))
handed = sorted(set(re.findall(r"panelLoader\.item\.(\w+)\s*=(?!=)", widget)))
check("the widget hands the panel something to work with", len(handed) >= 4, handed)
for name in handed:
    # Names the shell's own Panel declares (bar, settings, ...) cannot be
    # checked from here; ours must at least be writable.
    if name in writable or name in readonly:
        check("the panel takes '%s' from the widget" % name, name not in readonly, "readonly")


# Demo mode: while development.mockData is on, nothing the panel shows is live,
# so the Configuration tab says so before anything the warning applies to.
tab = panel.split("id: configTab", 1)[-1]
banner = tab.find('objectName: "mockBanner"')
providers = tab.find('text: "PROVIDERS"')
check("the Configuration tab marks demo mode", banner >= 0)
check("... only while mock data is on", "visible: configTab.mockMode" in tab)
check("... and says so before the settings it applies to",
      0 <= banner < providers, (banner, providers))


# Opening and closing one job. The panel keeps what is open, because a refresh
# rebuilds the lists; a job it has never heard of follows JobDetail's default.
detail = (UI / "JobDetail.qml").read_text()
table = (UI / "RunTable.qml").read_text()
check("a job that failed opens by itself",
      '_status(g && g.status) === "failed"' in detail)
check("a closed job shows neither its tasks nor its message",
      detail.count("grp.open ? root._arr(") == 2, detail.count("grp.open ? root._arr("))
check("the job key names the run, so two runs do not share it",
      'detailKey + "#" + index' in detail)
# A job's stored state and its default can disagree, so the click says which
# state it wants; flipping what is stored would get the first click wrong.
check("the click carries the state the job should take",
      "signal toggleGroup(string key, bool open)" in detail
      and "root.toggleGroup(grp.key, !grp.open)" in detail)
check("...the tables pass it on",
      "signal toggleJob(string jobKey, bool open)" in table
      and "onToggleGroup: function(key, open)" in table
      and "signal toggleJob(string jobKey, bool open)" in wt
      and "onToggleJob: function(key, open)" in wt)
check("...and the panel stores it instead of flipping its own value",
      "function toggleJob(key, open)" in panel and "next[key] = open === true" in panel)
check("every table that shows job details can toggle one",
      panel.count("openJobs: root.jobOpen") == 3
      and panel.count("onToggleJob: function(key, open)") == 3,
      (panel.count("openJobs: root.jobOpen"), panel.count("onToggleJob: function(key, open)")))

# A step that has not started yet. Both backends report "pending"; it used to
# fall through to "unknown", so "waiting its turn" looked like "no idea".
icon = (UI / "StatusIcon.qml").read_text()
check("the icon knows a pending step", 'if (s === "pending") return "pending"' in icon)
check("...draws it its own way", 'kind === "pending"' in icon)
check("...and keeps it muted, like the other states that are not news",
      'root.kind === "pending"' in icon)
check("JobDetail passes 'pending' through instead of flattening it to unknown",
      '"running", "pending", "cancelled"' in detail)
for name in ("azure_devops", "job_detail"):
    src = (REPO / "scripts" / (name + ".py")).read_text()
    check("scripts/%s.py still reports it" % name, '"pending"' in src)

# Opening one job or one step in the browser. The address is built and checked
# by the backend; the panel checks it a second time before the browser sees it.
check("a job and a step each have a link control",
      'objectName: "jobLink"' in detail and 'objectName: "stepLink"' in detail)
check("...and no link means no clickable icon", detail.count('active: root._url(') == 2)
check("...the icon sits in a Link cell of its own, so nothing shifts when a row has no link",
      detail.count("width: root._linkCol") == 2
      and "width: root._linkCol - Style.space(4)" in detail
      and detail.count("anchors.horizontalCenter: parent.horizontalCenter") == 2)

# A job's time belongs under the table's Time heading, not beside its link.
check("a job and a step each put their time in the Time column",
      detail.count("width: root._timeW") == 2
      and 'objectName: "jobTime"' in detail and 'objectName: "taskTime"' in detail)
check("...measured with the table's own column shares",
      all(x in detail for x in ("width * 0.46", "width * 0.17", "width * 0.11", "width * 0.15")))
check("...which are the ones RunHeader draws the headings with",
      all(x in (REPO / "ui" / "RunHeader.qml").read_text()
          for x in ("_w * 0.46", "_w * 0.17", "_w * 0.11", "_w * 0.15")))
check("...and a step's name gives back its own indent, so the columns stay in line",
      "root._nameW(Style.space(23))" in detail and "root._nameW(0)" in detail)
# The row's own click area opens and closes the job, so it has to sit BELOW the
# row: declared after it, it would swallow the clicks on the link icon.
check("the job's click area is declared before its row, not over it",
      detail.index('objectName: "jobToggle"') < detail.index("id: header"))
check("the click travels to the host through the table's existing link path",
      "signal openUrl(string url)" in detail
      and "onOpenUrl: function(url) { root.openUrl(url) }" in table)


# Opening config.json hands the path to Omarchy's own editor launcher, so the
# person gets the terminal and editor they picked in Setup > Defaults. Omarchy
# 4.6 ships bin/omarchy-launch-editor; the name this used before,
# omarchy-launch-config-editor, is gone, and execDetached on a path that does
# not exist fails silently — the click simply did nothing.
service_src = (REPO / "Service.qml").read_text()
check("both names Omarchy has used are looked for",
      '"/usr/share/omarchy/bin/omarchy-launch-editor"' in service_src
      and '"/usr/share/omarchy/bin/omarchy-launch-config-editor"' in service_src)
check("...the one 4.6 ships is tried first",
      service_src.index('bin/omarchy-launch-editor"')
      < service_src.index('bin/omarchy-launch-config-editor"'))
check("...by asking whether the file is there, as the notify check does",
      '["/usr/bin/test", "-x", _launcherPaths[_launcherTried]]' in service_src)
check("...and nothing is opened until one is found",
      "if (!launcher) return" in panel)
check("the row is hidden when this machine has neither",
      'root.service.editorLauncher !== ""' in panel)
check("...and the path is shown instead, so the tab still says where to look",
      'objectName: "configPathFallback"' in panel
      and 'root.service.editorLauncher === ""' in panel
      and 'root.service.configPath : ""' in panel)
check("...with nothing to click, since there is nothing to open it with",
      "configPathFallback" in panel
      and "MouseArea" not in panel.split('objectName: "configPathFallback"')[1].split("\n                }\n                }")[0])
check("the path comes from the helper that owns it, not from input",
      "Quickshell.execDetached([launcher, root.service.configPath])" in panel
      and 'root.service._pluginDir + "/config.json"' not in panel)
# config.json must live outside the plugin folder: Omarchy watches that folder
# and reloads every plugin on any write inside it, so a toggle there would tear
# the shell's plugins down and build them again.
cfgpath_src = (SCRIPTS / "config_path.py").read_text()
check("the config file lives in the person's own config directory",
      'APP_ID = "io.github.heinsk.devops-monitor"' in cfgpath_src
      and 'os.environ.get("XDG_CONFIG_HOME"' in cfgpath_src
      and "os.path.isabs(base)" in cfgpath_src)
check("...and the panel is told the real path by that helper",
      "scripts/config_path.py" in service_src and "root.configPath =" in service_src)
for name in ("read_config.py", "write_config.py"):
    src = (SCRIPTS / name).read_text()
    check("%s no longer builds the path itself" % name,
          "from config_path import" in src
          and 'parent.parent / "config.json"' not in src, name)
check("...and goes as its own argument, so no shell re-reads it",
      "Quickshell.execDetached([launcher, " in panel)


# Where the files live. Service.qml reads its own folder as the plugin
# directory (scripts, config.json, assets all hang off it), so it stays at the
# root with the entry point and with Notifier, which the service builds.
root_qml = sorted(p.name for p in REPO.glob("*.qml"))
check("only the entry point and the service live at the root",
      root_qml == ["BarWidget.qml", "Notifier.qml", "Service.qml"], root_qml)
check("the views are in ui/", len(list(UI.glob("*.qml"))) > 20, len(list(UI.glob("*.qml"))))
check("the widget pulls the views in", 'import "ui"' in widget)
check("...and loads the panel from there", 'Qt.resolvedUrl("ui/Panel.qml")' in widget)
check("the manifest still points at the file at the root",
      json.loads((REPO / "manifest.json").read_text())["entryPoints"]["barWidget"] == "BarWidget.qml")
check("icons are still looked for in the plugin's own assets folder, not in ui/",
      '"../assets/"' in (UI / "ProviderIcon.qml").read_text())

# ── Kubernetes history (0.4.0) ────────────────────────────────────────────────
svc = (REPO / "Service.qml").read_text()
panel_src = (UI / "Panel.qml").read_text()
check("the history is on unless config.json says history.enabled = false",
      "h.enabled === false" in svc and "property bool historyEnabled: true" in svc)
check("--history is only sent when the history is on", 'if (root.historyEnabled) k8sArgs.push("--history")' in svc)
check("the switch goes through the same hardened config writer as the others",
      '"history", enabled === true' in svc)
check("Clear history only runs history_store.py clear", '"/scripts/history_store.py", "clear"' in svc)
check("Clear history asks for confirmation first",
      "historyCard.confirming = true" in panel_src and "root.service.clearHistory()" in panel_src
      and panel_src.index("historyCard.confirming = true") < panel_src.index("root.service.clearHistory()"))
check("history text is always drawn as plain text", "textFormat: Text.PlainText\n        text: root.errorText" in (UI / "HistoryStrip.qml").read_text())
check("the shipped config.json has no history key (it must not change between versions)",
      "history" not in json.loads((REPO / "config.json").read_text()))

# Reordering the provider cards: only the handle drags, the order is three provider
# names kept in the private state file, and nothing from QML reaches a command unchecked.
svc_src = (REPO / "Service.qml").read_text()
handle = (UI / "DragHandle.qml").read_text()
for name, obj in (("azureDevOps", "azureDragHandle"), ("kubernetes", "k8sDragHandle"), ("github", "githubDragHandle")):
    check("%s has its own drag handle, wired to its own name" % name,
          'objectName: "%s"' % obj in panel and 'providerStack.dragMoved("%s", dy)' % name in panel
          and 'providerStack.dragFinished("%s", sceneX)' % name in panel, name)
    check("%s card is placed by the stack, not by a Column" % name,
          'y: providerStack.yOf("%s") + providerStack.liftOf("%s")' % (name, name) in panel, name)
check("the handles are hidden when fewer than two providers are on",
      panel.count("visible: providerStack.shownCount >= 2") == 3)
check("only the handle drags: it is a MouseArea that keeps the press from the scrolling panel",
      "MouseArea {" in handle and "preventStealing: true" in handle and "DragHandler" not in handle)
check("Esc puts a dragged card back before it can close the panel",
      'if (providerStack.dragName !== "") providerStack.abortDrag(); else root.close()' in panel)
check("dropping saves through the service, and only inside the panel",
      "if (inside && root.service) root.service.setProviderOrder(next)" in panel)
check("the order reaches the script only after being cleaned to the three known names",
      "var next = _cleanOrder(list)" in svc_src and '"/scripts/state_store.py", "order"].concat(next)' in svc_src)
check("a late startup read cannot undo an order chosen meanwhile",
      "if (!root._orderChosen) root.providerOrder" in svc_src and "_orderChosen = true" in svc_src)
check("a failed save of the order is shown, in plain text",
      'objectName: "orderError"' in panel and "textFormat: Text.PlainText" in panel.split('objectName: "orderError"')[1][:200])
check("the order is not written to config.json", "write_config" not in svc_src.split("function setProviderOrder")[1].split("function ")[0])


# Hiding the history strip: per cluster, view only, never saved.
strip_src = (UI / "HistoryStrip.qml").read_text()
detail_src = (UI / "K8sClusterDetail.qml").read_text()
check("the history title is a button that only reports the click",
      'objectName: "historyTitleToggle"' in strip_src and "onClicked: root.hiddenToggled(!root.hidden)" in strip_src)
check("a hidden strip folds the chart, the axis and the collecting line away",
      "visible: root.hasData && !root.hidden" in strip_src and "visible: root.collecting && !root.hidden" in strip_src)
check("hiding the strip also drops the namespace mini-strips",
      "if (historyHidden) return \"\"" in detail_src)
check("which clusters are hidden is kept per cluster, in the panel, in memory",
      "property var historyHidden: ({})" in panel and "historyHidden: !!root.historyHidden[clusterBlock.stateKey]" in panel)
check("hiding never reaches the service, a script or a file",
      "service" not in panel.split("function setHistoryHidden")[1].split("function setK8sView")[0])

# The edit button: first thing after installing, so it comes first when nothing is on.
edit_src = (UI / "ConfigEditButton.qml").read_text()
check("the edit button only reports the click; opening is the panel's job",
      "signal clicked()" in edit_src and "execDetached" not in edit_src)
check("with nothing enabled the filled button comes first and the bottom one is hidden",
      'objectName: "openConfigFirst"' in panel and "filled: true" in panel
      and "!configTab.nothingEnabled" in panel and "visible: configTab.nothingEnabled" in panel)
check("both buttons open the file through the one safe launcher",
      panel.count("onClicked: keyCatcher.openConfigFile()") == 2)


# Saving config.json applies at once; the plugin's own writes do not trigger it.
service_src = (REPO / "Service.qml").read_text()
check("the config file is watched for changes, only as a signal to read it again",
      "watchChanges: true" in service_src and "preload: false" in service_src
      and "path: root.configPathOk ? root.configPath : \"\"" in service_src
      and "onFileChanged: configChangeDebounce.restart()" in service_src
      and "configWatch.text" not in service_src and "configWatch.data" not in service_src)
check("a change reads everything again after a short delay, except right after our own write",
      "root.toggling || Date.now() - root._ownWriteAt < 2000" in service_src
      and "root._ownWriteAt = Date.now()" in service_src and "root.refresh()" in service_src)


finish()
