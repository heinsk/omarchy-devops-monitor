"""ConfigEditor.qml: the safety rules of the settings editor, checked on its source.

These are static checks (they need no Qt). They fail when someone adds a process, a
clipboard read, rich text, or an unbounded or unguarded text box to the editor.
"""
import re
from support import *
import kubernetes as k8s

SRC = (REPO / "ConfigEditor.qml").read_text()
# Code without comments, so that explanations may use any word.
CODE = "\n".join(re.sub(r"//.*", "", line) for line in SRC.splitlines())


def blocks(kind):
    """The text of every `kind { ... }` block (braces matched)."""
    out = []
    for m in re.finditer(r"(?<![\w.])%s \{" % kind, CODE):
        depth, i = 0, m.end() - 1
        while i < len(CODE):
            depth += {"{": 1, "}": -1}.get(CODE[i], 0)
            if depth == 0:
                break
            i += 1
        out.append(CODE[m.start():i + 1])
    return out


READER = (REPO / "PasteReader.qml").read_text()
READER_CODE = "\n".join(re.sub(r"//.*", "", line) for line in READER.splitlines())

# 1. The editor starts nothing and reads no clipboard itself; only PasteReader starts a process.
check("imports only QtQuick and qs.Commons", re.findall(r"^import (.+)$", CODE, re.M) == ["QtQuick", "qs.Commons"], re.findall(r"^import (.+)$", CODE, re.M))
for word in ("Process", "Quickshell", "StdioCollector", "execDetached", "clipboard", "Clipboard", "wl-paste", "wl-copy", "/usr/bin", "XMLHttpRequest", "Qt.openUrlExternally", "Qt.createQmlObject", "eval("):
    check("no %r in the editor" % word, word not in CODE)
check("no paste() call (Qt's native paste is never used)", not re.search(r"\.paste\(|\bpaste\(", CODE))
check("exactly one PasteReader, and it is the only thing that starts a process", len(re.findall(r"\bPasteReader \{", CODE)) == 1)

# 1b. PasteReader: one process, an argument array, no shell, a time limit.
check("PasteReader imports only QtQuick and Quickshell.Io", re.findall(r"^import (.+)$", READER_CODE, re.M) == ["QtQuick", "Quickshell.Io"])
check("PasteReader has exactly one Process", len(re.findall(r"\bProcess \{", READER_CODE)) == 1)
check("its command is python3 + scripts/clipboard_read.py + the limit (+ --primary)", '["/usr/bin/python3", pluginDir + "/scripts/clipboard_read.py", String(Math.floor(limit))]' in READER_CODE and 'cmd.push("--primary")' in READER_CODE)
for word in ("sh -c", "bash", "/bin/sh", "execDetached", "Quickshell.exec", "environment", "workingDirectory"):
    check("PasteReader never uses %r" % word, word not in READER_CODE)
check("PasteReader has a watchdog that stops the process", "interval: 4000" in READER_CODE and "proc.running = false" in READER_CODE)
check("PasteReader runs one read at a time and checks the limit", "if (proc.running) return 0" in READER_CODE and "limit < 1 || limit > 200" in READER_CODE)
check("PasteReader passes on at most 800 characters of output", "text.length <= 800" in READER_CODE)

# 2. Every text drawn is plain text.
for fmt in ("RichText", "StyledText", "AutoText", "MarkdownText"):
    check("never Text.%s" % fmt, "Text." + fmt not in CODE)
bare = [b[:60] for b in blocks("Text") if "textFormat: Text.PlainText" not in b]
check("every Text sets textFormat: Text.PlainText (%d Text items)" % len(blocks("Text")), not bare and len(blocks("Text")) >= 8, bare)
check("the shared Label component is plain text", "textFormat: Text.PlainText" in blocks("component Label: Text")[0] if blocks("component Label: Text") else "textFormat: Text.PlainText" in CODE)

# 3. Every text box is bounded and has the paste guard.
inputs = blocks("TextInput")
check("there is exactly one TextInput (inside the guarded Field)", len(inputs) == 1, len(inputs))
check("it has a maximum length", "maximumLength: field.limit" in inputs[0])
check("it intercepts Ctrl+V / Shift+Insert (StandardKey.Paste) and accepts the event", "event.matches(StandardKey.Paste)" in inputs[0] and "event.accepted = true" in inputs[0])
check("the middle click is taken over", "acceptedButtons: Qt.MiddleButton" in CODE)
check("no other input type is used", not re.search(r"\b(TextField|TextArea|TextEdit|ComboBox|SpinBox|Drag\.|DropArea)\b", CODE))
limits = re.findall(r"^\s+limit: ([^\n]+)$", CODE, re.M)
uses = len(re.findall(r"(?<![\w.:] )(?<!component )\bField \{", CODE))
check("every Field instance sets a limit (%d of %d)" % (len(limits), uses), uses >= 4 and len(limits) == uses and all(l.startswith("root.") for l in limits), (uses, limits))

# 4. The limits of the form are the limits of the backend.
def const(name):
    return int(re.search(r"readonly property int %s: (\d+)" % name, CODE).group(1))
check("max contexts = backend", const("maxContexts") == k8s.MAX_CONTEXTS, (const("maxContexts"), k8s.MAX_CONTEXTS))
check("max namespaces = backend", const("maxNamespaces") == k8s.MAX_NS_FILTERS, (const("maxNamespaces"), k8s.MAX_NS_FILTERS))
import config_edit
for name, qml in (("MAX_TARGETS", "maxTargets"), ("MAX_REPOS", "maxRepos")):
    if hasattr(config_edit, name):
        check("max %s = backend" % qml, const(qml) == getattr(config_edit, name), (const(qml), getattr(config_edit, name)))
check("row caps are enforced when adding (targets, repos)", "targets.count < maxTargets" in CODE and "repos.count < maxRepos" in CODE)
check("a config that does not fit is not loaded", "loadProblem" in CODE and "_checkConfig" in CODE)

# 5. One write per Save, and only after a review.
calls = set(re.findall(r"service\.(\w+)\(", CODE))
check("the editor only calls these Service functions", calls == {"resetConfigEdit", "loadKubeContexts", "previewConfigEdit", "applyConfigEdit"}, calls)
check("applyConfigEdit is called once, from save()", len(re.findall(r"applyConfigEdit\(", CODE)) == 1 and "function save() { if (service) service.applyConfigEdit() }" in CODE)
check("Save is only offered in the review state", re.search(r'objectName: "confirmSave"\s+visible: root.editState === "review"', CODE) is not None)

# 6. Save is bound to the reviewed file: Service sends the preview's fingerprint with apply.
SERVICE = (REPO / "Service.qml").read_text()
check("Service sends the preview's fingerprint with apply", 'if (mode === "apply") cmd.push(_editBase)' in SERVICE)
check("Service refuses to apply without a well-formed fingerprint", '/^[0-9a-f]{64}$/.test(_editBase)' in SERVICE)
check("Service keeps the fingerprint only from a preview and forgets it after a stale answer", "root._editBase = base" in SERVICE and "if (obj.stale === true) { root._editPending = null; root._editBase = \"\" }" in SERVICE)
finish()
