import QtQuick
import qs.Commons

// The last 24 hours of one cluster, under its counters row:
//   LAST 24 H            48 half-hour blocks coloured by state
//   CONTAINER RESTARTS   one small bar per block
// An empty (outlined) block means "no data": the shell was not running.
// Hovering a block says when it was and what it recorded. Anything the history
// could not do (not saved, file replaced, still collecting) is said in a line
// of text; the rest of the card is never affected.
// The title is a button: it folds the strip away (hidden) and brings it back.
// That only hides it, the history keeps being recorded; the parent keeps the
// state and this item only reports the click.
Column {
    id: root

    property var history: null
    property color textColor: "white"
    property var fontFamily: Style.font.family
    property bool hidden: false

    signal hiddenToggled(bool hidden)

    readonly property int slots: 48
    readonly property real slotMs: 30 * 60 * 1000
    readonly property bool hasData: !!history && typeof history.strip === "string" && history.strip.length === slots
    readonly property string errorText: (!!history && typeof history.error === "string") ? history.error : ""
    readonly property var restarts: toArray(hasData ? history.restarts : null)
    readonly property real restartsMax: (hasData && typeof history.restartsMax === "number") ? history.restartsMax : 0
    readonly property bool reset: hasData && history.reset === true
    readonly property bool collecting: hasData && typeof history.seen === "number" && history.seen < 2
    readonly property real barHeight: Style.space(14)
    property int hovered: -1

    // Nested arrays arrive from the model as list-like objects, not JS arrays.
    function toArray(v) {
        var out = []
        if (v && typeof v.length === "number")
            for (var i = 0; i < v.length; i++) out.push(Number(v[i]) || 0)
        return out
    }

    function stateWord(letter) {
        return letter === "H" ? "healthy" : (letter === "W" ? "warning" : (letter === "F" ? "failed" : "no data"))
    }

    // Blocks are aligned to the half hour of the clock; the newest one is the current slot.
    function blockText(index) {
        var endMs = (Math.floor(Date.now() / slotMs) - (slots - 1 - index) + 1) * slotMs
        var text = Qt.formatTime(new Date(endMs - slotMs), "HH:mm") + " – " + Qt.formatTime(new Date(endMs), "HH:mm")
            + " · " + stateWord(history.strip.charAt(index))
        var n = restarts[index] || 0
        if (history.strip.charAt(index) !== "N" && n > 0)
            text += " · " + n + (n === 1 ? " restart" : " restarts")
        return text
    }

    width: parent ? parent.width : 0
    spacing: Style.space(2)
    visible: hasData || errorText !== ""

    Text {
        visible: root.errorText !== ""
        textFormat: Text.PlainText
        text: root.errorText
        width: root.width
        wrapMode: Text.WordWrap
        leftPadding: Style.space(2)
        topPadding: Style.space(2)
        color: "#f9e2af"
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
    }

    Text {
        visible: root.hasData && root.reset
        textFormat: Text.PlainText
        text: "History file could not be read. A new one was started; the earlier history is lost."
        width: root.width
        wrapMode: Text.WordWrap
        leftPadding: Style.space(2)
        topPadding: Style.space(2)
        color: "#f9e2af"
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
    }

    Item {
        id: titleRow
        objectName: "historyTitle"
        visible: root.hasData
        width: root.width
        height: title.implicitHeight + Style.space(6)

        Rectangle {
            anchors.fill: parent
            radius: Style.space(4)
            color: root.textColor
            opacity: titleMouse.containsMouse ? 0.08 : 0
        }
        Row {
            x: Style.space(2)
            y: Style.space(4)
            spacing: Style.space(6)
            CollapseChevron {
                open: !root.hidden
                tint: root.textColor
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                id: title
                text: "LAST 24 H"
                color: root.textColor
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
                opacity: 0.4
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                visible: root.hidden
                text: "hidden"
                color: root.textColor
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                opacity: 0.4
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        MouseArea {
            id: titleMouse
            objectName: "historyTitleToggle"
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.hiddenToggled(!root.hidden)
        }
    }

    Item {
        id: chart
        objectName: "historyChart"
        visible: root.hasData && !root.hidden
        width: root.width - Style.space(4)
        x: Style.space(2)
        height: Style.space(12) + Style.space(3) + root.barHeight

        readonly property real gap: 2
        readonly property real blockW: Math.max(1, (width - (root.slots - 1) * gap) / root.slots)

        Row {
            id: stateRow
            spacing: chart.gap
            Repeater {
                model: root.hasData ? root.slots : 0
                delegate: HistoryBlock {
                    width: chart.blockW
                    height: Style.space(12)
                    letter: root.history.strip.charAt(index)
                    textColor: root.textColor
                }
            }
        }
        Row {
            id: restartRow
            y: Style.space(12) + Style.space(3)
            spacing: chart.gap
            height: root.barHeight
            Repeater {
                model: root.hasData ? root.slots : 0
                delegate: Item {
                    width: chart.blockW
                    height: root.barHeight
                    readonly property real count: root.restarts[index] || 0
                    Rectangle {
                        width: parent.width
                        height: parent.count <= 0 ? 1 : Math.max(3, parent.count / Math.max(1, root.restartsMax) * root.barHeight)
                        anchors.bottom: parent.bottom
                        radius: 1
                        color: parent.count >= 5 ? "#e05050" : (parent.count > 0 ? "#f9e2af" : root.textColor)
                        opacity: parent.count > 0 ? 0.85 : 0.18
                    }
                }
            }
        }
        MouseArea {
            id: hover
            objectName: "historyHover"
            anchors.fill: parent
            hoverEnabled: true
            onPositionChanged: function(mouse) {
                root.hovered = Math.max(0, Math.min(root.slots - 1, Math.floor(mouse.x / (chart.width / root.slots))))
            }
            onExited: root.hovered = -1
        }
        Rectangle {
            id: tip
            objectName: "historyTip"
            visible: root.hovered >= 0
            z: 2
            y: -tipText.implicitHeight - Style.space(10)
            x: Math.max(0, Math.min(chart.width - width, (root.hovered + 0.5) * (chart.width / root.slots) - width / 2))
            width: tipText.implicitWidth + Style.space(12)
            height: tipText.implicitHeight + Style.space(6)
            radius: Style.space(4)
            color: "#161d30"
            border.width: 1
            border.color: "#2a3350"
            Text {
                id: tipText
                anchors.centerIn: parent
                textFormat: Text.PlainText
                text: root.hovered >= 0 && root.hasData ? root.blockText(root.hovered) : ""
                color: "#e6e8ee"
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
            }
        }
    }

    Item {
        visible: root.hasData && !root.hidden
        width: root.width - Style.space(4)
        x: Style.space(2)
        height: visible ? axisLeft.implicitHeight : 0
        Text { id: axisLeft; text: "24 h ago"; color: root.textColor; opacity: 0.45; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "12 h"; color: root.textColor; opacity: 0.45; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
        Text { anchors.right: parent.right; text: "now"; color: root.textColor; opacity: 0.45; font.family: root.fontFamily; font.pixelSize: Style.font.caption }
    }

    Text {
        visible: root.collecting && !root.hidden
        text: "Collecting history… the strip fills in as time passes."
        leftPadding: Style.space(2)
        color: root.textColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        opacity: 0.55
    }
}
