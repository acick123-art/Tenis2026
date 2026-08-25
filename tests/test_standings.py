import pytest

from app.extensions import db
from app.models import Court, Group, Match, MatchSet, Player, Tournament, TournamentEntry
from app.round_robin import build_group_schedule
from app.scoring_engine import add_point, start_match
from app.standings import build_crosstable, compute_standings, seed_bracket_from_groups


def make_group_tournament(app, group_sizes, num_courts=2, advance_per_group=2):
    tournament = Tournament(name="Standings Cup", advance_per_group=advance_per_group)
    db.session.add(tournament)
    db.session.commit()

    for i in range(num_courts):
        db.session.add(Court(tournament_id=tournament.id, name=f"Court {i+1}"))
    db.session.commit()

    groups = []
    all_entries = {}
    for group_index, size in enumerate(group_sizes):
        group = Group(tournament_id=tournament.id, name=f"Group {chr(65 + group_index)}")
        db.session.add(group)
        db.session.flush()
        groups.append(group)
        entries = []
        for i in range(size):
            player = Player(name=f"G{group_index}P{i}")
            db.session.add(player)
            db.session.flush()
            entry = TournamentEntry(tournament_id=tournament.id, player_id=player.id, seed=i + 1, group_id=group.id)
            db.session.add(entry)
            db.session.flush()
            entries.append(entry)
        all_entries[group.id] = entries
    db.session.commit()
    return tournament, groups, all_entries


def finish_match_directly(match, entry1_points, entry2_points, winner_entry_id):
    """Fast path for tests: record a single-set result without the full point-by-point engine."""
    match_set = MatchSet(
        match_id=match.id,
        set_number=1,
        entry1_points=entry1_points,
        entry2_points=entry2_points,
        winner_entry_id=winner_entry_id,
    )
    db.session.add(match_set)
    match.winner_entry_id = winner_entry_id
    db.session.commit()


def test_compute_standings_ranks_by_wins_then_point_diff(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[3])
    group = groups[0]
    e1, e2, e3 = all_entries[group.id]

    build_group_schedule(tournament)
    db.session.commit()

    matches = Match.query.filter_by(tournament_id=tournament.id).all()

    def find_match(a, b):
        for m in matches:
            if {m.entry1_id, m.entry2_id} == {a.id, b.id}:
                return m
        raise AssertionError("match not found")

    # e1 beats e2 6-2, e1 beats e3 6-0, e2 beats e3 6-4
    finish_match_directly(find_match(e1, e2), 6, 2, e1.id)
    finish_match_directly(find_match(e1, e3), 6, 0, e1.id)
    finish_match_directly(find_match(e2, e3), 6, 4, e2.id)

    standings = compute_standings(group)
    assert [row["entry"].id for row in standings] == [e1.id, e2.id, e3.id]
    assert standings[0]["wins"] == 2
    assert standings[0]["point_diff"] == 10  # (6-2)+(6-0)
    ranks = [row["rank"] for row in standings]
    assert ranks == [1, 2, 3]  # strictly increasing, no duplicate ranks


def test_compute_standings_tie_break_by_seed_when_everything_equal(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[2])
    group = groups[0]
    # no matches played at all -> everyone tied at 0 - must still get distinct ranks
    standings = compute_standings(group)
    assert len(standings) == 2
    assert standings[0]["rank"] == 1
    assert standings[1]["rank"] == 2
    assert standings[0]["entry"].seed < standings[1]["entry"].seed


def test_seed_bracket_from_groups_requires_finished_matches(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[4, 4])
    build_group_schedule(tournament)
    db.session.commit()

    with pytest.raises(ValueError):
        seed_bracket_from_groups(tournament)


def test_seed_bracket_from_groups_builds_bracket_with_qualifiers(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[4, 4], advance_per_group=2)
    build_group_schedule(tournament)
    db.session.commit()

    matches = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all()
    # finish every group match: entry1 always beats entry2 (arbitrary but deterministic)
    for match in matches:
        finish_match_directly(match, 6, 3, match.entry1_id)

    seeded = seed_bracket_from_groups(tournament)
    db.session.commit()

    assert len(seeded) == 4  # 2 groups x advance_per_group=2
    assert tournament.total_rounds == 2  # 4 qualifiers -> 2 rounds
    bracket_matches = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).all()
    assert len(bracket_matches) == 3  # 2 semis + 1 final

    # no bracket round-1 match should pit two entries from the same group together
    # (guaranteed for this clean 2-group/4-qualifier case)
    round1 = [m for m in bracket_matches if m.round == 1]
    for m in round1:
        e1_group = next(e.group_id for e in all_entries[groups[0].id] + all_entries[groups[1].id] if e.id == m.entry1_id)
        e2_group = next(e.group_id for e in all_entries[groups[0].id] + all_entries[groups[1].id] if e.id == m.entry2_id)
        assert e1_group != e2_group


