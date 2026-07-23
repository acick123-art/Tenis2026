"""Full lifecycle integration test: groups -> live scoring -> standings ->
bracket seeded from groups -> live scoring the bracket -> final rankings.

Individual phase tests exercise each piece (and some use a fast-path
"finish_match_directly" helper that bypasses the point-by-point engine);
this test drives everything through the real HTTP + scoring engine to make
sure the phases actually compose into one working tournament.
"""

from app.extensions import db
from app.models import Group, Match, Player, Tournament, TournamentEntry, User
from conftest import assign_referee


def create_player(client, name):
    client.post("/players/new", data={"name": name, "email": ""})


def score_match_to_win(client, tournament_id, match, winner_entry_id, points=4):
    client.post(f"/tournaments/{tournament_id}/matches/{match.id}/start")
    for _ in range(points):
        client.post(
            f"/tournaments/{tournament_id}/matches/{match.id}/point",
            data={"entry_id": winner_entry_id},
        )


def test_full_tournament_lifecycle_groups_to_bracket_to_rankings(admin_client, app):
    client = admin_client

    client.post("/tournaments/new", data={"name": "Lifecycle Cup", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="Lifecycle Cup").first()
    tournament.points_to_win = 4
    tournament.win_margin = 2
    tournament.advance_per_group = 1
    db.session.commit()

    names = ["A1", "A2", "A3", "B1", "B2", "B3"]
    for name in names:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Court 1"})
    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Court 2"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group B"})
    group_a = Group.query.filter_by(tournament_id=tournament.id, name="Group A").first()
    group_b = Group.query.filter_by(tournament_id=tournament.id, name="Group B").first()

    for name in ["A1", "A2", "A3"]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group_a.id})
    for name in ["B1", "B2", "B3"]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group_b.id})

    assign_referee(tournament.id)
    resp = client.post(f"/tournaments/{tournament.id}/groups/schedule")
    assert resp.status_code == 302
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_GROUP_STAGE

    group_matches = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all()
    assert len(group_matches) == 6  # 3 matches per group (round robin of 3) x 2 groups

    # In each group: entry seeded #1 beats everyone (deterministic winner for a clean standings check)
    entries_by_player = {e.player_id: e for e in TournamentEntry.query.filter_by(tournament_id=tournament.id).all()}
    a1_entry = entries_by_player[players["A1"].id]
    b1_entry = entries_by_player[players["B1"].id]

    for match in group_matches:
        if match.entry1_id == a1_entry.id or match.entry2_id == a1_entry.id:
            winner = a1_entry.id
        elif match.entry1_id == b1_entry.id or match.entry2_id == b1_entry.id:
            winner = b1_entry.id
        else:
            winner = match.entry1_id  # the remaining match: arbitrary but deterministic
        score_match_to_win(client, tournament.id, match, winner, points=tournament.points_to_win)

    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        assert match.is_finished

    monitor_resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert monitor_resp.status_code == 200
    assert "Pořadí ve skupinách".encode() in monitor_resp.data

    resp = client.post(f"/tournaments/{tournament.id}/bracket/from-groups")
    assert resp.status_code == 302
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS
    assert tournament.total_rounds == 1  # 2 qualifiers (1 per group) -> a single final

    final = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET, round=1).first()
    assert {final.entry1_id, final.entry2_id} == {a1_entry.id, b1_entry.id}

    score_match_to_win(client, tournament.id, final, a1_entry.id, points=tournament.points_to_win)

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED

    rankings_resp = client.get("/rankings/")
    assert rankings_resp.status_code == 200
    assert b"A1" in rankings_resp.data

    champion_page = client.get(f"/players/{players['A1'].id}")
    assert "Champion".encode() in champion_page.data


def test_referee_role_can_run_the_whole_scoring_flow_but_not_admin_actions(app, client):
    # Set up the tournament as admin first.
    admin = User(username="boss", role=User.ROLE_ADMIN, first_name="B", last_name="O")
    admin.set_password("adminpw")
    db.session.add(admin)
    db.session.commit()
    client.post("/login", data={"username": "boss", "password": "adminpw"})

    client.post("/tournaments/new", data={"name": "Referee Cup", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="Referee Cup").first()
    for name in ["X", "Y"]:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["X", "Y"]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})

    referee = User(username="ref", role=User.ROLE_REFEREE, first_name="R", last_name="F")
    referee.set_password("refpw")
    db.session.add(referee)
    db.session.commit()
    assign_referee(tournament.id, username="ref")

    client.post(f"/tournaments/{tournament.id}/generate")
    client.post("/logout")

    # Now the assigned referee scores the match.
    client.post("/login", data={"username": "ref", "password": "refpw"})

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).first()
    score_match_to_win(client, tournament.id, match, match.entry1_id, points=6)
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED

    # But the referee cannot create a new tournament.
    resp = client.get("/tournaments/new")
    assert resp.status_code == 403
