import itertools

import pytest

from app.extensions import db
from app.models import Court, Group, Match, Player, Tournament, TournamentEntry
from app.round_robin import build_group_schedule, generate_round_robin_rounds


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
    tournament = make_group_tournament(app, num_entries_per_group=[6, 6], num_courts=3)
    matches = build_group_schedule(tournament)
    db.session.commit()

    for court in tournament.courts:
        court_matches = sorted(
            (m for m in matches if m.court_id == court.id), key=lambda m: m.order_in_court
        )
        groups_in_order = [m.group_id for m in court_matches]
        # No court should ever see more than 2 matches from the same group
        # in a row before the other group gets a turn.
        streak = 1
        for prev, cur in zip(groups_in_order, groups_in_order[1:]):
            streak = streak + 1 if cur == prev else 1
            assert streak <= 2, f"court {court.name} has a same-group streak of {streak}"


def test_build_group_schedule_spreads_entries_across_courts(app):
    tournament = make_group_tournament(app, num_entries_per_group=[6], num_courts=3)
    matches = build_group_schedule(tournament)
    db.session.commit()

    courts_used_by_entry = {}
    for m in matches:
        courts_used_by_entry.setdefault(m.entry1_id, set()).add(m.court_id)
        courts_used_by_entry.setdefault(m.entry2_id, set()).add(m.court_id)

    # Each entry plays 5 matches (round-robin of 6); with 3 courts available
    # nobody should be stuck on a single court the whole time.
    for entry_id, courts_used in courts_used_by_entry.items():
        assert len(courts_used) > 1, f"entry {entry_id} only ever played on one court"


def test_build_group_schedule_avoids_immediate_same_court_repeat(app):
    tournament = make_group_tournament(app, num_entries_per_group=[6, 6], num_courts=3)
    matches = build_group_schedule(tournament)
    db.session.commit()

    for court in tournament.courts:
        court_matches = sorted(
            (m for m in matches if m.court_id == court.id), key=lambda m: m.order_in_court
        )
        for prev, cur in zip(court_matches, court_matches[1:]):
            prev_entries = {prev.entry1_id, prev.entry2_id}
            cur_entries = {cur.entry1_id, cur.entry2_id}
            assert not (prev_entries & cur_entries), (
                f"entry sent straight back onto {court.name} for the next match with no break"
            )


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
