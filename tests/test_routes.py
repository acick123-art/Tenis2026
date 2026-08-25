from app.extensions import db
from app.models import Match, Player, Tournament, TournamentEntry
from conftest import assign_referee


def create_player(client, name):
    client.post("/players/new", data={"name": name, "email": ""})


def test_index_redirects_to_tournaments(client):
    response = client.get("/")
    assert response.status_code == 302
    assert "/tournaments/" in response.headers["Location"]


def test_new_player_requires_login(client):
    response = client.get("/players/new")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_create_player(admin_client, app):
    response = admin_client.post("/players/new", data={"name": "Novak", "email": "novak@example.com"})
    assert response.status_code == 302
    assert Player.query.filter_by(name="Novak").count() == 1


def test_full_singles_tournament_via_http(admin_client, app):
    client = admin_client
    for name in ["Alice", "Bob", "Carol", "Dave"]:
        create_player(client, name)

    response = client.post("/tournaments/new", data={"name": "Cup", "event_date": "", "format": "singles"})
    assert response.status_code == 302
    tournament = Tournament.query.filter_by(name="Cup").first()
    assert tournament is not None
    assert tournament.format == "singles"

    for player in Player.query.all():
        resp = client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": player.id})
        assert resp.status_code == 302

    assign_referee(tournament.id)
    resp = client.post(f"/tournaments/{tournament.id}/generate")
    assert resp.status_code == 302

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS

    round1 = Match.query.filter_by(tournament_id=tournament.id, round=1).all()
    for match in round1:
        client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
        for _ in range(6):
            resp = client.post(
                f"/tournaments/{tournament.id}/matches/{match.id}/point",
                data={"entry_id": match.entry1_id},
            )
        assert resp.status_code == 200

    final = Match.query.filter_by(tournament_id=tournament.id, round=2).first()
    db.session.refresh(final)
    client.post(f"/tournaments/{tournament.id}/matches/{final.id}/start")
    for _ in range(6):
        resp = client.post(
            f"/tournaments/{tournament.id}/matches/{final.id}/point",
            data={"entry_id": final.entry1_id},
        )
    assert resp.status_code == 200

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED

    rankings_resp = client.get("/rankings/")
    assert rankings_resp.status_code == 200

    bracket_resp = client.get(f"/tournaments/{tournament.id}")
    assert bracket_resp.status_code == 200
    assert b"Champion" in bracket_resp.data


def test_full_doubles_tournament_via_http(admin_client, app):
    client = admin_client
    for name in ["A1", "A2", "B1", "B2"]:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}

    resp = client.post("/tournaments/new", data={"name": "Doubles Open", "event_date": "", "format": "doubles"})
    assert resp.status_code == 302
    tournament = Tournament.query.filter_by(name="Doubles Open").first()
    assert tournament.format == "doubles"

    resp = client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["A1"].id, "partner_id": players["A2"].id},
    )
    assert resp.status_code == 302
    resp = client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["B1"].id, "partner_id": players["B2"].id},
    )
    assert resp.status_code == 302

    assert TournamentEntry.query.filter_by(tournament_id=tournament.id).count() == 2

    assign_referee(tournament.id)
    resp = client.post(f"/tournaments/{tournament.id}/generate")
    assert resp.status_code == 302

    final = Match.query.filter_by(tournament_id=tournament.id, round=1).first()
    db.session.refresh(tournament)
    client.post(f"/tournaments/{tournament.id}/matches/{final.id}/start")
    for _ in range(6):
        resp = client.post(
            f"/tournaments/{tournament.id}/matches/{final.id}/point",
            data={"entry_id": final.entry1_id},
        )
    assert resp.status_code == 200

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED

    # both players of the winning team should be credited
    winning_entry = db.session.get(TournamentEntry, final.entry1_id)
    resp_a = client.get(f"/players/{winning_entry.player_id}")
    assert resp_a.status_code == 200
    assert b"Champion" in resp_a.data
    resp_partner = client.get(f"/players/{winning_entry.partner_id}")
    assert resp_partner.status_code == 200
    assert b"Champion" in resp_partner.data


