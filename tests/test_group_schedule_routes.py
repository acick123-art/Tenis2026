from app.extensions import db
from app.models import Court, Group, Match, Player, Tournament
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
    assert "Rozpis postupně".encode() in view.data


def test_group_schedule_sequential_view_cycles_through_courts(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "SeqViewT", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="SeqViewT").first()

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

    court_a = Court.query.filter_by(tournament_id=tournament.id, name="Kurt A").first()
    court_b = Court.query.filter_by(tournament_id=tournament.id, name="Kurt B").first()
    matches_a = Match.query.filter_by(tournament_id=tournament.id, court_id=court_a.id).order_by(Match.order_in_court).all()
    matches_b = Match.query.filter_by(tournament_id=tournament.id, court_id=court_b.id).order_by(Match.order_in_court).all()
    # 4 entries round-robin -> 3 rounds, 2 matches/round, exactly 1 per
    # court/round with 2 courts, so this is a clean A,B,A,B,A,B cycle.
    assert len(matches_a) == 3
    assert len(matches_b) == 3

    view = client.get(f"/tournaments/{tournament.id}")
    assert view.status_code == 200
    body = view.data.decode()
    seq_section = body.split("Rozpis postupně")[1].split("Rozpis podle kurt")[0]

    expected_order = []
    for a, b in zip(matches_a, matches_b):
        expected_order.append(f"{a.entry1.display_name} vs. {a.entry2.display_name}")
        expected_order.append(f"{b.entry1.display_name} vs. {b.entry2.display_name}")

    cursor = 0
    for text in expected_order:
        pos = seq_section.index(text, cursor)
        cursor = pos + len(text)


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
