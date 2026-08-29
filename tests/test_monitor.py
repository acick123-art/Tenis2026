from app.extensions import db
from app.live_updates import get_tournament_version, notify_tournament
from app.models import Group, Match, MatchSet, Player, Tournament
from conftest import assign_referee


def test_monitor_pending_for_draft_tournament(client, app):
    tournament = Tournament(name="Pending Cup")
    db.session.add(tournament)
    db.session.commit()

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert b"monitor_pending.jpg" in resp.data
    assert "Pending Cup".encode() in resp.data


def test_monitor_is_public_no_login_required(client, app):
    tournament = Tournament(name="Public Cup")
    db.session.add(tournament)
    db.session.commit()
    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200  # not a redirect to /login


def test_monitor_shows_deleted_screen_for_removed_tournament(admin_client, app):
    admin_client.post("/tournaments/new", data={"name": "Doomed Cup", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="Doomed Cup").first()
    tournament_id = tournament.id

    resp = admin_client.post(f"/tournaments/{tournament_id}/delete", follow_redirects=True)
    assert resp.status_code == 200
    assert Tournament.query.get(tournament_id) is None

    resp = admin_client.get(f"/tournaments/{tournament_id}/monitor")
    assert resp.status_code == 404
    assert "byl smazán".encode() in resp.data


def test_monitor_version_endpoint_reflects_notify_tournament_calls(client, app):
    tournament = Tournament(name="Version Cup")
    db.session.add(tournament)
    db.session.commit()

    before = client.get(f"/tournaments/{tournament.id}/monitor/version").get_json()["version"]
    notify_tournament(tournament.id)
    after = client.get(f"/tournaments/{tournament.id}/monitor/version").get_json()["version"]
    assert after == before + 1
    assert get_tournament_version(tournament.id) == after


def test_monitor_page_embeds_its_own_render_time_version(admin_client, app):
    tournament = Tournament(name="Embed Cup")
    db.session.add(tournament)
    db.session.commit()

    # A fast-scoring referee can fire several points within the single
    # reload one point already triggers - whatever's broadcast into that
    # gap is lost for good (Socket.IO doesn't replay missed events), so the
    # monitor actively checks this embedded version against the live one
    # right after every socket connect, instead of only reacting to events
    # that happen to arrive after the fact. See _live_reload_socket.html.
    notify_tournament(tournament.id)
    notify_tournament(tournament.id)
    current_version = get_tournament_version(tournament.id)

    resp = admin_client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert f"const liveReloadRenderedVersion = {current_version};".encode() in resp.data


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


def test_group_stage_monitor_shows_who_is_up_next_on_each_court(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "UpNextCup", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="UpNextCup").first()

    for name in ["A", "B", "C"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Court 1"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B", "C"]:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[name].id, "group_id": group.id},
        )
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    # A round robin of 3 queues all 3 matches on the one court - starting
    # the first leaves the second sitting there as "up next".
    matches = (
        Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP)
        .order_by(Match.order_in_court)
        .all()
    )
    current_match, next_match = matches[0], matches[1]
    client.post(f"/tournaments/{tournament.id}/matches/{current_match.id}/start")

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert "Právě se hraje".encode() in resp.data
    assert "Připravte se".encode() in resp.data

    current_pairing = f"{current_match.entry1.short_label} vs. {current_match.entry2.short_label}".encode()
    next_pairing = f"{next_match.entry1.short_label} vs. {next_match.entry2.short_label}".encode()
    assert next_pairing in resp.data
    # the currently-live match's pairing shows once (as the live line) -
    # not a second time as if it were also "up next".
    assert resp.data.count(current_pairing) == 1


def test_up_next_is_hidden_while_the_crosstable_slide_is_the_active_one(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "CrosstableUpNextCup", "event_date": "", "format": "singles"})
    tournament = Tournament.query.filter_by(name="CrosstableUpNextCup").first()

    for name in ["A", "B", "C"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}

    client.post(f"/tournaments/{tournament.id}/courts", data={"name": "Court 1"})
    client.post(f"/tournaments/{tournament.id}/groups", data={"name": "Group A"})
    group = Group.query.filter_by(tournament_id=tournament.id).first()
    for name in ["A", "B", "C"]:
        client.post(
            f"/tournaments/{tournament.id}/entries",
            data={"player_id": players[name].id, "group_id": group.id},
        )
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/groups/schedule")

    matches = (
        Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP)
        .order_by(Match.order_in_court)
        .all()
    )
    client.post(f"/tournaments/{tournament.id}/matches/{matches[0].id}/start")

    client.post(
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

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    # "Právě se hraje" itself always shows, but the "up next" hint is
    # suppressed specifically while the crosstable is the active slide.
    assert "Právě se hraje".encode() in resp.data
    assert b'class="court-next" hidden' in resp.data


def test_monitor_bracket_shows_team_name_only_and_live_score(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "TeamNameCup", "event_date": "", "format": "doubles"})
    tournament = Tournament.query.filter_by(name="TeamNameCup").first()

    for name in ["A1", "A2", "B1", "B2"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}
    client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["A1"].id, "partner_id": players["A2"].id, "team_name": "Raketa"},
    )
    client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["B1"].id, "partner_id": players["B2"].id, "team_name": "Blesk"},
    )
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/generate")

    match = Match.query.filter_by(tournament_id=tournament.id).first()
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": match.entry1_id})
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": match.entry1_id})
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": match.entry2_id})

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert "Raketa".encode() in resp.data
    assert "Blesk".encode() in resp.data
    # just the team name - not "Raketa (A1 / A2)"
    assert "A1".encode() not in resp.data
    assert "A2".encode() not in resp.data
    assert "živě".encode() not in resp.data
    assert "row-score-live".encode() in resp.data
    assert ">2</span>".encode() in resp.data
    assert ">1</span>".encode() in resp.data


def test_monitor_results_show_team_name_with_players_underneath_and_no_points(admin_client, app):
    client = admin_client
    client.post("/tournaments/new", data={"name": "ResultsTeamCup", "event_date": "", "format": "doubles"})
    tournament = Tournament.query.filter_by(name="ResultsTeamCup").first()

    for name in ["A1", "A2", "B1", "B2"]:
        client.post("/players/new", data={"name": name, "email": ""})
    players = {p.name: p for p in Player.query.all()}
    client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["A1"].id, "partner_id": players["A2"].id, "team_name": "Raketa"},
    )
    client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["B1"].id, "partner_id": players["B2"].id, "team_name": "Blesk"},
    )
    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/generate")

    match = Match.query.filter_by(tournament_id=tournament.id).first()
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    for _ in range(6):
        client.post(
            f"/tournaments/{tournament.id}/matches/{match.id}/point",
            data={"entry_id": match.entry1_id},
        )
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED

    resp = client.get(f"/tournaments/{tournament.id}/monitor")
    assert resp.status_code == 200
    assert "Raketa".encode() in resp.data
    assert "Blesk".encode() in resp.data
    # the team name is the headline - player names still show, just smaller
    assert "A1 / A2".encode() in resp.data
    assert "B1 / B2".encode() in resp.data
    assert b"Body" not in resp.data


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
