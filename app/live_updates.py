"""Broadcast helpers for the public monitor and any other tournament-wide
live viewers, distinct from the per-match `score_update` room used by the
referee scoring page.
"""

from app.extensions import socketio


def notify_tournament(tournament_id):
    socketio.emit("tournament_update", {}, room=f"tournament_{tournament_id}")


def notify_referee_dashboards():
    """Tells every open referee dashboard to reload - used for changes that
    affect *which* tournaments/matches show up there at all (a referee gets
    assigned/unassigned, a schedule or bracket gets generated, a tournament
    is deleted), as opposed to score changes within an already-known match,
    which the per-match socket room handles without a full reload.
    """
    socketio.emit("dashboard_update", {}, room="referee_dashboard")
