import QtQuick
import QtQuick.Controls
import Quickshell
import qs.Commons
import qs.Ui

Panel {
    id: root
    moduleName: "io.github.heinsk.devops-monitor"
    manageIpc: false

    // Keep in sync with the "version" field in manifest.json on every release.
    readonly property string pluginVersion: "0.4.0"

    // Open / show-all state of each cluster's "Pods by namespace" section.
    // Kept here (not in the delegates) because the cluster list is rebuilt on
    // every refresh, which would otherwise collapse the section again.
    property var k8sView: ({})

    // Which pipeline / release / workflow rows are expanded (see RunTable.qml).
    // Kept here for the same reason: the lists are rebuilt on every refresh.
    property var detailOpen: ({})
    function toggleDetail(key) {
        var next = {}
        for (var k in detailOpen) next[k] = detailOpen[k]
        next[key] = !next[key]
        detailOpen = next
    }
    // Which jobs are open inside an expanded row (key -> true/false). Kept
    // here for the same reason, and left out of config.json like the rest of
    // this state. A job missing from the map follows JobDetail's default:
    // a failed job is open, the rest are closed.
    property var jobOpen: ({})
    function toggleJob(key, open) {
        var next = {}
        for (var k in jobOpen) next[k] = jobOpen[k]
        next[key] = open === true
        jobOpen = next
    }

    // Which provider cards are collapsed on the Status tab (name -> true).
    // Memory only, on purpose: saving it would rewrite config.json on every
    // click, and Omarchy reloads the plugin whenever a file in its folder changes.
    // Data keeps refreshing and alerts keep working while a card is collapsed.
    property var collapsed: ({})
    readonly property var providerNames: ["azureDevOps", "kubernetes", "github"]
    function toggleCollapsed(name) {
        if (providerNames.indexOf(name) < 0) return
        var next = {}
        for (var k in collapsed) next[k] = collapsed[k]
        next[name] = !next[name]
        collapsed = next
    }
    function setAllCollapsed(value) {
        var next = {}
        for (var i = 0; i < providerNames.length; i++) next[providerNames[i]] = !!value
        collapsed = next
    }
    // Which clusters have their history strip folded away (key -> true). Memory only,
    // like the collapsed cards: the strips start visible. The history keeps being recorded.
    property var historyHidden: ({})
    function setHistoryHidden(key, hidden) {
        var next = {}
        for (var k in historyHidden) next[k] = historyHidden[k]
        if (hidden) next[key] = true; else delete next[key]
        historyHidden = next
    }
    function setK8sView(key, open, all) {
        var next = {}
        for (var k in k8sView) next[k] = k8sView[k]
        next[key] = { open: !!open, all: !!open && !!all }
        k8sView = next
    }

    property var anchorItem: null
    property var hostWidget: null

    function open()  { root.controller.show() }
    function close() { root.controller.hide() }
    function switchPanel(direction) {
        if (root.bar && typeof root.bar.switchPanelFrom === "function")
            return root.bar.switchPanelFrom(root.hostWidget || root, direction)
        return false
    }

    // Handed over by BarWidget.injectPanel(), which owns the Service. It used
    // to be read as hostWidget.children[0]: the widget's first child is not
    // ours to count on, and the property being readonly made BarWidget's own
    // assignment fail.
    property var service: null

    KeyboardPanel {
        id: panel
        anchorItem: root.anchorItem
        owner: root.hostWidget || root
        bar: root.bar
        open: root.opened
        focusTarget: keyCatcher
        contentWidth: panel.fittedContentWidth(Style.space(640))
        contentHeight: panel.fittedContentHeight(Style.space(640))

        PanelKeyCatcher {
            id: keyCatcher
            anchors.fill: parent
            // Esc while a card is being dragged puts it back; otherwise it closes the panel.
            onCloseRequested: { if (providerStack.dragName !== "") providerStack.abortDrag(); else root.close() }
            onTabRequested: function(dir) { root.switchPanel(dir) }

            // Security: only open validated HTTPS Azure DevOps URLs. The script already
            // validates them (azure_devops.py); this is the second, UI-side check.
            function isTrustedAzureUrl(url) {
                if (typeof url !== "string" || url === "" || url.indexOf("https://") !== 0) return false
                if (/[\s\\\u0000-\u001f\u007f]/.test(url)) return false
                var allowed = ["dev.azure.com", "vsrm.dev.azure.com", "visualstudio.com"]
                // Authority = what is between "https://" and the first / ? or #. Any "@"
                // means user information ("https://dev.azure.com:443@evil.com/"): refuse it.
                var authority = url.substring(8).split(/[\/?#]/)[0]
                if (authority.indexOf("@") >= 0) return false
                var host = authority.split(":")[0].toLowerCase()
                for (var i = 0; i < allowed.length; i++) {
                    // exact host, or a real subdomain ("." + allowed host at the very end)
                    var suffix = "." + allowed[i]
                    if (host === allowed[i]
                            || (host.length > suffix.length && host.substring(host.length - suffix.length) === suffix))
                        return true
                }
                return false
            }

            function openAzureUrl(url) {
                if (isTrustedAzureUrl(url)) Qt.openUrlExternally(url)
            }

            // Security: only open validated HTTPS github.com URLs (the script
            // already drops anything else; this is the second, UI-side check).
            function isTrustedGithubUrl(url) {
                if (!url || typeof url !== "string") return false
                if (url.indexOf("https://github.com/") !== 0) return false
                if (/[\s\\\u0000-\u001f\u007f]/.test(url) || url.length > 300) return false
                return true
            }

            function openGithubUrl(url) {
                if (isTrustedGithubUrl(url)) Qt.openUrlExternally(url)
            }

            // Opens config.json in the person's own editor (see the "Open
            // config.json in terminal" row in the Configuration tab for how this
            // stays safe). Also used by the "empty" provider notices.
            function openConfigFile() {
                if (!root.service || !root.service.configPath) return
                var launcher = root.service.editorLauncher
                if (!launcher) return               // nothing on this machine to open it with
                Quickshell.execDetached([launcher, root.service.configPath])
            }

            // Builds the github.com page of a configured "owner/repo" entry, or
            // "" when the entry is not a plain, valid repository name. Same rule
            // as REPO_RE in github_actions.py, plus: a name made only of dots
            // ("." or "..") is never a repository and would alter the URL path.
            function githubRepoUrl(name) {
                if (typeof name !== "string") return ""
                if (!/^[A-Za-z0-9][A-Za-z0-9-]{0,38}\/[A-Za-z0-9._-]{1,100}$/.test(name)) return ""
                if (/^\.+$/.test(name.split("/")[1])) return ""
                return "https://github.com/" + name
            }

            Column {
                id: tabs
                width: parent.width
                spacing: 0

                // -- Header ----------------------------------------------------

                Item {
                    width: parent.width
                    height: headerTitle.implicitHeight + Style.space(4)

                    Row {
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Style.space(6)

                        Text {
                            // Same icon as the bar button (BarWidget.qml), same font family.
                            text: "󰓋"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: 18
                            anchors.verticalCenter: parent.verticalCenter
                        }

                        Text {
                            id: headerTitle
                            text: "DevOps Monitor"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: 18
                            font.bold: true
                            anchors.verticalCenter: parent.verticalCenter
                        }

                        Text {
                            textFormat: Text.PlainText
                            text: "v" + root.pluginVersion
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            opacity: 0.4
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }

                    // Refreshing indicator only — each provider has its own
                    // refresh icon (with last-updated time) on the Status tab.
                    Text {
                        textFormat: Text.PlainText
                        visible: !!root.service && root.service.refreshing
                        text: "Refreshing..."
                        color: root.barForeground
                        font.family: root.bar ? root.bar.fontFamily : Style.font.family
                        font.pixelSize: Style.font.caption
                        opacity: 0.5
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }

                // -- Tabs ------------------------------------------------------

                property int _tab: 0

                Row {
                    width: parent.width
                    spacing: Style.space(4)

                    Repeater {
                        model: ["Status", "Configuration", "About"]
                        delegate: Item {
                            width: (parent.width - Style.space(4) * 2) / 3
                            height: tabLabel.implicitHeight + Style.space(10)

                            readonly property bool active: parent.parent._tab === index

                            Rectangle {
                                anchors.fill: parent
                                color: active
                                    ? Qt.rgba(root.barForeground.r, root.barForeground.g, root.barForeground.b, 0.12)
                                    : "transparent"
                                border.color: Qt.rgba(root.barForeground.r, root.barForeground.g, root.barForeground.b, active ? 0.3 : 0.1)
                                border.width: 1
                                radius: 4
                            }

                            Text {
                                id: tabLabel
                                anchors.centerIn: parent
                                text: modelData
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.caption
                                font.bold: active
                                opacity: active ? 1.0 : 0.5
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: parent.parent.parent._tab = index
                            }
                        }
                    }
                }

                Item { width: 1; height: Style.space(8) }

                // -- Tab: Status (Azure DevOps pipelines + Kubernetes clusters) --

                ScrollView {
                    id: pipelineScroll
                    visible: parent._tab === 0
                    width: parent.width
                    // Fill what is left of the panel below the header and tabs
                    // (a fixed 420 left a gap on tall panels and overflowed on short ones).
                    height: keyCatcher.height > 0
                            ? Math.max(Style.space(160), keyCatcher.height - y - Style.space(4))
                            : Style.space(420)
                    clip: true
                    ScrollBar.vertical.policy: ScrollBar.AsNeeded
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    Column {
                        width: pipelineScroll.width
                        spacing: Style.space(8)

                        // Nothing enabled: the first thing anyone sees after
                        // installing. Say which tool each provider needs, since
                        // none is installed for them, and offer the one step.
                        SectionCard {
                            objectName: "noProviders"
                            visible: !!root.service
                                && root.service.azureDevOps.status === "disabled"
                                && root.service.kubernetes.status === "disabled"
                                && root.service.github.status === "disabled"
                            tint: root.barForeground
                            spacing: Style.space(12)

                            Column {
                                width: parent.width
                                spacing: Style.space(6)

                                Text {
                                    text: "NOTHING TO WATCH YET"
                                    textFormat: Text.PlainText
                                    color: root.barForeground
                                    opacity: 0.55
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.caption
                                    font.letterSpacing: 1.2
                                }
                                Text {
                                    text: "Turn on a provider whose command-line tool you already have. "
                                        + "Each one reads the session you are signed in with; the plugin "
                                        + "stores no credentials."
                                    textFormat: Text.PlainText
                                    color: root.barForeground
                                    opacity: 0.8
                                    width: parent.width
                                    wrapMode: Text.WordWrap
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.body
                                }
                            }

                            Column {
                                width: parent.width
                                spacing: Style.space(7)

                                Repeater {
                                    model: [
                                        { name: "Azure DevOps", icon: "azure-devops", glyph: "\u25B6",
                                          colour: "#0078d4", need: "needs az with the azure-devops extension" },
                                        { name: "Kubernetes", icon: "kubernetes", glyph: "\u25C8",
                                          colour: "#326ce5", need: "needs kubectl and a kubeconfig" },
                                        { name: "GitHub Actions", icon: "github", glyph: "\u25C6",
                                          colour: "#e6e8ee", need: "needs gh, already signed in" }
                                    ]
                                    delegate: Row {
                                        width: parent.width
                                        spacing: Style.space(10)

                                        ProviderIcon {
                                            iconName: modelData.icon
                                            glyph: modelData.glyph
                                            fallbackColor: modelData.colour
                                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                            anchors.verticalCenter: parent.verticalCenter
                                        }
                                        Text {
                                            text: modelData.name
                                            textFormat: Text.PlainText
                                            color: root.barForeground
                                            width: Style.space(130)
                                            elide: Text.ElideRight
                                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                            font.pixelSize: Style.font.body
                                            anchors.verticalCenter: parent.verticalCenter
                                        }
                                        Text {
                                            objectName: "providerNeed"
                                            text: modelData.need
                                            textFormat: Text.PlainText
                                            color: root.barForeground
                                            opacity: 0.6
                                            width: parent.width - Style.space(16) - Style.space(130)
                                                   - Style.space(10) * 2
                                            elide: Text.ElideRight
                                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                            font.pixelSize: Style.font.caption
                                            anchors.verticalCenter: parent.verticalCenter
                                        }
                                    }
                                }
                            }

                            Row {
                                width: parent.width
                                spacing: Style.space(12)

                                Rectangle {
                                    id: toConfig
                                    objectName: "openConfigTab"
                                    width: toConfigText.implicitWidth + Style.space(24)
                                    height: toConfigText.implicitHeight + Style.space(14)
                                    radius: Style.space(6)
                                    color: Qt.rgba(root.barForeground.r, root.barForeground.g,
                                                   root.barForeground.b, toConfigArea.containsMouse ? 0.22 : 0.12)
                                    anchors.verticalCenter: parent.verticalCenter

                                    Text {
                                        id: toConfigText
                                        anchors.centerIn: parent
                                        text: "Open the Configuration tab"
                                        textFormat: Text.PlainText
                                        color: root.barForeground
                                        font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                        font.pixelSize: Style.font.caption
                                    }
                                    MouseArea {
                                        id: toConfigArea
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: tabs._tab = 1
                                    }
                                }
                                Text {
                                    text: "or set providers in config.json"
                                    textFormat: Text.PlainText
                                    color: root.barForeground
                                    opacity: 0.45
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.caption
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }
                        }

                        // Collapse / expand every card at once. Shown only when two
                        // or more providers are on (with one, its own header is enough).
                        CollapseAllBar {
                            width: parent.width
                            visible: !!root.service
                                && ((root.service.azureDevOps.status !== "disabled" ? 1 : 0)
                                  + (root.service.kubernetes.status !== "disabled" ? 1 : 0)
                                  + (root.service.github.status !== "disabled" ? 1 : 0)) >= 2
                            textColor: root.barForeground
                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                            onCollapseAll: root.setAllCollapsed(true)
                            onExpandAll: root.setAllCollapsed(false)
                        }

                        // The three provider cards, in the order the person chose. Dragging a card
                        // by its handle (DragHandle) moves it; the order is saved by the Service in
                        // the private state file. A Column cannot reorder its children, so each card
                        // is placed by hand: its y is the height of the visible cards before it.
                        // While a card is dragged it keeps its slot (shown as a dashed outline) and
                        // follows the pointer; the others stay still until it is dropped.
                        Item {
                            id: providerStack
                            objectName: "providerStack"
                            width: parent.width
                            visible: shownCount > 0
                            height: stackHeight()

                            readonly property real gap: Style.space(8)
                            readonly property var order: root.service ? root.service.providerOrder
                                                                      : ["azureDevOps", "kubernetes", "github"]
                            readonly property int shownCount: (shown("azureDevOps") ? 1 : 0)
                                                            + (shown("kubernetes") ? 1 : 0)
                                                            + (shown("github") ? 1 : 0)
                            readonly property color accent: "#4a90d9"
                            property string dragName: ""      // the card being dragged, "" when none
                            property real dragDy: 0           // how far it is from its slot
                            property bool ignoring: false     // after Esc: ignore the rest of that press

                            function shown(name) {
                                return !!root.service && !!root.service[name] && root.service[name].status !== "disabled"
                            }
                            function card(name) {
                                return name === "azureDevOps" ? azureCard : (name === "kubernetes" ? k8sCard : githubCard)
                            }
                            function yOf(name) {
                                var y = 0
                                for (var i = 0; i < order.length; i++) {
                                    if (order[i] === name) return y
                                    if (shown(order[i])) y += card(order[i]).height + gap
                                }
                                return y
                            }
                            function stackHeight() {
                                var h = 0, n = 0
                                for (var i = 0; i < order.length; i++)
                                    if (shown(order[i])) { h += card(order[i]).height; n++ }
                                return h + gap * Math.max(0, n - 1)
                            }
                            function liftOf(name) { return dragName === name ? dragDy : 0 }
                            // The other cards fade while one is dragged, so the lifted card stays readable over them.
                            function dimOf(name) { return dragName === "" || dragName === name ? 1 : 0.3 }

                            // The visible cards other than the one being dragged, top to bottom.
                            function others() {
                                var out = []
                                for (var i = 0; i < order.length; i++)
                                    if (order[i] !== dragName && shown(order[i])) out.push(order[i])
                                return out
                            }
                            // How many of the other cards the dragged one has passed: it passes a card
                            // when its leading edge (bottom going down, top going up) crosses that card's
                            // middle. With no movement this is the card's own place, so nothing changes.
                            function targetIndex() {
                                var top = yOf(dragName) + dragDy
                                var edge = dragDy > 0 ? top + card(dragName).height : top
                                var list = others(), n = 0
                                for (var i = 0; i < list.length; i++)
                                    if (yOf(list[i]) + card(list[i]).height / 2 < edge) n++
                                return n
                            }
                            // The order if the card were dropped now. Hidden (disabled) providers keep their place.
                            function dropOrder() {
                                var list = others(), t = targetIndex(), out = [], placed = false
                                var before = t < list.length ? list[t] : ""
                                var last = list.length > 0 ? list[list.length - 1] : ""
                                for (var i = 0; i < order.length; i++) {
                                    var name = order[i]
                                    if (name === dragName) continue
                                    if (name === before) { out.push(dragName); placed = true }
                                    out.push(name)
                                    if (before === "" && name === last) { out.push(dragName); placed = true }
                                }
                                if (!placed) out.push(dragName)
                                return out
                            }
                            function dropLineY() {
                                var list = others(), t = targetIndex()
                                if (list.length === 0) return 0
                                if (t < list.length) return Math.max(0, yOf(list[t]) - gap / 2 - 1)
                                var lastName = list[list.length - 1]
                                return yOf(lastName) + card(lastName).height + gap / 2 - 1
                            }

                            function dragMoved(name, dy) {
                                if (ignoring || !shown(name)) return
                                if (dragName === "") {
                                    if (Math.abs(dy) < Style.space(4)) return    // a click is not a drag
                                    dragName = name
                                }
                                if (dragName !== name) return
                                var low = -yOf(name)
                                var high = stackHeight() - card(name).height - yOf(name)
                                dragDy = Math.max(low, Math.min(high, dy))
                            }
                            // Dropped: save the new order, unless the pointer left the panel sideways.
                            function dragFinished(name, sceneX) {
                                var wasIgnoring = ignoring
                                ignoring = false
                                if (wasIgnoring || dragName !== name) { cancelDrag(); return }
                                var x = mapFromItem(null, sceneX, 0).x
                                var inside = x >= -gap && x <= width + gap
                                var next = dropOrder()
                                cancelDrag()
                                if (inside && root.service) root.service.setProviderOrder(next)
                            }
                            function cancelDrag() { dragName = ""; dragDy = 0 }
                            // Esc while dragging: put the card back and ignore the rest of that press.
                            function abortDrag() { if (dragName !== "") { ignoring = true; cancelDrag() } }

                        // Azure DevOps card (label + refresh, banner, projects)
                        SectionCard {
                            id: azureCard
                            objectName: "azureCard"
                            tint: root.barForeground
                            spacing: Style.space(4)
                            visible: providerStack.shown("azureDevOps")
                            y: providerStack.yOf("azureDevOps") + providerStack.liftOf("azureDevOps")
                            z: providerStack.dragName === "azureDevOps" ? 10 : 0
                            opacity: providerStack.dimOf("azureDevOps")

                        // Azure DevOps label + per-provider refresh
                        Item {
                            width: parent.width
                            height: azureLabelRow.implicitHeight

                        // Click anywhere on the header (not on its controls) to collapse / expand.
                        MouseArea {
                            objectName: "azureHeaderToggle"
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.toggleCollapsed("azureDevOps")
                        }

                        Row {
                            id: azureLabelRow
                            spacing: Style.space(8)

                            DragHandle {
                                objectName: "azureDragHandle"
                                visible: providerStack.shownCount >= 2
                                tint: root.barForeground
                                anchors.verticalCenter: parent.verticalCenter
                                onMoved: function(dy) { providerStack.dragMoved("azureDevOps", dy) }
                                onFinished: function(dy, sceneX) { providerStack.dragFinished("azureDevOps", sceneX) }
                                onCancelled: providerStack.cancelDrag()
                            }

                            CollapseChevron {
                                open: !root.collapsed.azureDevOps
                                tint: root.barForeground
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            ProviderIcon {
                                iconName: "azure-devops"
                                glyph: "\u25B6"  // ▶ pipelines
                                fallbackColor: "#0078d4"
                                fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            Text {
                                text: "Azure DevOps"
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                font.bold: true
                                opacity: 0.6
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }

                        // One-line summary, only while the card is collapsed
                        ProviderSummary {
                            objectName: "azureSummary"
                            visible: !!root.collapsed.azureDevOps
                            anchors.left: azureLabelRow.right
                            anchors.leftMargin: Style.space(12)
                            anchors.right: azureSilence.left
                            anchors.rightMargin: Style.space(10)
                            anchors.verticalCenter: parent.verticalCenter
                            kind: "azure"
                            providerData: root.service ? root.service.azureDevOps : null
                            textColor: root.barForeground
                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                        }

                        SilenceControl {
                            id: azureSilence
                            anchors.right: azureRefresh.left
                            anchors.rightMargin: Style.space(10)
                            anchors.verticalCenter: parent.verticalCenter
                            service: root.service
                            provider: "azureDevOps"
                            textColor: root.barForeground
                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                        }

                        ProviderRefreshButton {
                            id: azureRefresh
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            refreshing: !!root.service && root.service.azureRefreshing
                            lastUpdated: root.service ? root.service.azureLastUpdated : ""
                            textColor: root.barForeground
                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                            onClicked: if (root.service) root.service.refreshProvider("azureDevOps")
                        }
                        }

                        // Notice / error card — generic component, shared with
                        // Kubernetes, GitHub and any future provider (see
                        // ProviderNotice.qml).
                        ProviderNotice {
                            visible: !root.collapsed.azureDevOps && (_plain || _notice !== null)
                            width: parent.width
                            providerData: root.service ? root.service.azureDevOps : null
                            textColor: root.barForeground
                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                            onOpenConfigRequested: keyCatcher.openConfigFile()
                        }

                        Repeater {
                            model: root.service ? (root.service.azureDevOps.targets || []) : []

                            delegate: Column {
                                visible: !root.collapsed.azureDevOps
                                width: parent.width
                                spacing: Style.space(4)

                                // Project name
                                Text {
                                    textFormat: Text.PlainText
                                    text: modelData.project || ""
                                    color: root.barForeground
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.body
                                    font.bold: true
                                    opacity: 0.8
                                    leftPadding: Style.space(8)
                                }

                                // Pipelines and releases: one table each (RunTable.qml). The
                                // Link column has Copy URL and Open link; a row with details
                                // can be expanded to show its jobs, tasks and errors.
                                RunTable {
                                    width: parent.width
                                    title: "PIPELINES"
                                    kind: "pipeline"
                                    scope: "az|" + (modelData.organization || "") + "|" + (modelData.project || "")
                                    org: modelData.organization || ""
                                    project: modelData.project || ""
                                    items: modelData.pipelineList || []
                                    details: root.service ? root.service.jobDetails : ({})
                                    openKeys: root.detailOpen
                                    openJobs: root.jobOpen
                                    isTrusted: keyCatcher.isTrustedAzureUrl
                                    textColor: root.barForeground
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                    onOpenUrl: function(url) { keyCatcher.openAzureUrl(url) }
                                    onToggleDetail: function(key) { root.toggleDetail(key) }
                                    onDetailRequested: function(key, spec, force) {
                                        if (root.service) root.service.loadJobDetail(key, spec, force)
                                    }
                                    onDetailCancelled: function(key) {
                                        if (root.service) root.service.cancelJobDetail(key)
                                    }
                                    onToggleJob: function(key, open) { root.toggleJob(key, open) }
                                }

                                RunTable {
                                    width: parent.width
                                    visible: (modelData.releaseList || []).length > 0
                                    title: "RELEASES"
                                    kind: "release"
                                    scope: "az|" + (modelData.organization || "") + "|" + (modelData.project || "")
                                    items: modelData.releaseList || []
                                    openKeys: root.detailOpen
                                    openJobs: root.jobOpen
                                    isTrusted: keyCatcher.isTrustedAzureUrl
                                    textColor: root.barForeground
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                    onOpenUrl: function(url) { keyCatcher.openAzureUrl(url) }
                                    onToggleDetail: function(key) { root.toggleDetail(key) }
                                    onToggleJob: function(key, open) { root.toggleJob(key, open) }
                                }
                            }
                        }
                        }

                        // Kubernetes card (label + refresh, banner, clusters)
                        SectionCard {
                            id: k8sCard
                            objectName: "k8sCard"
                            tint: root.barForeground
                            visible: providerStack.shown("kubernetes")
                            spacing: Style.space(4)
                            y: providerStack.yOf("kubernetes") + providerStack.liftOf("kubernetes")
                            z: providerStack.dragName === "kubernetes" ? 10 : 0
                            opacity: providerStack.dimOf("kubernetes")

                            Item {
                                width: parent.width
                                height: k8sLabelRow.implicitHeight

                            // Click anywhere on the header (not on its controls) to collapse / expand.
                            MouseArea {
                                objectName: "k8sHeaderToggle"
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.toggleCollapsed("kubernetes")
                            }

                            Row {
                                id: k8sLabelRow
                                spacing: Style.space(8)

                                DragHandle {
                                    objectName: "k8sDragHandle"
                                    visible: providerStack.shownCount >= 2
                                    tint: root.barForeground
                                    anchors.verticalCenter: parent.verticalCenter
                                    onMoved: function(dy) { providerStack.dragMoved("kubernetes", dy) }
                                    onFinished: function(dy, sceneX) { providerStack.dragFinished("kubernetes", sceneX) }
                                    onCancelled: providerStack.cancelDrag()
                                }

                                CollapseChevron {
                                    open: !root.collapsed.kubernetes
                                    tint: root.barForeground
                                    anchors.verticalCenter: parent.verticalCenter
                                }

                                ProviderIcon {
                                    iconName: "kubernetes"
                                    glyph: "\u25C8"  // ◈ cluster
                                    fallbackColor: "#326ce5"
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                    anchors.verticalCenter: parent.verticalCenter
                                }

                                Text {
                                    text: "Kubernetes"
                                    color: root.barForeground
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.body
                                    font.bold: true
                                    opacity: 0.6
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }

                            // One-line summary, only while the card is collapsed
                            ProviderSummary {
                                objectName: "k8sSummary"
                                visible: !!root.collapsed.kubernetes
                                anchors.left: k8sLabelRow.right
                                anchors.leftMargin: Style.space(12)
                                anchors.right: k8sSilence.left
                                anchors.rightMargin: Style.space(10)
                                anchors.verticalCenter: k8sLabelRow.verticalCenter
                                kind: "kubernetes"
                                providerData: root.service ? root.service.kubernetes : null
                                textColor: root.barForeground
                                fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                            }

                            SilenceControl {
                                id: k8sSilence
                                anchors.right: k8sRefresh.left
                                anchors.rightMargin: Style.space(10)
                                anchors.verticalCenter: k8sRefresh.verticalCenter
                                service: root.service
                                provider: "kubernetes"
                                textColor: root.barForeground
                                fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                            }

                            ProviderRefreshButton {
                                id: k8sRefresh
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                refreshing: !!root.service && root.service.kubernetesRefreshing
                                lastUpdated: root.service ? root.service.kubernetesLastUpdated : ""
                                textColor: root.barForeground
                                fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                onClicked: if (root.service) root.service.refreshProvider("kubernetes")
                            }
                            }

                            // Notice / error card — shown when the provider itself
                            // failed (kubectl missing, no auth, bad context).
                            // Generic component, shared with any other
                            // provider (see ProviderNotice.qml).
                            ProviderNotice {
                                visible: !root.collapsed.kubernetes && (_plain || _notice !== null)
                                width: parent.width
                                providerData: root.service ? root.service.kubernetes : null
                                textColor: root.barForeground
                                fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                onOpenConfigRequested: keyCatcher.openConfigFile()
                            }

                            // Column headers — same style as the Azure DevOps
                            // pipeline/release tables above.
                            Row {
                                visible: !root.collapsed.kubernetes
                                         && (root.service && (root.service.kubernetes.clusters || []).length > 0)
                                leftPadding: Style.space(16)
                                width: parent.width - Style.space(16)
                                spacing: 0
                                Text { text: "Cluster";     width: parent.width * 0.28; color: root.barForeground; font.family: root.bar ? root.bar.fontFamily : Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; opacity: 0.4 }
                                Text { text: "Status";      width: parent.width * 0.20; color: root.barForeground; font.family: root.bar ? root.bar.fontFamily : Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; opacity: 0.4 }
                                Text { text: "Nodes";       width: parent.width * 0.17; color: root.barForeground; font.family: root.bar ? root.bar.fontFamily : Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; opacity: 0.4 }
                                Text { text: "Pods";        width: parent.width * 0.17; color: root.barForeground; font.family: root.bar ? root.bar.fontFamily : Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; opacity: 0.4 }
                                Text { text: "Deployments"; width: parent.width * 0.18; color: root.barForeground; font.family: root.bar ? root.bar.fontFamily : Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; opacity: 0.4 }
                            }

                            Repeater {
                                model: root.service ? (root.service.kubernetes.clusters || []) : []

                                delegate: Column {
                                    id: clusterBlock
                                    visible: !root.collapsed.kubernetes
                                    width: parent.width - Style.space(16)
                                    x: Style.space(16)
                                    spacing: Style.space(2)
                                    readonly property string stateKey: "c:" + (modelData.name || "")

                                    Row {
                                        width: parent.width
                                        spacing: 0

                                        Text {
                                            textFormat: Text.PlainText
                                            text: modelData.name || ""
                                            width: parent.width * 0.28
                                            color: root.barForeground
                                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                            font.pixelSize: Style.font.body
                                            font.bold: true
                                            opacity: 0.85
                                            elide: Text.ElideRight
                                        }
                                        StatusBadge {
                                            width: parent.width * 0.20
                                            status: modelData.status || "unknown"
                                            label: modelData.status === "healthy" ? "Healthy" : modelData.status === "warning" ? "Warning" : modelData.status === "offline" ? "Offline" : "Unknown"
                                            textColor: root.barForeground
                                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                        }
                                        Text {
                                            textFormat: Text.PlainText
                                            width: parent.width * 0.17
                                            text: {
                                                var n = modelData.nodes || {}
                                                return (n.ready !== undefined ? n.ready : "—") + "/" + (n.total !== undefined ? n.total : "—")
                                            }
                                            color: root.barForeground
                                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                            font.pixelSize: Style.font.body
                                            opacity: 0.8
                                        }
                                        Text {
                                            textFormat: Text.PlainText
                                            width: parent.width * 0.17
                                            text: {
                                                var p = modelData.pods || {}
                                                return (p.ready !== undefined ? p.ready : "—") + "/" + (p.total !== undefined ? p.total : "—")
                                            }
                                            color: root.barForeground
                                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                            font.pixelSize: Style.font.body
                                            opacity: 0.8
                                        }
                                        Text {
                                            textFormat: Text.PlainText
                                            width: parent.width * 0.18
                                            text: {
                                                var d = modelData.deployments || {}
                                                return (d.ready !== undefined ? d.ready : "—") + "/" + (d.total !== undefined ? d.total : "—")
                                            }
                                            color: root.barForeground
                                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                            font.pixelSize: Style.font.body
                                            opacity: 0.8
                                        }
                                    }

                                    K8sClusterDetail {
                                        width: parent.width
                                        cluster: modelData
                                        textColor: root.barForeground
                                        fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                        expanded: !!(root.k8sView[clusterBlock.stateKey] && root.k8sView[clusterBlock.stateKey].open)
                                        showAll: !!(root.k8sView[clusterBlock.stateKey] && root.k8sView[clusterBlock.stateKey].all)
                                        historyHidden: !!root.historyHidden[clusterBlock.stateKey]
                                        onHistoryHiddenToggled: function(hidden) { root.setHistoryHidden(clusterBlock.stateKey, hidden) }
                                        onExpandedToggled: function(open) { root.setK8sView(clusterBlock.stateKey, open, false) }
                                        onShowAllToggled: function(all) { root.setK8sView(clusterBlock.stateKey, true, all) }
                                    }
                                }
                            }
                        }

                        // GitHub Actions card (label + refresh, banner, repositories)
                        SectionCard {
                            id: githubCard
                            objectName: "githubCard"
                            tint: root.barForeground
                            visible: providerStack.shown("github")
                            spacing: Style.space(4)
                            y: providerStack.yOf("github") + providerStack.liftOf("github")
                            z: providerStack.dragName === "github" ? 10 : 0
                            opacity: providerStack.dimOf("github")

                            Item {
                                width: parent.width
                                height: githubLabelRow.implicitHeight

                                // Click anywhere on the header (not on its controls) to collapse / expand.
                                MouseArea {
                                    objectName: "githubHeaderToggle"
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.toggleCollapsed("github")
                                }

                                Row {
                                    id: githubLabelRow
                                    spacing: Style.space(8)

                                    DragHandle {
                                        objectName: "githubDragHandle"
                                        visible: providerStack.shownCount >= 2
                                        tint: root.barForeground
                                        anchors.verticalCenter: parent.verticalCenter
                                        onMoved: function(dy) { providerStack.dragMoved("github", dy) }
                                        onFinished: function(dy, sceneX) { providerStack.dragFinished("github", sceneX) }
                                        onCancelled: providerStack.cancelDrag()
                                    }

                                    CollapseChevron {
                                        open: !root.collapsed.github
                                        tint: root.barForeground
                                        anchors.verticalCenter: parent.verticalCenter
                                    }

                                    ProviderIcon {
                                        iconName: "github"
                                        glyph: "\u25C6"  // ◆ repositories
                                        fallbackColor: "#a371f7"
                                        fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                        anchors.verticalCenter: parent.verticalCenter
                                    }

                                    Text {
                                        text: "GitHub Actions"
                                        color: root.barForeground
                                        font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                        font.pixelSize: Style.font.body
                                        font.bold: true
                                        opacity: 0.6
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                }

                                // One-line summary, only while the card is collapsed
                                ProviderSummary {
                                    objectName: "githubSummary"
                                    visible: !!root.collapsed.github
                                    anchors.left: githubLabelRow.right
                                    anchors.leftMargin: Style.space(12)
                                    anchors.right: githubSilence.left
                                    anchors.rightMargin: Style.space(10)
                                    anchors.verticalCenter: parent.verticalCenter
                                    kind: "github"
                                    providerData: root.service ? root.service.github : null
                                    textColor: root.barForeground
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                }

                                SilenceControl {
                                    id: githubSilence
                                    anchors.right: githubRefresh.left
                                    anchors.rightMargin: Style.space(10)
                                    anchors.verticalCenter: parent.verticalCenter
                                    service: root.service
                                    provider: "github"
                                    textColor: root.barForeground
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                }

                                ProviderRefreshButton {
                                    id: githubRefresh
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    refreshing: !!root.service && root.service.githubRefreshing
                                    lastUpdated: root.service ? root.service.githubLastUpdated : ""
                                    textColor: root.barForeground
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                    onClicked: if (root.service) root.service.refreshProvider("github")
                                }
                            }

                            ProviderNotice {
                                visible: !root.collapsed.github && (_plain || _notice !== null)
                                width: parent.width
                                providerData: root.service ? root.service.github : null
                                textColor: root.barForeground
                                fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                onOpenConfigRequested: keyCatcher.openConfigFile()
                            }

                            Repeater {
                                model: root.service ? (root.service.github.repos || []) : []
                                delegate: WorkflowTable {
                                    visible: !root.collapsed.github
                                    width: parent.width
                                    repoData: modelData
                                    details: root.service ? root.service.jobDetails : ({})
                                    openKeys: root.detailOpen
                                    openJobs: root.jobOpen
                                    isTrusted: keyCatcher.isTrustedGithubUrl
                                    textColor: root.barForeground
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                    onOpenUrl: function(url) { keyCatcher.openGithubUrl(url) }
                                    onToggleDetail: function(key) { root.toggleDetail(key) }
                                    onDetailRequested: function(key, spec, force) {
                                        if (root.service) root.service.loadJobDetail(key, spec, force)
                                    }
                                    onDetailCancelled: function(key) {
                                        if (root.service) root.service.cancelJobDetail(key)
                                    }
                                    onToggleJob: function(key, open) { root.toggleJob(key, open) }
                                }
                            }
                        }

                        // Where the lifted card was, and where it would land
                        DropSlot {
                            visible: providerStack.dragName !== ""
                            x: 0
                            y: providerStack.dragName !== "" ? providerStack.yOf(providerStack.dragName) : 0
                            width: providerStack.width
                            height: providerStack.dragName !== "" ? providerStack.card(providerStack.dragName).height : 0
                            tint: root.barForeground
                        }
                        Rectangle {
                            objectName: "dropLine"
                            visible: providerStack.dragName !== ""
                                && providerStack.dropOrder().join() !== providerStack.order.join()
                            x: 0
                            y: providerStack.dragName !== "" ? providerStack.dropLineY() : 0
                            width: providerStack.width
                            height: 2
                            radius: 1
                            color: providerStack.accent
                            z: 12
                        }
                        Rectangle {
                            objectName: "liftedFrame"
                            visible: providerStack.dragName !== ""
                            x: 0
                            y: providerStack.dragName !== "" ? providerStack.card(providerStack.dragName).y : 0
                            width: providerStack.width
                            height: providerStack.dragName !== "" ? providerStack.card(providerStack.dragName).height : 0
                            radius: Style.space(6)
                            color: "transparent"
                            border.width: 2
                            border.color: providerStack.accent
                            z: 11
                        }
                        }

                        // The order could not be saved: it still applies until the shell restarts.
                        Text {
                            objectName: "orderError"
                            textFormat: Text.PlainText
                            visible: !!root.service && root.service.orderError !== ""
                            width: parent.width
                            wrapMode: Text.WordWrap
                            text: "The card order could not be saved (it lasts until the shell restarts): "
                                  + (root.service ? root.service.orderError : "")
                            color: "#e05050"
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                        }
                    }
                }

                // -- Tab: Configuration ----------------------------------------
                // Wrapped in a ScrollView (same as Status) so content
                // that grows taller than the panel — like an expanded
                // "View config.json" — scrolls and clips instead of
                // overflowing past the panel's edges.

                ScrollView {
                    id: configScroll
                    visible: parent._tab === 1
                    width: parent.width
                    height: keyCatcher.height > 0
                            ? Math.max(Style.space(160), keyCatcher.height - y - Style.space(4))
                            : Style.space(420)
                    clip: true
                    ScrollBar.vertical.policy: ScrollBar.AsNeeded
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                Column {
                    id: configTab
                    width: configScroll.width
                    spacing: Style.space(12)

                    readonly property var cfg: root.service ? (root.service._config || {}) : {}
                    readonly property var providers: configTab.cfg.providers || {}
                    readonly property var targets: (configTab.cfg.azureDevOps && configTab.cfg.azureDevOps.targets) || []
                    // Effective per-provider refresh interval — same rule as
                    // Service.qml (_intervalMs): default 60 s, clamped to 30..3600.
                    function effectiveSecs(v) {
                        if (typeof v !== "number" || !isFinite(v)) return 60
                        return Math.min(3600, Math.max(30, Math.round(v)))
                    }
                    readonly property int azureRefreshSecs: effectiveSecs(configTab.cfg.refresh ? configTab.cfg.refresh.azureDevOps : undefined)
                    readonly property int k8sRefreshSecs: effectiveSecs(configTab.cfg.refresh ? configTab.cfg.refresh.kubernetes : undefined)
                    readonly property int ghRefreshSecs: effectiveSecs(configTab.cfg.refresh ? configTab.cfg.refresh.github : undefined)
                    readonly property bool mockMode: !!(configTab.cfg.development && configTab.cfg.development.mockData)
                    readonly property bool azureEnabled: !!configTab.providers.azureDevOps
                    readonly property bool k8sEnabled: !!configTab.providers.kubernetes
                    readonly property bool ghEnabled: !!configTab.providers.github
                    readonly property bool nothingEnabled: !configTab.azureEnabled
                        && !configTab.k8sEnabled && !configTab.ghEnabled
                    readonly property var ghRepos: (configTab.cfg.github && Array.isArray(configTab.cfg.github.repos)) ? configTab.cfg.github.repos : []
                    readonly property var k8sConfig: configTab.cfg.kubernetes || {}
                    readonly property var k8sContexts: k8sConfig.contexts || []
                    readonly property bool k8sAllContexts: !!k8sConfig.allContexts
                    readonly property var k8sNamespaces: Array.isArray(k8sConfig.namespaces) ? k8sConfig.namespaces : []
                    readonly property var k8sExcluded: Array.isArray(k8sConfig.excludeNamespaces) ? k8sConfig.excludeNamespaces : []

                    // Config read error/rejection banner
                    Row {
                        visible: root.service && root.service.configError !== ""
                        width: parent.width
                        spacing: Style.space(8)
                        leftPadding: Style.space(8)

                        Text {
                            text: "⚠"
                            color: "#e05050"
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.body
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            textFormat: Text.PlainText
                            text: root.service ? root.service.configError : ""
                            color: "#e05050"
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.body
                            width: parent.width - Style.space(32)
                            wrapMode: Text.WordWrap
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }

                    // Mock data: nothing on the Status tab is live while this is
                    // on, so it is said first, before anything it applies to.
                    SectionCard {
                        objectName: "mockBanner"
                        visible: configTab.mockMode
                        tint: "#f0c040"
                        spacing: Style.space(4)

                        Row {
                            width: parent.width
                            spacing: Style.space(8)

                            Text {
                                text: "⚠"
                                textFormat: Text.PlainText
                                color: "#f0c040"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                text: "DEMO MODE — MOCK DATA"
                                textFormat: Text.PlainText
                                color: "#f0c040"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.caption
                                font.bold: true
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }

                        Text {
                            text: "Every provider answers from mock/*.json. Nothing shown is live. "
                                + "Set development.mockData to false in config.json to go back."
                            textFormat: Text.PlainText
                            color: root.barForeground
                            opacity: 0.8
                            width: parent.width
                            wrapMode: Text.WordWrap
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.body
                        }
                    }

                    // Nothing enabled yet (the first visit after installing):
                    // the file is the way in, so its button comes first and
                    // says what to do. Once one provider is on, the same
                    // button sits at the end of the tab instead.
                    SectionCard {
                        objectName: "firstEditConfig"
                        visible: configTab.nothingEnabled
                        tint: root.barForeground
                        spacing: Style.space(10)

                        Text {
                            text: "No provider is active yet. Turn one on below, or edit the "
                                + "file to add your project, cluster or repositories."
                            textFormat: Text.PlainText
                            color: root.barForeground
                            opacity: 0.8
                            width: parent.width
                            wrapMode: Text.WordWrap
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.body
                        }
                        ConfigEditButton {
                            objectName: "openConfigFirst"
                            visible: !!root.service && root.service.editorLauncher !== ""
                                     && root.service.configPath !== ""
                            filled: true
                            textColor: root.barForeground
                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                            onClicked: keyCatcher.openConfigFile()
                        }
                    }

                    // Providers
                    SectionCard {
                        tint: root.barForeground
                        spacing: Style.space(6)

                        Text {
                            text: "PROVIDERS"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            opacity: 0.4
                        }

                        Row {
                            width: parent.width
                            spacing: Style.space(10)
                            leftPadding: Style.space(8)
                            Text {
                                text: configTab.azureEnabled ? "●" : "○"
                                color: configTab.azureEnabled ? "#4ec94e" : "#585b70"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                text: "Azure DevOps"
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: configTab.azureEnabled ? 1.0 : 0.4
                                anchors.verticalCenter: parent.verticalCenter
                                width: Style.space(120)
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: configTab.azureEnabled ? "Active" : "Disabled"
                                color: configTab.azureEnabled ? "#4ec94e" : "#585b70"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.caption
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            ProviderToggle {
                                anchors.verticalCenter: parent.verticalCenter
                                checked: configTab.azureEnabled
                                busy: !root.service || root.service.toggling || root.service.azureRefreshing
                                onToggled: function(v) { root.service.setProviderEnabled("azureDevOps", v) }
                            }
                        }

                        Row {
                            width: parent.width
                            spacing: Style.space(10)
                            leftPadding: Style.space(8)
                            Text {
                                text: configTab.k8sEnabled ? "●" : "○"
                                color: configTab.k8sEnabled ? "#4ec94e" : "#585b70"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                text: "Kubernetes"
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: configTab.k8sEnabled ? 1.0 : 0.4
                                anchors.verticalCenter: parent.verticalCenter
                                width: Style.space(120)
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: configTab.k8sEnabled ? "Active" : "Disabled"
                                color: configTab.k8sEnabled ? "#4ec94e" : "#585b70"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.caption
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            ProviderToggle {
                                anchors.verticalCenter: parent.verticalCenter
                                checked: configTab.k8sEnabled
                                busy: !root.service || root.service.toggling || root.service.kubernetesRefreshing
                                onToggled: function(v) { root.service.setProviderEnabled("kubernetes", v) }
                            }
                        }

                        Row {
                            width: parent.width
                            spacing: Style.space(10)
                            leftPadding: Style.space(8)
                            Text {
                                text: configTab.ghEnabled ? "●" : "○"
                                color: configTab.ghEnabled ? "#4ec94e" : "#585b70"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                text: "GitHub Actions"
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: configTab.ghEnabled ? 1.0 : 0.4
                                anchors.verticalCenter: parent.verticalCenter
                                width: Style.space(120)
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: configTab.ghEnabled ? "Active" : "Disabled"
                                color: configTab.ghEnabled ? "#4ec94e" : "#585b70"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.caption
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            ProviderToggle {
                                anchors.verticalCenter: parent.verticalCenter
                                checked: configTab.ghEnabled
                                busy: !root.service || root.service.toggling || root.service.githubRefreshing
                                onToggled: function(v) { root.service.setProviderEnabled("github", v) }
                            }
                        }

                        Text {
                            textFormat: Text.PlainText
                            visible: !!root.service && root.service.toggleError !== ""
                            text: root.service ? ("Could not save: " + root.service.toggleError) : ""
                            color: "#f38ba8"
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }
                    }

                    // Targets
                    SectionCard {
                        tint: root.barForeground
                        spacing: Style.space(6)

                        Text {
                            text: "AZURE DEVOPS TARGETS"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            opacity: 0.4
                        }

                        Repeater {
                            model: configTab.targets
                            delegate: Column {
                                width: parent.width
                                spacing: Style.space(2)
                                leftPadding: Style.space(8)

                                Text {
                                    text: "Target " + (index + 1)
                                    color: root.barForeground
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.caption
                                    font.bold: true
                                    opacity: 0.5
                                }

                                Item {
                                    id: tgtRow
                                    width: parent.width - Style.space(8) - Style.space(4)
                                    x: Style.space(4)
                                    readonly property real gap: 0   // no spaces: org/project reads like the real URL path
                                    readonly property real avail: width - tgtLink.width - Style.space(6)
                                    readonly property real sepW: sepText.implicitWidth + gap * 2
                                    readonly property real lineH: Math.max(orgText.implicitHeight, tgtLink.height)
                                    // Organization and project share one line when both fit; otherwise
                                    // the project goes on its own line. Either way each one can use the
                                    // whole width before it is cut.
                                    readonly property bool sameLine: !!modelData.project
                                        && orgText.implicitWidth + sepW + projText.implicitWidth <= avail
                                    height: sameLine || !modelData.project
                                        ? lineH
                                        : lineH + Math.ceil(projText.implicitHeight) + Style.space(2)

                                    Text {
                                        id: orgText
                                        objectName: "targetOrganization"
                                        textFormat: Text.PlainText
                                        text: modelData.organization || ""
                                        color: "#89b4fa"
                                        font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                        font.pixelSize: Style.font.body
                                        opacity: 0.8
                                        elide: Text.ElideMiddle
                                        width: Math.min(implicitWidth, tgtRow.avail)
                                        y: (tgtRow.lineH - height) / 2

                                        MouseArea {
                                            anchors.fill: parent
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: keyCatcher.openAzureUrl(modelData.organization)
                                        }
                                    }
                                    Text {
                                        id: sepText
                                        visible: tgtRow.sameLine && !!modelData.organization
                                        text: "/"
                                        color: root.barForeground
                                        opacity: 0.35
                                        font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                        font.pixelSize: Style.font.body
                                        x: orgText.width + tgtRow.gap
                                        y: (tgtRow.lineH - height) / 2
                                    }
                                    Text {
                                        id: projText
                                        objectName: "targetProject"
                                        visible: !!modelData.project
                                        textFormat: Text.PlainText
                                        text: modelData.project || ""
                                        color: "#89b4fa"
                                        font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                        font.pixelSize: Style.font.body
                                        elide: Text.ElideRight
                                        width: tgtRow.sameLine ? implicitWidth : tgtRow.width
                                        x: tgtRow.sameLine ? (modelData.organization ? orgText.width + tgtRow.sepW : 0) : 0
                                        y: tgtRow.sameLine ? (tgtRow.lineH - height) / 2 : tgtRow.lineH + Style.space(2)
                                    }

                                    LinkIcon {
                                        id: tgtLink
                                        width: iconSize + Style.space(8)
                                        anchors.right: parent.right
                                        y: 0
                                        active: !!modelData.organization
                                        mutedColor: root.barForeground
                                        onClicked: keyCatcher.openAzureUrl(modelData.organization)
                                    }
                                }
                            }
                        }
                    }

                    // Kubernetes contexts
                    SectionCard {
                        tint: root.barForeground
                        spacing: Style.space(6)
                        visible: configTab.k8sEnabled

                        Text {
                            text: "KUBERNETES CONTEXTS"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            opacity: 0.4
                        }

                        Text {
                            textFormat: Text.PlainText
                            visible: configTab.k8sAllContexts
                            text: "All contexts in kubeconfig"
                            color: "#89b4fa"
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.body
                            leftPadding: Style.space(8)
                        }

                        Text {
                            textFormat: Text.PlainText
                            visible: !configTab.k8sAllContexts && configTab.k8sContexts.length === 0
                            text: "Current active context (none specified)"
                            color: root.barForeground
                            opacity: 0.5
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.body
                            leftPadding: Style.space(8)
                        }

                        Repeater {
                            model: configTab.k8sAllContexts ? [] : configTab.k8sContexts
                            delegate: Text {
                                textFormat: Text.PlainText
                                text: modelData
                                color: "#89b4fa"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                leftPadding: Style.space(8)
                            }
                        }
                    }

                    // Kubernetes namespace filter (kubernetes.namespaces / excludeNamespaces)
                    SectionCard {
                        tint: root.barForeground
                        spacing: Style.space(6)
                        visible: configTab.k8sEnabled

                        Text {
                            text: "KUBERNETES NAMESPACES"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            opacity: 0.4
                        }

                        NamespaceChips {
                            width: parent.width
                            label: "Included"
                            names: configTab.k8sNamespaces
                            emptyText: "All namespaces"
                            chipColor: "#89b4fa"
                            textColor: root.barForeground
                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                        }

                        NamespaceChips {
                            width: parent.width
                            label: "Excluded"
                            names: configTab.k8sExcluded
                            emptyText: "None"
                            chipColor: "#f38ba8"
                            textColor: root.barForeground
                            fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                        }

                        Text {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            leftPadding: Style.space(8)
                            text: "Set kubernetes.namespaces / excludeNamespaces in config.json. An excluded namespace is always ignored."
                            color: root.barForeground
                            opacity: 0.35
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                        }
                    }

                    // GitHub repositories
                    SectionCard {
                        tint: root.barForeground
                        spacing: Style.space(6)
                        visible: configTab.ghEnabled

                        Text {
                            text: "GITHUB REPOSITORIES"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            opacity: 0.4
                        }

                        Text {
                            textFormat: Text.PlainText
                            visible: configTab.ghRepos.length === 0
                            text: "None yet \u2014 add \"owner/repo\" entries under github.repos in config.json"
                            color: root.barForeground
                            opacity: 0.5
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.body
                            leftPadding: Style.space(8)
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        Repeater {
                            model: configTab.ghRepos
                            delegate: Item {
                                id: repoRow
                                width: parent.width
                                height: Math.max(repoText.implicitHeight, repoLink.height)
                                readonly property string repoUrl: keyCatcher.githubRepoUrl(modelData)

                                Text {
                                    id: repoText
                                    objectName: "githubRepoName"
                                    textFormat: Text.PlainText
                                    text: String(modelData)
                                    color: "#89b4fa"
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.body
                                    leftPadding: Style.space(8)
                                    elide: Text.ElideRight
                                    width: parent.width - repoLink.width - Style.space(6)
                                    anchors.verticalCenter: parent.verticalCenter
                                }

                                LinkIcon {
                                    id: repoLink
                                    objectName: "githubRepoLink"
                                    width: iconSize + Style.space(8)
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    active: repoRow.repoUrl !== ""
                                    mutedColor: root.barForeground
                                    onClicked: keyCatcher.openGithubUrl(repoRow.repoUrl)
                                }
                            }
                        }
                    }

                    // Desktop notifications (read-only here; edit notifications in config.json)
                    SectionCard {
                        id: notifyCard
                        tint: root.barForeground
                        spacing: Style.space(6)
                        readonly property var nc: root.service ? root.service.notifyConfig : ({ enabled: false, providers: [], onRecovery: false, branches: [], maxPerHour: 5 })
                        readonly property var names: ({ azureDevOps: "Azure DevOps", kubernetes: "Kubernetes", github: "GitHub" })

                        Text {
                            text: "NOTIFICATIONS"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            opacity: 0.4
                        }

                        // Master switch (shown only when notify-send exists): writes notifications.enabled.
                        Row {
                            objectName: "notifyToggleRow"
                            visible: !!root.service && root.service.notifyDelivery === "ready"
                            spacing: Style.space(10)
                            leftPadding: Style.space(8)
                            Text {
                                text: "Desktop alerts"
                                width: Style.space(120)
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: 0.7
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                objectName: "notifyState"
                                text: notifyCard.nc.enabled ? "On" : "Off"
                                color: notifyCard.nc.enabled ? "#4ec94e" : "#585b70"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.caption
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            ProviderToggle {
                                objectName: "notifyToggle"
                                anchors.verticalCenter: parent.verticalCenter
                                checked: notifyCard.nc.enabled === true
                                busy: !root.service || root.service.toggling
                                onToggled: function(v) { root.service.setNotificationsEnabled(v) }
                            }
                        }

                        Repeater {
                            model: [
                                { label: "Desktop alerts", value: (root.service && root.service.notifyDelivery === "missing") ? "Unavailable \u2014 notify-send not found" : (notifyCard.nc.enabled ? "On" : "Off \u2014 set notifications.enabled to true in config.json") },
                                { label: "Providers", value: notifyCard.nc.providers.length === 0 ? "none" : notifyCard.nc.providers.map(function(p) { return notifyCard.names[p] || p }).join(", ") },
                                { label: "On recovery", value: notifyCard.nc.onRecovery ? "Yes" : "No" },
                                { label: "Branches", value: notifyCard.nc.branches.length === 0 ? "all" : notifyCard.nc.branches.join(", ") },
                                { label: "Max per hour", value: String(notifyCard.nc.maxPerHour) + " per provider" },
                                { label: "Delivery", value: !root.service ? "unknown"
                                    : (root.service.notifyDelivery === "ready" ? "notify-send found"
                                    : (root.service.notifyDelivery === "missing"
                                        ? "notify-send not found \u2014 install libnotify; alerts stay in the panel and bar"
                                        : "checking\u2026")) }
                            ].filter(function(r) {
                                // Without notify-send the other settings mean nothing: show only why.
                                var d = root.service ? root.service.notifyDelivery : ""
                                if (d === "ready" && r.label === "Desktop alerts") return false   // the switch above shows it
                                return d !== "missing" || r.label === "Desktop alerts" || r.label === "Delivery"
                            })
                            delegate: Row {
                                spacing: Style.space(10)
                                leftPadding: Style.space(8)
                                Text {
                                    textFormat: Text.PlainText
                                    text: modelData.label
                                    width: Style.space(120)
                                    color: root.barForeground
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.body
                                    opacity: 0.7
                                }
                                Text {
                                    objectName: "notifyValue"
                                    textFormat: Text.PlainText
                                    text: modelData.value
                                    width: notifyCard.width - Style.space(150) - Style.space(20)
                                    wrapMode: Text.WordWrap
                                    color: root.barForeground
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.body
                                    opacity: 0.8
                                }
                            }
                        }

                        Text {
                            textFormat: Text.PlainText
                            visible: !!root.service && root.service.muteError !== ""
                            text: "A silence could not be saved (it lasts until the shell restarts): " + (root.service ? root.service.muteError : "")
                            color: "#f9e2af"
                            wrapMode: Text.WordWrap
                            width: parent.width
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            leftPadding: Style.space(8)
                        }
                    }

                    // Kubernetes history: the last 24 hours kept on this computer (nothing from the clusters
                    // is stored except counts and severity). Hidden for people without the Kubernetes provider.
                    SectionCard {
                        id: historyCard
                        objectName: "historyCard"
                        tint: root.barForeground
                        spacing: Style.space(6)
                        visible: !!root.service && root.service.kubernetes.status !== "disabled"
                        property bool confirming: false

                        Text {
                            text: "KUBERNETES HISTORY"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            opacity: 0.4
                        }

                        Row {
                            spacing: Style.space(10)
                            leftPadding: Style.space(8)
                            Text {
                                text: "Record history"
                                width: Style.space(120)
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: 0.7
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                objectName: "historyState"
                                text: root.service && root.service.historyEnabled ? "On" : "Off"
                                color: root.service && root.service.historyEnabled ? "#4ec94e" : "#585b70"
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.caption
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            ProviderToggle {
                                objectName: "historyToggle"
                                anchors.verticalCenter: parent.verticalCenter
                                checked: !!root.service && root.service.historyEnabled
                                busy: !root.service || root.service.toggling
                                onToggled: function(v) { root.service.setHistoryEnabled(v) }
                            }
                        }

                        Repeater {
                            model: [
                                { label: "Keeps", value: "24 hours" },
                                { label: "Recorded", value: "On every Kubernetes refresh, while the panel or the bar is running" },
                                { label: "Stored in", value: "~/.local/state/io.github.heinsk.devops-monitor/history.json" },
                                { label: "Saves", value: "Only counts and severity, never names of pods, images or messages" }
                            ]
                            delegate: Row {
                                spacing: Style.space(10)
                                leftPadding: Style.space(8)
                                Text {
                                    textFormat: Text.PlainText
                                    text: modelData.label
                                    width: Style.space(120)
                                    color: root.barForeground
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.body
                                    opacity: 0.7
                                }
                                Text {
                                    textFormat: Text.PlainText
                                    text: modelData.value
                                    width: historyCard.width - Style.space(150) - Style.space(20)
                                    wrapMode: Text.WordWrap
                                    color: root.barForeground
                                    font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                    font.pixelSize: Style.font.body
                                    opacity: 0.8
                                }
                            }
                        }

                        Row {
                            visible: !historyCard.confirming
                            leftPadding: Style.space(8)
                            ActionButton {
                                objectName: "historyClear"
                                label: "Clear history"
                                tint: "#f38ba8"
                                fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                busy: !root.service || root.service.historyClearing
                                onClicked: historyCard.confirming = true
                            }
                        }

                        Column {
                            visible: historyCard.confirming
                            spacing: Style.space(6)
                            leftPadding: Style.space(8)
                            Text {
                                textFormat: Text.PlainText
                                text: "Delete the recorded history of all clusters? It cannot be undone."
                                width: historyCard.width - Style.space(20)
                                wrapMode: Text.WordWrap
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                            }
                            Row {
                                spacing: Style.space(8)
                                ActionButton {
                                    objectName: "historyCancel"
                                    label: "Cancel"
                                    tint: root.barForeground
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                    onClicked: historyCard.confirming = false
                                }
                                ActionButton {
                                    objectName: "historyConfirm"
                                    label: "Delete history"
                                    tint: "#f38ba8"
                                    fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                                    onClicked: { historyCard.confirming = false; root.service.clearHistory() }
                                }
                            }
                        }

                        Text {
                            textFormat: Text.PlainText
                            visible: !!root.service && root.service.historyError !== ""
                            text: "The history could not be cleared: " + (root.service ? root.service.historyError : "")
                            color: "#f9e2af"
                            wrapMode: Text.WordWrap
                            width: parent.width
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            leftPadding: Style.space(8)
                        }
                    }

                    // Auto-refresh
                    SectionCard {
                        tint: root.barForeground
                        spacing: Style.space(6)

                        Text {
                            text: "AUTO-REFRESH"
                            color: root.barForeground
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            opacity: 0.4
                        }

                        Row {
                            spacing: Style.space(10)
                            leftPadding: Style.space(8)
                            Text {
                                text: "Azure DevOps"
                                width: Style.space(120)
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: 0.7
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: "Every " + configTab.azureRefreshSecs + " seconds"
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: 0.8
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }

                        Row {
                            spacing: Style.space(10)
                            leftPadding: Style.space(8)
                            Text {
                                text: "Kubernetes"
                                width: Style.space(120)
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: 0.7
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: "Every " + configTab.k8sRefreshSecs + " seconds"
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: 0.8
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }

                        Row {
                            spacing: Style.space(10)
                            leftPadding: Style.space(8)
                            Text {
                                text: "GitHub Actions"
                                width: Style.space(120)
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: 0.7
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: "Every " + configTab.ghRefreshSecs + " seconds"
                                color: root.barForeground
                                font.family: root.bar ? root.bar.fontFamily : Style.font.family
                                font.pixelSize: Style.font.body
                                opacity: 0.8
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                    }

                    // Edit config.json — delegates to Omarchy's own editor
                    // launcher (Service.editorLauncher, whichever of the two
                    // names this Omarchy ships), which resolves
                    // whatever terminal + editor the person actually
                    // picked in Setup > Defaults (foot/nvim by default,
                    // but user-changeable) instead of this plugin
                    // guessing or hardcoding a pair. The row is shown only
                    // when a launcher was found and the path is known, so the
                    // click is never dead. The path comes from
                    // Service.configPath, which scripts/config_path.py derives
                    // from $XDG_CONFIG_HOME or ~/.config and the plugin's own
                    // application id -- never from user or network input -- so
                    // there's nothing here for an attacker to redirect.
                    //
                    // Launched via Quickshell.execDetached() — fire-and-
                    // forget, not killed when the panel closes. No shell
                    // is involved: each argument is its own array entry,
                    // so there is no string for a shell to re-interpret.
                    ConfigEditButton {
                        objectName: "openConfigAction"
                        visible: !!root.service && root.service.editorLauncher !== ""
                                 && root.service.configPath !== "" && !configTab.nothingEnabled
                        textColor: root.barForeground
                        fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                        onClicked: keyCatcher.openConfigFile()
                    }

                    // No launcher on this machine: say where the file is,
                    // rather than leave the tab with nothing. No icon and no
                    // button, because there is nothing here to click.
                    Column {
                        objectName: "configPathFallback"
                        visible: !!root.service && root.service.configPath !== ""
                                 && root.service.editorLauncher === ""
                        width: parent.width
                        spacing: Style.space(4)
                        topPadding: Style.space(6)
                        leftPadding: Style.space(8)

                        Text {
                            text: "Edit this file with your own editor:"
                            textFormat: Text.PlainText
                            color: root.barForeground
                            opacity: 0.55
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                        }
                        Text {
                            objectName: "configPath"
                            text: root.service ? root.service.configPath : ""
                            textFormat: Text.PlainText
                            color: root.barForeground
                            opacity: 0.85
                            width: parent.width - Style.space(16)
                            wrapMode: Text.WrapAnywhere
                            font.family: root.bar ? root.bar.fontFamily : Style.font.family
                            font.pixelSize: Style.font.caption
                        }
                    }
                }
                }

                // -- Tab: About ------------------------------------------------
                // Summary of what the plugin does and a small pixel animation;
                // the animation runs only while this tab is the one shown.
                ScrollView {
                    id: aboutScroll
                    visible: parent._tab === 2
                    width: parent.width
                    height: keyCatcher.height > 0
                            ? Math.max(Style.space(160), keyCatcher.height - y - Style.space(4))
                            : Style.space(420)
                    clip: true
                    ScrollBar.vertical.policy: ScrollBar.AsNeeded
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    AboutTab {
                        width: aboutScroll.width
                        version: root.pluginVersion
                        active: aboutScroll.visible && root.opened
                        textColor: root.barForeground
                        fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
                        onOpenUrl: function(url) { keyCatcher.openGithubUrl(url) }
                    }
                }
            }
        }
    }
}
