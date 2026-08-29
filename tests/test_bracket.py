from app.bracket import (
    bracket_render_groups,
    build_bracket,
    build_ranked_bracket,
    advance_ranked_result,
    advance_winner,
    finalize_tournament,
    generate_seeding,
    is_tournament_complete,
    next_power_of_two,
    recompute_bracket_courts,
    retract_ranked_result,
)
from app.extensions import db
from app.models import Court, Match, Player, PlayerTournamentResult, Tournament, TournamentEntry


def make_courts(tournament, names):
    courts = [Court(tournament_id=tournament.id, name=name) for name in names]
    db.session.add_all(courts)
    db.session.commit()
    return sorted(courts, key=lambda c: c.name)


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


def test_build_ranked_bracket_gives_every_entrant_a_distinct_placement(app):
    tournament = Tournament(name="Ranked Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 4)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN)
    db.session.commit()

    assert tournament.total_rounds == 2
    round1 = tournament.matches_in_round(1, bracket_type=Match.BRACKET_MAIN)
    assert len(round1) == 2
    for m in round1:
        assert (m.rank_range_low, m.rank_range_high) == (1, 4)
        assert not m.is_placement_leaf

    for m in round1:
        advance_ranked_result(tournament, m, m.entry1_id)
    db.session.commit()

    round2 = tournament.matches_in_round(2, bracket_type=Match.BRACKET_MAIN)
    assert len(round2) == 2  # final + 3rd place match
    final = next(m for m in round2 if m.rank_range_low == 1)
    third_place = next(m for m in round2 if m.rank_range_low == 3)
    assert final.is_placement_leaf and third_place.is_placement_leaf
    assert final.is_ready and third_place.is_ready
    assert final.rank_label == "Finále"
    assert third_place.rank_label == "O 3. místo"

    assert not is_tournament_complete(tournament)

    advance_ranked_result(tournament, final, final.entry1_id)
    advance_ranked_result(tournament, third_place, third_place.entry1_id)
    db.session.commit()

    assert is_tournament_complete(tournament)
    finalize_tournament(tournament)
    db.session.commit()

    results = PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).all()
    assert len(results) == 4
    placements = {r.player_id: (r.placement, r.points) for r in results}

    def player_of(entry_id):
        return next(e.player_id for e in entries if e.id == entry_id)

    assert placements[player_of(final.entry1_id)] == ("1. místo", 100)
    assert placements[player_of(final.entry2_id)] == ("2. místo", 90)
    assert placements[player_of(third_place.entry1_id)] == ("3. místo", 80)
    assert placements[player_of(third_place.entry2_id)] == ("4. místo", 70)


def test_ranked_bracket_bye_auto_resolves_and_ranks_everyone(app):
    tournament = Tournament(name="Ranked Bye Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 3)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN)
    db.session.commit()

    round1 = tournament.matches_in_round(1, bracket_type=Match.BRACKET_MAIN)
    real_match = next(m for m in round1 if not m.is_bye)
    bye_match = next(m for m in round1 if m.is_bye)
    assert bye_match.winner_entry_id is not None  # auto-resolved immediately at build time

    advance_ranked_result(tournament, real_match, real_match.entry1_id)
    db.session.commit()

    round2 = tournament.matches_in_round(2, bracket_type=Match.BRACKET_MAIN)
    final = next(m for m in round2 if m.rank_range_low == 1)
    third_place = next(m for m in round2 if m.rank_range_low == 3)

    # the "3rd place match" auto-resolves too: the real match's loser has
    # no one left to play, since the other 3rd-place slot was always a
    # phantom (the round-1 bye's nonexistent loser)
    assert third_place.winner_entry_id == real_match.loser_entry_id
    assert third_place.entry1_id is None  # no real 4th-place entrant exists

    assert final.is_ready
    advance_ranked_result(tournament, final, final.entry1_id)
    db.session.commit()

    assert is_tournament_complete(tournament)
    finalize_tournament(tournament)
    db.session.commit()

    results = PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).all()
    assert len(results) == 3  # only 3 real entrants - no 4th place awarded to anyone
    assert {r.placement for r in results} == {"1. místo", "2. místo", "3. místo"}


