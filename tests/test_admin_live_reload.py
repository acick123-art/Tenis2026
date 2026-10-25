from app.extensions import db
from app.live_updates import get_tournament_version, notify_tournament
from app.models import Group, Match, Player, Tournament
from conftest import assign_referee


def create_tournament(client, name="Live Cup", format="singles"):
    client.post("/tournaments/new", data={"name": name, "event_date": "", "format": format})
    return Tournament.query.filter_by(name=name).first()


def create_player(client, name):
    client.post("/players/new", data={"name": name, "email": ""})


def test_draft_page_embeds_live_reload_socket(admin_client, app):
    tournament = create_tournament(admin_client, name="Draft Live Cup")
    notify_tournament(tournament.id)
    current_version = get_tournament_version(tournament.id)

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert resp.status_code == 200
    assert b"join_tournament" in resp.data
    assert f"const liveReloadRenderedVersion = {current_version};".encode() in resp.data


def test_groups_page_embeds_live_reload_socket(admin_client, app):
    tournament = create_tournament(admin_client, name="Groups Live Cup")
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
    assign_referee(tournament.id)
    admin_client.post(f"/tournaments/{tournament.id}/groups/schedule")

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert resp.status_code == 200
    assert b"join_tournament" in resp.data


def test_bracket_page_auto_reflects_a_match_finishing_without_manual_refresh(admin_client, app):
    tournament = create_tournament(admin_client, name="Bracket Live Cup")
    tournament.points_to_win = 1
    tournament.win_margin = 1
    db.session.commit()

    for name in ["A", "B"]:
        create_player(admin_client, name)
    players = {p.name: p for p in Player.query.all()}
    for name in ["A", "B"]:
        admin_client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": players[name].id})
    assign_referee(tournament.id)
    admin_client.post(f"/tournaments/{tournament.id}/generate")

    resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert b"join_tournament" in resp.data
    version_before = get_tournament_version(tournament.id)
    assert f"const liveReloadRenderedVersion = {version_before};".encode() in resp.data

    match = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).first()
    admin_client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    admin_client.post(
        f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": match.entry1_id}
    )

    # The version bumped, matching what the socket script's version-check
    # would find on reconnect (see _live_reload_socket.html) - proving a
    # page rendered before the match finished is now stale and due for a
    # reload, without the admin needing to hit refresh themselves.
    version_after = get_tournament_version(tournament.id)
    assert version_after > version_before

    fresh_resp = admin_client.get(f"/tournaments/{tournament.id}")
    assert f"const liveReloadRenderedVersion = {version_after};".encode() in fresh_resp.data
    assert b"status-completed" in fresh_resp.data
