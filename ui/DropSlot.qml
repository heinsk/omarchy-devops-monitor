import QtQuick
import qs.Commons

// Dashed outline left where a card was lifted for dragging: it shows the card's
// place until it is dropped. Drawn with Canvas (plain QtQuick), purely presentational.
Canvas {
    id: root
    objectName: "dropSlot"

    property color tint: "white"

    antialiasing: true
    opacity: 0.55

    onTintChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        ctx.clearRect(0, 0, width, height)
        if (width < 4 || height < 4) return
        var r = Style.space(6)
        ctx.strokeStyle = tint
        ctx.lineWidth = 1
        ctx.setLineDash([4, 4])
        ctx.beginPath()
        ctx.moveTo(r + 0.5, 0.5)
        ctx.lineTo(width - r - 0.5, 0.5)
        ctx.arcTo(width - 0.5, 0.5, width - 0.5, r + 0.5, r)
        ctx.lineTo(width - 0.5, height - r - 0.5)
        ctx.arcTo(width - 0.5, height - 0.5, width - r - 0.5, height - 0.5, r)
        ctx.lineTo(r + 0.5, height - 0.5)
        ctx.arcTo(0.5, height - 0.5, 0.5, height - r - 0.5, r)
        ctx.lineTo(0.5, r + 0.5)
        ctx.arcTo(0.5, 0.5, r + 0.5, 0.5, r)
        ctx.stroke()
    }
}
