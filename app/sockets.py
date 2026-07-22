from flask_socketio import join_room

from app.extensions import socketio


@socketio.on("join_match")
def handle_join_match(data):
    match_id = data.get("match_id")
    if match_id is not None:
        join_room(f"match_{match_id}")
