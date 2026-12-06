"""Opening a pipeline row must not leave it waiting for ever, nor ask again for a run that ended.

These are static checks on the QML: the behaviour itself is exercised in the
offscreen harness, which is not part of the repository.
"""
from support import *

UI = REPO / "ui"

service = (REPO / "Service.qml").read_text()
table = (UI / "RunTable.qml").read_text()
panel = (UI / "Panel.qml").read_text()

# A request that is never started must still tell the row, or JobDetail.qml shows
# its spinner for ever (it shows "loading" whenever there is no record).
full = service.split("_maxDetailQueue)")[1].split("\n\n")[0] if "_maxDetailQueue)" in service else ""
check("a request refused because the queue is full sets a state on the row",
      "_setDetail(key" in full and '"error"' in full, full.strip()[:160])
check("... and keeps the jobs a row already has",
      'cur.state !== "done"' in full, full.strip()[:160])

check("closing a row can cancel its request", "function cancelJobDetail(key)" in service)
cancel = service.split("function cancelJobDetail(key)")[1].split("\n    }")[0]
check("... the one already running is left alone", "key === _detailKey) return" in cancel)
check("... and a cancelled row is forgotten, so opening it again asks afresh",
      "delete next[key]" in cancel and "_detailOrder.filter" in cancel)

check("the row asks again only while the run can still change",
      "detailRequested(dataKey, spec(), !finished)" in table, "force is not bound to `finished`")
check("... 'finished' is the set of states that cannot change",
      '["success", "failed", "cancelled", "skipped"].indexOf' in table)
check("closing a row reaches the service",
      "detailCancelled(dataKey)" in table and panel.count("onDetailCancelled") == 2
      and "cancelJobDetail(key)" in panel)

# scripts/job_detail.py: one 20 s call for the jobs, then annotation lookups that
# may start up to 40 s in, so the script's own worst case is about 60 s.
jd = (REPO / "scripts" / "job_detail.py").read_text()
budget = int(jd.split("GH_TOTAL_BUDGET")[1].split("=")[1].split("#")[0].strip())
per_call = int(jd.split("GH_API_TIMEOUT")[1].split("=")[1].split("#")[0].strip())
watchdog = int(service.split("id: detailWatchdog")[1].split("interval:")[1].split("\n")[0].strip()) / 1000
check("the watchdog waits longer than the script's own worst case",
      watchdog > budget + per_call, "watchdog %gs vs %gs" % (watchdog, budget + per_call))

check("the in-flight request is not dropped from the eviction order",
      "inFlight.concat(order)" in service)

finish()
