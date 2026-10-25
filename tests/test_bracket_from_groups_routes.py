from app.extensions import db
from app.models import Court, Group, Match, MatchSet, Player, Tournament
from conftest import assign_referee


def test_generate_bracket_from_groups_via_http(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "GroupsToBracket", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="GroupsToBracket").first()

    for name in ["A1", "A2", "B1", "B2"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Court 1"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group B"})
    group_a = Group.query.filter_by(tournament_id=tournament.id, name="Group A").first()
    group_b = Group.query.filter_by(tournament_id=tournament.id, name="Group B").first()

    client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players["A1"].id, "group_id": group_a.id})
    client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players["A2"].id, "group_id": group_a.id})
    client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players["B1"].id, "group_id": group_b.id})
    client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players["B2"].id, "group_id": group_b.id})

    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_GROUP_STAGE

    # too early - group matches not finished yet
    resp = client.post(f"/tournaments/{tournament.id}/bracket/from-groups", follow_redirects=True)
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_GROUP_STAGE

    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        db.session.add(MatchSet(match_id=match.id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=match.entry1_id))
        match.winner_entry_id = match.entry1_id
    db.session.commit()

    view = client.get(f"/tournaments/{tournament.id}")
    assert view.status_code == 200
    assert b"Po\xc5\x99ad\xc3\xad ve skupin\xc3\xa1ch" in view.data

    resp = client.post(f"/tournaments/{tournament.id}/bracket/from-groups")
    assert resp.status_code == 302

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS
    # advance_per_group defaults to 2, and each 2-player group only has 2 entries,
    # so all 4 entries qualify -> semis + final
    assert tournament.total_rounds == 2

    bracket_view = client.get(f"/tournaments/{tournament.id}")
    assert bracket_view.status_code == 200
    assert "Finále".encode() in bracket_view.data
    # the group-stage summary (standings + schedule) is still shown, read-only
    assert "Pořadí ve skupinách".encode() in bracket_view.data
    assert "Rozpis postupně".encode() in bracket_view.data
    assert "Rozpis podle kurtů".encode() in bracket_view.data
    assert "Opravit výsledek".encode() not in bracket_view.data
    assert ">Skórovat<".encode() not in bracket_view.data


def test_generate_bracket_from_groups_with_per_group_split_makes_a_plate_bracket(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "SplitBracket", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="SplitBracket").first()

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

    # top 2 of each group into the main bracket, the 3rd of each group into the plate
    resp = client.post(
        f"/tournaments/{tournament.id}/bracket/from-groups",
        data={"main_per_group": "2", "plate_per_group": "1"},
    )
    assert resp.status_code == 302

    db.session.refresh(tournament)
    assert tournament.total_rounds == 2
    assert tournament.plate_total_rounds == 1
    assert tournament.has_plate_bracket is True

    view = client.get(f"/tournaments/{tournament.id}")
    assert view.status_code == 200
    assert "Velký pavouk".encode() in view.data
    assert "Malý pavouk".encode() in view.data
    assert "O 3. místo".encode() in view.data  # fully ranked - a real 3rd-place match exists


def test_recompute_bracket_courts_route(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "RecomputeRouteCup", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="RecomputeRouteCup").first()

    names = [f"P{i}" for i in range(6)]
    for name in names:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt C"})
    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt B"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group B"})
    group_a = Group.query.filter_by(tournament_id=tournament.id, name="Group A").first()
    group_b = Group.query.filter_by(tournament_id=tournament.id, name="Group B").first()

    for name in names[:3]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group_a.id})
    for name in names[3:]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group_b.id})

    tournament.advance_per_group = 2
    db.session.commit()

    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    # no bracket generated yet -> the recompute route refuses
    resp = client.post(f"/tournaments/{tournament.id}/bracket/recompute-courts")
    assert resp.status_code == 400

    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        db.session.add(MatchSet(match_id=match.id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=match.entry1_id))
        match.winner_entry_id = match.entry1_id
    db.session.commit()

    client.post(
        f"/tournaments/{tournament.id}/bracket/from-groups",
        data={"main_per_group": "2", "plate_per_group": "1"},
    )
    db.session.refresh(tournament)
    assert tournament.has_plate_bracket is True

    view = client.get(f"/tournaments/{tournament.id}")
    assert "Přepočítat kurty pavouku".encode() in view.data

    kurt_a = Court.query.filter_by(tournament_id=tournament.id, name="Kurt A").first()
    kurt_c = Court.query.filter_by(tournament_id=tournament.id, name="Kurt C").first()

    # scramble every bracket match onto Kurt A, as if it had been built
    # before the plate bracket got its own dedicated court
    all_matches = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).all()
    for match in all_matches:
        match.court_id = kurt_a.id
    db.session.commit()

    resp = client.post(f"/tournaments/{tournament.id}/bracket/recompute-courts", follow_redirects=True)
    assert resp.status_code == 200

    plate_matches = Match.query.filter_by(tournament_id=tournament.id, bracket_type=Match.BRACKET_PLATE).all()
    assert plate_matches
    assert all(m.court_id == kurt_c.id for m in plate_matches)
