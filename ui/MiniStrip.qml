import QtQuick

// A row of history blocks, one per character of `blocks` (see HistoryBlock for
// the letters). Used for the 24 hourly blocks of a namespace.
Row {
    id: root

    property string blocks: ""
    property color textColor: "white"

    spacing: 1
    height: 12

    Repeater {
        model: root.blocks.length
        delegate: HistoryBlock {
            width: Math.max(1, (root.width - (root.blocks.length - 1) * root.spacing) / root.blocks.length)
            height: root.height
            letter: root.blocks.charAt(index)
            textColor: root.textColor
        }
    }
}