def test_ranked_bracket_handles_sparse_byes_across_multiple_tiers(app):
    """5 entries in an 8-slot bracket: byes reach past round 1, so some
    placement matches only ever have one possible real side - this must
    still resolve everyone to a distinct, gapless placement 1-5."""
    tournament = Tournament(name="Ranked Sparse Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 5)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN)
    db.session.commit()

    for _ in range(20):  # generous bound - a handful of rounds is all this needs
        ready = [
            m for m in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).all()
            if m.is_ready
        ]
        if not ready:
            break
        for m in ready:
            advance_ranked_result(tournament, m, m.entry1_id)
        db.session.commit()

    assert is_tournament_complete(tournament)
    finalize_tournament(tournament)
    db.session.commit()

    results = PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).all()
    assert len(results) == 5  # every real entrant placed, exactly once
    ranks = sorted(int(r.placement.split(".")[0]) for r in results)
    assert ranks == [1, 2, 3, 4, 5]  # no gaps, no duplicates


def test_is_tournament_complete_requires_both_ranked_brackets_finished(app):
    tournament = Tournament(name="Two Ranked Brackets Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 6)
    main_entries, plate_entries = entries[:4], entries[4:]

    build_ranked_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN, rank_offset=1)
    build_ranked_bracket(tournament, plate_entries, bracket_type=Match.BRACKET_PLATE, rank_offset=5)
    db.session.commit()

    def play_out(bracket_type):
        for _ in range(10):
            ready = [
                m for m in Match.query.filter_by(tournament_id=tournament.id, bracket_type=bracket_type).all()
                if m.is_ready
            ]
            if not ready:
                break
            for m in ready:
                advance_ranked_result(tournament, m, m.entry1_id)
            db.session.commit()

    play_out(Match.BRACKET_MAIN)
    assert not is_tournament_complete(tournament)  # plate bracket still unplayed

    play_out(Match.BRACKET_PLATE)
    assert is_tournament_complete(tournament)


def test_finalize_tournament_ranked_mode_offsets_plate_placements_past_main(app):
    tournament = Tournament(name="Ranked Offset Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 6)
    main_entries, plate_entries = entries[:4], entries[4:]

    build_ranked_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN, rank_offset=1)
    build_ranked_bracket(
        tournament, plate_entries, bracket_type=Match.BRACKET_PLATE, rank_offset=len(main_entries) + 1
    )
    db.session.commit()

    for bracket_type in (Match.BRACKET_MAIN, Match.BRACKET_PLATE):
        for _ in range(10):
            ready = [
                m for m in Match.query.filter_by(tournament_id=tournament.id, bracket_type=bracket_type).all()
                if m.is_ready
            ]
            if not ready:
                break
            for m in ready:
                advance_ranked_result(tournament, m, m.entry1_id)
            db.session.commit()

    finalize_tournament(tournament)
    db.session.commit()

    results = PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).all()
    assert len(results) == 6
    ranks = sorted(int(r.placement.split(".")[0]) for r in results)
    assert ranks == [1, 2, 3, 4, 5, 6]  # the plate's 2 entrants continue on from the main's 4

    main_player_ids = {e.player_id for e in main_entries}
    plate_player_ids = {e.player_id for e in plate_entries}
    main_points = [r.points for r in results if r.player_id in main_player_ids]
    plate_points = [r.points for r in results if r.player_id in plate_player_ids]
    assert min(main_points) > max(plate_points)  # every plate placement scores worse than every main one


