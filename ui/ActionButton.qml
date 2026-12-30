import QtQuick
import qs.Commons

// A small text button in the style of "Show all" / "Hide list".
Item {
    id: root

    property string label: ""
    property color tint: "#89b4fa"
    property var fontFamily: Style.font.family
    property bool busy: false

    signal clicked()

    implicitWidth: text.implicitWidth + Style.space(16)
    implicitHeight: Style.space(20)
    width: implicitWidth
    height: implicitHeight
    opacity: busy ? 0.4 : 1.0

    Rectangle {
        anchors.fill: parent
        radius: Style.space(5)
        color: root.tint
        opacity: area.containsMouse ? 0.28 : 0.14
    }
    Text {
        id: text
        anchors.centerIn: parent
        text: root.label
        color: root.tint
        font.bold: true
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: root.busy ? Qt.ArrowCursor : Qt.PointingHandCursor
        onClicked: if (!root.busy) root.clicked()
    }
}
