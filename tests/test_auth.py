from flask import Blueprint
from flask_login import login_required

from app.access_control import roles_required
from app.extensions import db
from app.models import User


def make_user(username, password, role):
    user = User(username=username, role=role, first_name="Test", last_name=username)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


def login(client, username, password):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=True)


def test_password_is_hashed_not_plaintext(app):
    user = make_user("alice", "s3cret", User.ROLE_ADMIN)
    assert user.password_hash != "s3cret"
    assert user.check_password("s3cret")
    assert not user.check_password("wrong")


def test_login_with_correct_credentials_succeeds(client, app):
    make_user("alice", "s3cret", User.ROLE_ADMIN)
    response = login(client, "alice", "s3cret")
    assert response.status_code == 200
    with client.session_transaction() as sess:
        assert "_user_id" in sess


def test_login_with_wrong_password_fails(client, app):
    make_user("alice", "s3cret", User.ROLE_ADMIN)
    response = login(client, "alice", "wrong-password")
    assert b"Nespr\xc3\xa1vn\xc3\xa9" in response.data
    with client.session_transaction() as sess:
        assert "_user_id" not in sess


def test_logout_clears_session(client, app):
    make_user("alice", "s3cret", User.ROLE_ADMIN)
    login(client, "alice", "s3cret")
    client.post("/logout")
    with client.session_transaction() as sess:
        assert "_user_id" not in sess


def test_repeated_failed_logins_lock_out_the_ip(app, client):
    make_user("alice", "s3cret", User.ROLE_ADMIN)

    for _ in range(5):
        login(client, "alice", "wrong-password")

    response = login(client, "alice", "s3cret")  # correct password, but now locked out
    assert "Příliš".encode() in response.data
    with client.session_transaction() as sess:
        assert "_user_id" not in sess


def test_login_attempts_tracked_separately_per_app_instance(app, client):
    # A fresh app (as each test's `app` fixture creates) must not inherit
    # lockout state from a previous test's requests against a different app.
    make_user("alice", "s3cret", User.ROLE_ADMIN)
    response = login(client, "alice", "s3cret")
    with client.session_transaction() as sess:
        assert "_user_id" in sess


def test_roles_required_blocks_anonymous_and_wrong_role(app, client):
    probe_bp = Blueprint("probe", __name__)

    @probe_bp.route("/__probe/admin-only")
    @login_required
    @roles_required(User.ROLE_ADMIN)
    def admin_only():
        return "ok"

    app.register_blueprint(probe_bp)

    # anonymous -> Flask-Login redirects to the login page
    response = client.get("/__probe/admin-only")
    assert response.status_code == 302

    make_user("ref", "pw", User.ROLE_REFEREE)
    login(client, "ref", "pw")
    response = client.get("/__probe/admin-only")
    assert response.status_code == 403

    make_user("boss", "pw", User.ROLE_ADMIN)
    client.post("/logout")
    login(client, "boss", "pw")
    response = client.get("/__probe/admin-only")
    assert response.status_code == 200
