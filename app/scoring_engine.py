"""Point-by-point live scoring for a Match.

A simplified "race to N points, win by margin, optional sudden-death
tiebreak at N-N" format - the same shape the legacy PHP app used, but
correctly implemented and configurable per tournament, and supporting more
than one set (the legacy app only ever tracked a single set regardless of
its own "how many sets" setting).

Points are logged one at a time (Point rows) rather than only keeping an
incrementing counter, so the referee can unambiguously undo the last point
scored, even across a set boundary.

All reads in here go through fresh queries rather than the `match.sets` /
`match.points` relationship collections, since those can be cached stale
mid-transaction (before commit expires them) relative to rows just flushed
by this same function.
"""

from datetime import datetime

from app.bracket import (
    advance_ranked_result,
    advance_winner,
    finalize_tournament,
    get_match,
    is_tournament_complete,
    retract_ranked_result,
    retract_winner,
)
from app.extensions import db
from app.models import Match, MatchSet, PlayerTournamentResult, Point, Tournament


class ScoringError(ValueError):
    """Raised for invalid scoring operations (bad entry, match not startable, ...)."""


def entry_has_active_match(tournament, entry_id, exclude_match_id=None):
    """True if `entry_id` is currently in another started-but-unfinished match."""
    query = Match.query.filter(
        Match.tournament_id == tournament.id,
        Match.started.is_(True),
        Match.winner_entry_id.is_(None),
        db.or_(Match.entry1_id == entry_id, Match.entry2_id == entry_id),
    )
    if exclude_match_id is not None:
        query = query.filter(Match.id != exclude_match_id)
    return db.session.query(query.exists()).scalar()


def court_has_active_match(tournament, court_id, exclude_match_id=None):
    """True if `court_id` already has another started-but-unfinished match on
    it. Only enforced for group-stage matches (see start_match) - a bracket
    court is assigned to a match as soon as it's built, and several matches
    on the same court can be simultaneously "ready" (their entries already
    known) well before the earlier one is finished, so referees are trusted
    to actually use a court just once at a time themselves there.
    """
    query = Match.query.filter(
        Match.tournament_id == tournament.id,
        Match.court_id == court_id,
        Match.started.is_(True),
        Match.winner_entry_id.is_(None),
    )
    if exclude_match_id is not None:
        query = query.filter(Match.id != exclude_match_id)
    return db.session.query(query.exists()).scalar()


def start_match(match):
    if not match.is_ready:
        raise ScoringError("Zápas ještě nemá oba soupeře.")
    if match.started:
        raise ScoringError("Zápas už byl zahájen.")

    for entry_id in (match.entry1_id, match.entry2_id):
        if entry_has_active_match(match.tournament, entry_id, exclude_match_id=match.id):
            raise ScoringError("Jeden ze soupeřů právě hraje jiný zápas.")

    if (
        match.phase == Match.PHASE_GROUP
        and match.court_id is not None
        and court_has_active_match(match.tournament, match.court_id, exclude_match_id=match.id)
    ):
        raise ScoringError("Na tomto kurtu už právě probíhá jiný zápas.")

    match.started = True


def _finalized_sets(match):
    return MatchSet.query.filter_by(match_id=match.id).order_by(MatchSet.set_number).all()


def _current_set_number(match):
    return MatchSet.query.filter_by(match_id=match.id).count() + 1


def _live_points(match, set_number):
    entry1_points = Point.query.filter_by(
        match_id=match.id, set_number=set_number, entry_id=match.entry1_id
    ).count()
    entry2_points = Point.query.filter_by(
        match_id=match.id, set_number=set_number, entry_id=match.entry2_id
    ).count()
    return entry1_points, entry2_points


def get_score_summary(match):
    sets = _finalized_sets(match)
    current_set_number = len(sets) + 1
    entry1_points, entry2_points = _live_points(match, current_set_number)
    sets_won_entry1 = sum(1 for s in sets if s.winner_entry_id == match.entry1_id)
    sets_won_entry2 = sum(1 for s in sets if s.winner_entry_id == match.entry2_id)

    return {
        "match_id": match.id,
        "sets": [
            {
                "set_number": s.set_number,
                "entry1_points": s.entry1_points,
                "entry2_points": s.entry2_points,
                "winner_entry_id": s.winner_entry_id,
            }
            for s in sets
        ],
        "current_set_number": current_set_number,
        "current_entry1_points": entry1_points,
        "current_entry2_points": entry2_points,
        "sets_won_entry1": sets_won_entry1,
        "sets_won_entry2": sets_won_entry2,
        "started": match.started,
        "finished": match.is_finished,
        "winner_entry_id": match.winner_entry_id,
    }


