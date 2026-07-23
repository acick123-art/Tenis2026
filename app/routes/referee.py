from flask import Blueprint, render_template
from flask_login import current_user, login_required

from app.access_control import roles_required
from app.models import Match, Tournament, TournamentReferee, User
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


def _current_court_match(court):
    """The court's first not-yet-finished group match, in play order -
    the one a referee standing at that court actually needs right now."""
    matches = (
        Match.query.filter_by(court_id=court.id, phase=Match.PHASE_GROUP)
        .order_by(Match.order_in_court)
        .all()
    )
    for match in matches:
        if not match.is_finished:
            return match
    return None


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
                match = _current_court_match(court)
                court_entries.append({"tournament": tournament, "court": court, "match": match})
                if match is not None:
                    summaries[match.id] = get_score_summary(match)
        else:
            matches = Match.query.filter_by(
                tournament_id=tournament.id, phase=Match.PHASE_BRACKET, winner_entry_id=None
            ).all()
            for match in matches:
                if match.is_ready:
                    bracket_entries.append({"tournament": tournament, "match": match})
                    summaries[match.id] = get_score_summary(match)

    return render_template(
        "referee/dashboard.html",
        court_entries=court_entries, bracket_entries=bracket_entries, summaries=summaries,
    )
