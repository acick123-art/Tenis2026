from app.extensions import db
from app.models import Court, Group, Tournament, TournamentEntry


def create_tournament(client, name="Group Cup", format="singles"):
    client.post("/tournaments/new", data={"name": name, "event_date": "", "format": format})
    return Tournament.query.filter_by(name=name).first()


def create_player(client, name):
    client.post("/players/new", data={"name": name, "email": ""})


def test_add_and_delete_court(admin_client, app):
    tournament = create_tournament(admin_client)

    resp = admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    assert resp.status_code == 302
    court = Court.query.filter_by(tournament_id=tournament.id, name="Kurt A").first()
    assert court is not None

    resp = admin_client.post(f"/tournaments/{tournament.id}/courts/{court.id}/delete")
    assert resp.status_code == 302
    assert Court.query.filter_by(id=court.id).first() is None


def test_duplicate_court_name_rejected(admin_client, app):
    tournament = create_tournament(admin_client)
    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    assert Court.query.filter_by(tournament_id=tournament.id, name="Kurt A").count() == 1


def test_add_and_delete_group(admin_client, app):
    tournament = create_tournament(admin_client)

    resp = admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    assert resp.status_code == 302
    group = Group.query.filter_by(tournament_id=tournament.id, name="Skupina A").first()
    assert group is not None

    resp = admin_client.post(f"/tournaments/{tournament.id}/groups/{group.id}/delete")
    assert resp.status_code == 302
    assert Group.query.filter_by(id=group.id).first() is None


def test_entry_can_be_assigned_to_group(admin_client, app):
    from app.models import Player

    tournament = create_tournament(admin_client)
    create_player(admin_client, "Alice")
    player = Player.query.filter_by(name="Alice").first()

    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id, name="Skupina A").first()

    admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": player.id, "group_id": group.id})
    entry = TournamentEntry.query.filter_by(tournament_id=tournament.id, player_id=player.id).first()
    assert entry.group_id == group.id

    # reassign to no group
    resp = admin_client.post(
        f"/tournaments/{tournament.id}/entries/{entry.id}/group", data={"group_id": ""}
    )
    assert resp.status_code == 302
    db.session.refresh(entry)
    assert entry.group_id is None


def test_group_court_management_requires_staff_role(client, app):
    from app.models import User

    tournament = Tournament(name="Locked Cup")
    db.session.add(tournament)
    db.session.commit()

    resp = client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]
    assert Court.query.filter_by(tournament_id=tournament.id).count() == 0
