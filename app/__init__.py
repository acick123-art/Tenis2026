import os

import click
from flask import Flask
from flask_wtf.csrf import generate_csrf
from markupsafe import Markup

from app.extensions import csrf, db, login_manager, migrate, socketio


DEFAULT_DEV_SECRET_KEY = "dev-secret-key"


def create_app(config_overrides=None):
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", DEFAULT_DEV_SECRET_KEY)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "tenis2026.db")
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    # Cookie hardening: SameSite=Lax mitigates CSRF on its own for most
    # navigations; Secure is left to the deployer to enable once served
    # over HTTPS (forcing it on would break local http development).
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

    if config_overrides:
        app.config.update(config_overrides)

    if app.config["SECRET_KEY"] == DEFAULT_DEV_SECRET_KEY and not app.config.get("TESTING"):
        app.logger.warning(
            "Using the default development SECRET_KEY - set the SECRET_KEY "
            "environment variable before running this anywhere but local dev."
        )

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Pro přístup se prosím přihlas."
    socketio.init_app(app, async_mode="threading", cors_allowed_origins="*")

    from app import sockets  # noqa: F401  (registers socketio event handlers)

    from app import models  # noqa: F401  (ensure models are registered before create_all)
    from app.models import User

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    from app.routes.auth import auth_bp
    from app.routes.players import players_bp
    from app.routes.tournaments import tournaments_bp
    from app.routes.rankings import rankings_bp
    from app.routes.scoring import scoring_bp
    from app.routes.users import users_bp
    from app.routes.referee import referee_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(players_bp)
    app.register_blueprint(tournaments_bp)
    app.register_blueprint(rankings_bp)
    app.register_blueprint(scoring_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(referee_bp)

    if app.config.get("TESTING"):
        # Tests run against a throwaway (usually in-memory) database with no
        # migration history to speak of - just build the schema directly
        # from the current models. Everywhere else, schema changes go
        # through Flask-Migrate (`flask db upgrade`) so an existing database
        # gets ALTERed forward instead of silently staying stale.
        with app.app_context():
            db.create_all()

    @app.route("/")
    def index():
        from flask import redirect, url_for

        return redirect(url_for("tournaments.list_tournaments"))

    @app.context_processor
    def inject_csrf_field():
        def csrf_field():
            return Markup(f'<input type="hidden" name="csrf_token" value="{generate_csrf()}">')

        return dict(csrf_field=csrf_field)

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True)
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    @click.option("--first-name", default="")
    @click.option("--last-name", default="")
    def create_admin(username, password, first_name, last_name):
        """Create an admin user (or promote an existing one to admin)."""
        user = User.query.filter_by(username=username).first()
        if user is None:
            user = User(username=username, role=User.ROLE_ADMIN, first_name=first_name, last_name=last_name)
            db.session.add(user)
        else:
            user.role = User.ROLE_ADMIN
        user.set_password(password)
        db.session.commit()
        click.echo(f"Admin '{username}' je připraven.")

    return app
