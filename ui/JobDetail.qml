import QtQuick
import qs.Commons

// Jobs (or release stages) of one run with their tasks, shown under an
// expanded row. The failing task is highlighted and its error message is
// shown under it, with a Copy icon.
//
//   groups = [ { name, stage?, status, durationSec?, messages: [str],
//                tasks: [ { name, status, durationSec?, messages: [str] } ] } ]
//
// Data comes from scripts/job_detail.py (Azure DevOps builds, GitHub runs)
// or from the release that the Azure DevOps refresh already read (stages).
// Everything is displayed as plain text.
Rectangle {
    id: root
    objectName: "jobDetail"

    property string loadState: "done"     // loading | done | error
    property var groups: []
    property string error: ""
    property color textColor: "white"
    property var fontFamily: Style.font.family

    // Each job can be opened or closed on its own. What is open is kept by the
    // panel (`openGroups`), not here, because a refresh rebuilds these lists.
    // A job the person has not touched follows the default below.
    property string detailKey: ""         // identifies the run these jobs belong to
    property var openGroups: ({})
    // Carries the state the job should take, not a request to flip the
    // stored value: a job absent from the map follows the default below,
    // so flipping what is stored would get the first click wrong.
    signal toggleGroup(string key, bool open)

    // Asks the host to open a job's or a step's own page. The address comes
    // from the backend, which builds and checks it; the host checks it again
    // before handing it to the browser.
    signal openUrl(string url)

    // Width kept for the link icon, so every duration lines up whether or not
    // a job or step has a page of its own.
    readonly property real linkWidth: Style.space(16) + Style.space(8)

    // The columns of the table this block sits in (the shares are RunHeader's:
    // Name 46%, Status 17%, Last 11%, Time 11%, Link 15%). RunTable gives this
    // block exactly the width the header measures its columns against, and the
    // Column inside is inset by Style.space(8), which the Name and Link cells
    // give back. So a job's time falls under the Time heading instead of
    // floating beside its link. Status and Last stay empty: a job's state is
    // already the icon beside its name.
    readonly property real _statusW: width * 0.17
    readonly property real _lastW: width * 0.11
    readonly property real _timeW: width * 0.11
    readonly property real _linkCol: width * 0.15 - Style.space(8)
    function _nameW(indent) {
        return Math.max(Style.space(40), width * 0.46 - Style.space(8) - indent)
    }

    // The address the backend built for this job or step, if any.
    function _url(item) {
        var u = item && item.url
        return (typeof u === "string" && u.length > 0 && u.length <= 300) ? u : ""
    }

    function groupKey(index, g) {
        return detailKey + "#" + index + "#" + _clip(g && g.name, 120)
    }

    // Untouched: a job that failed opens, so its failing task and message are
    // there to read; the rest stay closed.
    function groupOpen(index, g) {
        var stored = openGroups[groupKey(index, g)]
        if (stored === undefined) return _status(g && g.status) === "failed"
        return stored === true
    }

    // Objects reached through a Repeater's modelData are not always real JS
    // arrays (Array.isArray() is false for them), so lists are recognised by
    // their length instead.
    function _arr(v) { return (v && typeof v === "object" && typeof v.length === "number") ? v : [] }

    readonly property var _groups: _arr(groups)

    function _clip(s, n) {
        return String(s === undefined || s === null ? "" : s)
            .replace(/[\u0000-\u001f\u007f-\u009f​-‏‪-‮⁠-⁤⁦-⁯﻿]/g, "")
            .substring(0, n)
    }

    function duration(sec) {
        if (typeof sec !== "number" || !isFinite(sec) || sec < 0) return ""
        var s = Math.floor(sec)
        if (s < 60) return s + "s"
        var m = Math.floor(s / 60)
        if (m >= 10 || s % 60 === 0) return m + "m"
        return m + "m " + (s % 60) + "s"
    }

    function _status(s) {
        return ["success", "failed", "running", "pending", "cancelled", "skipped"].indexOf(s) >= 0 ? s : "unknown"
    }

    width: parent ? parent.width : 0
    implicitHeight: col.implicitHeight + Style.space(10)
    height: implicitHeight
    radius: Style.space(5)
    color: Qt.rgba(textColor.r, textColor.g, textColor.b, 0.04)
    border.width: 1
    border.color: Qt.rgba(textColor.r, textColor.g, textColor.b, 0.14)

    Column {
        id: col
        x: Style.space(8)
        y: Style.space(5)
        width: root.width - Style.space(16)
        spacing: Style.space(2)

        Text {
            objectName: "detailLoading"
            visible: root.loadState === "loading"
            textFormat: Text.PlainText
            text: "Loading details…"
            color: root.textColor; opacity: 0.6
            font.family: root.fontFamily; font.pixelSize: Style.font.caption
        }
        Text {
            objectName: "detailError"
            visible: root.loadState === "error"
            textFormat: Text.PlainText
            width: parent.width
            wrapMode: Text.Wrap
            text: "Could not load the details" + (root.error !== "" ? ": " + root._clip(root.error, 200) : "")
            color: "#e05050"
            font.family: root.fontFamily; font.pixelSize: Style.font.caption
        }
        Text {
            objectName: "detailEmpty"
            visible: root.loadState === "done" && root._groups.length === 0
            textFormat: Text.PlainText
            text: "No job details for this run"
            color: root.textColor; opacity: 0.5
            font.family: root.fontFamily; font.pixelSize: Style.font.caption
        }

        Repeater {
            model: root.loadState === "done" ? root._groups : []
            delegate: Column {
                id: grp
                width: col.width
                spacing: Style.space(1)
                readonly property var g: modelData || ({})
                readonly property string key: root.groupKey(index, grp.g)
                readonly property bool open: root.groupOpen(index, grp.g)
                readonly property bool hasContent:
                    root._arr(grp.g.tasks).length > 0 || root._arr(grp.g.messages).length > 0

                Item {
                    width: parent.width
                    height: header.implicitHeight

                    MouseArea {
                        objectName: "jobToggle"
                        anchors.fill: parent
                        enabled: grp.hasContent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.toggleGroup(grp.key, !grp.open)
                    }

                    Row {
                        id: header
                        width: parent.width
                        spacing: 0

                        Row {                                   // Name
                            width: root._nameW(0)
                            spacing: Style.space(6)
                            anchors.verticalCenter: parent.verticalCenter
                            CollapseChevron {
                                objectName: "jobChevron"
                                open: grp.open
                                tint: root.textColor
                                // Kept in the layout when there is nothing to
                                // open, so every job name starts in line.
                                opacity: grp.hasContent ? 0.6 : 0
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            StatusIcon {
                                status: root._status(grp.g.status)
                                size: Style.space(13)
                                mutedColor: root.textColor
                                animate: false
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                objectName: "groupName"
                                textFormat: Text.PlainText
                                text: root._clip((grp.g.stage ? grp.g.stage + " · " : "") + (grp.g.name || ""), 120)
                                width: parent.width - Style.space(10) - Style.space(13) - Style.space(6) * 2
                                elide: Text.ElideRight
                                color: root.textColor
                                opacity: grp.g.status === "failed" ? 1.0 : 0.85
                                font.family: root.fontFamily; font.pixelSize: Style.font.caption; font.bold: true
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                        Item { width: root._statusW; height: 1 }    // Status
                        Item { width: root._lastW; height: 1 }      // Last
                        Text {                                      // Time
                            objectName: "jobTime"
                            width: root._timeW
                            textFormat: Text.PlainText
                            text: root.duration(grp.g.durationSec)
                            color: root.textColor; opacity: 0.55
                            elide: Text.ElideRight
                            font.family: root.fontFamily; font.pixelSize: Style.font.caption
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Item {                                      // Link
                            width: root._linkCol
                            height: jobLink.height
                            anchors.verticalCenter: parent.verticalCenter
                            LinkIcon {
                                id: jobLink
                                objectName: "jobLink"
                                width: root.linkWidth
                                anchors.horizontalCenter: parent.horizontalCenter
                                active: root._url(grp.g) !== ""
                                mutedColor: root.textColor
                                onClicked: root.openUrl(root._url(grp.g))
                            }
                        }
                    }
                }

                Repeater {
                    model: grp.open ? root._arr(grp.g.messages) : []
                    delegate: ErrorMessage {
                        x: Style.space(19)
                        width: grp.width - Style.space(19)
                        message: String(modelData)
                        textColor: root.textColor
                        fontFamily: root.fontFamily
                    }
                }

                Repeater {
                    model: grp.open ? root._arr(grp.g.tasks) : []
                    delegate: Column {
                        id: tk
                        x: Style.space(19)
                        width: grp.width - Style.space(19)
                        spacing: Style.space(1)
                        readonly property var t: modelData || ({})
                        Rectangle {
                            width: parent.width
                            height: taskRow.height + Style.space(2)
                            radius: Style.space(3)
                            color: tk.t.status === "failed" ? Qt.rgba(0.88, 0.31, 0.31, 0.08) : "transparent"
                            Row {
                                id: taskRow
                                x: Style.space(4)
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - Style.space(8)
                                spacing: 0

                                Row {                               // Name
                                    // Indented by the step's own inset
                                    // (19 + 4), so the cells after it stay in
                                    // line with the job's and the table's.
                                    width: root._nameW(Style.space(23))
                                    spacing: Style.space(6)
                                    anchors.verticalCenter: parent.verticalCenter
                                    StatusIcon {
                                        status: root._status(tk.t.status)
                                        size: Style.space(11)
                                        mutedColor: root.textColor
                                        animate: false
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                    Text {
                                        objectName: "taskName"
                                        textFormat: Text.PlainText
                                        text: root._clip(tk.t.name, 100)
                                        width: parent.width - Style.space(11) - Style.space(6)
                                        elide: Text.ElideRight
                                        color: tk.t.status === "failed" ? "#e05050" : root.textColor
                                        opacity: tk.t.status === "failed" ? 1.0 : 0.7
                                        font.family: root.fontFamily; font.pixelSize: Style.font.caption
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                }
                                Item { width: root._statusW; height: 1 }   // Status
                                Item { width: root._lastW; height: 1 }     // Last
                                Text {                                     // Time
                                    objectName: "taskTime"
                                    width: root._timeW
                                    textFormat: Text.PlainText
                                    text: root.duration(tk.t.durationSec)
                                    color: root.textColor; opacity: 0.45
                                    elide: Text.ElideRight
                                    font.family: root.fontFamily; font.pixelSize: Style.font.caption
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                                Item {                                     // Link
                                    width: root._linkCol - Style.space(4)
                                    height: stepLink.height
                                    anchors.verticalCenter: parent.verticalCenter
                                    LinkIcon {
                                        id: stepLink
                                        objectName: "stepLink"
                                        width: root.linkWidth
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        active: root._url(tk.t) !== ""
                                        mutedColor: root.textColor
                                        onClicked: root.openUrl(root._url(tk.t))
                                    }
                                }
                            }
                        }
                        Repeater {
                            model: root._arr(tk.t.messages)
                            delegate: ErrorMessage {
                                x: Style.space(14)
                                width: tk.width - Style.space(14)
                                message: String(modelData)
                                textColor: root.textColor
                                fontFamily: root.fontFamily
                            }
                        }
                    }
                }
            }
        }
    }
}
