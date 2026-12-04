import QtQuick
import Quickshell.Io

// Reads ONE line of text from the clipboard (or the primary selection) for a text box
// of the settings editor, through scripts/clipboard_read.py, which limits the read in
// bytes and in time and stops everything it started (see that file).
//
//   start(limit, primary)  -> a request number (> 0), or 0 when a read is already running
//   finished(request, code, text)  code 0 = ok; 2 too long, 3 nothing to paste,
//                                  4 not installed, 5 failed / too slow, 6 not one plain line
//
// Only one read runs at a time. The command is an argument array (no shell). This is the
// ONLY place in the editor that starts a process.
Item {
    id: reader
    visible: false

    property string pluginDir: ""
    readonly property bool busy: proc.running

    signal finished(int request, int code, string text)

    property int _request: 0
    property string _out: ""

    function start(limit, primary) {
        if (proc.running) return 0
        if (pluginDir === "" || typeof limit !== "number" || limit < 1 || limit > 200) return 0
        _request += 1
        _out = ""
        var cmd = ["/usr/bin/python3", pluginDir + "/scripts/clipboard_read.py", String(Math.floor(limit))]
        if (primary === true) cmd.push("--primary")
        proc.command = cmd
        proc.running = true
        watchdog.restart()
        return _request
    }

    Process {
        id: proc
        running: false
        stdout: StdioCollector {
            waitForEnd: true
            onStreamFinished: reader._out = text
        }
        onExited: function(exitCode) {
            watchdog.stop()
            // The script prints at most 200 characters; anything else is not from it.
            var text = String(reader._out || "")
            reader.finished(reader._request, exitCode, text.length <= 800 ? text : "")
        }
    }
    // The script gives up by itself after 2 seconds; this only covers a script that does not start.
    Timer {
        id: watchdog
        interval: 4000
        repeat: false
        onTriggered: { if (proc.running) proc.running = false }
    }
}
