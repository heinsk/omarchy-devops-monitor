import QtQuick
import qs.Commons

// The "Edit config.json" button. Outlined by default; `filled` makes it the
// primary action, used when nothing is enabled yet (the first thing anyone
// needs after installing).
Item {
    id: root

    property bool filled: false
    property color tint: "#4a90d9"
    property color textColor: "#e6e8ee"
    property color onFilledColor: "#070b14"
    property var fontFamily: Style.font.family

    signal clicked()

    implicitWidth: row.implicitWidth + Style.space(24)
    implicitHeight: row.implicitHeight + Style.space(14)
    width: implicitWidth
    height: implicitHeight

    Rectangle {
        anchors.fill: parent
        radius: Style.space(6)
        color: root.filled ? root.tint : Qt.rgba(root.tint.r, root.tint.g, root.tint.b,
                                                 area.containsMouse ? 0.22 : 0.12)
        border.width: root.filled ? 0 : 1
        border.color: root.tint
        opacity: root.filled && area.containsMouse ? 0.85 : 1.0
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: Style.space(8)

        Text {
            text: "\u270E"
            textFormat: Text.PlainText
            color: root.filled ? root.onFilledColor : root.tint
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            text: "Edit config.json"
            textFormat: Text.PlainText
            color: root.filled ? root.onFilledColor : root.textColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            font.bold: true
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
}
