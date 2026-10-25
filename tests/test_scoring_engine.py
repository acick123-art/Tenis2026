import pytest

from app.bracket import build_bracket, build_ranked_bracket
from app.extensions import db
from app.models import Court, Match, Player, PlayerTournamentResult, Tournament, TournamentEntry
from app.scoring_engine import (
    ScoringError,
    add_point,
    court_has_active_match,
    entry_has_active_match,
    remove_last_point,
    reset_match_result,
    start_match,
    undo_last_point,
)


def make_singles_entries(tournament, n):
    players = [Player(name=f"P{i+1}") for i in range(n)]
    db.session.add_all(players)
    db.session.commit()
    entries = []
    for i, player in enumerate(players):
        entry = TournamentEntry(tournament_id=tournament.id, player_id=player.id, seed=i + 1)
        db.session.add(entry)
        entries.append(entry)
    db.session.commit()
    return entries


def make_bracket_tournament(app, n=4, best_of_sets=1):
    tournament = Tournament(name="Bracket Cup", best_of_sets=best_of_sets)
    db.session.add(tournament)
    db.session.commit()
    entries = make_singles_entries(tournament, n)
    build_bracket(tournament, entries)
    db.session.commit()
    return tournament, entries


def make_ranked_bracket_tournament(app, n=4, best_of_sets=1):
    tournament = Tournament(name="Ranked Bracket Cup", best_of_sets=best_of_sets)
    db.session.add(tournament)
    db.session.commit()
    entries = make_singles_entries(tournament, n)
    build_ranked_bracket(tournament, entries)
    db.session.commit()
    return tournament, entries


def make_group_match(app, points_to_win=6, win_margin=2, tiebreak_enabled=True, best_of_sets=1):
    tournament = Tournament(
        name="Group Match Cup",
        points_to_win=points_to_win,
        win_margin=win_margin,
        tiebreak_enabled=tiebreak_enabled,
        best_of_sets=best_of_sets,
    )
    db.session.add(tournament)
    db.session.commit()
    entries = make_singles_entries(tournament, 2)
    match = Match(
        tournament_id=tournament.id,
        phase=Match.PHASE_GROUP,
        round=1,
        entry1_id=entries[0].id,
        entry2_id=entries[1].id,
    )
    db.session.add(match)
    db.session.commit()
    return tournament, entries, match


def test_start_match_requires_ready(app):
    tournament, entries, match = make_group_match(app)
    match.entry2_id = None
    db.session.commit()
    with pytest.raises(ScoringError):
        start_match(match)


def test_start_match_rejects_double_booking(app):
    tournament, entries, match = make_group_match(app)
    other_match = Match(
        tournament_id=tournament.id,
        phase=Match.PHASE_GROUP,
        round=1,
        entry1_id=entries[0].id,
        entry2_id=entries[1].id,
        started=True,
    )
    db.session.add(other_match)
    db.session.commit()

    assert entry_has_active_match(tournament, entries[0].id)
    with pytest.raises(ScoringError):
        start_match(match)


def test_start_match_rejects_court_double_booking_for_group_matches(app):
    tournament, entries, match_a = make_group_match(app)
    court = Court(tournament_id=tournament.id, name="Kurt A")
    db.session.add(court)
    db.session.commit()

    other_players = make_singles_entries(tournament, 2)
    match_b = Match(
        tournament_id=tournament.id,
        phase=Match.PHASE_GROUP,
        round=1,
        entry1_id=other_players[0].id,
        entry2_id=other_players[1].id,
    )
    db.session.add(match_b)
    db.session.commit()

    match_a.court_id = court.id
    match_b.court_id = court.id
    match_a.started = True
    db.session.commit()

    assert court_has_active_match(tournament, court.id, exclude_match_id=match_b.id)
    with pytest.raises(ScoringError):
        start_match(match_b)


def test_start_match_allows_court_double_booking_for_bracket_matches(app):
    """Unlike group-stage matches, a bracket court isn't locked to one
    match at a time - several of its matches can be simultaneously ready
    well before an earlier one on the same court finishes (e.g. the whole
    plate bracket sharing a court with main-bracket overflow - see
    bracket.py's _assign_bracket_courts), and referees are trusted to
    actually use the physical court just once at a time themselves."""
    tournament, entries = make_bracket_tournament(app, n=4)
    court = Court(tournament_id=tournament.id, name="Kurt A")
    db.session.add(court)
    db.session.commit()

    round1 = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET, round=1).order_by(Match.slot).all()
    assert len(round1) == 2
    match_a, match_b = round1
    match_a.court_id = court.id
    match_b.court_id = court.id
    match_a.started = True
    db.session.commit()

    assert court_has_active_match(tournament, court.id, exclude_match_id=match_b.id)
    start_match(match_b)  # no ScoringError - the court lock doesn't apply to bracket matches
    assert match_b.started


