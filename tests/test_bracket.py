from app.bracket import (
    build_bracket,
    advance_winner,
    finalize_tournament,
    generate_seeding,
    is_tournament_complete,
    next_power_of_two,
)
from app.extensions import db
from app.models import Player, PlayerTournamentResult, Tournament


def make_players(app, n):
    players = [Player(name=f"Player {i+1}") for i in range(n)]
    db.session.add_all(players)
    db.session.commit()
    return players


def test_next_power_of_two():
    assert next_power_of_two(1) == 1
    assert next_power_of_two(2) == 2
    assert next_power_of_two(3) == 4
    assert next_power_of_two(5) == 8
    assert next_power_of_two(8) == 8
    assert next_power_of_two(9) == 16


def test_generate_seeding_standard_order():
    assert generate_seeding(2) == [1, 2]
    assert generate_seeding(4) == [1, 4, 2, 3]
    assert generate_seeding(8) == [1, 8, 4, 5, 2, 7, 3, 6]


def test_build_bracket_power_of_two_no_byes(app):
    players = make_players(app, 4)
    tournament = Tournament(name="Test Cup")
    db.session.add(tournament)
    db.session.commit()

    build_bracket(tournament, players)
    db.session.commit()

    assert tournament.total_rounds == 2
    assert tournament.status == Tournament.STATUS_IN_PROGRESS
    round1 = tournament.matches_in_round(1)
    assert len(round1) == 2
    assert not any(m.is_bye for m in round1)
    # seed 1 vs seed 4, seed 2 vs seed 3
    assert {round1[0].player1_id, round1[0].player2_id} == {players[0].id, players[3].id}
    assert {round1[1].player1_id, round1[1].player2_id} == {players[1].id, players[2].id}


def test_build_bracket_with_byes_auto_advances(app):
    players = make_players(app, 5)
    tournament = Tournament(name="Bye Cup")
    db.session.add(tournament)
    db.session.commit()

    build_bracket(tournament, players)
    db.session.commit()

    assert tournament.total_rounds == 3  # next_power_of_two(5) == 8
    round1 = tournament.matches_in_round(1)
    assert len(round1) == 4

    bye_matches = [m for m in round1 if m.is_bye]
    assert len(bye_matches) == 3  # 8 - 5 = 3 byes
    for match in bye_matches:
        assert match.winner_id is not None  # auto-advanced

    real_match = [m for m in round1 if not m.is_bye][0]
    assert real_match.winner_id is None

    round2 = tournament.matches_in_round(2)
    assert len(round2) == 2
    # at least one round-2 match already has a player seeded in from a bye
    assert any(m.player1_id is not None or m.player2_id is not None for m in round2)


def test_full_tournament_flow_and_points(app):
    players = make_players(app, 4)
    tournament = Tournament(name="Flow Cup")
    db.session.add(tournament)
    db.session.commit()

    build_bracket(tournament, players)
    db.session.commit()

    assert not is_tournament_complete(tournament)

    round1 = tournament.matches_in_round(1)
    for match in round1:
        advance_winner(tournament, match, match.player1_id)
    db.session.commit()

    assert not is_tournament_complete(tournament)

    final = tournament.matches_in_round(2)[0]
    assert final.is_ready
    champion_id = final.player1_id
    advance_winner(tournament, final, champion_id)
    db.session.commit()

    assert is_tournament_complete(tournament)

    finalize_tournament(tournament)
    db.session.commit()

    assert tournament.status == Tournament.STATUS_COMPLETED
    results = PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).all()
    assert len(results) == 4

    champion_result = next(r for r in results if r.player_id == champion_id)
    assert champion_result.placement == "Champion"
    assert champion_result.points == 100

    runner_up_result = next(r for r in results if r.player_id == final.loser_id)
    assert runner_up_result.placement == "Runner-up"
    assert runner_up_result.points == 60

    semifinalists = [r for r in results if r.placement == "Semifinalist"]
    assert len(semifinalists) == 2
    assert all(r.points == 35 for r in semifinalists)


def test_bracket_requires_at_least_two_players(app):
    players = make_players(app, 1)
    tournament = Tournament(name="Too Small")
    db.session.add(tournament)
    db.session.commit()

    try:
        build_bracket(tournament, players)
        assert False, "expected ValueError"
    except ValueError:
        pass
