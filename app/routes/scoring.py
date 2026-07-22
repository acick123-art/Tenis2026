from flask import Blueprint, jsonify, render_template, request
from flask_login import login_required

from app.access_control import roles_required
from app.extensions import db, socketio
from app.live_updates import notify_tournament
from app.models import Match, Tournament, User
from app.scoring_engine import ScoringError, add_point, get_score_summary, start_match, undo_last_point

scoring_bp = Blueprint("scoring", __name__, url_prefix="/tournaments/<int:tournament_id>/matches/<int:match_id>")

MATCH_ROLES = (User.ROLE_ADMIN, User.ROLE_EDITOR, User.ROLE_REFEREE)


def _get_match(tournament_id, match_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    match = Match.query.filter_by(id=match_id, tournament_id=tournament.id).first_or_404()
    return tournament, match


def _broadcast(match):
    socketio.emit("score_update", get_score_summary(match), room=f"match_{match.id}")
    notify_tournament(match.tournament_id)


@scoring_bp.route("/score")
@login_required
@roles_required(*MATCH_ROLES)
def score_match(tournament_id, match_id):
    tournament, match = _get_match(tournament_id, match_id)
    return render_template(
        "tournaments/score_match.html",
        tournament=tournament,
        match=match,
        summary=get_score_summary(match),
    )


@scoring_bp.route("/start", methods=["POST"])
@login_required
@roles_required(*MATCH_ROLES)
def start(tournament_id, match_id):
    tournament, match = _get_match(tournament_id, match_id)
    try:
        start_match(match)
        db.session.commit()
    except ScoringError as exc:
        return jsonify({"error": str(exc)}), 400

    summary = get_score_summary(match)
    _broadcast(match)
    return jsonify(summary)


@scoring_bp.route("/point", methods=["POST"])
@login_required
@roles_required(*MATCH_ROLES)
def point(tournament_id, match_id):
    tournament, match = _get_match(tournament_id, match_id)
    entry_id = request.form.get("entry_id", type=int)

    try:
        summary = add_point(match, entry_id)
        db.session.commit()
    except ScoringError as exc:
        db.session.rollback()
        return jsonify({"error": str(exc)}), 400

    _broadcast(match)
    return jsonify(summary)


@scoring_bp.route("/undo", methods=["POST"])
@login_required
@roles_required(*MATCH_ROLES)
def undo(tournament_id, match_id):
    tournament, match = _get_match(tournament_id, match_id)

    try:
        summary = undo_last_point(match)
        db.session.commit()
    except ScoringError as exc:
        db.session.rollback()
        return jsonify({"error": str(exc)}), 400

    _broadcast(match)
    return jsonify(summary)