def test_live_score_is_none_before_the_match_starts(app):
    tournament, entries, match = make_group_match(app)
    assert match.live_score is None


def test_live_score_reflects_points_in_the_current_unfinished_set(app):
    tournament, entries, match = make_group_match(app)
    start_match(match)
    db.session.commit()
    add_point(match, match.entry1_id)
    add_point(match, match.entry1_id)
    add_point(match, match.entry2_id)
    db.session.commit()

    assert match.live_score == (2, 1)


def test_live_score_is_none_once_the_match_is_finished(app):
    tournament, entries, match = make_group_match(app, best_of_sets=1)
    start_match(match)
    db.session.commit()
    for _ in range(6):
        add_point(match, match.entry1_id)
    db.session.commit()

    assert match.is_finished
    assert match.live_score is None


def test_add_point_requires_started_match(app):
    tournament, entries, match = make_group_match(app)
    with pytest.raises(ScoringError):
        add_point(match, entries[0].id)


def test_race_to_points_win_by_margin(app):
    tournament, entries, match = make_group_match(app, points_to_win=6, win_margin=2)
    start_match(match)
    db.session.commit()

    for _ in range(6):
        summary = add_point(match, entries[0].id)
    db.session.commit()

    assert summary["finished"] is True
    assert summary["winner_entry_id"] == entries[0].id
    assert summary["sets"][0] == {
        "set_number": 1, "entry1_points": 6, "entry2_points": 0, "winner_entry_id": entries[0].id,
    }


def test_win_by_two_margin_enforced(app):
    tournament, entries, match = make_group_match(app, points_to_win=6, win_margin=2)
    start_match(match)
    db.session.commit()

    # interleave to reach 5-5, then 6-5, which is not a win yet (needs a 2-point margin)
    for _ in range(5):
        add_point(match, entries[0].id)
        add_point(match, entries[1].id)
    summary = add_point(match, entries[0].id)  # 6-5
    db.session.commit()
    assert summary["finished"] is False
    assert not match.is_finished

    summary = add_point(match, entries[0].id)  # 7-5, margin of 2 reached
    assert summary["finished"] is True
    assert summary["winner_entry_id"] == entries[0].id


def test_tiebreak_sudden_death_at_cap(app):
    tournament, entries, match = make_group_match(app, points_to_win=6, win_margin=2, tiebreak_enabled=True)
    start_match(match)
    db.session.commit()

    for _ in range(6):
        add_point(match, entries[0].id)
        add_point(match, entries[1].id)
    db.session.commit()
    assert not match.is_finished  # tied 6-6, not decided yet

    summary = add_point(match, entries[1].id)  # sudden death: 6-7
    assert summary["finished"] is True
    assert summary["winner_entry_id"] == entries[1].id


def test_best_of_three_sets_requires_two_set_wins(app):
    tournament, entries, match = make_group_match(app, points_to_win=6, win_margin=2, best_of_sets=3)
    start_match(match)
    db.session.commit()

    for _ in range(6):
        add_point(match, entries[0].id)  # set 1 to entry1
    db.session.commit()
    assert not match.is_finished
    assert len(match.sets) == 1

    for _ in range(6):
        add_point(match, entries[1].id)  # set 2 to entry2
    db.session.commit()
    assert not match.is_finished
    assert len(match.sets) == 2

    for _ in range(6):
        summary = add_point(match, entries[0].id)  # set 3 to entry1 -> match decided 2-1
    db.session.commit()
    assert summary["finished"] is True
    assert summary["winner_entry_id"] == entries[0].id
    assert len(match.sets) == 3


def test_undo_within_current_set(app):
    tournament, entries, match = make_group_match(app)
    start_match(match)
    db.session.commit()
    add_point(match, entries[0].id)
    add_point(match, entries[0].id)
    db.session.commit()

    summary = undo_last_point(match)
    db.session.commit()
    assert summary["current_entry1_points"] == 1
    assert summary["current_entry2_points"] == 0


def test_remove_last_point_decrements_only_that_entry(app):
    tournament, entries, match = make_group_match(app)
    start_match(match)
    db.session.commit()
    add_point(match, entries[0].id)
    add_point(match, entries[1].id)
    db.session.commit()

    summary = remove_last_point(match, entries[0].id)
    db.session.commit()
    assert summary["current_entry1_points"] == 0
    assert summary["current_entry2_points"] == 1


