from app.extensions import db
from app.models import Group, Match, Player, Tournament, User


def make_user(username, password, role):
    user = User(username=username, role=role, first_name="Test", last_name=username)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


def login(client, username, password):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=True)


def make_group_stage_tournament(client, name="Rotation Cup"):
    client.post("/tournaments/new", data={"name": name, "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name=name).first()

    for player_name in ["P1", "P2"]:
        client.post("/players/new", data={"name": player_name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()

    for player_name in ["P1", "P2"]:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[player_name].id, "group_id": group.id},
        )
    client.post(f"/tournaments/{tournament.id}/groups/schedule")
    db.session.refresh(tournament)
    return tournament


def test_monitor_rotation_disabled_by_default(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)
    assert tournament.monitor_rotation_enabled is False
    assert tournament.monitor_standings_seconds == 8
    assert tournament.monitor_crosstable_seconds == 8

    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert b"Krosov\xc3\xa1 tabulka" not in resp.data  # crosstable slide isn't rendered at all
    assert b"Po\xc5\x99ad\xc3\xad ve skupin\xc3\xa1ch" in resp.data


def test_monitor_settings_requires_staff_role(client, app):
    tournament = Tournament(name="Locked Settings")
    db.session.add(tournament)
    db.session.commit()

    resp = client.get(f"/tournaments/{tournament.id}/monitor-settings")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]

    make_user("ref", "pw", User.ROLE_REFEREE)
    login(client, "ref", "pw")
    resp = client.get(f"/tournaments/{tournament.id}/monitor-settings")
    assert resp.status_code == 403


def test_admin_can_enable_rotation_and_set_durations(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_rotation_enabled": "on",
            "monitor_standings_seconds": "5",
            "monitor_crosstable_seconds": "12",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(tournament)
    assert tournament.monitor_rotation_enabled is True
    assert tournament.monitor_standings_seconds == 5
    assert tournament.monitor_crosstable_seconds == 12

    monitor_resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert monitor_resp.status_code == 200
    assert "Křížová tabulka".encode() in monitor_resp.data
    assert b'data-slide="standings"' in monitor_resp.data
    assert b'data-slide="crosstable"' in monitor_resp.data
    assert b"5 * 1000" in monitor_resp.data
    assert b"12 * 1000" in monitor_resp.data


def test_monitor_settings_rejects_out_of_range_duration(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_rotation_enabled": "on",
            "monitor_standings_seconds": "1",  # below the 2s minimum
            "monitor_crosstable_seconds": "8",
        },
        follow_redirects=True,
    )
    assert "2\xe2\x80\x93300".encode() in resp.data or "musí být".encode() in resp.data
    db.session.refresh(tournament)
    assert tournament.monitor_rotation_enabled is False  # unchanged, save was rejected


def test_disabling_rotation_removes_crosstable_slide(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)
    admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={"monitor_rotation_enabled": "on", "monitor_standings_seconds": "8", "monitor_crosstable_seconds": "8"},
    )
    admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={"monitor_standings_seconds": "8", "monitor_crosstable_seconds": "8"},  # checkbox omitted = off
    )
    db.session.refresh(tournament)
    assert tournament.monitor_rotation_enabled is False

    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert b'data-slide="crosstable"' not in resp.data
