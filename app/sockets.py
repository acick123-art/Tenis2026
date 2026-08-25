from flask_socketio import join_room

from app.extensions import socketio


@socketio.on("join_match")
def handle_join_match(data):
    match_id = data.get("match_id")
    if match_id is not None:
        join_room(f"match_{match_id}")


@socketio.on("join_tournament")
def handle_join_tournament(data):
    tournament_id = data.get("tournament_id")
    if tournament_id is not None:
        join_room(f"tournament_{tournament_id}")


@socketio.on("join_referee_dashboard")
def handle_join_referee_dashboard(_data=None):
    join_room("referee_dashboard")