def test_remove_last_point_targets_that_entrys_own_last_point_not_the_overall_last(app):
    # entry1 scores twice, then entry2 scores once - the overall last point
    # (highest id) is entry2's, but asking to remove entry1's point should
    # still take back entry1's own most recent one, leaving entry2's
    # point untouched - unlike undo_last_point, which would have taken
    # back entry2's point instead since that's the globally last one.
    tournament, entries, match = make_group_match(app)
    start_match(match)
    db.session.commit()
    add_point(match, entries[0].id)
    add_point(match, entries[0].id)
    add_point(match, entries[1].id)
    db.session.commit()

    summary = remove_last_point(match, entries[0].id)
    db.session.commit()
    assert summary["current_entry1_points"] == 1
    assert summary["current_entry2_points"] == 1


def test_remove_last_point_requires_started_match(app):
    tournament, entries, match = make_group_match(app)
    with pytest.raises(ScoringError):
        remove_last_point(match, entries[0].id)


def test_remove_last_point_raises_when_entry_has_nothing_to_take_back(app):
    tournament, entries, match = make_group_match(app)
    start_match(match)
    db.session.commit()
    add_point(match, entries[0].id)
    db.session.commit()

    with pytest.raises(ScoringError):
        remove_last_point(match, entries[1].id)  # entry2 has no points yet this set


def test_remove_last_point_blocked_once_match_finished(app):
    tournament, entries, match = make_group_match(app, points_to_win=6, win_margin=2)
    start_match(match)
    db.session.commit()
    for _ in range(6):
        add_point(match, entries[0].id)
    db.session.commit()
    assert match.is_finished

    with pytest.raises(ScoringError):
        remove_last_point(match, entries[0].id)


def test_undo_reopens_previous_completed_set(app):
    tournament, entries, match = make_group_match(app, best_of_sets=3)
    start_match(match)
    db.session.commit()
    for _ in range(6):
        add_point(match, entries[0].id)
    db.session.commit()
    assert len(match.sets) == 1

    summary = undo_last_point(match)  # nothing in set 2 yet -> reopen set 1
    db.session.commit()
    assert len(match.sets) == 0
    assert summary["current_set_number"] == 1
    assert summary["current_entry1_points"] == 5
    assert summary["current_entry2_points"] == 0


def test_undo_nothing_to_undo_raises(app):
    tournament, entries, match = make_group_match(app)
    start_match(match)
    db.session.commit()
    with pytest.raises(ScoringError):
        undo_last_point(match)


def test_bracket_match_decision_propagates_and_finalizes(app):
    tournament, entries = make_bracket_tournament(app, n=4)
    round1 = tournament.matches_in_round(1)

    for match in round1:
        start_match(match)
        db.session.commit()
        for _ in range(6):
            summary = add_point(match, match.entry1_id)
        db.session.commit()
        assert summary["finished"] is True

    final = tournament.matches_in_round(2)[0]
    assert final.is_ready

    start_match(final)
    db.session.commit()
    for _ in range(6):
        summary = add_point(final, final.entry1_id)
    db.session.commit()

    assert summary["finished"] is True
    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED
    assert PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).count() == 4


def test_undo_retracts_bracket_propagation_when_next_match_untouched(app):
    tournament, entries = make_bracket_tournament(app, n=4)
    round1 = tournament.matches_in_round(1)
    match = round1[0]
    start_match(match)
    db.session.commit()
    for _ in range(6):
        add_point(match, match.entry1_id)
    db.session.commit()

    final = tournament.matches_in_round(2)[0]
    assert final.entry1_id == match.entry1_id  # propagated already

    undo_last_point(match)
    db.session.commit()

    assert match.winner_entry_id is None
    db.session.refresh(final)
    assert final.entry1_id is None  # propagation retracted


def test_undo_blocked_when_next_match_already_started(app):
    tournament, entries = make_bracket_tournament(app, n=4)
    round1 = tournament.matches_in_round(1)

    for match in round1:
        start_match(match)
        db.session.commit()
        for _ in range(6):
            add_point(match, match.entry1_id)
        db.session.commit()

    final = tournament.matches_in_round(2)[0]
    start_match(final)
    db.session.commit()

    with pytest.raises(ScoringError):
        undo_last_point(round1[0])


def test_reset_match_result_requires_a_finished_match(app):
    tournament, entries, match = make_group_match(app)
    with pytest.raises(ScoringError):
        reset_match_result(match)


def test_reset_match_result_clears_a_group_match_entirely(app):
    tournament, entries, match = make_group_match(app, points_to_win=4)
    start_match(match)
    db.session.commit()
    for _ in range(4):
        add_point(match, entries[0].id)
    db.session.commit()
    assert match.is_finished

    reset_match_result(match)
    db.session.commit()

    assert match.is_finished is False
    assert match.started is False
    assert match.winner_entry_id is None
    assert len(match.sets) == 0
    assert len(match.points) == 0


