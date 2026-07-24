import os

from app import create_app
from app.extensions import socketio

app = create_app()

if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    # Binding only to 127.0.0.1 (Flask-SocketIO's default) makes the app
    # reachable from this machine alone - no firewall rule can fix that,
    # since the OS never even sees a connection attempt from another
    # device as one meant for this process. 0.0.0.0 listens on every
    # network interface so referees on other phones/tablets on the same
    # Wi-Fi/LAN can reach it too.
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    # This app is meant to run on a local machine/LAN during a tournament,
    # not as a hardened public deployment - Werkzeug's dev server refuses
    # to start outside debug mode without this explicit opt-in.
    socketio.run(app, host=host, port=port, debug=debug, allow_unsafe_werkzeug=True)
