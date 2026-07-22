import os

from flask import Flask

from app.extensions import db


def create_app(config_overrides=None):
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "tenis2026.db")
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    if config_overrides:
        app.config.update(config_overrides)

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)

    from app.routes.players import players_bp
    from app.routes.tournaments import tournaments_bp
    from app.routes.rankings import rankings_bp

    app.register_blueprint(players_bp)
    app.register_blueprint(tournaments_bp)
    app.register_blueprint(rankings_bp)

    from app import models  # noqa: F401  (ensure models are registered before create_all)

    with app.app_context():
        db.create_all()

    @app.route("/")
    def index():
        from flask import redirect, url_for

        return redirect(url_for("tournaments.list_tournaments"))

    return app
