from app.extensions import db
from app.models import Match, Player, Tournament, TournamentEntry, TournamentReferee, User


def make_group_match(app, points_to_win=4):
    tournament = Tournament(name="Score HTTP Cup", points_to_win=points_to_win, win_margin=2, best_of_sets=1)
    db.session.add(tournament)
    db.session.commit()

    p1, p2 = Player(name="A"), Player(name="B")
    db.session.add_all([p1, p2])
    db.session.commit()

    e1 = TournamentEntry(tournament_id=tournament.id, player_id=p1.id, seed=1)
    e2 = TournamentEntry(tournament_id=tournament.id, player_id=p2.id, seed=2)
    db.session.add_all([e1, e2])
    db.session.commit()

    match = Match(tournament_id=tournament.id, phase=Match.PHASE_GROUP, round=1, entry1_id=e1.id, entry2_id=e2.id)
    db.session.add(match)
    db.session.commit()
    return tournament, e1, e2, match


def test_score_page_requires_login(client, app):
    tournament, e1, e2, match = make_group_match(app)
    resp = client.get(f"/tournaments/{tournament.id}/matches/{match.id}/score")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_referee_can_start_and_score_match(app, client):
    tournament, e1, e2, match = make_group_match(app, points_to_win=4)

    user = User(username="ref1", role=User.ROLE_REFEREE, first_name="R", last_name="F")
    user.set_password("pw")
    db.session.add(user)
    db.session.commit()
    db.session.add(TournamentReferee(tournament_id=tournament.id, user_id=user.id))
    db.session.commit()
    client.post("/login", data={"username": "ref1", "password": "pw"})

    resp = client.get(f"/tournaments/{tournament.id}/matches/{match.id}/score")
    assert resp.status_code == 200

    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    assert resp.status_code == 200
    assert resp.get_json()["started"] is True

    for _ in range(3):
        resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": e1.id})
    data = resp.get_json()
    assert data["current_entry1_points"] == 3
    assert data["finished"] is False

    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": e1.id})
    data = resp.get_json()
    assert data["finished"] is True
    assert data["winner_entry_id"] == e1.id

    db.session.refresh(match)
    assert match.winner_entry_id == e1.id


def test_undo_via_http(app, client):
    tournament, e1, e2, match = make_group_match(app, points_to_win=4)
    user = User(username="ref2", role=User.ROLE_REFEREE, first_name="R", last_name="F")
    user.set_password("pw")
    db.session.add(user)
    db.session.commit()
    db.session.add(TournamentReferee(tournament_id=tournament.id, user_id=user.id))
    db.session.commit()
    client.post("/login", data={"username": "ref2", "password": "pw"})

    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": e1.id})
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": e1.id})

    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/undo")
    data = resp.get_json()
    assert data["current_entry1_points"] == 1


def test_remove_point_via_http(app, client):
    tournament, e1, e2, match = make_group_match(app, points_to_win=4)
    user = User(username="ref4", role=User.ROLE_REFEREE, first_name="R", last_name="F")
    user.set_password("pw")
    db.session.add(user)
    db.session.commit()
    db.session.add(TournamentReferee(tournament_id=tournament.id, user_id=user.id))
    db.session.commit()
    client.post("/login", data={"username": "ref4", "password": "pw"})

    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": e1.id})
    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": e2.id})

    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point/remove", data={"entry_id": e1.id})
    data = resp.get_json()
    assert data["current_entry1_points"] == 0
    assert data["current_entry2_points"] == 1


def test_remove_point_with_nothing_to_take_back_returns_400(app, client):
    tournament, e1, e2, match = make_group_match(app, points_to_win=4)
    user = User(username="ref5", role=User.ROLE_REFEREE, first_name="R", last_name="F")
    user.set_password("pw")
    db.session.add(user)
    db.session.commit()
    db.session.add(TournamentReferee(tournament_id=tournament.id, user_id=user.id))
    db.session.commit()
    client.post("/login", data={"username": "ref5", "password": "pw"})

    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point/remove", data={"entry_id": e1.id})
    assert resp.status_code == 400


def test_invalid_entry_id_returns_400(app, client):
    tournament, e1, e2, match = make_group_match(app)
    user = User(username="ref3", role=User.ROLE_REFEREE, first_name="R", last_name="F")
    user.set_password("pw")
    db.session.add(user)
    db.session.commit()
    db.session.add(TournamentReferee(tournament_id=tournament.id, user_id=user.id))
    db.session.commit()
    client.post("/login", data={"username": "ref3", "password": "pw"})

    client.post(f"/tournaments/{tournament.id}/matches/{match.id}/start")
    resp = client.post(f"/tournaments/{tournament.id}/matches/{match.id}/point", data={"entry_id": 999999})
    assert resp.status_code == 400