def test_retract_ranked_result_reverts_a_leaf_match(app):
    tournament = Tournament(name="Ranked Retract Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 4)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN)
    db.session.commit()

    for m in tournament.matches_in_round(1, bracket_type=Match.BRACKET_MAIN):
        advance_ranked_result(tournament, m, m.entry1_id)
    db.session.commit()

    final = next(m for m in tournament.matches_in_round(2, bracket_type=Match.BRACKET_MAIN) if m.rank_range_low == 1)
    advance_ranked_result(tournament, final, final.entry1_id)
    db.session.commit()
    assert final.winner_entry_id is not None

    retract_ranked_result(tournament, final)
    db.session.commit()

    assert final.winner_entry_id is None


def test_retract_winner_only_affects_its_own_bracket(app):
    tournament = Tournament(name="Retract Scope Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 6)
    main_entries, plate_entries = entries[:4], entries[4:]

    build_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN)
    build_bracket(tournament, plate_entries, bracket_type=Match.BRACKET_PLATE)
    db.session.commit()

    plate_final = tournament.matches_in_round(1, bracket_type=Match.BRACKET_PLATE)[0]
    advance_winner(tournament, plate_final, plate_final.entry1_id)
    db.session.commit()

    from app.bracket import retract_winner
    retract_winner(tournament, plate_final)
    db.session.commit()

    assert plate_final.winner_entry_id is None
    # untouched: no main-bracket match was ever finished, so nothing there to retract
    assert all(m.winner_entry_id is None for m in tournament.matches_in_round(1, bracket_type=Match.BRACKET_MAIN))


def _count_nodes(node):
    return 1 + sum(_count_nodes(child) for child in node["children"])


def test_bracket_render_groups_shapes_an_8_entry_bracket_like_a_diagram(app):
    tournament = Tournament(name="Diagram Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 8)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN)
    db.session.commit()

    groups = bracket_render_groups(tournament, Match.BRACKET_MAIN)
    by_low = {g["rank_range_low"]: g for g in groups}

    assert sorted(by_low.keys()) == [1, 3, 5, 7]

    # rank_range_low=1: round1 (4) + semis (2) + final (1) = 7 matches,
    # nested 3 deep - the "Velké finále" headline tree
    final_group = by_low[1]["node"]
    assert final_group["match"].rank_label == "Finále"
    assert _count_nodes(final_group) == 7
    assert len(final_group["children"]) == 2
    assert len(final_group["children"][0]["children"]) == 2
    assert final_group["children"][0]["children"][0]["children"] == []

    # rank_range_low=3: the 3rd-place match stands alone - its semifinal
    # feeders are NOT re-drawn here, since they already appear in the
    # rank_range_low=1 tree above
    third_place_group = by_low[3]["node"]
    assert third_place_group["match"].rank_label == "O 3. místo"
    assert third_place_group["children"] == []

    # rank_range_low=5: the 5th/7th-place mini-bracket has its own fresh
    # round1 (2 matches) feeding the O-5th leaf - a separate small tree
    fifth_group = by_low[5]["node"]
    assert fifth_group["match"].rank_label == "O 5. místo"
    assert _count_nodes(fifth_group) == 3
    assert len(fifth_group["children"]) == 2
    assert fifth_group["children"][0]["children"] == []

    # rank_range_low=7: O-7th stands alone too, fed (via lose-links) by the
    # same round1 matches already drawn under rank_range_low=5
    seventh_group = by_low[7]["node"]
    assert seventh_group["match"].rank_label == "O 7. místo"
    assert seventh_group["children"] == []


def test_bracket_render_groups_offsets_plate_ranks_past_main(app):
    tournament = Tournament(name="Diagram Plate Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 4)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_PLATE, rank_offset=9)
    db.session.commit()

    groups = bracket_render_groups(tournament, Match.BRACKET_PLATE)
    by_low = {g["rank_range_low"]: g for g in groups}

    assert sorted(by_low.keys()) == [9, 11]
    ninth_group = by_low[9]["node"]
    assert ninth_group["match"].rank_label == "O 9. místo"
    assert _count_nodes(ninth_group) == 3  # its own round1 (2) + the leaf

    eleventh_group = by_low[11]["node"]
    assert eleventh_group["match"].rank_label == "O 11. místo"
    assert eleventh_group["children"] == []


def test_build_bracket_pins_final_to_the_first_court(app):
    tournament = Tournament(name="Simple Court Cup")
    db.session.add(tournament)
    db.session.commit()
    courts = make_courts(tournament, ["Kurt B", "Kurt A"])  # deliberately out of alpha order
    players, entries = make_singles_entries(app, tournament, 4)

    build_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN)
    db.session.commit()

    kurt_a = next(c for c in courts if c.name == "Kurt A")
    final = Match.query.filter_by(tournament_id=tournament.id, round=2).first()
    assert final.court_id == kurt_a.id

    # every match got some court - none left unassigned
    all_matches = Match.query.filter_by(tournament_id=tournament.id).all()
    assert all(m.court_id is not None for m in all_matches)


def test_build_bracket_without_courts_leaves_matches_unassigned(app):
    tournament = Tournament(name="No Courts Cup")
    db.session.add(tournament)
    db.session.commit()
    players, entries = make_singles_entries(app, tournament, 4)

    build_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN)
    db.session.commit()

    assert all(m.court_id is None for m in Match.query.filter_by(tournament_id=tournament.id).all())


def test_build_ranked_bracket_pins_final_and_third_place_to_first_two_courts(app):
    tournament = Tournament(name="Ranked Court Cup")
    db.session.add(tournament)
    db.session.commit()
    courts = make_courts(tournament, ["Kurt C", "Kurt A", "Kurt B"])
    players, entries = make_singles_entries(app, tournament, 8)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN)
    db.session.commit()

    kurt_a = next(c for c in courts if c.name == "Kurt A")
    kurt_b = next(c for c in courts if c.name == "Kurt B")

    final = Match.query.filter_by(
        tournament_id=tournament.id, bracket_type=Match.BRACKET_MAIN, rank_range_low=1, rank_range_high=2
    ).first()
    third_place = Match.query.filter_by(
        tournament_id=tournament.id, bracket_type=Match.BRACKET_MAIN, rank_range_low=3, rank_range_high=4
    ).first()
    assert final.court_id == kurt_a.id
    assert third_place.court_id == kurt_b.id

    # every match (including the placement matches like 5th/7th) got a court
    all_matches = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).all()
    assert all(m.court_id is not None for m in all_matches)

    # load stayed roughly balanced across all 3 courts
    from collections import Counter
    counts = Counter(m.court_id for m in all_matches)
    assert max(counts.values()) - min(counts.values()) <= 1


