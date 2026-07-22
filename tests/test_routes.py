from app.extensions import db
from app.models import Match, Player, Tournament


def create_player(client, name):
    client.post("/players/new", data={"name": name, "email": ""})


def test_index_redirects_to_tournaments(client):
    response = client.get("/")
    assert response.status_code == 302
    assert "/tournaments/" in response.headers["Location"]


def test_create_player(client, app):
    response = client.post("/players/new", data={"name": "Novak", "email": "novak@example.com"})
    assert response.status_code == 302
    assert Player.query.filter_by(name="Novak").count() == 1


def test_full_tournament_via_http(client, app):
    for name in ["Alice", "Bob", "Carol", "Dave"]:
        create_player(client, name)

    response = client.post("/tournaments/new", data={"name": "Cup", "event_date": ""})
    assert response.status_code == 302
    tournament = Tournament.query.filter_by(name="Cup").first()
    assert tournament is not None

    for player in Player.query.all():
        resp = client.post(f"/tournaments/{tournament.id}/entries", data={"player_id": player.id})
        assert resp.status_code == 302

    resp = client.post(f"/tournaments/{tournament.id}/generate")
    assert resp.status_code == 302

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS

    round1 = Match.query.filter_by(tournament_id=tournament.id, round=1).all()
    for match in round1:
        resp = client.post(
            f"/tournaments/{tournament.id}/matches/{match.id}/result",
            data={"winner_id": match.player1_id, "score": "6-0 6-0"},
        )
        assert resp.status_code == 302

    final = Match.query.filter_by(tournament_id=tournament.id, round=2).first()
    db.session.refresh(final)
    resp = client.post(
        f"/tournaments/{tournament.id}/matches/{final.id}/result",
        data={"winner_id": final.player1_id, "score": "6-1 6-2"},
    )
    assert resp.status_code == 302

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED

    rankings_resp = client.get("/rankings/")
    assert rankings_resp.status_code == 200
    assert b"Champion" not in rankings_resp.data  # placement text lives on tournament page, not rankings

    bracket_resp = client.get(f"/tournaments/{tournament.id}")
    assert bracket_resp.status_code == 200
    assert b"Champion" in bracket_resp.data
