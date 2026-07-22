import pytest

from app import create_app
from app.extensions import db
from app.models import User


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