def test_build_ranked_bracket_plate_is_pinned_entirely_to_the_third_court(app):
    """The whole plate ("malý pavouk") bracket - not just its own final -
    is played on a single dedicated court: the third by name, regardless
    of how the main bracket's own matches happen to be loaded."""
    tournament = Tournament(name="Plate Court Cup")
    db.session.add(tournament)
    db.session.commit()
    courts = make_courts(tournament, ["Kurt C", "Kurt A", "Kurt B"])
    players, entries = make_singles_entries(app, tournament, 8)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_PLATE, rank_offset=9)
    db.session.commit()

    kurt_c = next(c for c in courts if c.name == "Kurt C")
    all_matches = Match.query.filter_by(
        tournament_id=tournament.id, phase=Match.PHASE_BRACKET, bracket_type=Match.BRACKET_PLATE
    ).all()
    assert all_matches
    assert all(m.court_id == kurt_c.id for m in all_matches)


def test_build_ranked_bracket_plate_falls_back_to_the_last_court_with_fewer_than_three(app):
    tournament = Tournament(name="Plate Court Cup Small")
    db.session.add(tournament)
    db.session.commit()
    courts = make_courts(tournament, ["Kurt A", "Kurt B"])
    players, entries = make_singles_entries(app, tournament, 4)

    build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_PLATE, rank_offset=9)
    db.session.commit()

    kurt_b = next(c for c in courts if c.name == "Kurt B")
    all_matches = Match.query.filter_by(
        tournament_id=tournament.id, phase=Match.PHASE_BRACKET, bracket_type=Match.BRACKET_PLATE
    ).all()
    assert all_matches
    assert all(m.court_id == kurt_b.id for m in all_matches)