def test_doubles_rejects_same_player_as_partner(admin_client, app):
    client = admin_client
    for name in ["Solo1", "Solo2"]:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}

    client.post("/tournaments/new", data={"name": "Bad Doubles", "event_date": "", "format": "doubles"})
    tournament = Tournament.query.filter_by(name="Bad Doubles").first()

    resp = client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["Solo1"].id, "partner_id": players["Solo1"].id},
    )
    assert resp.status_code == 302
    assert TournamentEntry.query.filter_by(tournament_id=tournament.id).count() == 0


def test_doubles_entry_can_have_custom_team_name(admin_client, app):
    client = admin_client
    for name in ["A1", "A2"]:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}

    client.post("/tournaments/new", data={"name": "Named Doubles", "event_date": "", "format": "doubles"})
    tournament = Tournament.query.filter_by(name="Named Doubles").first()

    resp = client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["A1"].id, "partner_id": players["A2"].id, "team_name": "Smečaři"},
    )
    assert resp.status_code == 302
    entry = TournamentEntry.query.filter_by(tournament_id=tournament.id).first()
    assert entry.team_name == "Smečaři"
    assert entry.display_name == "Smečaři (A1 / A2)"
    assert entry.players_label == "A1 / A2"
    assert entry.short_label == "Smečaři"  # team name alone, without the players in parens


def test_doubles_rejects_duplicate_team_name(admin_client, app):
    client = admin_client
    for name in ["A1", "A2", "B1", "B2"]:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}

    client.post("/tournaments/new", data={"name": "Dup Names", "event_date": "", "format": "doubles"})
    tournament = Tournament.query.filter_by(name="Dup Names").first()

    client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["A1"].id, "partner_id": players["A2"].id, "team_name": "Smečaři"},
    )
    resp = client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["B1"].id, "partner_id": players["B2"].id, "team_name": "smečaři"},
        follow_redirects=True,
    )
    assert "použitý".encode() in resp.data
    assert TournamentEntry.query.filter_by(tournament_id=tournament.id).count() == 1


def test_admin_can_rename_team(admin_client, app):
    client = admin_client
    for name in ["A1", "A2"]:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}

    client.post("/tournaments/new", data={"name": "Rename Doubles", "event_date": "", "format": "doubles"})
    tournament = Tournament.query.filter_by(name="Rename Doubles").first()
    client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["A1"].id, "partner_id": players["A2"].id},
    )
    entry = TournamentEntry.query.filter_by(tournament_id=tournament.id).first()
    assert entry.display_name == "A1 / A2"

    resp = client.post(
        f"/tournaments/{tournament.id}/entries/{entry.id}/team-name",
        data={"team_name": "Nové jméno"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(entry)
    assert entry.team_name == "Nové jméno"


def test_admin_can_rename_team_after_tournament_has_started(admin_client, app):
    client = admin_client
    for name in ["A1", "A2", "B1", "B2"]:
        create_player(client, name)
    players = {p.name: p for p in Player.query.all()}

    client.post("/tournaments/new", data={"name": "Rename After Start", "event_date": "", "format": "doubles"})
    tournament = Tournament.query.filter_by(name="Rename After Start").first()
    client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["A1"].id, "partner_id": players["A2"].id, "team_name": "Raketa"},
    )
    client.post(
        f"/tournaments/{tournament.id}/entries",
        data={"player_id": players["B1"].id, "partner_id": players["B2"].id, "team_name": "Blesk"},
    )
    entry = TournamentEntry.query.filter_by(tournament_id=tournament.id, team_name="Raketa").first()

    assign_referee(tournament.id)
    client.post(f"/tournaments/{tournament.id}/generate")
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS

    resp = client.post(
        f"/tournaments/{tournament.id}/entries/{entry.id}/team-name",
        data={"team_name": "Raketa 2.0"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(entry)
    assert entry.team_name == "Raketa 2.0"

    # The players behind the entry - and every match already referencing it -
    # are unaffected by a rename after the tournament has started.
    assert entry.player_id == players["A1"].id
    assert entry.partner_id == players["A2"].id
    match = Match.query.filter_by(tournament_id=tournament.id).first()
    assert entry.id in (match.entry1_id, match.entry2_id)

    resp = client.get(f"/tournaments/{tournament.id}")
    assert "Raketa 2.0".encode() in resp.data
