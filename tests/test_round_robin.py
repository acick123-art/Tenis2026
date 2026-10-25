import itertools

import pytest

from app.extensions import db
from app.models import Court, Group, Match, Player, Tournament, TournamentEntry
from app.round_robin import (
    _pick_court,
    build_group_schedule,
    generate_round_robin_rounds,
    sequential_match_order,
)


def test_even_count_every_pair_plays_exactly_once():
    rounds = generate_round_robin_rounds([1, 2, 3, 4])
    assert len(rounds) == 3  # n - 1 rounds
    all_pairs = [frozenset(pair) for round_ in rounds for pair in round_]
    expected_pairs = {frozenset(p) for p in itertools.combinations([1, 2, 3, 4], 2)}
    assert set(all_pairs) == expected_pairs
    assert len(all_pairs) == len(expected_pairs)  # no duplicates

    # no entry appears twice within the same round
    for round_ in rounds:
        entries_in_round = [e for pair in round_ for e in pair]
        assert len(entries_in_round) == len(set(entries_in_round))


def test_odd_count_every_pair_plays_exactly_once_with_one_bye_per_round():
    entries = [1, 2, 3, 4, 5]
    rounds = generate_round_robin_rounds(entries)
    assert len(rounds) == 5  # odd N needs N rounds, one bye each

    all_pairs = [frozenset(pair) for round_ in rounds for pair in round_]
    expected_pairs = {frozenset(p) for p in itertools.combinations(entries, 2)}
    assert set(all_pairs) == expected_pairs
    assert len(all_pairs) == len(expected_pairs)

    bye_counts = {e: 0 for e in entries}
    for round_ in rounds:
        playing = {e for pair in round_ for e in pair}
        assert len(playing) == 2 * len(round_)  # sanity: no repeats within round
        for e in entries:
            if e not in playing:
                bye_counts[e] += 1

    assert all(count == 1 for count in bye_counts.values())


def test_single_entry_or_empty_has_no_rounds():
    assert generate_round_robin_rounds([]) == []
    assert generate_round_robin_rounds([1]) == []


def make_group_tournament(app, num_entries_per_group, num_courts):
    tournament = Tournament(name="Group Cup")
    db.session.add(tournament)
    db.session.commit()

    courts = [Court(tournament_id=tournament.id, name=f"Court {i+1}") for i in range(num_courts)]
    db.session.add_all(courts)

    groups = []
    for group_index, count in enumerate(num_entries_per_group):
        group = Group(tournament_id=tournament.id, name=f"Group {chr(65 + group_index)}")
        db.session.add(group)
        db.session.flush()
        groups.append(group)
        for i in range(count):
            player = Player(name=f"G{group_index}P{i}")
            db.session.add(player)
            db.session.flush()
            entry = TournamentEntry(tournament_id=tournament.id, player_id=player.id, seed=i + 1, group_id=group.id)
            db.session.add(entry)

    db.session.commit()
    return tournament


def test_build_group_schedule_creates_matches_and_no_court_conflicts(app):
    tournament = make_group_tournament(app, num_entries_per_group=[4, 3], num_courts=2)

    matches = build_group_schedule(tournament)
    db.session.commit()

    assert len(matches) > 0
    assert tournament.status == Tournament.STATUS_GROUP_STAGE
    assert all(m.phase == Match.PHASE_GROUP for m in matches)

    # No entry should ever be double-booked within the same round of its own
    # group (real double-booking across courts at runtime is separately
    # guarded by scoring_engine.entry_has_active_match - a court queue
    # position isn't a synchronized clock shared with other courts, so it's
    # not itself a meaningful thing to assert two different courts never
    # collide on).
    by_group_round = {}
    for m in matches:
        by_group_round.setdefault((m.group_id, m.round), []).append(m)
    for (group_id, round_), round_matches in by_group_round.items():
        entries_seen = [e for m in round_matches for e in (m.entry1_id, m.entry2_id)]
        assert len(entries_seen) == len(set(entries_seen)), f"conflict in group {group_id} round {round_}"

    # No two matches should land on the exact same (court, position) slot.
    seen_slots = [(m.court_id, m.order_in_court) for m in matches]
    assert len(seen_slots) == len(set(seen_slots))