def test_reset_match_result_clears_bracket_slot_when_next_round_untouched(app):
    tournament, entries = make_bracket_tournament(app, n=4)
    round1 = tournament.matches_in_round(1)
    match = round1[0]
    start_match(match)
    db.session.commit()
    for _ in range(6):
        add_point(match, match.entry1_id)
    db.session.commit()

    final = tournament.matches_in_round(2)[0]
    assert final.entry1_id == match.entry1_id or final.entry2_id == match.entry1_id

    reset_match_result(match)
    db.session.commit()

    assert match.is_finished is False
    db.session.refresh(final)
    assert match.entry1_id not in (final.entry1_id, final.entry2_id)


def test_reset_match_result_cascades_through_a_completed_tournament(app):
    tournament, entries = make_bracket_tournament(app, n=4)
    round1 = tournament.matches_in_round(1)

    for match in round1:
        start_match(match)
        db.session.commit()
        for _ in range(6):
            add_point(match, match.entry1_id)
        db.session.commit()

    final = tournament.matches_in_round(2)[0]
    other_finalist_entry_id = final.entry2_id if final.entry1_id == round1[0].entry1_id else final.entry1_id

    start_match(final)
    db.session.commit()
    for _ in range(6):
        add_point(final, final.entry1_id)
    db.session.commit()

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED
    assert PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).count() == 4

    # Correct round1[0] - its winner already played (and possibly won) the
    # final, so that result can't stand either: it cascades.
    reset_match_result(round1[0])
    db.session.commit()

    assert round1[0].is_finished is False
    db.session.refresh(final)
    assert final.is_finished is False
    assert final.started is False
    assert len(final.sets) == 0
    # The untouched semifinal's winner is still waiting in the final - only
    # the corrected branch's slot was cleared, not the whole final.
    assert other_finalist_entry_id in (final.entry1_id, final.entry2_id)
    assert round1[0].entry1_id not in (final.entry1_id, final.entry2_id)

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS
    assert PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).count() == 0


def test_reset_match_result_only_wipes_started_next_match_not_finished_one(app):
    # If the next match had only been *started* (live points logged, no
    # winner yet) when the correction happens, its in-progress score is
    # meaningless once the entry that's mid-match there gets yanked out -
    # so it gets cleared too, without needing a "finished" result to cascade.
    tournament, entries = make_bracket_tournament(app, n=4)
    round1 = tournament.matches_in_round(1)

    for match in round1:
        start_match(match)
        db.session.commit()
        for _ in range(6):
            add_point(match, match.entry1_id)
        db.session.commit()

    final = tournament.matches_in_round(2)[0]
    start_match(final)
    add_point(final, final.entry1_id)
    db.session.commit()
    assert final.started
    assert not final.is_finished

    reset_match_result(round1[0])
    db.session.commit()

    assert final.started is False
    assert len(final.points) == 0


def test_ranked_bracket_scores_live_and_cascades_both_win_and_lose_chains_on_reset(app):
    """A fully ranked bracket (see build_ranked_bracket) routes a match's
    LOSER on to a placement match too, not just its winner - so correcting
    an early match has to cascade down both chains, not just one."""
    tournament, entries = make_ranked_bracket_tournament(app, n=4)
    round1 = tournament.matches_in_round(1)
    assert len(round1) == 2

    for match in round1:
        start_match(match)
        db.session.commit()
        for _ in range(6):
            add_point(match, match.entry1_id)
        db.session.commit()

    round2 = tournament.matches_in_round(2)
    assert len(round2) == 2  # final + 3rd-place match, both ready now
    final = next(m for m in round2 if m.rank_range_low == 1)
    third_place = next(m for m in round2 if m.rank_range_low == 3)
    assert final.is_ready and third_place.is_ready

    for match in (final, third_place):
        start_match(match)
        db.session.commit()
        for _ in range(6):
            add_point(match, match.entry1_id)
        db.session.commit()

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_COMPLETED
    assert PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).count() == 4

    # correct round1[0]: its winner already played (and won) the final, and
    # its loser already played (and won) the 3rd-place match - both need
    # to cascade, not just the winner's chain.
    reset_match_result(round1[0])
    db.session.commit()

    assert round1[0].is_finished is False
    db.session.refresh(final)
    db.session.refresh(third_place)
    assert final.is_finished is False
    assert final.started is False
    assert len(final.sets) == 0
    assert third_place.is_finished is False
    assert third_place.started is False
    assert len(third_place.sets) == 0

    db.session.refresh(tournament)
    assert tournament.status == Tournament.STATUS_IN_PROGRESS
    assert PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).count() == 0