def test_recompute_bracket_courts_fixes_up_an_already_built_ranked_bracket(app):
    """Simulates the exact situation this was built for: a tournament
    that already generated its velký/malý pavouk (e.g. before the plate
    bracket got its own dedicated court), and now wants the court
    assignment brought in line with the current rules - without
    rebuilding the bracket and losing whatever's already been played."""
    tournament = Tournament(name="Recompute Cup")
    db.session.add(tournament)
    db.session.commit()
    courts = make_courts(tournament, ["Kurt C", "Kurt A", "Kurt B"])
    kurt_a = next(c for c in courts if c.name == "Kurt A")
    kurt_b = next(c for c in courts if c.name == "Kurt B")
    kurt_c = next(c for c in courts if c.name == "Kurt C")

    players, main_entries = make_singles_entries(app, tournament, 8)
    plate_players, plate_entries = make_singles_entries(app, tournament, 4)

    build_ranked_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN, rank_offset=1)
    build_ranked_bracket(tournament, plate_entries, bracket_type=Match.BRACKET_PLATE, rank_offset=9)
    db.session.commit()

    # Play out (and win) one main-bracket match, then scramble every
    # match's court to simulate a bracket built under the old rules.
    first_match = Match.query.filter_by(
        tournament_id=tournament.id, bracket_type=Match.BRACKET_MAIN, round=1
    ).first()
    advance_ranked_result(tournament, first_match, first_match.entry1_id)
    db.session.commit()

    all_matches = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).all()
    for match in all_matches:
        match.court_id = kurt_a.id
        match.order_in_court = 1
    db.session.commit()

    recompute_bracket_courts(tournament)
    db.session.commit()

    final = Match.query.filter_by(
        tournament_id=tournament.id, bracket_type=Match.BRACKET_MAIN, rank_range_low=1, rank_range_high=2
    ).first()
    third_place = Match.query.filter_by(
        tournament_id=tournament.id, bracket_type=Match.BRACKET_MAIN, rank_range_low=3, rank_range_high=4
    ).first()
    plate_matches = Match.query.filter_by(tournament_id=tournament.id, bracket_type=Match.BRACKET_PLATE).all()

    assert final.court_id == kurt_a.id
    assert third_place.court_id == kurt_b.id
    assert plate_matches
    assert all(m.court_id == kurt_c.id for m in plate_matches)

    # The already-played match's result survived untouched.
    db.session.refresh(first_match)
    assert first_match.winner_entry_id == first_match.entry1_id


def test_recompute_bracket_courts_does_nothing_without_a_bracket(app):
    tournament = Tournament(name="No Bracket Yet Cup")
    db.session.add(tournament)
    db.session.commit()
    make_courts(tournament, ["Kurt A", "Kurt B"])

    recompute_bracket_courts(tournament)  # must not raise
    db.session.commit()

    assert Match.query.filter_by(tournament_id=tournament.id).count() == 0


def test_recompute_bracket_courts_queues_the_plate_bracket_ahead_of_any_main_match_sharing_its_court(app):
    """When the main bracket's own load-balanced overflow lands some of
    its matches on the plate bracket's dedicated court too (entirely
    allowed - see build_ranked_bracket), those main-bracket matches must
    be queued *after* every plate-bracket match on that same court, so
    the court isn't shown as playing a main-bracket match until the
    plate bracket ("malý pavouk") is done with it."""
    tournament = Tournament(name="Shared Court Cup")
    db.session.add(tournament)
    db.session.commit()
    courts = make_courts(tournament, ["Kurt C", "Kurt A", "Kurt B"])
    kurt_c = next(c for c in courts if c.name == "Kurt C")

    players, main_entries = make_singles_entries(app, tournament, 16)
    plate_players, plate_entries = make_singles_entries(app, tournament, 2)

    build_ranked_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN, rank_offset=1)
    build_ranked_bracket(tournament, plate_entries, bracket_type=Match.BRACKET_PLATE, rank_offset=17)
    db.session.commit()

    recompute_bracket_courts(tournament)
    db.session.commit()

    kurt_c_matches = (
        Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET, court_id=kurt_c.id)
        .order_by(Match.order_in_court)
        .all()
    )
    bracket_types_in_order = [m.bracket_type for m in kurt_c_matches]
    # every plate match must precede every main match in this court's queue
    assert Match.BRACKET_MAIN in bracket_types_in_order  # the scenario actually overflowed onto Kurt C
    assert Match.BRACKET_PLATE in bracket_types_in_order
    last_plate_index = max(i for i, bt in enumerate(bracket_types_in_order) if bt == Match.BRACKET_PLATE)
    first_main_index = min(i for i, bt in enumerate(bracket_types_in_order) if bt == Match.BRACKET_MAIN)
    assert last_plate_index < first_main_index
    # order_in_court itself is a clean 1..N sequence with no duplicates
    assert [m.order_in_court for m in kurt_c_matches] == list(range(1, len(kurt_c_matches) + 1))


