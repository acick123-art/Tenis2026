import pytest

from app import create_app
from app.extensions import db
from app.models import TournamentReferee, User


@pytest.fixture
def app():
    application = create_app({
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
    })
    with application.app_context():
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login_as(client, username, password):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=True)


@pytest.fixture
def admin_client(app, client):
    user = User(username="admin", role=User.ROLE_ADMIN, first_name="Admin", last_name="User")
    user.set_password("adminpass")
    db.session.add(user)
    db.session.commit()
    login_as(client, "admin", "adminpass")
    return client


def assign_referee(tournament_id, username="ref", password="refpass"):
    """Create (or reuse) a referee user and assign them to a tournament -
    generating a group schedule or bracket now requires at least one
    referee, so most tests that exercise that flow need this first."""
    user = User.query.filter_by(username=username).first()
    if user is None:
        user = User(username=username, role=User.ROLE_REFEREE, first_name="Ref", last_name=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
    if not TournamentReferee.query.filter_by(tournament_id=tournament_id, user_id=user.id).first():
        db.session.add(TournamentReferee(tournament_id=tournament_id, user_id=user.id))
        db.session.commit()
    return user