def test_build_group_schedule_interleaves_groups_instead_of_blocks(app):
    # Two equally-sized groups sharing 3 courts is exactly the situation
    # that used to produce long same-group streaks on a court (see
    # docstring history) - the per-wave match count (6) isn't a clean
    # multiple of the court count (3), which used to make the naive
    # cyclic court assignment drift and pile up one group's matches before
    # the other's ever got a look-in on some courts.
    #
    # This is now a secondary concern behind giving pairs a rest (see
    # _pick_court's priority order), so it's checked as a loose sanity
    # bound rather than a strict per-instance cap - an entire group's
    # worth of matches all in a row on one court would still be a real
    # regression, a streak of 3-4 out of a handful of matches isn't.
    tournament = make_group_tournament(app, num_entries_per_group=[6, 6], num_courts=3)
    matches = build_group_schedule(tournament)
    db.session.commit()

    for court in tournament.courts:
        court_matches = sorted(
            (m for m in matches if m.court_id == court.id), key=lambda m: m.order_in_court
        )
        groups_in_order = [m.group_id for m in court_matches]
        streak = 1
        for prev, cur in zip(groups_in_order, groups_in_order[1:]):
            streak = streak + 1 if cur == prev else 1
            assert streak <= 5, f"court {court.name} has a same-group streak of {streak}"


def test_build_group_schedule_spreads_entries_across_courts(app):
    # Rest between matches is the primary rule now (see _pick_court), and
    # court variety only a secondary one - so most entries should still
    # end up spread across more than one court, even if not literally
    # every single one every time.
    tournament = make_group_tournament(app, num_entries_per_group=[6], num_courts=3)
    matches = build_group_schedule(tournament)
    db.session.commit()

    courts_used_by_entry = {}
    for m in matches:
        courts_used_by_entry.setdefault(m.entry1_id, set()).add(m.court_id)
        courts_used_by_entry.setdefault(m.entry2_id, set()).add(m.court_id)

    stuck_on_one_court = sum(1 for courts_used in courts_used_by_entry.values() if len(courts_used) <= 1)
    assert stuck_on_one_court <= 1


def test_build_group_schedule_rarely_repeats_the_same_court_immediately(app):
    # Avoiding an immediate same-court repeat is now secondary to giving
    # the pair a rest at all (see _pick_court's priority order) - it
    # should still be rare, just not an absolute guarantee anymore.
    tournament = make_group_tournament(app, num_entries_per_group=[6, 6], num_courts=3)
    matches = build_group_schedule(tournament)
    db.session.commit()

    repeats = 0
    for court in tournament.courts:
        court_matches = sorted(
            (m for m in matches if m.court_id == court.id), key=lambda m: m.order_in_court
        )
        for prev, cur in zip(court_matches, court_matches[1:]):
            if {prev.entry1_id, prev.entry2_id} & {cur.entry1_id, cur.entry2_id}:
                repeats += 1

    assert repeats <= 2


def test_build_group_schedule_requires_groups(app):
    tournament = Tournament(name="No Groups")
    db.session.add(tournament)
    db.session.flush()
    db.session.add(Court(tournament_id=tournament.id, name="Court 1"))
    db.session.commit()

    with pytest.raises(ValueError):
        build_group_schedule(tournament)


def test_build_group_schedule_requires_courts(app):
    tournament = Tournament(name="No Courts")
    db.session.add(tournament)
    db.session.commit()
    db.session.add(Group(tournament_id=tournament.id, name="Group A"))
    db.session.commit()

    with pytest.raises(ValueError):
        build_group_schedule(tournament)


def test_build_group_schedule_requires_all_entries_assigned(app):
    tournament = make_group_tournament(app, num_entries_per_group=[2], num_courts=1)
    player = Player(name="Unassigned")
    db.session.add(player)
    db.session.flush()
    db.session.add(TournamentEntry(tournament_id=tournament.id, player_id=player.id, seed=99, group_id=None))
    db.session.commit()

    with pytest.raises(ValueError):
        build_group_schedule(tournament)


def test_pick_court_avoids_predicted_adjacency_to_entrys_last_match():
    # Two courts, both empty so far except that entry 10 last landed at
    # flat position 3 (e.g. court B's 2nd match, rank 1: 1*2+1=3). Court A
    # is next in line for its 3rd match (flat position 2*2+0=4) - right
    # next to entry 10's last one - while court B's next slot would be
    # flat position 1*2+1... already used, so its *next* slot is 2*2+1=5,
    # comfortably further away. Entry 10 should therefore avoid court A.
    court_a = Court(id=1, name="A")
    court_b = Court(id=2, name="B")
    courts = [court_a, court_b]
    court_rank = {1: 0, 2: 1}
    order_by_court = {1: 2, 2: 2}  # both already have 2 matches queued

    chosen = _pick_court(
        courts, entry1_id=10, entry2_id=20,
        order_by_court=order_by_court, last_court_of_entry={},
        court_uses_of_entry={}, court_rank=court_rank,
        last_flat_position_of_entry={10: 3},
    )

    # Court A's next slot (flat position 4) is right next to entry 10's
    # last one (position 3, gap 0) - court B's (position 5) leaves a gap.
    assert chosen.id == 2


