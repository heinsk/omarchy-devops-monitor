import QtQuick
import qs.Commons

// Settings editor (v0.3.8): a small fixed form for the settings the panel may change.
//
//   Azure DevOps targets   organization|project ; organization|project
//   GitHub repositories    owner/repo owner/repo
//   Kubernetes contexts    context-a context-b           (+ "all contexts" switch)
//   Kubernetes namespaces  one-ns another-ns             (included / excluded)
//   Development            use mock data
//
// One single-line box per list, values separated by a space (Azure targets by ";").
// There are no dynamic rows. Nothing is written while typing: "Review & save" sends
// the draft to the backend (config_edit.py, through Service.previewConfigEdit), which
// checks every value and returns the lines that would change; only "Save" writes, once.
// The checks here only look at the SHAPE of what was typed; the backend decides.
//
// Pasting is switched off. The boxes live inside the shell that draws the bar, and
// Qt's paste reads the whole clipboard before a box can apply its length limit, so
// Ctrl+V, Shift+Insert and the middle click do nothing (the box says so). This file
// reads no clipboard and starts no process; all work goes through Service.qml.
Column {
    id: root
    objectName: "configEditor"

    property var service: null
    property color textColor: "white"
    property var fontFamily: Style.font.family

    signal closed()

    readonly property color accent: "#89b4fa"
    readonly property color bad: "#e05050"

    // What the providers accept, and what one box can hold.
    readonly property int maxTargets: 20
    readonly property int maxRepos: 20
    readonly property int maxContexts: 20
    readonly property int maxNamespaces: 50
    readonly property var boxLimit: ({ az: 5400, gh: 3000, ctx: 5200, ns: 3300 })

    spacing: Style.space(12)

    // ── Draft ────────────────────────────────────────────────────────────────
    property string azText: ""
    property string ghText: ""
    property string ctxText: ""
    property string nsText: ""
    property string exText: ""
    property bool allContexts: false
    property bool mockData: false
    property string original: ""        // collect() as JSON right after loading
    property string loadProblem: ""     // why the saved settings cannot be edited here ("" = fine)

    readonly property string editState: service ? service.editState : "idle"
    readonly property bool inReview: editState === "review" || editState === "nochange" || editState === "saving"
                                     || editState === "saved" || editState === "error" || editState === "previewing"

    function _words(text) {
        var t = String(text).trim()
        return t === "" ? [] : t.split(/\s+/)
    }

    // Azure targets: "organization|project; organization|project". Returns
    // { targets: [...], error: "" }.
    function _targets(text) {
        var out = [], t = String(text).trim()
        if (t === "") return { targets: out, error: "" }
        var parts = t.split(";")
        for (var i = 0; i < parts.length; i++) {
            var p = parts[i].trim()
            if (p === "") continue
            var halves = p.split("|")
            if (halves.length !== 2 || halves[0].trim() === "" || halves[1].trim() === "")
                return { targets: [], error: "Write each target as organization|project and separate targets with ;" }
            out.push({ organization: halves[0].trim(), project: halves[1].trim() })
        }
        return { targets: out, error: "" }
    }

    function collect() {
        return {
            azureDevOps: { targets: _targets(azText).targets },
            github: { repos: _words(ghText) },
            kubernetes: {
                contexts: _words(ctxText),
                allContexts: allContexts,
                namespaces: _words(nsText),
                excludeNamespaces: _words(exText)
            },
            development: { mockData: mockData }
        }
    }

    // What is wrong with the draft before asking the backend: the shape of what was
    // typed and how many entries there are.
    readonly property var localErrors: {
        var out = {}
        var t = _targets(azText)
        if (t.error) out.az = t.error
        else if (t.targets.length > maxTargets) out.az = "At most " + maxTargets + " targets"
        if (_words(ghText).length > maxRepos) out.gh = "At most " + maxRepos + " repositories"
        if (_words(ctxText).length > maxContexts) out.ctx = "At most " + maxContexts + " contexts"
        if (_words(nsText).length > maxNamespaces) out.ns = "At most " + maxNamespaces + " namespaces"
        if (_words(exText).length > maxNamespaces) out.ex = "At most " + maxNamespaces + " namespaces"
        return out
    }

    // The backend's answer for the draft it last checked: field name -> message.
    // It is shown per box (the first message of that box, with the entry number).
    function _backend(prefix) {
        var errs = service ? service.editErrors : null
        if (!errs) return ""
        var keys = []
        for (var f in errs) if (f === prefix || f.indexOf(prefix + ".") === 0) keys.push(f)
        if (keys.length === 0) return ""
        keys.sort()
        var m = /\.(\d+)(\.|$)/.exec(keys[0].substring(prefix.length))
        return (m ? "Entry " + (parseInt(m[1]) + 1) + ": " : "") + String(errs[keys[0]])
    }
    readonly property var backendErrors: ({
        az: _backend("azureDevOps.targets"),
        gh: _backend("github.repos"),
        ctx: _backend("kubernetes.contexts"),
        ns: _backend("kubernetes.namespaces"),
        ex: _backend("kubernetes.excludeNamespaces")
    })
    function problem(box) { return localErrors[box] || backendErrors[box] || "" }

    readonly property bool hasLocalError: Object.keys(localErrors).length > 0
    readonly property bool dirty: JSON.stringify(collect()) !== original

    // ── Load ─────────────────────────────────────────────────────────────────
    // A hand-edited file with more entries than the providers accept, with values
    // that do not fit the boxes (too long, or containing the characters used to
    // separate values) cannot be drawn or saved without cutting something. Then
    // nothing is loaded and the person is told to edit the file by hand.
    function _strings(v, max, itemOk) {
        if (v === undefined || v === null) return []
        if (typeof v === "string" || typeof v.length !== "number" || v.length > max) return null
        var out = []
        for (var i = 0; i < v.length; i++) {
            if (typeof v[i] !== "string" || !itemOk(v[i])) return null
            out.push(v[i])
        }
        return out
    }
    function _checkConfig(cfg) {
        var word = function(s) { return s !== "" && s.length <= 253 && !/\s/.test(s) }
        var az = cfg.azureDevOps, gh = cfg.github, k = cfg.kubernetes
        var lines = []
        if (az && typeof az === "object" && az.targets !== undefined && az.targets !== null) {
            var tg = az.targets
            if (typeof tg === "string" || typeof tg.length !== "number" || tg.length > maxTargets) return "azureDevOps.targets"
            for (var i = 0; i < tg.length; i++) {
                var t = tg[i]
                if (!t || typeof t !== "object" || typeof t.length === "number") return "azureDevOps.targets"
                for (var key in t) if (key !== "organization" && key !== "project") return "azureDevOps.targets"
                if (typeof t.organization !== "string" || typeof t.project !== "string") return "azureDevOps.targets"
                if (/[|;]/.test(t.organization + t.project) || t.organization.length > 200 || t.project.length > 64
                    || t.organization.trim() === "" || t.project.trim() === "") return "azureDevOps.targets"
                lines.push(t.organization + "|" + t.project)
            }
        }
        var repos = (gh && typeof gh === "object") ? _strings(gh.repos, maxRepos, word) : []
        if (repos === null) return "github.repos"
        var ctxs = [], nss = [], exs = []
        if (k && typeof k === "object") {
            ctxs = _strings(k.contexts, maxContexts, word)
            if (ctxs === null) return "kubernetes.contexts"
            nss = _strings(k.namespaces, maxNamespaces, word)
            if (nss === null) return "kubernetes.namespaces"
            exs = _strings(k.excludeNamespaces, maxNamespaces, word)
            if (exs === null) return "kubernetes.excludeNamespaces"
        }
        if (lines.join("; ").length > boxLimit.az) return "azureDevOps.targets"
        if (repos.join(" ").length > boxLimit.gh) return "github.repos"
        if (ctxs.join(" ").length > boxLimit.ctx) return "kubernetes.contexts"
        if (nss.join(" ").length > boxLimit.ns) return "kubernetes.namespaces"
        if (exs.join(" ").length > boxLimit.ns) return "kubernetes.excludeNamespaces"
        _loaded = { az: lines.join("; "), gh: repos.join(" "), ctx: ctxs.join(" "), ns: nss.join(" "), ex: exs.join(" ") }
        return ""
    }
    property var _loaded: ({ az: "", gh: "", ctx: "", ns: "", ex: "" })

    function load() {
        // A result left over from an earlier use of the editor (for example "Saved"
        // after the panel was closed) must not show up again.
        if (service && service.editState !== "saving" && service.editState !== "previewing") service.resetConfigEdit()
        var cfg = (service && service._config && typeof service._config === "object") ? service._config : {}
        azText = ""; ghText = ""; ctxText = ""; nsText = ""; exText = ""
        allContexts = false; mockData = false
        loadProblem = _checkConfig(cfg)
        if (loadProblem !== "") { original = ""; return }
        azText = _loaded.az; ghText = _loaded.gh; ctxText = _loaded.ctx; nsText = _loaded.ns; exText = _loaded.ex
        allContexts = !!(cfg.kubernetes && cfg.kubernetes.allContexts === true)
        mockData = !!(cfg.development && cfg.development.mockData === true)
        original = JSON.stringify(collect())
        if (service) service.loadKubeContexts()
    }
    Component.onCompleted: load()

    // ── Actions ──────────────────────────────────────────────────────────────
    function review() {
        if (hasLocalError || !dirty || !service) return
        service.previewConfigEdit(collect())
    }
    function save() { if (service) service.applyConfigEdit() }
    function backToForm() { if (service) service.resetConfigEdit() }
    function cancel() { if (service) service.resetConfigEdit(); load(); closed() }
    // The backend's message belongs to the draft that was sent: the next edit clears it.
    function touched() { if (service && service.editState === "invalid") service.resetConfigEdit() }

    Timer {
        id: closeSoon
        interval: 900
        onTriggered: { if (root.service) root.service.resetConfigEdit(); root.closed() }
    }
    Connections {
        target: root.service
        function onEditStateChanged() { if (root.service.editState === "saved") closeSoon.restart() }
    }

    // ── Pieces ───────────────────────────────────────────────────────────────
    component Label: Text {
        width: parent ? parent.width : 0
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        color: root.textColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
    }

    component Button: Rectangle {
        id: btn
        property string label: ""
        property bool primary: false
        property bool enabledButton: true
        signal clicked()
        width: btnText.implicitWidth + Style.space(22)
        height: Style.space(28)
        radius: Style.space(5)
        opacity: enabledButton ? 1.0 : 0.4
        color: primary ? Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.28)
                       : Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.06)
        border.width: 1
        border.color: primary ? root.accent : Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.25)
        Text {
            id: btnText
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: btn.label
            color: root.textColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            font.bold: btn.primary
        }
        MouseArea {
            anchors.fill: parent
            cursorShape: btn.enabledButton ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: { if (btn.enabledButton) btn.clicked() }
        }
    }

    component Card: Rectangle {
        id: card
        default property alias content: inner.data
        width: parent ? parent.width : 0
        implicitHeight: inner.implicitHeight + Style.space(20)
        height: implicitHeight
        radius: Style.space(6)
        color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.04)
        border.width: 1
        border.color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.22)
        Column {
            id: inner
            x: Style.space(10); y: Style.space(10)
            width: card.width - Style.space(20)
            spacing: Style.space(6)
        }
    }

    // A switch with a label.
    component Check: Row {
        id: chk
        property bool on: false
        property string label: ""
        signal toggled()
        spacing: Style.space(8)
        Rectangle {
            width: Style.space(16); height: Style.space(16); radius: Style.space(3)
            color: chk.on ? root.accent : "transparent"
            border.width: 1
            border.color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.5)
            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: chk.toggled() }
        }
        Text {
            textFormat: Text.PlainText
            text: chk.label
            color: root.textColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            MouseArea { anchors.fill: parent; onClicked: chk.toggled() }
        }
    }

    // A titled single-line box with a hint and a problem line. Typing only.
    component Box: Column {
        id: box
        property string title: ""
        property string hint: ""
        property string problem: ""
        property int limit: 200
        property alias text: input.text
        signal edited()
        width: parent ? parent.width : 0
        spacing: Style.space(3)

        Label { text: box.title; font.bold: true; opacity: 0.55 }
        Rectangle {
            id: frame
            width: parent.width
            height: Style.space(26)
            radius: Style.space(4)
            color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.06)
            border.width: 1
            border.color: box.problem !== "" ? root.bad
                          : Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, input.activeFocus ? 0.5 : 0.22)
            clip: true
            TextInput {
                id: input
                objectName: "boxInput"
                anchors.fill: parent
                anchors.leftMargin: Style.space(7)
                anchors.rightMargin: Style.space(7)
                verticalAlignment: TextInput.AlignVCenter
                color: root.textColor
                selectionColor: root.accent
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                maximumLength: box.limit
                selectByMouse: true
                onTextEdited: box.edited()
                // Ctrl+V and Shift+Insert: never let Qt read the clipboard.
                Keys.onPressed: function(event) {
                    if (event.matches(StandardKey.Paste)) { event.accepted = true; box.noPaste() }
                }
            }
            // The middle click would paste the primary selection: take it over.
            MouseArea {
                objectName: "middleClick"
                anchors.fill: parent
                acceptedButtons: Qt.MiddleButton
                onClicked: { input.forceActiveFocus(); box.noPaste() }
            }
            Text {
                objectName: "noPasteMessage"
                visible: box.notice !== ""
                anchors.right: parent.right
                anchors.rightMargin: Style.space(6)
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: box.notice
                color: root.bad
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
            }
        }
        Label { objectName: "problemText"; visible: box.problem !== ""; text: box.problem; color: root.bad }
        Label { visible: box.problem === "" && box.hint !== ""; text: box.hint; opacity: 0.45 }

        property string notice: ""
        function noPaste() { box.notice = "Paste is off: type it"; noticeTimer.restart() }
        Timer { id: noticeTimer; interval: 2500; onTriggered: box.notice = "" }
    }

    // ── The form ─────────────────────────────────────────────────────────────
    Card {
        objectName: "loadProblemCard"
        visible: root.loadProblem !== ""
        Label { text: "CANNOT EDIT HERE"; font.bold: true; opacity: 0.4 }
        Label {
            text: "The saved value of " + root.loadProblem + " is too large or has a shape this form cannot show without changing it. Edit config.json by hand."
        }
        Button { objectName: "closeProblem"; label: "Close"; onClicked: root.closed() }
    }

    Card {
        objectName: "formCard"
        visible: !root.inReview && root.loadProblem === ""

        Label { text: "SETTINGS"; font.bold: true; opacity: 0.4 }

        Box {
            objectName: "azBox"
            title: "Azure DevOps targets"
            hint: "organization|project ; organization|project   (https://dev.azure.com/my-org|My Project)"
            limit: root.boxLimit.az
            problem: root.problem("az")
            text: root.azText
            onEdited: { root.azText = text; root.touched() }
        }
        Box {
            objectName: "ghBox"
            title: "GitHub repositories"
            hint: "owner/repo, separated by spaces"
            limit: root.boxLimit.gh
            problem: root.problem("gh")
            text: root.ghText
            onEdited: { root.ghText = text; root.touched() }
        }
        Box {
            objectName: "ctxBox"
            title: "Kubernetes contexts"
            hint: root.service && root.service.kubeContexts.state === "ready" && root.service.kubeContexts.names.length > 0
                  ? "Available: " + root.service.kubeContexts.names.join(" ")
                  : "Names from kubectl config get-contexts, separated by spaces"
            limit: root.boxLimit.ctx
            problem: root.problem("ctx")
            text: root.ctxText
            onEdited: { root.ctxText = text; root.touched() }
        }
        Check {
            objectName: "allContexts"
            label: "Use all contexts"
            on: root.allContexts
            onToggled: { root.allContexts = !root.allContexts; root.touched() }
        }
        Box {
            objectName: "nsBox"
            title: "Namespaces to show"
            hint: "Empty means all namespaces; separated by spaces"
            limit: root.boxLimit.ns
            problem: root.problem("ns")
            text: root.nsText
            onEdited: { root.nsText = text; root.touched() }
        }
        Box {
            objectName: "exBox"
            title: "Namespaces to hide"
            hint: "Separated by spaces"
            limit: root.boxLimit.ns
            problem: root.problem("ex")
            text: root.exText
            onEdited: { root.exText = text; root.touched() }
        }
        Check {
            objectName: "mockData"
            label: "Use mock data (development)"
            on: root.mockData
            onToggled: { root.mockData = !root.mockData; root.touched() }
        }

        Label {
            objectName: "formStatus"
            opacity: 0.55
            text: root.hasLocalError ? "Fix the marked box to continue."
                : root.dirty ? "Changes not saved yet."
                : "No changes yet."
        }
        Row {
            spacing: Style.space(8)
            Button { objectName: "cancel"; label: "Cancel"; onClicked: root.cancel() }
            Button {
                objectName: "reviewSave"
                label: "Review & save"
                primary: true
                enabledButton: root.dirty && !root.hasLocalError
                onClicked: root.review()
            }
        }
    }

    // ── Review ───────────────────────────────────────────────────────────────
    Card {
        objectName: "reviewCard"
        visible: root.inReview && root.loadProblem === ""

        Label { text: "REVIEW CHANGES"; font.bold: true; opacity: 0.4 }
        Label {
            objectName: "reviewStatus"
            color: root.editState === "error" ? root.bad : root.textColor
            font.pixelSize: Style.font.body
            text: root.editState === "previewing" ? "Checking the values…"
                : root.editState === "nochange" ? "Nothing would change."
                : root.editState === "saving" ? "Saving…"
                : root.editState === "saved" ? "Saved. The providers are refreshing with the new settings."
                : root.editState === "error" ? "Could not continue: " + (root.service ? root.service.editError : "")
                : "These lines of config.json will change. The previous content is kept as config.json.bak."
        }
        Column {
            visible: root.editState === "review" || root.editState === "saving"
            width: parent.width
            spacing: 1
            Repeater {
                model: root.service ? root.service.editPreview.diff : []
                delegate: Rectangle {
                    width: parent.width
                    height: diffText.implicitHeight + 2
                    color: modelData.t === "+" ? Qt.rgba(0.3, 0.8, 0.3, 0.14) : modelData.t === "-" ? Qt.rgba(0.88, 0.31, 0.31, 0.16) : "transparent"
                    Text {
                        id: diffText
                        objectName: "diffLine"
                        x: Style.space(4)
                        width: parent.width - Style.space(8)
                        textFormat: Text.PlainText
                        text: modelData.t + " " + modelData.s
                        elide: Text.ElideRight
                        color: modelData.t === "+" ? "#4ec94e" : modelData.t === "-" ? "#e05050" : root.textColor
                        opacity: modelData.t === " " ? 0.55 : 1.0
                        font.family: "monospace"
                        font.pixelSize: Style.font.caption
                    }
                }
            }
        }
        Label { visible: root.service && root.service.editPreview.truncated && root.editState === "review"; text: "Only the first lines are shown here."; opacity: 0.45 }
        Label { visible: root.service && root.service.editPreview.reformat && root.editState === "review"; text: "The file will also be re-formatted (2-space JSON); your other settings are kept as they are."; opacity: 0.45 }
        Row {
            spacing: Style.space(8)
            Button {
                objectName: "backToForm"
                label: root.editState === "saved" ? "Close" : "Back"
                enabledButton: root.editState !== "saving" && root.editState !== "previewing"
                onClicked: { if (root.editState === "saved") { closeSoon.stop(); root.service.resetConfigEdit(); root.closed() } else root.backToForm() }
            }
            Button {
                objectName: "confirmSave"
                visible: root.editState === "review"
                label: "Save"
                primary: true
                onClicked: root.save()
            }
        }
    }
}
