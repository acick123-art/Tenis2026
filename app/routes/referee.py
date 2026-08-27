from flask import Blueprint, abort, render_template
from flask_login import current_user, login_required

from app.access_control import roles_required
from app.models import Court, Match, Tournament, TournamentReferee, User
from app.scoring_engine import get_score_summary

referee_bp = Blueprint("referee", __name__, url_prefix="/referee")

DASHBOARD_ROLES = (User.ROLE_ADMIN, User.ROLE_EDITOR, User.ROLE_REFEREE)


def _active_tournaments_for(user):
    """Tournaments currently worth showing on the dashboard: group stage or
    bracket phase (draft has no matches yet, completed needs no scoring).
    Admins/editors see every active tournament; a referee only the ones
    they're assigned to (mirrors Tournament.can_be_scored_by).
    """
    query = Tournament.query.filter(
        Tournament.status.in_([Tournament.STATUS_GROUP_STAGE, Tournament.STATUS_IN_PROGRESS])
    )
    if user.role == User.ROLE_REFEREE:
        tournament_ids = [a.tournament_id for a in TournamentReferee.query.filter_by(user_id=user.id).all()]
        if not tournament_ids:
            return []
        query = query.filter(Tournament.id.in_(tournament_ids))
    return query.order_by(Tournament.name).all()


def _court_state(court):
    """Where a court's queue of group matches currently stands: the match
    to score right now (if any), and the one right after it so the referee
    knows who to call up next.
    """
    matches = (
        Match.query.filter_by(court_id=court.id, phase=Match.PHASE_GROUP)
        .order_by(Match.order_in_court)
        .all()
    )
    current = None
    next_match = None
    for match in matches:
        if match.is_finished:
            continue
        if current is None:
            current = match
        elif next_match is None:
            next_match = match
    return {"current": current, "next": next_match}


@referee_bp.route("/")
@login_required
@roles_required(*DASHBOARD_ROLES)
def dashboard():
    tournaments = _active_tournaments_for(current_user)

    court_entries = []
    bracket_entries = []
    summaries = {}

    for tournament in tournaments:
        if tournament.status == Tournament.STATUS_GROUP_STAGE:
            for court in sorted(tournament.courts, key=lambda c: c.name):
                state = _court_state(court)
                court_entries.append({"tournament": tournament, "court": court, **state})
                if state["current"] is not None:
                    summaries[state["current"].id] = get_score_summary(state["current"])
        else:
            matches = Match.query.filter_by(
                tournament_id=tournament.id, phase=Match.PHASE_BRACKET, winner_entry_id=None
            ).all()
            for match in matches:
                if match.is_ready:
                    bracket_entries.append({"tournament": tournament, "current": match, "next": None})
                    summaries[match.id] = get_score_summary(match)

    return render_template(
        "referee/dashboard.html",
        court_entries=court_entries, bracket_entries=bracket_entries, summaries=summaries,
    )


@referee_bp.route("/courts/<int:court_id>/panel")
@login_required
@roles_required(*DASHBOARD_ROLES)
def court_panel(court_id):
    """Re-renders just one court's scoring widget (whatever match is now
    current on it, or none) - used by "Pokračovat na další zápas" instead of
    a full dashboard reload, so finishing/moving on from one court's match
    doesn't wipe out another court's still-open "Zápas dokončen" correction
    screen, which only ever exists in that other tab's DOM.
    """
    court = Court.query.get_or_404(court_id)
    if current_user.role == User.ROLE_REFEREE:
        assigned = TournamentReferee.query.filter_by(
            tournament_id=court.tournament_id, user_id=current_user.id
        ).first()
        if not assigned:
            abort(403)

    state = _court_state(court)
    summaries = {state["current"].id: get_score_summary(state["current"])} if state["current"] else {}
    return render_template("referee/_score_widget.html", entry=state, summaries=summaries)
