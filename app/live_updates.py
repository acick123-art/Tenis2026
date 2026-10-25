"""Broadcast helpers for the public monitor and any other tournament-wide
live viewers, distinct from the per-match `score_update` room used by the
referee scoring page.
"""

import threading
from collections import defaultdict

from app.extensions import socketio

# A monotonic per-tournament counter, bumped every time notify_tournament()
# fires. The monitor page embeds the value it was rendered with and, on
# every socket connect, asks /monitor/version whether that's still current -
# a fast-scoring referee can easily fire several points within the single
# reload a tournament_update triggers (page unload -> fresh page -> socket
# reconnect), and any event broadcast into that gap has nowhere to land and
# is gone for good, so the monitor can't just wait to be told again. This is
# in-process/in-memory (matches the room membership Flask-SocketIO itself
# already keeps in memory) - fine since the app runs as a single process,
# and it's disposable bookkeeping, not domain data worth persisting.
_tournament_versions = defaultdict(int)
_tournament_versions_lock = threading.Lock()


def notify_tournament(tournament_id):
    with _tournament_versions_lock:
        _tournament_versions[tournament_id] += 1
    socketio.emit("tournament_update", {}, room=f"tournament_{tournament_id}")


def get_tournament_version(tournament_id):
    return _tournament_versions[tournament_id]


def notify_referee_dashboards():
    """Tells every open referee dashboard to reload outright - used for
    changes that affect *which* tournaments/matches show up there at all
    (a referee gets assigned/unassigned, a schedule or bracket gets
    generated, a tournament is deleted), as opposed to score changes within
    an already-known match, which the per-match socket room handles
    without a full reload.
    """
    socketio.emit("dashboard_update", {}, room="referee_dashboard")


def notify_bracket_advanced():
    """A bracket match just finished (or had its finish undone) - distinct
    from notify_referee_dashboards() above because this happens far more
    often, during ordinary live play, and only ever means "a match may
    have newly become ready (or un-ready)": the dashboard just needs to
    check for newly-ready matches to add as tabs, not reload outright -
    reloading would also wipe out every OTHER open tab's own still-open
    "Zápas dokončen / Vrátit poslední bod" correction view, which (like
    Socket.IO room membership) only ever exists in that tab's own DOM, not
    on the server. See dashboard.html's syncTabs().
    """
    socketio.emit("bracket_advanced", {}, room="referee_dashboard")
