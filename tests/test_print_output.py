from app.extensions import db
from app.models import Group, Match, MatchSet, Player, Tournament, TournamentEntry, User
from conftest import assign_referee


def create_tournament(client, name="Print Cup", format="singles"):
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


def make_group_stage_tournament(client, name="Print Groups Cup"):
    tournament = create_tournament(client, name=name)
    for player_name in ["P1", "P2"]:
        create_player(client, player_name)
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for player_name in ["P1", "P2"]:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[player_name].id, "group_id": group.id},
        )
    assign_referee(tournament.id)
    return tournament


def make_completed_tournament(client, name="Print Completed Cup"):
    tournament = create_tournament(client, name=name)
    tournament.points_to_win = 1
    tournament.win_margin = 1
    db.session.commit()

    for player_name in ["W", "L"]:
        create_player(client, player_name)
    players = {p.name: p for p in Player.query.all()}
    for player_name in ["W", "L"]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[player_name].id})

    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/generate")

    final = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).first()
    winner_entry = TournamentEntry.query.filter_by(tournament_id=tournament.id, player_id=players["W"].id).first()
    client.post(f"/tournaments/{tournament.id}/matches/{final.id}/start")
    client.post(f"/tournaments/{tournament.id}/matches/{final.id}/point", data={"entry_id": winner_entry.id})

    db.session.refresh(tournament)
    return tournament


def test_print_links_only_show_what_is_currently_available(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players["A"].id})

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert resp.status_code == 200
    # Only one entry so far and no groups/bracket/results yet.
    assert "Hráči</a>".encode() in resp.data or b"print/teams" in resp.data
    assert b"print/schedule" not in resp.data
    assert b"print/standings" not in resp.data
    assert b"print/bracket" not in resp.data
    assert b"print/results" not in resp.data
    assert "kompletní výstup".encode() not in resp.data


def test_print_teams_available_and_correct_before_anything_else(admin_client, app):
    tournament = create_tournament(admin_client, format="doubles")
    for name in ["A1", "A2"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    admin_client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["A1"].id, "partner_id": players["A2"].id, "team_name": "Raketa"},
    )

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert b"print/teams" in resp.data

    print_resp = admin_client.get(f"/tournaments/{tournament.id}/print/teams")
    assert print_resp.status_code == 200
    assert "Raketa".encode() in print_resp.data
    assert "A1 / A2".encode() in print_resp.data
    assert b"<html" in print_resp.data
    assert b"site-header" not in print_resp.data  # no site nav on a print page


def test_print_schedule_and_standings_appear_once_group_schedule_exists(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert b"print/schedule" not in resp.data  # schedule not generated yet

    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert b"print/schedule" in resp.data
    assert b"print/standings" in resp.data
    assert b"print/crosstable" in resp.data

    schedule_resp = admin_client.get(f"/tournaments/{tournament.id}/print/schedule")
    assert schedule_resp.status_code == 200
    assert "Rozpis postupně".encode() in schedule_resp.data
    assert "Rozpis podle kurtů".encode() in schedule_resp.data
    assert "Kurt A".encode() in schedule_resp.data
    assert "P1".encode() in schedule_resp.data and "P2".encode() in schedule_resp.data

    standings_resp = admin_client.get(f"/tournaments/{tournament.id}/print/standings")
    assert standings_resp.status_code == 200
    assert "Skupina A".encode() in standings_resp.data

    crosstable_resp = admin_client.get(f"/tournaments/{tournament.id}/print/crosstable")
    assert crosstable_resp.status_code == 200
    assert "Křížová tabulka".encode() in crosstable_resp.data
    assert "Skupina A".encode() in crosstable_resp.data
    assert "P1".encode() in crosstable_resp.data and "P2".encode() in crosstable_resp.data


def test_print_schedule_and_standings_404_without_a_group_stage(admin_client, app):
    tournament = create_tournament(admin_client)
    assert admin_client.get(f"/tournaments/{tournament.id}/print/schedule").status_code == 404
    assert admin_client.get(f"/tournaments/{tournament.id}/print/standings").status_code == 404
    assert admin_client.get(f"/tournaments/{tournament.id}/print/crosstable").status_code == 404


def test_print_bracket_available_once_generated(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["A", "B"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})

    assert admin_client.get(f"/tournaments/{tournament.id}/print/bracket").status_code == 404

    assign_referee(tournament.id)
    admin_client.post(f"/tournaments/{tournament.id}/generate")

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert b"print/bracket" in resp.data
    assert b"print/results" not in resp.data  # not finished yet
    assert "kompletní výstup".encode() not in resp.data

    bracket_resp = admin_client.get(f"/tournaments/{tournament.id}/print/bracket")
    assert bracket_resp.status_code == 200
    assert "Finále".encode() in bracket_resp.data
    assert "A".encode() in bracket_resp.data and "B".encode() in bracket_resp.data


def test_print_results_and_full_output_only_after_completion(admin_client, app):
    tournament = make_completed_tournament(admin_client)
    assert tournament.status == Tournament.STATUS_COMPLETED

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert b"print/results" in resp.data
    assert "kompletní výstup".encode() in resp.data

    results_resp = admin_client.get(f"/tournaments/{tournament.id}/print/results")
    assert results_resp.status_code == 200
    assert "W".encode() in results_resp.data

    full_resp = admin_client.get(f"/tournaments/{tournament.id}/print")
    assert full_resp.status_code == 200
    assert "Kompletní výstup".encode() in full_resp.data
    assert "W".encode() in full_resp.data  # teams section
    assert "Finále".encode() in full_resp.data  # bracket section


def test_print_full_rejected_before_tournament_is_completed(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["A", "B"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id)
    admin_client.post(f"/tournaments/{tournament.id}/generate")

    resp = admin_client.get(f"/tournaments/{tournament.id}/print")
    assert resp.status_code == 400


def test_print_routes_require_staff_role(client, app):
    tournament = Tournament(name="Locked Print")
    db.session.add(tournament)
    db.session.commit()

    resp = client.get(f"/tournaments/{tournament.id}/print/teams")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]

    make_user("ref", "pw", User.ROLE_REFEREE)
    login(client, "ref", "pw")
    resp = client.get(f"/tournaments/{tournament.id}/print/teams")
    assert resp.status_code == 403
