from app.extensions import db
from app.models import Group, Match, MatchSet, Player, Tournament, User
from conftest import assign_referee


def create_tournament(client, name="Dashboard Cup", format="singles"):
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


def test_dashboard_requires_login(client, app):
    resp = client.get("/referee/")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_login_redirects_referee_straight_to_dashboard(admin_client, app):
    tournament = create_tournament(admin_client)
    ref = make_user("ref1", "pw", User.ROLE_REFEREE)
    admin_client.post(f"/tournaments/{tournament.id}/referees", data={"user_id": ref.id})

    client = admin_client
    client.post("/logout")
    resp = client.post("/login", data={"username": "ref1", "password": "pw"})
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/referee/")


def test_login_still_sends_admin_to_tournament_list(admin_client, app):
    client = admin_client
    client.post("/logout")
    resp = client.post("/login", data={"username": "admin", "password": "adminpass"})
    assert resp.status_code == 302
    assert "/tournaments/" in resp.headers["Location"]
    assert "/referee/" not in resp.headers["Location"]


def test_dashboard_shows_placeholder_when_no_active_tournament(admin_client, app):
    make_user("lonely_ref", "pw", User.ROLE_REFEREE)
    client = admin_client
    client.post("/logout")
    login(client, "lonely_ref", "pw")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    assert "Nemáš přiřazen".encode() in resp.data