def test_seed_bracket_from_groups_without_main_bracket_size_is_a_single_bracket(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[4, 4], advance_per_group=2)
    build_group_schedule(tournament)
    db.session.commit()
    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        finish_match_directly(match, 6, 3, match.entry1_id)

    seed_bracket_from_groups(tournament)
    db.session.commit()

    assert tournament.plate_total_rounds is None
    assert tournament.has_plate_bracket is False
    assert Match.query.filter_by(tournament_id=tournament.id, bracket_type=Match.BRACKET_PLATE).count() == 0


def test_seed_bracket_from_groups_splits_into_main_and_plate_brackets(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[3, 3], advance_per_group=3)
    build_group_schedule(tournament)
    db.session.commit()
    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        finish_match_directly(match, 6, 3, match.entry1_id)

    # top 2 of each group (4 total) into the main bracket, the 3rd of each
    # group (2 total) into the plate bracket
    seeded = seed_bracket_from_groups(tournament, main_per_group=2, plate_per_group=1)
    db.session.commit()

    assert len(seeded) == 6  # 2 groups x 3 qualifiers each
    assert tournament.total_rounds == 2  # main bracket: 4 entries -> 2 rounds
    assert tournament.plate_total_rounds == 1  # plate bracket: 2 entries -> 1 round
    assert tournament.has_plate_bracket is True

    main_matches = Match.query.filter_by(
        tournament_id=tournament.id, phase=Match.PHASE_BRACKET, bracket_type=Match.BRACKET_MAIN
    ).all()
    plate_matches = Match.query.filter_by(
        tournament_id=tournament.id, phase=Match.PHASE_BRACKET, bracket_type=Match.BRACKET_PLATE
    ).all()
    assert len(main_matches) == 4  # 2 semis + final + 3rd-place match (fully ranked)
    assert len(plate_matches) == 1  # single plate final (only 2 entrants - nothing more to decide)
    assert all(m.is_ranked for m in main_matches + plate_matches)  # fully ranked, not just win/lose

    main_round1 = [m for m in main_matches if m.round == 1]
    plate_round1 = [m for m in plate_matches if m.round == 1]
    main_entry_ids = {m.entry1_id for m in main_round1} | {m.entry2_id for m in main_round1}
    plate_entry_ids = {m.entry1_id for m in plate_round1} | {m.entry2_id for m in plate_round1}
    assert main_entry_ids.isdisjoint(plate_entry_ids)
    assert main_entry_ids | plate_entry_ids == {e.id for e in seeded}
    # the top 4 qualifiers (by seeding order) went to the main bracket
    assert main_entry_ids == {e.id for e in seeded[:4]}
    assert plate_entry_ids == {e.id for e in seeded[4:]}


def test_seed_bracket_from_groups_rejects_too_few_for_the_main_bracket(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[3, 3], advance_per_group=3)
    build_group_schedule(tournament)
    db.session.commit()
    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        finish_match_directly(match, 6, 3, match.entry1_id)

    with pytest.raises(ValueError):
        seed_bracket_from_groups(tournament, main_per_group=0)


def test_seed_bracket_from_groups_rejects_a_lone_leftover_for_the_plate(app):
    # group A has 3 entries, group B only 2 - with plate_per_group=1, only
    # group A has anyone left at that rank, leaving exactly 1 for the plate
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[3, 2], advance_per_group=2)
    build_group_schedule(tournament)
    db.session.commit()
    for match in Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_GROUP).all():
        finish_match_directly(match, 6, 3, match.entry1_id)

    with pytest.raises(ValueError):
        seed_bracket_from_groups(tournament, main_per_group=2, plate_per_group=1)


def test_seed_bracket_from_groups_requires_groups(app):
    tournament = Tournament(name="No Groups Bracket")
    db.session.add(tournament)
    db.session.commit()

    with pytest.raises(ValueError):
        seed_bracket_from_groups(tournament)


