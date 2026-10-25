from app.extensions import db
from app.models import Group, Match, MatchSet, Player, Tournament, TournamentEntry, User
from conftest import assign_referee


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
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")
    db.session.refresh(tournament)
    return tournament


def test_monitor_defaults_to_standings_only(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)
    assert tournament.monitor_show_standings is True
    assert tournament.monitor_show_crosstable is False
    assert tournament.monitor_standings_seconds == 8
    assert tournament.monitor_crosstable_seconds == 8

    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert b"K\xc5\x99\xc3\xado\xc5\xbeov\xc3\xa1 tabulka" not in resp.data  # crosstable slide isn't rendered at all
    assert b"Po\xc5\x99ad\xc3\xad ve skupin\xc3\xa1ch" in resp.data
    assert b'data-slide="standings"' in resp.data
    assert b"hidden" not in resp.data  # only one slide - nothing to hide, no flipping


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


def test_admin_can_enable_both_and_set_durations(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_show_standings": "on",
            "monitor_show_crosstable": "on",
            "monitor_standings_seconds": "5",
            "monitor_crosstable_seconds": "12",
            "monitor_bracket_seconds": "8",
            "monitor_results_seconds": "8",
            "monitor_schedule_seconds": "8",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(tournament)
    assert tournament.monitor_show_standings is True
    assert tournament.monitor_show_crosstable is True
    assert tournament.monitor_standings_seconds == 5
    assert tournament.monitor_crosstable_seconds == 12

    monitor_resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert monitor_resp.status_code == 200
    assert b'data-slide="standings"' in monitor_resp.data
    assert b'data-slide="crosstable"' in monitor_resp.data
    assert b"5 * 1000" in monitor_resp.data
    assert b"12 * 1000" in monitor_resp.data


def test_crosstable_only_shows_statically_without_flipping(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_show_crosstable": "on",
            "monitor_standings_seconds": "8",
            "monitor_crosstable_seconds": "8",
            "monitor_bracket_seconds": "8",
            "monitor_results_seconds": "8",
            "monitor_schedule_seconds": "8",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(tournament)
    assert tournament.monitor_show_standings is False
    assert tournament.monitor_show_crosstable is True

    monitor_resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert monitor_resp.status_code == 200
    assert b'data-slide="standings"' not in monitor_resp.data
    assert b'data-slide="crosstable"' in monitor_resp.data
    assert b'data-slide="standings" hidden' not in monitor_resp.data  # only one slide - no rotation script needed
    assert b"Po\xc5\x99ad\xc3\xad ve skupin\xc3\xa1ch" not in monitor_resp.data


def test_standings_only_is_the_explicit_choice_too(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_show_standings": "on",
            "monitor_standings_seconds": "8",
            "monitor_crosstable_seconds": "8",
            "monitor_bracket_seconds": "8",
            "monitor_results_seconds": "8",
            "monitor_schedule_seconds": "8",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(tournament)
    assert tournament.monitor_show_standings is True
    assert tournament.monitor_show_crosstable is False

    monitor_resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert b'data-slide="crosstable"' not in monitor_resp.data
    assert b"hidden" not in monitor_resp.data


def test_monitor_settings_rejects_disabling_both(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={"monitor_standings_seconds": "8", "monitor_crosstable_seconds": "8"},  # both checkboxes omitted
        follow_redirects=True,
    )
    assert "zůstat zapnuté".encode() in resp.data
    db.session.refresh(tournament)
    assert tournament.monitor_show_standings is True  # unchanged, save was rejected


def test_monitor_settings_rejects_out_of_range_duration(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_show_standings": "on",
            "monitor_show_crosstable": "on",
            "monitor_standings_seconds": "1",  # below the 2s minimum
            "monitor_crosstable_seconds": "8",
        },
        follow_redirects=True,
    )
    assert "2\xe2\x80\x93300".encode() in resp.data or "musí být".encode() in resp.data
    db.session.refresh(tournament)
    assert tournament.monitor_show_crosstable is False  # unchanged, save was rejected


def make_bracket_from_groups_tournament(client, name="Bracket Rotation Cup"):
    client.post("/tournaments/new", data={"name": name, "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name=name).first()

    names = [f"P{i}" for i in range(4)]
    for player_name in names:
        client.post("/players/new", data={"name": player_name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Kurt A"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Skupina A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for player_name in names:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[player_name].id, "group_id": group.id},
        )
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        db.session.add(MatchSet(match_id=match.id, set_number=1, entry1_points=6, entry2_points=2, winner_entry_id=match.entry1_id))
        match.winner_entry_id = match.entry1_id
    db.session.commit()

    client.post(f"/tournaments/{tournament.id}/bracket/from-groups", data={"main_per_group": "2"})
    db.session.refresh(tournament)
    return tournament


def test_bracket_joins_the_monitor_rotation_alongside_group_slides(admin_client, app):
    tournament = make_bracket_from_groups_tournament(admin_client)

    # Defaults: standings on, crosstable off, bracket on - so two slides
    # should rotate together once a bracket exists.
    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert b'data-slide="standings"' in resp.data
    assert b'data-slide="bracket"' in resp.data
    assert b'data-slide="crosstable"' not in resp.data
    assert b"hidden" in resp.data  # exactly one of the two slides starts hidden
    assert b"bracket: 8 * 1000" in resp.data


def test_disabling_bracket_slide_leaves_it_out_of_the_monitor(admin_client, app):
    tournament = make_bracket_from_groups_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_show_standings": "on",
            "monitor_standings_seconds": "8",
            "monitor_crosstable_seconds": "8",
            "monitor_bracket_seconds": "8",
            "monitor_results_seconds": "8",
            "monitor_schedule_seconds": "8",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(tournament)
    assert tournament.monitor_show_bracket is False

    monitor_resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert monitor_resp.status_code == 200
    assert b'data-slide="bracket"' not in monitor_resp.data
    assert b"hidden" not in monitor_resp.data  # only the standings slide is left - nothing to hide


def make_completed_tournament(client, name="Finished Cup"):
    client.post("/tournaments/new", data={"name": name, "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name=name).first()
    tournament.points_to_win = 1
    tournament.win_margin = 1
    db.session.commit()

    for player_name in ["W", "L"]:
        client.post("/players/new", data={"name": player_name, "email": ""})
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


def test_results_join_the_monitor_rotation_once_the_tournament_is_finished(admin_client, app):
    tournament = make_completed_tournament(admin_client)
    assert tournament.status == Tournament.STATUS_COMPLETED

    # Defaults: bracket and results both on, so the two rotate together.
    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert b'data-slide="bracket"' in resp.data
    assert b'data-slide="results"' in resp.data
    assert b"hidden" in resp.data  # exactly one of the two starts hidden
    assert b"results: 8 * 1000" in resp.data
    assert "Výsledky turnaje".encode() in resp.data


def test_disabling_results_slide_leaves_it_out_of_the_monitor(admin_client, app):
    tournament = make_completed_tournament(admin_client)

    resp = admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_show_bracket": "on",
            "monitor_standings_seconds": "8",
            "monitor_crosstable_seconds": "8",
            "monitor_bracket_seconds": "8",
            "monitor_results_seconds": "8",
            "monitor_schedule_seconds": "8",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(tournament)
    assert tournament.monitor_show_results is False

    monitor_resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert monitor_resp.status_code == 200
    assert b'data-slide="results"' not in monitor_resp.data
    assert b"hidden" not in monitor_resp.data  # only the bracket slide is left - nothing to hide


def test_results_slide_does_not_appear_before_tournament_is_finished(admin_client, app):
    tournament = make_bracket_from_groups_tournament(admin_client)

    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert b'data-slide="results"' not in resp.data


def test_schedule_slide_hidden_by_default(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert b'data-slide="schedule"' not in resp.data


def test_schedule_slide_shows_matches_by_court_read_only_with_finished_ones_struck_through(admin_client, app):
    tournament = make_group_stage_tournament(admin_client)
    tournament.points_to_win = 1
    tournament.win_margin = 1
    db.session.commit()
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    admin_client.post(
        f"/tournaments/{tournament.id}/monitor-settings",
        data={
            "monitor_show_schedule": "on",
            "monitor_standings_seconds": "8",
            "monitor_crosstable_seconds": "8",
            "monitor_bracket_seconds": "8",
            "monitor_results_seconds": "8",
            "monitor_schedule_seconds": "8",
        },
        follow_redirects=True,
    )

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).first()
    admin_client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    admin_client.post(
        f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": match.entry1_id}
    )

    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert b'data-slide="schedule"' in resp.data
    assert "Rozpis podle kurtů".encode() in resp.data
    assert b"Kurt A" in resp.data
    assert "P1".encode() in resp.data and "P2".encode() in resp.data
    # Finished match reads as crossed off, not offered for scoring - unlike
    # the admin page's version of this table.
    assert b"schedule-match-done" in resp.data
    assert b"/score" not in resp.data
