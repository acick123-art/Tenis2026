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

    # No entry should be double-booked within the same court "wave" position:
    # matches sharing the same order_in_court value must not share any entry.
    by_order = {}
    for m in matches:
        by_order.setdefault(m.order_in_court, []).append(m)
    for order, group_matches in by_order.items():
        entries_seen = []
        for m in group_matches:
            entries_seen.extend([m.entry1_id, m.entry2_id])
        assert len(entries_seen) == len(set(entries_seen)), f"conflict at order_in_court={order}"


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
