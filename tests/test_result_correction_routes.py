from app.extensions import db
from app.models import Group, Match, MatchSet, Player, PlayerTournamentResult, Tournament, User
from conftest import assign_referee


def make_group_tournament_with_finished_match(client, name="ResultFixT"):
    client.post("/tournaments/new", data={"name": name, "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name=name).first()

    for pname in ["A", "B"]:
        client.post("/players/new", data={"name": pname, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for pname in ["A", "B"]:
        client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[pname].id, "group_id": group.id}
        )
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()
    db.session.add(MatchSet(match_id=match.id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=match.entry1_id))
    match.started = True
    match.winner_entry_id = match.entry1_id
    db.session.commit()
    return tournament, match


def finish_match_live_via_http(client, tournament_id, match, winner_entry_id, points=6):
    client.post(f"/tournaments/{tournament_id}/matches/{match.id}/start")
    for _ in range(points):
        client.post(
            f"/tournaments/{tournament_id}/matches/{match.id}/point",
            data={"entry_id": winner_entry_id},
        )


def make_bracket_tournament_via_http(client, name="ResultFixBracketT", n=4):
    client.post("/tournaments/new", data={"name": name, "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name=name).first()

    names = [f"P{i}" for i in range(n)]
    for pname in names:
        client.post("/players/new", data={"name": pname, "email": ""})
    players = {p.name: p for p in Player.query.all()}
    for pname in names:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[pname].id})

    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/generate")
    db.session.refresh(tournament)
    return tournament


def test_admin_can_reset_a_finished_group_match(admin_client, app):
    tournament, match = make_group_tournament_with_finished_match(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/matches/{match.id}/reset-result", follow_redirects=True
    )
    assert resp.status_code == 200
    assert "Výsledek zápasu byl zrušen".encode() in resp.data

    db.session.refresh(match)
    assert match.is_finished is False
    assert match.started is False
    assert len(match.sets) == 0


def test_reset_result_requires_admin_role(admin_client, app):
    tournament, match = make_group_tournament_with_finished_match(admin_client)

    editor = User(username="editor1", role=User.ROLE_EDITOR, first_name="Ed", last_name="Itor")
    editor.set_password("pw")
    db.session.add(editor)
    db.session.commit()

    admin_client.post("/logout")
    admin_client.post("/login", data={"username": "editor1", "password": "pw"})

    resp = admin_client.post(f"/tournaments/{tournament.id}/matches/{match.id}/reset-result")
    assert resp.status_code == 403

    db.session.refresh(match)
    assert match.is_finished is True  # untouched


def test_reset_result_rejects_referee_role(admin_client, app):
    tournament, match = make_group_tournament_with_finished_match(admin_client)
    ref = assign_referee(tournament.id, username="reff")

    admin_client.post("/logout")
    admin_client.post("/login", data={"username": "reff", "password": "refpass"})

    resp = admin_client.post(f"/tournaments/{tournament.id}/matches/{match.id}/reset-result")
    assert resp.status_code == 403


def test_reset_result_requires_login(client, app):
    resp = client.post("/tournaments/1/matches/1/reset-result")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_reset_result_on_unfinished_match_flashes_error(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "NotFinishedT", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="NotFinishedT").first()
    for pname in ["A", "B"]:
        client.post("/players/new", data={"name": pname, "email": ""})
    players = {p.name: p for p in Player.query.all()}
    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for pname in ["A", "B"]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[pname].id, "group_id": group.id})
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()
    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/reset-result", follow_redirects=True)
    assert resp.status_code == 200
    assert "nemá zapsaný výsledek".encode() in resp.data


def test_reset_group_result_blocked_once_bracket_generated_from_groups(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "LockedGroupT", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="LockedGroupT").first()
    for pname in ["A", "B"]:
        client.post("/players/new", data={"name": pname, "email": ""})
    players = {p.name: p for p in Player.query.all()}
    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for pname in ["A", "B"]:
        client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[pname].id, "group_id": group.id})
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()
    db.session.add(MatchSet(match_id=match.id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=match.entry1_id))
    match.winner_entry_id = match.entry1_id
    db.session.commit()

    client.post(f"/tournaments/{tournament.id}/bracket/from-groups")
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS

    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/reset-result", follow_redirects=True)
    assert resp.status_code == 200
    assert "už byl mezitím vygenerován pavouk".encode() in resp.data or "vygenerován pavouk".encode() in resp.data

    db.session.refresh(match)
    assert match.is_finished is True  # untouched


def test_admin_can_reset_a_bracket_match(admin_client, app):
    tournament = make_bracket_tournament_via_http(admin_client)
    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET, round=1).first()

    finish_match_live_via_http(admin_client, tournament.id, match, match.entry1_id)
    db.session.refresh(match)
    assert match.is_finished

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/matches/{match.id}/reset-result", follow_redirects=True
    )
    assert resp.status_code == 200
    assert "Výsledek zápasu byl zrušen".encode() in resp.data
    db.session.refresh(match)
    assert match.is_finished is False


def test_reset_bracket_match_cascades_and_retracts_ranking_via_http(admin_client, app):
    client = admin_client
    tournament = make_bracket_tournament_via_http(client, n=4)
    round1_matches = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET, round=1).all()

    for match in round1_matches:
        finish_match_live_via_http(client, tournament.id, match, match.entry1_id)

    final = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET, round=2).first()
    db.session.refresh(final)
    finish_match_live_via_http(client, tournament.id, final, final.entry1_id)

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED
    assert PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).count() == 4

    corrected_match = round1_matches[0]
    resp = client.post(
        f"/tournaments/{tournament.id}/matches/{corrected_match.id}/reset-result", follow_redirects=True
    )
    assert resp.status_code == 200

    db.session.refresh(final)
    db.session.refresh(tournament)
    assert final.is_finished is False
    assert tournament.status == Tournament.STATUS_IN_PROGRESS
    assert PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).count() == 0