def test_pick_court_prefers_rest_over_avoiding_the_same_court():
    # Both remaining candidate courts (B and C) were each just used by one
    # of these two entries - but court A, the only one that wasn't, would
    # place this match right next to entry 10's last one (flat position 6,
    # one after their last at 5). Rest is the primary rule now, so court A
    # is ruled out even though it's the only one that avoids a same-court
    # repeat - the tie between B and C then falls to court B (first in
    # list order, all else being equal).
    court_a = Court(id=1, name="A")
    court_b = Court(id=2, name="B")
    court_c = Court(id=3, name="C")
    courts = [court_a, court_b, court_c]
    court_rank = {1: 0, 2: 1, 3: 2}
    order_by_court = {1: 2, 2: 2, 3: 2}

    chosen = _pick_court(
        courts, entry1_id=12, entry2_id=10,
        order_by_court=order_by_court,
        last_court_of_entry={12: 2, 10: 3},  # 12 last on court B, 10 last on court C
        court_uses_of_entry={}, court_rank=court_rank,
        last_flat_position_of_entry={12: 1, 10: 5},
    )

    assert chosen.id == 2


def test_pick_court_never_lets_a_court_fall_behind_even_for_rest():
    # Court A has a much shorter queue (1) than court B (5) - even though
    # court B would give this entry more breathing room (its predicted
    # position is far from their last one), letting an already-behind
    # court fall further behind is worse: it can spiral (a lagging court
    # always looks "far enough" from anyone's last match, so it would
    # keep getting skipped and never catch up). Balance wins.
    court_a = Court(id=1, name="A")
    court_b = Court(id=2, name="B")
    courts = [court_a, court_b]
    court_rank = {1: 0, 2: 1}
    order_by_court = {1: 1, 2: 5}

    chosen = _pick_court(
        courts, entry1_id=10, entry2_id=20,
        order_by_court=order_by_court, last_court_of_entry={},
        court_uses_of_entry={}, court_rank=court_rank,
        last_flat_position_of_entry={10: 2},  # right next to court A's next slot (1*2+0=2)
    )

    assert chosen.id == 1


def test_pick_court_falls_back_when_no_court_avoids_adjacency():
    # Only one court exists at all - there's nothing else to pick, no
    # matter how recently either entry played.
    court_a = Court(id=1, name="A")
    courts = [court_a]
    court_rank = {1: 0}
    order_by_court = {1: 5}

    chosen = _pick_court(
        courts, entry1_id=10, entry2_id=20,
        order_by_court=order_by_court, last_court_of_entry={1: 10},
        court_uses_of_entry={}, court_rank=court_rank,
        last_flat_position_of_entry={10: 5},
    )

    assert chosen.id == 1


def test_build_group_schedule_avoids_zero_gap_even_across_different_courts(app):
    # 2 groups of 6 sharing 4 courts - with enough court headroom, nobody
    # *needs* to be scheduled with literally zero other matches between
    # their own appearances, even when their next one lands on a
    # different court than last time.
    tournament = make_group_tournament(app, num_entries_per_group=[6, 6], num_courts=4)
    matches = build_group_schedule(tournament)
    db.session.commit()

    courts = sorted(tournament.courts, key=lambda c: c.name)
    matches_by_court = {}
    for match in matches:
        matches_by_court.setdefault(match.court_id, []).append(match)
    for court_matches in matches_by_court.values():
        court_matches.sort(key=lambda m: m.order_in_court)

    sequential = sequential_match_order(courts, matches_by_court)

    last_seen_position = {}
    min_gap = None
    for position, match in enumerate(sequential):
        for entry_id in (match.entry1_id, match.entry2_id):
            if entry_id in last_seen_position:
                gap = position - last_seen_position[entry_id] - 1
                min_gap = gap if min_gap is None else min(min_gap, gap)
            last_seen_position[entry_id] = position

    assert min_gap is not None
    assert min_gap >= 1


def test_build_group_schedule_minimizes_zero_gap_occurrences_when_courts_are_tight(app):
    # With only 3 courts for 2 groups of 6, giving every pair a gap isn't
    # always achievable - but with rest as the primary rule, the number of
    # times it isn't should be small, not the common case.
    tournament = make_group_tournament(app, num_entries_per_group=[6, 6], num_courts=3)
    matches = build_group_schedule(tournament)
    db.session.commit()

    courts = sorted(tournament.courts, key=lambda c: c.name)
    matches_by_court = {}
    for match in matches:
        matches_by_court.setdefault(match.court_id, []).append(match)
    for court_matches in matches_by_court.values():
        court_matches.sort(key=lambda m: m.order_in_court)

    sequential = sequential_match_order(courts, matches_by_court)

    last_seen_position = {}
    zero_gap_count = 0
    for position, match in enumerate(sequential):
        for entry_id in (match.entry1_id, match.entry2_id):
            if entry_id in last_seen_position and position - last_seen_position[entry_id] - 1 <= 0:
                zero_gap_count += 1
            last_seen_position[entry_id] = position

    assert zero_gap_count <= 2  # rare, out of 30 matches - not the norm
