from app.extensions import db
from app.models import Match, Player, Tournament, TournamentReferee, User
from conftest import assign_referee


def create_tournament(client, name="Referee Cup", format="singles"):
    client.post("/tournaments/new", data={"name": name, "event_date": "", "format": format})
    return Tournament.query.filter_by(name=name).first()


def create_player(client, name):
    client.post("/players/new", data={"name": name, "email": ""})


def make_user(username, password, role):
    user = User(username=username, role=role, first_name="Test", last_name=username)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


def login(client, username, password):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=True)


def make_single_match_tournament(client):
    tournament = create_tournament(client)
    for name in ["X", "Y"]:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["X", "Y"]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/generate")
    db.session.refresh(tournament)
    match = Match.query.filter_by(tournament_id=tournament.id).first()
    return tournament, match


# --- assigning/removing referees ---


def test_admin_can_assign_and_remove_referee(admin_client, app):
    tournament = create_tournament(admin_client)
    ref = make_user("ref1", "pw", User.ROLE_REFEREE)

    resp = admin_client.post(f"/tournaments/{tournament.id}/referees", data={"user_id": ref.id})
    assert resp.status_code == 302
    assignment = TournamentReferee.query.filter_by(tournament_id=tournament.id, user_id=ref.id).first()
    assert assignment is not None

    resp = admin_client.post(f"/tournaments/{tournament.id}/referees/{assignment.id}/delete")
    assert resp.status_code == 302
    assert TournamentReferee.query.filter_by(id=assignment.id).first() is None


def test_cannot_assign_non_referee_user(admin_client, app):
    tournament = create_tournament(admin_client)
    editor = make_user("ed1", "pw", User.ROLE_EDITOR)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/referees", data={"user_id": editor.id}, follow_redirects=True
    )
    assert "Neplatn".encode() in resp.data
    assert TournamentReferee.query.filter_by(tournament_id=tournament.id).count() == 0


def test_cannot_assign_same_referee_twice(admin_client, app):
    tournament = create_tournament(admin_client)
    ref = make_user("ref2", "pw", User.ROLE_REFEREE)
    admin_client.post(f"/tournaments/{tournament.id}/referees", data={"user_id": ref.id})

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/referees", data={"user_id": ref.id}, follow_redirects=True
    )
    assert "už je".encode() in resp.data
    assert TournamentReferee.query.filter_by(tournament_id=tournament.id, user_id=ref.id).count() == 1


def test_referee_assignment_requires_staff_role(client, app):
    tournament = Tournament(name="Locked Referees")
    db.session.add(tournament)
    db.session.commit()

    resp = client.post(f"/tournaments/{tournament.id}/referees", data={"user_id": 1})
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]

    make_user("ref3", "pw", User.ROLE_REFEREE)
    login(client, "ref3", "pw")
    resp = client.post(f"/tournaments/{tournament.id}/referees", data={"user_id": 1})
    assert resp.status_code == 403


# --- "at least one referee" requirement before starting ---


def test_generate_bracket_blocked_without_referee(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["A", "B"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})

    resp = admin_client.post(f"/tournaments/{tournament.id}/generate", follow_redirects=True)
    assert "rozhod".encode() in resp.data
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_DRAFT

    assign_referee(tournament.id)
    resp = admin_client.post(f"/tournaments/{tournament.id}/generate")
    assert resp.status_code == 302
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS


def test_generate_group_schedule_blocked_without_referee(admin_client, app):
    tournament = create_tournament(admin_client)
    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    from app.models import Group

    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["A", "B"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )

    resp = admin_client.post(f"/tournaments/{tournament.id}/groups/schedule", follow_redirects=True)
    assert "rozhod".encode() in resp.data
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_DRAFT


# --- access control: referees are scoped to their assigned tournaments ---


def test_unassigned_referee_cannot_score_match(admin_client, app):
    tournament, match = make_single_match_tournament(admin_client)
    make_user("outsider", "pw", User.ROLE_REFEREE)  # not assigned to this tournament

    client = admin_client
    client.post("/logout")
    login(client, "outsider", "pw")

    resp = client.get(f"/tournaments/{tournament.id}/matches/{match.id}/score")
    assert resp.status_code == 403
    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    assert resp.status_code == 403
    resp = client.post(
        f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": match.entry1_id}
    )
    assert resp.status_code == 403


def test_assigned_referee_can_score_match(admin_client, app):
    tournament, match = make_single_match_tournament(admin_client)
    assigned = TournamentReferee.query.filter_by(tournament_id=tournament.id).first().user

    client = admin_client
    client.post("/logout")
    login(client, assigned.username, "refpass")

    resp = client.get(f"/tournaments/{tournament.id}/matches/{match.id}/score")
    assert resp.status_code == 200
    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    assert resp.status_code == 200


def test_admin_and_editor_can_score_any_tournament_regardless_of_assignment(admin_client, app):
    tournament, match = make_single_match_tournament(admin_client)
    # admin_client itself is not in TournamentReferee, but should still work:
    resp = admin_client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    assert resp.status_code == 200

    editor = make_user("editor1", "pw", User.ROLE_EDITOR)
    client = admin_client
    client.post("/logout")
    login(client, "editor1", "pw")
    resp = client.post(
        f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": match.entry1_id}
    )
    assert resp.status_code == 200


def test_can_be_scored_by_model_method(admin_client, app):
    tournament, match = make_single_match_tournament(admin_client)
    assigned = TournamentReferee.query.filter_by(tournament_id=tournament.id).first().user
    outsider = make_user("outsider2", "pw", User.ROLE_REFEREE)
    admin = User.query.filter_by(username="admin").first()

    assert tournament.can_be_scored_by(admin) is True
    assert tournament.can_be_scored_by(assigned) is True
    assert tournament.can_be_scored_by(outsider) is False
