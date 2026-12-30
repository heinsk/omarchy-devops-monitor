import QtQuick

// One block of a history strip: H healthy, W warning, F failed, anything else
// (N) = no data. "No data" is drawn as an outline so it can never be mistaken
// for a failure: the shell was simply not running then.
Rectangle {
    id: root

    property string letter: "N"
    property color textColor: "white"

    readonly property bool noData: letter !== "H" && letter !== "W" && letter !== "F"

    radius: 2
    color: noData ? "transparent" : (letter === "H" ? "#4ec94e" : (letter === "W" ? "#f9e2af" : "#e05050"))
    opacity: noData ? 0.4 : 0.85
    border.width: noData ? 1 : 0
    border.color: textColor
}
