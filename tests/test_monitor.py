from app.extensions import db
from app.models import Group, Match, MatchSet, Player, Tournament
from conftest import assign_referee


def test_monitor_pending_for_draft_tournament(client, app):
    tournament = Tournament(name="Pending Cup")
    db.session.add(tournament)
    db.session.commit()

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert "připravuje".encode() in resp.data


def test_monitor_is_public_no_login_required(client, app):
    tournament = Tournament(name="Public Cup")
    db.session.add(tournament)
    db.session.commit()
    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200  # not a redirect to /login


def test_monitor_shows_group_standings(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "MonitorGroups", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="MonitorGroups").first()

    for name in ["A", "B"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Court 1"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[name].id, "group_id": group.id},
        )
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert "Pořadí ve skupinách".encode() in resp.data
    assert b"join_tournament" in resp.data


def test_monitor_shows_bracket(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "MonitorBracket", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="MonitorBracket").first()

    for name in ["A", "B"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}
    for name in ["A", "B"]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/generate")

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert "Finále".encode() in resp.data


def test_monitor_shows_ranked_bracket_tree_with_plate(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "MonitorRankedBracket", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="MonitorRankedBracket").first()

    names = [f"P{i}" for i in range(6)]
    for name in names:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Court 1"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group B"})
    group_a = Group.query.filter_by(tournament_id=tournament.id, name="Group A").first()
    group_b = Group.query.filter_by(tournament_id=tournament.id, name="Group B").first()

    for name in names[:3]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group_a.id})
    for name in names[3:]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group_b.id})

    tournament.advance_per_group = 3
    db.session.commit()
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        db.session.add(MatchSet(match_id=match.id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=match.entry1_id))
        match.winner_entry_id = match.entry1_id
    db.session.commit()

    client.post(
        f"/tournaments/{tournament.id}/bracket/from-groups",
        data={"main_per_group": "2", "plate_per_group": "1"},
    )

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert "Velké finále".encode() in resp.data
    assert "Malé finále".encode() in resp.data
    assert "O 3. místo".encode() in resp.data
    assert "bracket-tree-wrap".encode() in resp.data