def test_build_crosstable_shows_finished_and_unplayed_matches(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[3])
    group = groups[0]
    entries = all_entries[group.id]
    build_group_schedule(tournament)

    match_a_b = Match.query.filter_by(
        group_id=group.id, entry1_id=entries[0].id, entry2_id=entries[1].id
    ).first() or Match.query.filter_by(
        group_id=group.id, entry1_id=entries[1].id, entry2_id=entries[0].id
    ).first()
    finish_match_directly(match_a_b, 6, 2, winner_entry_id=match_a_b.entry1_id)

    crosstable = build_crosstable(group)
    # fixed seed order (join order), not live standings rank
    assert [e.id for e in crosstable["entries"]] == [e.id for e in sorted(entries, key=lambda e: e.seed)]

    by_entry_id = {line["row"]["entry"].id: line for line in crosstable["grid"]}
    entry_ids = [e.id for e in crosstable["entries"]]

    winner_line = by_entry_id[match_a_b.winner_entry_id]
    winner_cell = winner_line["cells"][entry_ids.index(match_a_b.loser_entry_id)]
    assert winner_cell["self"] is False
    assert winner_cell["score"] == "6:2"
    assert winner_cell["in_progress"] is False

    loser_line = by_entry_id[match_a_b.loser_entry_id]
    loser_cell = loser_line["cells"][entry_ids.index(match_a_b.winner_entry_id)]
    assert loser_cell["score"] == "2:6"  # mirrored from the loser's perspective

    # diagonal is always "self"
    for line in crosstable["grid"]:
        self_index = entry_ids.index(line["row"]["entry"].id)
        assert line["cells"][self_index]["self"] is True

    # the third entry hasn't played anyone yet
    third_entry = next(e for e in entries if e.id not in (match_a_b.entry1_id, match_a_b.entry2_id))
    third_line = by_entry_id[third_entry.id]
    for i, cell in enumerate(third_line["cells"]):
        if entry_ids[i] == third_entry.id:
            continue
        assert cell["score"] is None


def test_build_crosstable_order_stays_fixed_by_seed_even_as_rank_changes(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[3])
    group = groups[0]
    e1, e2, e3 = all_entries[group.id]  # seeds 1, 2, 3 in that order
    build_group_schedule(tournament)

    crosstable_before = build_crosstable(group)
    assert [e.id for e in crosstable_before["entries"]] == [e1.id, e2.id, e3.id]

    matches = Match.query.filter_by(tournament_id=tournament.id).all()

    def find_match(a, b):
        for m in matches:
            if {m.entry1_id, m.entry2_id} == {a.id, b.id}:
                return m
        raise AssertionError("match not found")

    # lowest-seeded entry (e1) loses both its matches, so its rank drops to
    # last - but its position in the crosstable must not move.
    finish_match_directly(find_match(e1, e2), 2, 6, winner_entry_id=e2.id)
    finish_match_directly(find_match(e1, e3), 0, 6, winner_entry_id=e3.id)

    standings = compute_standings(group)
    assert standings[-1]["entry"].id == e1.id  # rank did change

    crosstable_after = build_crosstable(group)
    assert [e.id for e in crosstable_after["entries"]] == [e1.id, e2.id, e3.id]  # order didn't

    # the "Pořadí" (rank) value shown per row does reflect the new standings
    rank_by_entry_id = {row["entry"].id: row["rank"] for row in standings}
    for line in crosstable_after["grid"]:
        assert line["row"]["rank"] == rank_by_entry_id[line["row"]["entry"].id]


def test_build_crosstable_shows_manually_recorded_result_without_sets(app):
    # The "zapsat ručně" form only sets winner_entry_id + a free-text score
    # string - no MatchSet rows at all - unlike the live scoring engine.
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[2])
    group = groups[0]
    build_group_schedule(tournament)
    match = Match.query.filter_by(group_id=group.id).first()
    match.winner_entry_id = match.entry1_id
    match.score = "6-4 6-2"
    db.session.commit()

    crosstable = build_crosstable(group)
    entry_ids = [e.id for e in crosstable["entries"]]
    winner_line = next(line for line in crosstable["grid"] if line["row"]["entry"].id == match.entry1_id)
    cell = winner_line["cells"][entry_ids.index(match.entry2_id)]
    assert cell["score"] == "6-4 6-2"
    assert cell["in_progress"] is False


def test_build_crosstable_marks_started_unfinished_match_in_progress(app):
    tournament, groups, all_entries = make_group_tournament(app, group_sizes=[2])
    group = groups[0]
    build_group_schedule(tournament)
    match = Match.query.filter_by(group_id=group.id).first()

    start_match(match)
    add_point(match, match.entry1_id)
    add_point(match, match.entry1_id)

    crosstable = build_crosstable(group)
    line = next(line for line in crosstable["grid"] if line["row"]["entry"].id == match.entry1_id)
    entry_ids = [e.id for e in crosstable["entries"]]
    cell = line["cells"][entry_ids.index(match.entry2_id)]
    assert cell["score"] == "2:0"
    assert cell["in_progress"] is True
