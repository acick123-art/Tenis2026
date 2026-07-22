from app.bracket import (
    build_bracket,
    advance_winner,
    finalize_tournament,
    generate_seeding,
    is_tournament_complete,
    next_power_of_two,
)
from app.extensions import db
from app.models import Player, PlayerTournamentResult, Tournament, TournamentEntry


def make_singles_entries(app, tournament, n):
    players = [Player(name=f"Player {i+1}") for i in range(n)]
    db.session.add_all(players)
    db.session.commit()
    entries = []
    for i, player in enumerate(players):
        entry = TournamentEntry(tournament_id=tournament.id, player_id=player.id, seed=i + 1)
        db.session.add(entry)
        entries.append(entry)
    db.session.commit()
    return players, entries


def make_doubles_entries(app, tournament, n_teams):
    entries = []
    for i in range(n_teams):
        p1 = Player(name=f"Team{i+1}A")
        p2 = Player(name=f"Team{i+1}B")
        db.session.add_all([p1, p2])
        db.session.commit()
        entry = TournamentEntry(tournament_id=tournament.id, player_id=p1.id, partner_id=p2.id, seed=i + 1)
        db.session.add(entry)
        entries.append(entry)
    db.session.commit()
    return entries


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
    tournament = Tournament(name="Test Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 4)

    build_bracket(tournament, entries)
    db.session.commit()

    assert tournament.total_rounds == 2
    assert tournament.status == Tournament.STATUS_IN_PROGRESS
    round1 = tournament.matches_in_round(1)
    assert len(round1) == 2
    assert not any(m.is_bye for m in round1)
    # seed 1 vs seed 4, seed 2 vs seed 3
    assert {round1[0].entry1_id, round1[0].entry2_id} == {entries[0].id, entries[3].id}
    assert {round1[1].entry1_id, round1[1].entry2_id} == {entries[1].id, entries[2].id}


def test_build_bracket_with_byes_auto_advances(app):
    tournament = Tournament(name="Bye Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 5)

    build_bracket(tournament, entries)
    db.session.commit()

    assert tournament.total_rounds == 3  # next_power_of_two(5) == 8
    round1 = tournament.matches_in_round(1)
    assert len(round1) == 4

    bye_matches = [m for m in round1 if m.is_bye]
    assert len(bye_matches) == 3  # 8 - 5 = 3 byes
    for match in bye_matches:
        assert match.winner_entry_id is not None  # auto-advanced

    real_match = [m for m in round1 if not m.is_bye][0]
    assert real_match.winner_entry_id is None

    round2 = tournament.matches_in_round(2)
    assert len(round2) == 2
    # at least one round-2 match already has an entry seeded in from a bye
    assert any(m.entry1_id is not None or m.entry2_id is not None for m in round2)


def test_full_singles_tournament_flow_and_points(app):
    tournament = Tournament(name="Flow Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 4)

    build_bracket(tournament, entries)
    db.session.commit()

    assert not is_tournament_complete(tournament)

    round1 = tournament.matches_in_round(1)
    for match in round1:
        advance_winner(tournament, match, match.entry1_id)
    db.session.commit()

    assert not is_tournament_complete(tournament)

    final = tournament.matches_in_round(2)[0]
    assert final.is_ready
    champion_entry_id = final.entry1_id
    advance_winner(tournament, final, champion_entry_id)
    db.session.commit()

    assert is_tournament_complete(tournament)

    finalize_tournament(tournament)
    db.session.commit()

    assert tournament.status == Tournament.STATUS_COMPLETED
    results = PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).all()
    assert len(results) == 4

    champion_player_id = next(e.player_id for e in entries if e.id == champion_entry_id)
    champion_result = next(r for r in results if r.player_id == champion_player_id)
    assert champion_result.placement == "Champion"
    assert champion_result.points == 100
    assert champion_result.partner_id is None

    runner_up_player_id = next(e.player_id for e in entries if e.id == final.loser_entry_id)
    runner_up_result = next(r for r in results if r.player_id == runner_up_player_id)
    assert runner_up_result.placement == "Runner-up"
    assert runner_up_result.points == 60

    semifinalists = [r for r in results if r.placement == "Semifinalist"]
    assert len(semifinalists) == 2
    assert all(r.points == 35 for r in semifinalists)


def test_bracket_requires_at_least_two_entries(app):
    tournament = Tournament(name="Too Small")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 1)

    try:
        build_bracket(tournament, entries)
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_full_doubles_tournament_credits_both_players(app):
    tournament = Tournament(name="Doubles Cup", format=Tournament.FORMAT_DOUBLES)
    db.session.add(tournament)
    db.session.commit()
    entries = make_doubles_entries(app, tournament, 4)

    build_bracket(tournament, entries)
    db.session.commit()

    round1 = tournament.matches_in_round(1)
    for match in round1:
        advance_winner(tournament, match, match.entry1_id)
    db.session.commit()

    final = tournament.matches_in_round(2)[0]
    champion_entry_id = final.entry1_id
    champion_entry = next(e for e in entries if e.id == champion_entry_id)
    advance_winner(tournament, final, champion_entry_id)
    db.session.commit()

    assert is_tournament_complete(tournament)
    finalize_tournament(tournament)
    db.session.commit()

    results = PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).all()
    # 4 teams x 2 players = 8 individual result rows
    assert len(results) == 8

    champion_rows = [r for r in results if r.placement == "Champion"]
    assert len(champion_rows) == 2
    assert {r.player_id for r in champion_rows} == {champion_entry.player_id, champion_entry.partner_id}
    assert all(r.points == 100 for r in champion_rows)
    # each champion row records the other teammate as partner
    for r in champion_rows:
        other = champion_entry.partner_id if r.player_id == champion_entry.player_id else champion_entry.player_id
        assert r.partner_id == other

    semifinalist_rows = [r for r in results if r.placement == "Semifinalist"]
    assert len(semifinalist_rows) == 4  # 2 teams x 2 players