def test_dashboard_shows_court_with_current_group_match(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    ref = assign_referee(tournament.id, username="refA")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    client = admin_client
    client.post("/logout")
    login(client, "refA", "refpass")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    assert b"Kurt A" in resp.data
    assert b"A" in resp.data and b"B" in resp.data
    assert b'data-action="start"' in resp.data
    assert b'data-action="point"' in resp.data
    assert b'data-action="point-minus"' in resp.data


def test_dashboard_shows_finished_court_as_no_active_match(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    ref = assign_referee(tournament.id, username="refB")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()
    db.session.add(MatchSet(match_id=match.id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=match.entry1_id))
    match.winner_entry_id = match.entry1_id
    db.session.commit()

    client = admin_client
    client.post("/logout")
    login(client, "refB", "refpass")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    assert "Žádný aktivní zápas".encode() in resp.data


def test_dashboard_renders_continue_button_hook_for_current_match(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    assign_referee(tournament.id, username="refF")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()

    client = admin_client
    client.post("/logout")
    login(client, "refF", "refpass")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    # There's no automatic reload once a match finishes - the referee gets
    # both "Vrátit poslední bod" (to correct a mis-tap) and this explicit
    # continue button, and picks. It must exist in the DOM for every
    # current match, hidden until the match actually finishes.
    assert f'id="continue-wrap-{match.id}"'.encode() in resp.data
    assert f'id="continue-{match.id}"'.encode() in resp.data
    assert b'data-action="continue"' in resp.data


def test_dashboard_shows_next_up_before_current_match_starts(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B", "C"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B", "C"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    assign_referee(tournament.id, username="refD")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    # Round-robin of 3 entries on a single court queues all 3 matches on it,
    # so there's both a "current" (not started) and a "next" behind it.
    matches = (
        Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP)
        .order_by(Match.order_in_court)
        .all()
    )
    assert len(matches) == 3
    current_match = matches[0]

    client = admin_client
    client.post("/logout")
    login(client, "refD", "refpass")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    # A referee doesn't need to see how the previous match on the court
    # ended - only who's up next, and only while they haven't started yet.
    assert "Poslední výsledek".encode() not in resp.data
    assert "Připravte se, jste další na řadě".encode() in resp.data
    assert f'id="next-up-{current_match.id}"'.encode() in resp.data
    assert f'id="next-up-{current_match.id}" hidden'.encode() not in resp.data


def test_dashboard_hides_next_up_once_current_match_is_started(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B", "C"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B", "C"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    assign_referee(tournament.id, username="refG")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    matches = (
        Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP)
        .order_by(Match.order_in_court)
        .all()
    )
    current_match = matches[0]
    current_match.started = True
    db.session.commit()

    client = admin_client
    client.post("/logout")
    login(client, "refG", "refpass")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    assert f'id="next-up-{current_match.id}" hidden'.encode() in resp.data


def test_score_widget_shows_who_is_next_next_to_the_undo_button_while_scoring(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B", "C"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B", "C"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    assign_referee(tournament.id, username="refH")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    matches = (
        Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP)
        .order_by(Match.order_in_court)
        .all()
    )
    current_match, next_match = matches[0], matches[1]
    current_match.started = True
    db.session.commit()

    client = admin_client
    client.post("/logout")
    login(client, "refH", "refpass")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    assert b"Vr\xc3\xa1tit posledn\xc3\xad bod" in resp.data
    assert "Připravte se".encode() in resp.data
    assert f"<strong>{next_match.entry1.short_label}</strong>".encode() in resp.data
    assert f"<strong>{next_match.entry2.short_label}</strong>".encode() in resp.data
    # It shows up alongside the live scoring UI, not just before the match starts.
    assert f'id="next-up-{current_match.id}" hidden'.encode() in resp.data
    assert b'class="next-up-inline"' in resp.data


def test_dashboard_hides_score_board_before_match_is_started(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    assign_referee(tournament.id, username="refE")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()

    client = admin_client
    client.post("/logout")
    login(client, "refE", "refpass")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    assert b'class="score-not-started"' in resp.data
    assert f'id="live-wrap-{match.id}" hidden'.encode() in resp.data


def test_dashboard_shows_ready_bracket_match(admin_client, app):
    tournament = create_tournament(admin_client)
    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    for name in ["X", "Y"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["X", "Y"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id, username="refC")
    admin_client.post(f"/tournaments/{tournament.id}/generate")

    client = admin_client
    client.post("/logout")
    login(client, "refC", "refpass")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    assert "pavouk".encode() in resp.data
    assert b'data-action="start"' in resp.data
    # The referee needs to know which court the bracket match is on, same as
    # for a group-stage match - not shown at all before this was fixed.
    assert b"Kurt A" in resp.data


def test_dashboard_hides_tournaments_referee_is_not_assigned_to(admin_client, app):
    tournament = create_tournament(admin_client, name="Not Mine")
    for name in ["X", "Y"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["X", "Y"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id, username="someone_else")
    admin_client.post(f"/tournaments/{tournament.id}/generate")

    make_user("outsider_ref", "pw", User.ROLE_REFEREE)
    client = admin_client
    client.post("/logout")
    login(client, "outsider_ref", "pw")

    resp = client.get("/referee/")
    assert resp.status_code == 200
    assert b"Not Mine" not in resp.data
    assert "Nemáš přiřazen".encode() in resp.data


def test_court_panel_shows_no_active_match_when_court_is_done(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    assign_referee(tournament.id, username="refH")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()
    court_id = match.court_id
    db.session.add(MatchSet(match_id=match.id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=match.entry1_id))
    match.winner_entry_id = match.entry1_id
    db.session.commit()

    client = admin_client
    client.post("/logout")
    login(client, "refH", "refpass")

    resp = client.get(f"/referee/courts/{court_id}/panel")
    assert resp.status_code == 200
    assert "Žádný aktivní zápas".encode() in resp.data
    # This is a partial - just the widget, not a whole "Kurt A" tab page.
    assert b"<html" not in resp.data


def test_court_panel_shows_the_queued_next_match_once_current_one_is_done(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B", "C"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B", "C"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    assign_referee(tournament.id, username="refI")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    matches = (
        Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP)
        .order_by(Match.order_in_court)
        .all()
    )
    court_id = matches[0].court_id
    db.session.add(
        MatchSet(match_id=matches[0].id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=matches[0].entry1_id)
    )
    matches[0].winner_entry_id = matches[0].entry1_id
    db.session.commit()

    client = admin_client
    client.post("/logout")
    login(client, "refI", "refpass")

    resp = client.get(f"/referee/courts/{court_id}/panel")
    assert resp.status_code == 200
    assert "Žádný aktivní zápas".encode() not in resp.data
    assert f'data-match-id="{matches[1].id}"'.encode() in resp.data
    assert b'data-action="start"' in resp.data


def test_court_panel_rejects_referee_not_assigned_to_the_tournament(admin_client, app):
    tournament = create_tournament(admin_client)
    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}

    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    admin_client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B"]:
        admin_client.post(
            f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id, "group_id": group.id}
        )
    assign_referee(tournament.id, username="refJ")
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")
    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()
    court_id = match.court_id

    make_user("outsider_ref2", "pw", User.ROLE_REFEREE)
    client = admin_client
    client.post("/logout")
    login(client, "outsider_ref2", "pw")

    resp = client.get(f"/referee/courts/{court_id}/panel")
    assert resp.status_code == 403


def test_bracket_match_finishing_makes_the_next_one_appear_in_entries(admin_client, app):
    tournament = create_tournament(admin_client)
    tournament.points_to_win = 1
    tournament.win_margin = 1
    db.session.commit()

    for name in ["A", "B", "C", "D"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["A", "B", "C", "D"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id, username="refK")
    admin_client.post(f"/tournaments/{tournament.id}/generate")

    semi1, semi2 = Match.query.filter_by(tournament_id=tournament.id, round=1).order_by(Match.slot).all()
    final = Match.query.filter_by(tournament_id=tournament.id, round=2).first()

    client = admin_client
    client.post("/logout")
    login(client, "refK", "refpass")

    resp = client.get("/referee/entries")
    data = resp.get_json()
    assert semi1.id in data["brackets"]
    assert semi2.id in data["brackets"]
    assert final.id not in data["brackets"]

    client.post(f"/tournaments/{tournament.id}/matches/{semi1.id}/start")
    client.post(f"/tournaments/{tournament.id}/matches/{semi1.id}/point", data={"entry_id": semi1.entry1_id})

    # The final needs BOTH semis decided - after just one, it's still not ready.
    data = client.get("/referee/entries").get_json()
    assert semi1.id not in data["brackets"]  # finished - handleContinue()'s job now, not a re-fetch
    assert final.id not in data["brackets"]

    client.post(f"/tournaments/{tournament.id}/matches/{semi2.id}/start")
    client.post(f"/tournaments/{tournament.id}/matches/{semi2.id}/point", data={"entry_id": semi2.entry1_id})

    data = client.get("/referee/entries").get_json()
    assert final.id in data["brackets"]

    tab_resp = client.get(f"/referee/matches/{final.id}/tab")
    assert tab_resp.status_code == 200
    tab_data = tab_resp.get_json()
    assert 'data-action="start"' in tab_data["panel_html"]
    assert "pavouk" in tab_data["button_html"]

    # A finished match is no longer "ready" - fetching its tab 404s, since
    # syncing an already-finished match makes no sense (see bracket_tab()).
    assert client.get(f"/referee/matches/{semi1.id}/tab").status_code == 404


def test_court_tab_and_bracket_tab_reject_referee_not_assigned(admin_client, app):
    tournament = create_tournament(admin_client)
    admin_client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    for name in ["X", "Y"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["X", "Y"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id, username="refL")
    admin_client.post(f"/tournaments/{tournament.id}/generate")

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).first()
    court = match.court

    make_user("outsider_ref3", "pw", User.ROLE_REFEREE)
    client = admin_client
    client.post("/logout")
    login(client, "outsider_ref3", "pw")

    assert client.get(f"/referee/matches/{match.id}/tab").status_code == 403
    assert client.get(f"/referee/courts/{court.id}/tab").status_code == 403


def test_dashboard_admin_sees_active_tournaments_without_being_assigned(admin_client, app):
    tournament = create_tournament(admin_client, name="Admin Sees All")
    for name in ["X", "Y"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["X", "Y"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id)  # admin itself is never in TournamentReferee
    admin_client.post(f"/tournaments/{tournament.id}/generate")

    resp = admin_client.get("/referee/")
    assert resp.status_code == 200
    assert b"Admin Sees All" in resp.data