def _set_winner(scorer_points, opponent_points, points_to_win, win_margin, tiebreak_enabled):
    if scorer_points >= points_to_win and (scorer_points - opponent_points) >= win_margin:
        return True
    if tiebreak_enabled and opponent_points == points_to_win and scorer_points == points_to_win + 1:
        return True
    return False


def add_point(match, entry_id):
    if not match.started:
        raise ScoringError("Zápas ještě nebyl zahájen.")
    if match.is_finished:
        raise ScoringError("Zápas je už dokončen.")
    if entry_id not in (match.entry1_id, match.entry2_id):
        raise ScoringError("Neplatný soupeř.")

    tournament = match.tournament
    set_number = _current_set_number(match)

    point = Point(match_id=match.id, set_number=set_number, entry_id=entry_id, created_at=datetime.utcnow())
    db.session.add(point)
    db.session.flush()

    entry1_points, entry2_points = _live_points(match, set_number)
    scorer_points = entry1_points if entry_id == match.entry1_id else entry2_points
    opponent_points = entry2_points if entry_id == match.entry1_id else entry1_points

    if _set_winner(scorer_points, opponent_points, tournament.points_to_win, tournament.win_margin, tournament.tiebreak_enabled):
        match_set = MatchSet(
            match_id=match.id,
            set_number=set_number,
            entry1_points=entry1_points,
            entry2_points=entry2_points,
            winner_entry_id=entry_id,
        )
        db.session.add(match_set)
        db.session.flush()

        sets = _finalized_sets(match)
        sets_won_entry1 = sum(1 for s in sets if s.winner_entry_id == match.entry1_id)
        sets_won_entry2 = sum(1 for s in sets if s.winner_entry_id == match.entry2_id)
        sets_to_win = (tournament.best_of_sets // 2) + 1

        if sets_won_entry1 >= sets_to_win or sets_won_entry2 >= sets_to_win:
            if match.phase == Match.PHASE_BRACKET:
                if match.is_ranked:
                    advance_ranked_result(tournament, match, entry_id)
                else:
                    advance_winner(tournament, match, entry_id)
                if is_tournament_complete(tournament):
                    finalize_tournament(tournament)
            else:
                match.winner_entry_id = entry_id

    return get_score_summary(match)


def remove_last_point(match, entry_id):
    """Take back this entry's own most recent point in the current
    (unfinished) set - the per-team mirror of add_point, for correcting a
    mis-tap without touching the other team's score.

    Deliberately scoped to the live set only, same as add_point: undoing a
    point that already decided a set/match (crossing that boundary, maybe
    retracting a bracket propagation) stays the job of undo_last_point,
    which already handles that carefully. If this entry hasn't scored at
    all in the current set, there's nothing of theirs to take back.
    """
    if not match.started:
        raise ScoringError("Zápas ještě nebyl zahájen.")
    if match.is_finished:
        raise ScoringError("Zápas je už dokončen.")
    if entry_id not in (match.entry1_id, match.entry2_id):
        raise ScoringError("Neplatný soupeř.")

    set_number = _current_set_number(match)
    last_point = (
        Point.query.filter_by(match_id=match.id, set_number=set_number, entry_id=entry_id)
        .order_by(Point.id.desc())
        .first()
    )
    if last_point is None:
        raise ScoringError("Tenhle tým nemá v aktuální sadě žádný bod k odebrání.")

    db.session.delete(last_point)
    db.session.flush()
    return get_score_summary(match)


def undo_last_point(match):
    sets_count = MatchSet.query.filter_by(match_id=match.id).count()
    current_set_number = sets_count + 1

    last_point = (
        Point.query.filter_by(match_id=match.id, set_number=current_set_number)
        .order_by(Point.id.desc())
        .first()
    )
    if last_point is not None:
        db.session.delete(last_point)
        db.session.flush()
        return get_score_summary(match)

    if sets_count == 0:
        raise ScoringError("Není co vracet.")

    if match.is_finished:
        if match.phase == Match.PHASE_BRACKET:
            try:
                if match.is_ranked:
                    retract_ranked_result(match.tournament, match)
                else:
                    retract_winner(match.tournament, match)
            except ValueError as exc:
                raise ScoringError(str(exc)) from exc
        else:
            match.winner_entry_id = None

    last_set = MatchSet.query.filter_by(match_id=match.id).order_by(MatchSet.set_number.desc()).first()
    db.session.delete(last_set)
    db.session.flush()

    reopened_point = (
        Point.query.filter_by(match_id=match.id, set_number=last_set.set_number)
        .order_by(Point.id.desc())
        .first()
    )
    if reopened_point is not None:
        db.session.delete(reopened_point)
        db.session.flush()

    return get_score_summary(match)


def _clear_match_result(match):
    MatchSet.query.filter_by(match_id=match.id).delete()
    Point.query.filter_by(match_id=match.id).delete()
    match.winner_entry_id = None
    match.started = False
    match.score = None


def _cascade_reset_bracket_descendants(tournament, match):
    """Wipe out anything downstream that depended on `match`'s winner,
    recursively, before `match` itself gets cleared by the caller.
    """
    if match.round == tournament.total_rounds_for(match.bracket_type):
        if tournament.status == Tournament.STATUS_COMPLETED:
            PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).delete()
            tournament.status = Tournament.STATUS_IN_PROGRESS
        return

    next_match = get_match(tournament, match.round + 1, match.slot // 2, match.bracket_type)
    if next_match is None:
        return

    if next_match.is_finished:
        _cascade_reset_bracket_descendants(tournament, next_match)
        _clear_match_result(next_match)
    elif next_match.started:
        _clear_match_result(next_match)

    if match.slot % 2 == 0:
        next_match.entry1_id = None
    else:
        next_match.entry2_id = None


def _cascade_reset_ranked_descendants(tournament, match):
    """Ranked-bracket counterpart of _cascade_reset_bracket_descendants:
    a match's result routes down TWO chains here (the winner keeps
    playing for a better placement, the loser for a worse one, instead of
    being simply eliminated), so both have to be walked and cleared.
    """
    for next_match_id, fills_entry1 in (
        (match.next_match_win_id, match.win_fills_entry1),
        (match.next_match_lose_id, match.lose_fills_entry1),
    ):
        if next_match_id is None:
            continue
        next_match = db.session.get(Match, next_match_id)
        if next_match.is_finished:
            _cascade_reset_ranked_descendants(tournament, next_match)
            _clear_match_result(next_match)
        elif next_match.started:
            _clear_match_result(next_match)

        if fills_entry1:
            next_match.entry1_id = None
        else:
            next_match.entry2_id = None

    if match.is_placement_leaf and tournament.status == Tournament.STATUS_COMPLETED:
        PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).delete()
        tournament.status = Tournament.STATUS_IN_PROGRESS


def reset_match_result(match):
    """Wipe a finished match's recorded result entirely - every point and
    set, the winner, the started flag - so an admin can have it rescored
    from scratch. For correcting a referee mistake or settling a dispute
    after the fact, once undoing point-by-point (undo_last_point) isn't
    practical any more (e.g. the match isn't the most recent one anymore).

    For a bracket match, there's no way to correct it in isolation once
    its winner has already advanced and played further rounds: whichever
    entry turns out to be the *real* winner here needs to replay whatever
    got played under the old, wrong assignment, so this cascades - every
    match downstream that depended on this one's winner gets its own
    result wiped too (recursively), and if the final had already been
    played, tournament ranking points get retracted the same way
    undo_last_point already does for a single-step undo.

    Raises ScoringError if the match doesn't have a result yet.
    """
    if not match.is_finished:
        raise ScoringError("Zápas ještě nemá zapsaný výsledek k opravě.")

    if match.phase == Match.PHASE_BRACKET:
        if match.is_ranked:
            _cascade_reset_ranked_descendants(match.tournament, match)
        else:
            _cascade_reset_bracket_descendants(match.tournament, match)

    _clear_match_result(match)
