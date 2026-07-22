"""Broadcast helpers for the public monitor and any other tournament-wide
live viewers, distinct from the per-match `score_update` room used by the
referee scoring page.
"""

from app.extensions import socketio


def notify_tournament(tournament_id):
    socketio.emit("tournament_update", {}, room=f"tournament_{tournament_id}")
