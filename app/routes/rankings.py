from flask import Blueprint, render_template

from app.models import Player

rankings_bp = Blueprint("rankings", __name__, url_prefix="/rankings")


@rankings_bp.route("/")
def show_rankings():
    players = Player.query.all()
    ranked = sorted(
        (p for p in players if p.results),
        key=lambda p: p.total_points,
        reverse=True,
    )
    return render_template("rankings/list.html", players=ranked)
