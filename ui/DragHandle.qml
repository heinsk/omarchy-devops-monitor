import QtQuick
import qs.Commons

// Six-dot grip in front of a provider's name. Only this handle starts a drag, so
// a click anywhere else in the header still collapses the card and the panel
// still scrolls. It only reports how far the pointer moved; the Status tab
// decides what that means. Plain MouseArea (no pointer handler), so the press
// is never shared with the collapse click underneath.
Item {
    id: root
    objectName: "dragHandle"

    property color tint: "white"
    readonly property bool pressed: area.pressed

    // dy: pointer movement since the press, in window pixels (the card moves with
    // the pointer, so item coordinates would drift).
    signal moved(real dy)
    // sceneX: where the pointer was released, so a drop far to the side can cancel.
    signal finished(real dy, real sceneX)
    signal cancelled()

    width: Style.space(10)
    height: Style.space(14)

    Grid {
        anchors.centerIn: parent
        columns: 2
        rowSpacing: Style.space(2)
        columnSpacing: Style.space(3)
        opacity: area.pressed || area.containsMouse ? 0.9 : 0.45
        Repeater {
            model: 6
            delegate: Rectangle {
                width: Style.space(2)
                height: Style.space(2)
                radius: width / 2
                color: root.tint
            }
        }
    }

    MouseArea {
        id: area
        objectName: "dragHandleArea"
        // A little larger than the dots: they are small to hit.
        anchors.fill: parent
        anchors.margins: -Style.space(4)
        acceptedButtons: Qt.LeftButton
        hoverEnabled: true
        preventStealing: true          // the panel scrolls; once pressed here, the drag is ours
        cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor

        property real startY: 0

        onPressed: function(mouse) { startY = mapToItem(null, mouse.x, mouse.y).y }
        onPositionChanged: function(mouse) {
            if (pressed) root.moved(mapToItem(null, mouse.x, mouse.y).y - startY)
        }
        onReleased: function(mouse) {
            var p = mapToItem(null, mouse.x, mouse.y)
            root.finished(p.y - startY, p.x)
        }
        onCanceled: root.cancelled()
    }
}
