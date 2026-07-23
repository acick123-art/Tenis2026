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


def test_admin_can_list_users(admin_client):
    response = admin_client.get("/users/")
    assert response.status_code == 200
    assert b"admin" in response.data


def test_non_admin_cannot_access_user_management(app, client):
    make_user("ref", "pw", User.ROLE_REFEREE)
    login(client, "ref", "pw")
    assert client.get("/users/").status_code == 403
    assert client.get("/users/new").status_code == 403


def test_anonymous_redirected_to_login(client):
    response = client.get("/users/")
    assert response.status_code == 302


def test_admin_can_create_user(admin_client):
    response = admin_client.post(
        "/users/new",
        data={
            "username": "newref",
            "first_name": "Nový",
            "last_name": "Rozhodčí",
            "role": User.ROLE_REFEREE,
            "password": "s3cret",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    user = User.query.filter_by(username="newref").first()
    assert user is not None
    assert user.role == User.ROLE_REFEREE
    assert user.check_password("s3cret")


def test_cannot_create_user_with_duplicate_username(admin_client):
    make_user("existing", "pw", User.ROLE_EDITOR)
    response = admin_client.post(
        "/users/new",
        data={
            "username": "existing",
            "first_name": "",
            "last_name": "",
            "role": User.ROLE_REFEREE,
            "password": "s3cret",
        },
        follow_redirects=True,
    )
    assert "existuje".encode() in response.data
    assert User.query.filter_by(username="existing").count() == 1


def test_admin_can_edit_user_role_and_reset_password(admin_client):
    user = make_user("someone", "oldpass", User.ROLE_REFEREE)
    response = admin_client.post(
        f"/users/{user.id}/edit",
        data={
            "username": "someone",
            "first_name": "Some",
            "last_name": "One",
            "role": User.ROLE_EDITOR,
            "password": "newpass",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    db.session.refresh(user)
    assert user.role == User.ROLE_EDITOR
    assert user.check_password("newpass")
    assert not user.check_password("oldpass")


def test_editing_without_password_keeps_old_password(admin_client):
    user = make_user("someone", "oldpass", User.ROLE_REFEREE)
    admin_client.post(
        f"/users/{user.id}/edit",
        data={"username": "someone", "first_name": "", "last_name": "", "role": User.ROLE_REFEREE, "password": ""},
        follow_redirects=True,
    )
    db.session.refresh(user)
    assert user.check_password("oldpass")


def test_admin_cannot_remove_own_admin_role(admin_client):
    admin = User.query.filter_by(username="admin").first()
    response = admin_client.post(
        f"/users/{admin.id}/edit",
        data={
            "username": "admin",
            "first_name": "Admin",
            "last_name": "User",
            "role": User.ROLE_REFEREE,
            "password": "",
        },
        follow_redirects=True,
    )
    assert "sám sobě".encode() in response.data
    db.session.refresh(admin)
    assert admin.role == User.ROLE_ADMIN


def test_admin_cannot_delete_own_account(admin_client):
    admin = User.query.filter_by(username="admin").first()
    response = admin_client.post(f"/users/{admin.id}/delete", follow_redirects=True)
    assert "vlastní účet".encode() in response.data
    assert User.query.get(admin.id) is not None


def test_admin_can_delete_other_user(admin_client):
    user = make_user("gone", "pw", User.ROLE_REFEREE)
    response = admin_client.post(f"/users/{user.id}/delete", follow_redirects=True)
    assert response.status_code == 200
    assert User.query.get(user.id) is None