def test_recompute_bracket_courts_leaves_an_already_finished_matchs_court_untouched(app):
    tournament = Tournament(name="Untouched History Cup")
    db.session.add(tournament)
    db.session.commit()
    courts = make_courts(tournament, ["Kurt C", "Kurt A", "Kurt B"])
    kurt_b = next(c for c in courts if c.name == "Kurt B")

    players, main_entries = make_singles_entries(app, tournament, 8)
    build_ranked_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN, rank_offset=1)
    db.session.commit()

    round1_match = Match.query.filter_by(tournament_id=tournament.id, bracket_type=Match.BRACKET_MAIN, round=1).first()
    advance_ranked_result(tournament, round1_match, round1_match.entry1_id)
    db.session.commit()

    # Give it a deliberately "wrong" court/order - as if it had been
    # played somewhere unexpected - to prove recompute leaves it alone.
    round1_match.court_id = kurt_b.id
    round1_match.order_in_court = 99
    db.session.commit()

    recompute_bracket_courts(tournament)
    db.session.commit()

    db.session.refresh(round1_match)
    assert round1_match.court_id == kurt_b.id
    assert round1_match.order_in_court == 99
    assert round1_match.winner_entry_id == round1_match.entry1_id


def test_recompute_bracket_courts_frees_the_plate_court_once_it_is_finished(app):
    """Once every plate-bracket match has a winner, its dedicated court
    stops being reserved and rejoins the ordinary load-balanced pool for
    whatever main-bracket matches are still unplayed - it doesn't sit
    idle just because the plate bracket used to live there."""
    tournament = Tournament(name="Freed Court Cup")
    db.session.add(tournament)
    db.session.commit()
    courts = make_courts(tournament, ["Kurt C", "Kurt A", "Kurt B"])
    kurt_c = next(c for c in courts if c.name == "Kurt C")

    players, main_entries = make_singles_entries(app, tournament, 16)
    plate_players, plate_entries = make_singles_entries(app, tournament, 2)

    build_ranked_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN, rank_offset=1)
    build_ranked_bracket(tournament, plate_entries, bracket_type=Match.BRACKET_PLATE, rank_offset=17)
    db.session.commit()
    recompute_bracket_courts(tournament)
    db.session.commit()

    plate_match = Match.query.filter_by(tournament_id=tournament.id, bracket_type=Match.BRACKET_PLATE).one()
    assert plate_match.court_id == kurt_c.id  # reserved while still unplayed

    advance_ranked_result(tournament, plate_match, plate_match.entry1_id)
    db.session.commit()

    recompute_bracket_courts(tournament)
    db.session.commit()

    unfinished_main = Match.query.filter_by(
        tournament_id=tournament.id, bracket_type=Match.BRACKET_MAIN, winner_entry_id=None
    ).all()
    # with the plate bracket done, Kurt C is back in the ordinary pool -
    # some still-unplayed main match ends up there instead of it sitting unused.
    assert any(m.court_id == kurt_c.id for m in unfinished_main)
