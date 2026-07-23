import os

from app import create_app
from app.extensions import socketio

app = create_app()

if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    # This app is meant to run on a local machine/LAN during a tournament,
    # not as a hardened public deployment - Werkzeug's dev server refuses
    # to start outside debug mode without this explicit opt-in.
    socketio.run(app, debug=debug, allow_unsafe_werkzeug=True)
