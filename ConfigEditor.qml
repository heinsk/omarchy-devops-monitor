import QtQuick
import qs.Commons

// Settings editor (v0.3.8): Azure DevOps targets, GitHub repositories, Kubernetes
// contexts and namespaces, and development.mockData.
//
// Security rules this file keeps (each one has a test in the repository's checks):
//   * It starts no process itself and never reads the clipboard itself. Saving goes
//     through Service.qml (preview / apply), which runs the validated backend scripts;
//     pasting goes through PasteReader.qml, the only place that starts a process.
//   * Qt's own paste is switched off (Ctrl+V, Shift+Insert, middle click): it reads the
//     whole clipboard before a box can apply its length limit. Those gestures paste
//     through PasteReader instead: scripts/clipboard_read.py reads one plain line with a
//     limit in bytes and in time, kills everything it started, and refuses what does not
//     fit instead of cutting it.
//   * Everything is bounded: every box has a maximum length, every list a maximum
//     number of rows, and a saved config that does not fit is not loaded at all.
//   * Every text drawn here is plain text (never rich text), whatever its origin.
//   * Nothing is written while typing. "Review & save" sends the draft to the backend,
//     which validates every value and returns the lines that would change; "Save"
//     writes, once. The checks in this file are early hints; the backend decides.
Column {
    id: root
    objectName: "configEditor"

    property var service: null
    property color textColor: "white"
    property var fontFamily: Style.font.family

    signal closed()

    readonly property color accent: "#89b4fa"
    readonly property color bad: "#e05050"

    readonly property int maxTargets: 20
    readonly property int maxRepos: 20
    readonly property int maxContexts: 20
    readonly property int maxNamespaces: 50
    readonly property int orgLimit: 200
    readonly property int projectLimit: 64
    readonly property int repoLimit: 140
    readonly property int contextLimit: 253
    readonly property int namespaceLimit: 63

    spacing: Style.space(12)

    // ── Draft ────────────────────────────────────────────────────────────────
    ListModel { id: targets }       // { organization, project }
    ListModel { id: repos }         // { value }
    ListModel { id: included }      // { value }
    ListModel { id: excluded }      // { value }
    property var selectedContexts: []
    property bool allContexts: false
    property bool mockData: false
    property string pendingInclude: ""      // typed in an "add" box but not added yet
    property string pendingExclude: ""
    property int rev: 0                     // bumped on every edit so the bindings refresh
    property string original: ""            // collect().data as JSON right after loading
    property string loadProblem: ""         // why the saved settings cannot be edited here

    readonly property string editState: service ? service.editState : "idle"
    readonly property bool inReview: editState === "review" || editState === "nochange" || editState === "saving"
                                     || editState === "saved" || editState === "error" || editState === "previewing"

    // ── Paste ────────────────────────────────────────────────────────────────
    PasteReader {
        id: pasteReader
        pluginDir: root.service ? String(root.service._pluginDir || "") : ""
        onFinished: function(request, code, text) { root._pasteDone(request, code, text) }
    }
    property int pasteRequest: 0
    property Item pasteTarget: null         // the box that asked; becomes null if it is removed meanwhile
    function requestPaste(field, primary) {
        if (pasteReader.busy) return
        var request = pasteReader.start(field.limit, primary)
        if (request === 0) { field.notify("Could not paste"); return }
        pasteRequest = request
        pasteTarget = field
    }
    function _pasteDone(request, code, text) {
        if (request !== pasteRequest) return
        var field = pasteTarget
        pasteTarget = null
        if (field) field.pasteResult(code, text)
    }

    // ── Load ─────────────────────────────────────────────────────────────────
    // A hand-edited file with more entries than the providers accept, values longer
    // than a box takes, or entries of an unexpected shape could neither be drawn
    // cheaply nor saved without silently cutting or dropping something. Then nothing
    // is loaded and the person is told to edit the file by hand.
    function _checkConfig(cfg) {
        var text = function(v, max) { return typeof v === "string" && v.length <= max }
        var list = function(v, max, itemOk) {
            if (v === undefined || v === null) return true
            if (typeof v === "string" || !v || typeof v.length !== "number" || v.length > max) return false
            for (var i = 0; i < v.length; i++) if (!itemOk(v[i])) return false
            return true
        }
        var targetOk = function(t) {
            if (!t || typeof t !== "object" || typeof t.length === "number") return false
            for (var key in t) if (key !== "organization" && key !== "project") return false
            return text(t.organization, orgLimit) && text(t.project, projectLimit)
        }
        var az = cfg.azureDevOps, gh = cfg.github, k = cfg.kubernetes
        if (az && typeof az === "object" && !list(az.targets, maxTargets, targetOk)) return "azureDevOps.targets"
        if (gh && typeof gh === "object" && !list(gh.repos, maxRepos, function(v) { return text(v, repoLimit) })) return "github.repos"
        if (k && typeof k === "object") {
            if (!list(k.contexts, maxContexts, function(v) { return text(v, contextLimit) })) return "kubernetes.contexts"
            if (!list(k.namespaces, maxNamespaces, function(v) { return text(v, namespaceLimit) })) return "kubernetes.namespaces"
            if (!list(k.excludeNamespaces, maxNamespaces, function(v) { return text(v, namespaceLimit) })) return "kubernetes.excludeNamespaces"
        }
        return ""
    }

    function _items(v) { return (v && typeof v !== "string" && typeof v.length === "number") ? v : [] }

    function load() {
        // A result left over from an earlier use of the editor must not show again.
        if (service && service.editState !== "saving" && service.editState !== "previewing") service.resetConfigEdit()
        var cfg = (service && service._config && typeof service._config === "object") ? service._config : {}
        targets.clear(); repos.clear(); included.clear(); excluded.clear()
        selectedContexts = []; allContexts = false; mockData = false
        pendingInclude = ""; pendingExclude = ""
        loadProblem = _checkConfig(cfg)
        if (loadProblem !== "") { original = ""; rev++; return }
        var t = _items(cfg.azureDevOps ? cfg.azureDevOps.targets : null)
        for (var i = 0; i < t.length; i++)
            targets.append({ organization: t[i].organization, project: t[i].project })
        var r = _items(cfg.github ? cfg.github.repos : null)
        for (var j = 0; j < r.length; j++) repos.append({ value: r[j] })
        var k = cfg.kubernetes || {}
        selectedContexts = _items(k.contexts).slice()
        allContexts = k.allContexts === true
        var n = _items(k.namespaces), e = _items(k.excludeNamespaces)
        for (var a = 0; a < n.length; a++) included.append({ value: n[a] })
        for (var b = 0; b < e.length; b++) excluded.append({ value: e[b] })
        mockData = !!(cfg.development && cfg.development.mockData === true)
        original = JSON.stringify(collect().data)
        rev++
        if (service) service.loadKubeContexts()
    }
    Component.onCompleted: load()

    // ── The draft as the backend expects it ──────────────────────────────────
    // Rows left completely blank are left out. rows.* remember which row each sent
    // entry came from, so a backend message ("github.repos.1") lands on the right row.
    function collect() {
        var tg = [], tgRows = [], rp = [], rpRows = [], i
        for (i = 0; i < targets.count; i++) {
            var o = String(targets.get(i).organization).trim(), p = String(targets.get(i).project).trim()
            if (o !== "" || p !== "") { tg.push({ organization: o, project: p }); tgRows.push(i) }
        }
        for (i = 0; i < repos.count; i++) {
            var v = String(repos.get(i).value).trim()
            if (v !== "") { rp.push(v); rpRows.push(i) }
        }
        var inc = [], exc = []
        for (i = 0; i < included.count; i++) inc.push(String(included.get(i).value))
        for (i = 0; i < excluded.count; i++) exc.push(String(excluded.get(i).value))
        return {
            data: {
                azureDevOps: { targets: tg },
                github: { repos: rp },
                kubernetes: { contexts: selectedContexts.slice(), allContexts: allContexts, namespaces: inc, excludeNamespaces: exc },
                development: { mockData: mockData }
            },
            rows: { targets: tgRows, repos: rpRows }
        }
    }

    // ── Early hints ──────────────────────────────────────────────────────────
    function repoShapeError(s) {
        if (!/^[A-Za-z0-9][A-Za-z0-9-]{0,38}\/[A-Za-z0-9._-]{1,100}$/.test(s)) return "Use owner/repo, for example my-org/web-app"
        return /^\.+$/.test(s.split("/")[1]) ? "Use owner/repo, for example my-org/web-app" : ""
    }
    function namespaceShapeError(s) {
        return (s.length <= namespaceLimit && /^[a-z0-9]([-a-z0-9]*[a-z0-9])?$/.test(s)) ? "" : "Lowercase letters, digits and '-' (a Kubernetes namespace)"
    }

    // Row-level messages: key -> message. Keys: "t<row>.o", "t<row>.p", "t<row>", "r<row>",
    // "i<row>", "x<row>", and the section ones "targets", "repos", "contexts", "include", "exclude".
    readonly property var problems: {
        rev
        var out = {}, i, seen = {}
        var c = collect()
        for (i = 0; i < c.data.azureDevOps.targets.length; i++) {
            var t = c.data.azureDevOps.targets[i], row = c.rows.targets[i]
            if (t.organization === "") out["t" + row + ".o"] = "Required"
            if (t.project === "") out["t" + row + ".p"] = "Required"
            if (t.organization !== "" && t.project !== "") {
                var key = t.organization.replace(/\/+$/, "").toLowerCase() + "|" + t.project.toLowerCase()
                if (seen[key]) out["t" + row] = "Listed twice"
                seen[key] = true
            }
        }
        seen = {}
        for (i = 0; i < c.data.github.repos.length; i++) {
            var rp = c.data.github.repos[i], rrow = c.rows.repos[i], e = repoShapeError(rp)
            if (e) out["r" + rrow] = e
            else if (seen[rp.toLowerCase()]) out["r" + rrow] = "Listed twice"
            else seen[rp.toLowerCase()] = true
        }
        if (pendingInclude.trim() !== "") out.include = "Press Enter to add it, or clear the box"
        if (pendingExclude.trim() !== "") out.exclude = "Press Enter to add it, or clear the box"
        // The backend's last answer, put on the rows it is about.
        var srv = service ? service.editErrors : null
        if (srv) {
            for (var f in srv) {
                var m, msg = String(srv[f])
                if ((m = /^azureDevOps\.targets\.(\d+)\.(organization|project)$/.exec(f))) {
                    var tr = c.rows.targets[parseInt(m[1])]
                    if (tr !== undefined && out["t" + tr + "." + m[2].charAt(0)] === undefined) out["t" + tr + "." + m[2].charAt(0)] = msg
                } else if ((m = /^azureDevOps\.targets\.(\d+)$/.exec(f))) {
                    var tr2 = c.rows.targets[parseInt(m[1])]
                    if (tr2 !== undefined && out["t" + tr2] === undefined) out["t" + tr2] = msg
                } else if ((m = /^github\.repos\.(\d+)$/.exec(f))) {
                    var rr = c.rows.repos[parseInt(m[1])]
                    if (rr !== undefined && out["r" + rr] === undefined) out["r" + rr] = msg
                } else if ((m = /^kubernetes\.namespaces\.(\d+)$/.exec(f))) {
                    if (out["i" + m[1]] === undefined) out["i" + m[1]] = msg
                } else if ((m = /^kubernetes\.excludeNamespaces\.(\d+)$/.exec(f))) {
                    if (out["x" + m[1]] === undefined) out["x" + m[1]] = msg
                } else if (f.indexOf("azureDevOps") === 0) { if (out.targets === undefined) out.targets = msg }
                else if (f.indexOf("github") === 0) { if (out.repos === undefined) out.repos = msg }
                else if (f.indexOf("kubernetes.contexts") === 0 || f === "kubernetes.allContexts") { if (out.contexts === undefined) out.contexts = msg }
                else if (f.indexOf("kubernetes.namespaces") === 0) { if (out.include === undefined) out.include = msg }
                else if (f.indexOf("kubernetes.excludeNamespaces") === 0) { if (out.exclude === undefined) out.exclude = msg }
            }
        }
        return out
    }
    readonly property int problemCount: { var n = 0; for (var k in problems) n++; return n }
    readonly property bool dirty: { rev; return JSON.stringify(collect().data) !== original }
    function problem(key) { return problems[key] || "" }

    // ── Editing ──────────────────────────────────────────────────────────────
    function touched() {
        rev++
        // The backend's message belongs to the draft that was sent: the next edit clears it.
        if (service && service.editState === "invalid") service.resetConfigEdit()
    }
    function addTarget() { if (targets.count < maxTargets) { targets.append({ organization: "", project: "" }); touched() } }
    function addRepo() { if (repos.count < maxRepos) { repos.append({ value: "" }); touched() } }
    function removeRow(model, index) { if (index >= 0 && index < model.count) { model.remove(index); touched() } }
    function setField(model, index, role, text) {
        if (index >= 0 && index < model.count) { model.setProperty(index, role, text); touched() }
    }
    function toggleContext(name) {
        var cur = selectedContexts.slice(), at = cur.indexOf(name)
        if (at >= 0) cur.splice(at, 1)
        else if (cur.length < maxContexts) cur.push(name)
        selectedContexts = cur
        touched()
    }
    // Returns "" when added, or the reason it was not.
    function addNamespace(model, text) {
        var s = String(text).trim()
        if (s === "") return ""
        var e = namespaceShapeError(s)
        if (e) return e
        for (var i = 0; i < model.count; i++) if (model.get(i).value === s) return "Listed twice"
        if (model.count >= maxNamespaces) return "At most " + maxNamespaces + " namespaces"
        model.append({ value: s })
        touched()
        return ""
    }

    function review() {
        if (problemCount > 0 || !dirty || !service) return
        service.previewConfigEdit(collect().data)
    }
    function save() { if (service) service.applyConfigEdit() }
    function backToForm() { if (service) service.resetConfigEdit(); rev++ }
    function cancel() { if (service) service.resetConfigEdit(); load(); closed() }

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
    component Caption: Label { font.bold: true; opacity: 0.4 }
    component Hint: Label { opacity: 0.45 }
    component Problem: Label {
        property string message: ""
        objectName: "problemText"
        visible: message !== ""
        text: message
        color: root.bad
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

    // Small round "×".
    component RemoveButton: Rectangle {
        id: rb
        signal clicked()
        width: Style.space(24); height: Style.space(24)
        radius: width / 2
        color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, rbArea.containsMouse ? 0.16 : 0.0)
        Text {
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: "×"
            color: root.textColor
            opacity: 0.7
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
        }
        MouseArea { id: rbArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: rb.clicked() }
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

    // A single-line text box. Typing only: paste is off (see the top of this file).
    component Field: Rectangle {
        id: field
        property string value: ""           // what the box shows; kept in sync with the draft
        property string placeholder: ""
        property bool invalid: false
        property int limit: 200
        property string notice: ""
        signal edited(string text)
        signal accepted(string text)
        property alias input: input

        function notify(message) { field.notice = message; noticeTimer.restart() }
        // The answer of the paste reader for this box.
        function pasteResult(code, text) {
            if (code !== 0) {
                notify(code === 2 ? "Too long to paste" : code === 3 ? "Nothing to paste"
                     : code === 4 ? "Paste is not available" : code === 6 ? "Paste one plain line" : "Could not paste")
                return
            }
            if (text === "") { notify("Nothing to paste"); return }
            var start = input.selectionStart, end = input.selectionEnd
            if (input.text.length - (end - start) + text.length > field.limit) { notify("Too long to paste"); return }
            if (end > start) input.remove(start, end)
            input.insert(start, text)
            field.edited(input.text)
        }
        Timer { id: noticeTimer; interval: 2500; onTriggered: field.notice = "" }

        height: Style.space(26)
        radius: Style.space(4)
        color: Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.06)
        border.width: 1
        border.color: invalid ? root.bad : Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, input.activeFocus ? 0.5 : 0.22)
        clip: true
        TextInput {
            id: input
            objectName: "fieldInput"
            anchors.fill: parent
            anchors.leftMargin: Style.space(7)
            anchors.rightMargin: Style.space(7)
            verticalAlignment: TextInput.AlignVCenter
            color: root.textColor
            selectionColor: root.accent
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            maximumLength: field.limit
            selectByMouse: true
            text: field.value
            onTextEdited: field.edited(text)
            onAccepted: field.accepted(text)
            // Ctrl+V and Shift+Insert: never let Qt read the clipboard; use the bounded reader.
            Keys.onPressed: function(event) {
                if (event.matches(StandardKey.Paste)) { event.accepted = true; root.requestPaste(field, false) }
            }
        }
        // The middle click would paste the primary selection natively: take it over.
        MouseArea {
            objectName: "middleClick"
            anchors.fill: parent
            acceptedButtons: Qt.MiddleButton
            onClicked: { input.forceActiveFocus(); root.requestPaste(field, true) }
        }
        Text {
            objectName: "noPasteMessage"
            visible: field.notice !== ""
            anchors.right: parent.right
            anchors.rightMargin: Style.space(6)
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: field.notice
            color: root.bad
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
        }
        Text {
            visible: input.text === "" && !input.activeFocus
            anchors.fill: input
            verticalAlignment: Text.AlignVCenter
            text: field.placeholder
            textFormat: Text.PlainText
            color: root.textColor
            opacity: 0.3
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            elide: Text.ElideRight
        }
    }

    component Chip: Rectangle {
        id: chip
        property string label: ""
        property bool on: true
        property bool removable: false
        signal clicked()
        signal removed()
        height: Style.space(24)
        width: Math.min(chipText.implicitWidth + Style.space(removable ? 34 : 20), root.width - Style.space(20))
        radius: height / 2
        color: on ? Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.30) : "transparent"
        border.width: 1
        border.color: on ? root.accent : Qt.rgba(root.textColor.r, root.textColor.g, root.textColor.b, 0.3)
        Text {
            id: chipText
            x: Style.space(10)
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, chip.width - Style.space(chip.removable ? 34 : 20))
            textFormat: Text.PlainText
            text: chip.label
            elide: Text.ElideRight
            color: root.textColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
        }
        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: chip.clicked() }
        Text {
            visible: chip.removable
            anchors.right: parent.right
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: "×"
            color: root.textColor
            font.pixelSize: Style.font.body
            MouseArea { anchors.fill: parent; anchors.margins: -4; cursorShape: Qt.PointingHandCursor; onClicked: chip.removed() }
        }
    }

    // A list of namespaces: chips with a "×" and an "add" box (Enter adds).
    component NamespaceList: Column {
        id: nl
        property string title: ""
        property var model: null
        property string prefix: ""          // "i" or "x" (problem keys)
        property string sectionKey: ""      // "include" or "exclude"
        property string pending: ""
        property string addError: ""
        signal pendingEdited(string text)
        width: parent ? parent.width : 0
        spacing: Style.space(4)

        Label { text: nl.title; opacity: 0.55 }
        Flow {
            width: parent.width
            spacing: Style.space(6)
            Repeater {
                model: nl.model
                delegate: Chip {
                    objectName: nl.prefix + "Chip"
                    label: model.value
                    removable: true
                    on: root.problem(nl.prefix + index) === ""
                    onRemoved: root.removeRow(nl.model, index)
                }
            }
        }
        Field {
            objectName: nl.sectionKey + "Add"
            width: parent.width
            limit: root.namespaceLimit
            placeholder: "add a namespace and press Enter"
            invalid: nl.addError !== "" || root.problem(nl.sectionKey) !== ""
            value: nl.pending
            onEdited: function(text) { nl.addError = ""; nl.pendingEdited(text) }
            onAccepted: function(text) {
                var err = root.addNamespace(nl.model, text)
                nl.addError = err
                if (err === "") { nl.pendingEdited(""); value = "" }
            }
        }
        Problem { message: nl.addError !== "" ? nl.addError : root.problem(nl.sectionKey) }
        Repeater {
            model: nl.model
            delegate: Problem { message: root.problem(nl.prefix + index) !== "" ? model.value + ": " + root.problem(nl.prefix + index) : "" }
        }
    }

    // ── The form ─────────────────────────────────────────────────────────────
    Card {
        objectName: "loadProblemCard"
        visible: root.loadProblem !== ""
        Caption { text: "CANNOT EDIT HERE" }
        Label { text: "The saved value of " + root.loadProblem + " is too large or has a shape this form cannot show without changing it. Edit config.json by hand." }
        Button { objectName: "closeProblem"; label: "Close"; onClicked: root.closed() }
    }

    Column {
        objectName: "form"
        width: parent.width
        spacing: Style.space(12)
        visible: !root.inReview && root.loadProblem === ""

        // Azure DevOps
        Card {
            Caption { text: "AZURE DEVOPS TARGETS" }
            Repeater {
                model: targets
                delegate: Column {
                    width: parent.width
                    spacing: Style.space(2)
                    Row {
                        width: parent.width
                        spacing: Style.space(6)
                        Field {
                            objectName: "targetOrganization"
                            width: (parent.width - Style.space(36)) * 0.6
                            limit: root.orgLimit
                            placeholder: "https://dev.azure.com/<organization>"
                            invalid: root.problem("t" + index + ".o") !== "" || root.problem("t" + index) !== ""
                            value: model.organization
                            onEdited: function(text) { root.setField(targets, index, "organization", text) }
                        }
                        Field {
                            objectName: "targetProject"
                            width: (parent.width - Style.space(36)) * 0.4
                            limit: root.projectLimit
                            placeholder: "project"
                            invalid: root.problem("t" + index + ".p") !== "" || root.problem("t" + index) !== ""
                            value: model.project
                            onEdited: function(text) { root.setField(targets, index, "project", text) }
                        }
                        RemoveButton { objectName: "removeTarget"; onClicked: root.removeRow(targets, index) }
                    }
                    Problem { message: root.problem("t" + index + ".o") }
                    Problem { message: root.problem("t" + index + ".p") }
                    Problem { message: root.problem("t" + index) }
                }
            }
            Problem { message: root.problem("targets") }
            Button {
                objectName: "addTarget"
                label: "+ Add target"
                enabledButton: targets.count < root.maxTargets
                onClicked: root.addTarget()
            }
        }

        // GitHub
        Card {
            Caption { text: "GITHUB REPOSITORIES" }
            Repeater {
                model: repos
                delegate: Column {
                    width: parent.width
                    spacing: Style.space(2)
                    Row {
                        width: parent.width
                        spacing: Style.space(6)
                        Field {
                            objectName: "repoField"
                            width: parent.width - Style.space(30)
                            limit: root.repoLimit
                            placeholder: "owner/repo"
                            invalid: root.problem("r" + index) !== ""
                            value: model.value
                            onEdited: function(text) { root.setField(repos, index, "value", text) }
                        }
                        RemoveButton { objectName: "removeRepo"; onClicked: root.removeRow(repos, index) }
                    }
                    Problem { message: root.problem("r" + index) }
                }
            }
            Problem { message: root.problem("repos") }
            Button {
                objectName: "addRepo"
                label: "+ Add repository"
                enabledButton: repos.count < root.maxRepos
                onClicked: root.addRepo()
            }
        }

        // Kubernetes
        Card {
            Caption { text: "KUBERNETES" }
            Label { text: "Contexts"; opacity: 0.55 }
            Flow {
                objectName: "contextChips"
                width: parent.width
                spacing: Style.space(6)
                Repeater {
                    // The contexts kubectl lists, then the selected ones kubectl does not list.
                    model: {
                        root.rev
                        var names = (root.service && root.service.kubeContexts && root.service.kubeContexts.names) ? root.service.kubeContexts.names.slice(0, 100) : []
                        for (var i = 0; i < root.selectedContexts.length; i++)
                            if (names.indexOf(root.selectedContexts[i]) < 0) names.push(root.selectedContexts[i])
                        return names
                    }
                    delegate: Chip {
                        objectName: "contextChip"
                        label: modelData
                        on: { root.rev; return root.selectedContexts.indexOf(modelData) >= 0 }
                        onClicked: root.toggleContext(modelData)
                    }
                }
            }
            Hint {
                visible: root.service && root.service.kubeContexts.state === "loading"
                text: "Reading the contexts from kubectl…"
            }
            Hint {
                visible: root.service && root.service.kubeContexts.state === "error"
                text: "kubectl did not answer: " + (root.service ? root.service.kubeContexts.error : "")
            }
            Problem { message: root.problem("contexts") }
            Check {
                objectName: "allContexts"
                label: "Use all contexts"
                on: root.allContexts
                onToggled: { root.allContexts = !root.allContexts; root.touched() }
            }
            NamespaceList {
                objectName: "includeList"
                title: "Namespaces to show (empty = all)"
                model: included
                prefix: "i"
                sectionKey: "include"
                pending: root.pendingInclude
                onPendingEdited: function(text) { root.pendingInclude = text; root.touched() }
            }
            NamespaceList {
                objectName: "excludeList"
                title: "Namespaces to hide (wins over show)"
                model: excluded
                prefix: "x"
                sectionKey: "exclude"
                pending: root.pendingExclude
                onPendingEdited: function(text) { root.pendingExclude = text; root.touched() }
            }
        }

        // Development
        Card {
            Caption { text: "DEVELOPMENT" }
            Check {
                objectName: "mockData"
                label: "Use mock data"
                on: root.mockData
                onToggled: { root.mockData = !root.mockData; root.touched() }
            }
        }

        Label {
            objectName: "formStatus"
            opacity: 0.55
            text: root.problemCount > 0 ? "Fix the marked values to continue."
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
                enabledButton: root.dirty && root.problemCount === 0
                onClicked: root.review()
            }
        }
    }

    // ── Review ───────────────────────────────────────────────────────────────
    Card {
        objectName: "reviewCard"
        visible: root.inReview && root.loadProblem === ""

        Caption { text: "REVIEW CHANGES" }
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
        Hint { visible: root.service && root.service.editPreview.truncated && root.editState === "review"; text: "Only the first lines are shown here." }
        Hint { visible: root.service && root.service.editPreview.reformat && root.editState === "review"; text: "The file will also be re-formatted (2-space JSON); your other settings are kept as they are." }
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
