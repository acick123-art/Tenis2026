from app.extensions import db
from app.models import Group, Match, Player, Tournament
from conftest import assign_referee


def test_generate_group_schedule_via_http(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "GroupT", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="GroupT").first()

    for name in ["P1", "P2", "P3", "P4"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt B"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()

    for name in ["P1", "P2", "P3", "P4"]:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[name].id, "group_id": group.id},
        )

    assign_referee(tournament.id)
    resp = client.post(f"/tournaments/{tournament.id}/groups/schedule")
    assert resp.status_code == 302

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_GROUP_STAGE

    matches = Match.query.filter_by(tournament_id=tournament.id).all()
    assert len(matches) == 6  # C(4,2) round robin pairs
    assert all(m.phase == Match.PHASE_GROUP for m in matches)
    assert all(m.court_id is not None for m in matches)

    view = client.get(f"/tournaments/{tournament.id}")
    assert view.status_code == 200
    assert b"Rozpis podle kurt" in view.data
    assert b"Rozpis podle kol" in view.data
    assert "Kolo 1".encode() in view.data


def test_group_schedule_by_round_groups_matches_across_courts(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "RoundViewT", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="RoundViewT").first()

    for name in ["P1", "P2", "P3", "P4"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt B"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()

    for name in ["P1", "P2", "P3", "P4"]:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[name].id, "group_id": group.id},
        )

    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    round1_matches = Match.query.filter_by(tournament_id=tournament.id, round=1).all()
    assert len(round1_matches) == 2  # 4 entries -> 2 matches per round, one per court

    view = client.get(f"/tournaments/{tournament.id}")
    assert view.status_code == 200
    body = view.data.decode()

    # Both round-1 matches (on different courts) should show up together
    # under "Kolo 1", not split apart across separate court sections only.
    round_section = body.split("Rozpis podle kol")[1].split("Rozpis podle kurt")[0]
    for match in round1_matches:
        expected = f"{match.entry1.display_name} vs. {match.entry2.display_name}"
        assert expected in round_section


def test_generate_group_schedule_fails_without_courts(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "NoCourts", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="NoCourts").first()

    for name in ["A", "B"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[name].id, "group_id": group.id},
        )

    resp = client.post(f"/tournaments/{tournament.id}/groups/schedule", follow_redirects=True)
    assert resp.status_code == 200
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_DRAFT


def test_generate_bracket_blocked_when_groups_configured(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "MixedT", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="MixedT").first()
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})

    resp = client.post(f"/tournaments/{tournament.id}/generate")
    assert resp.status_code == 400
