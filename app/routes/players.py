from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import login_required

from app.access_control import roles_required
from app.extensions import db
from app.models import Player, User

players_bp = Blueprint("players", __name__, url_prefix="/players")


@players_bp.route("/")
def list_players():
    players = Player.query.order_by(Player.name).all()
    players = sorted(players, key=lambda p: p.total_points, reverse=True)
    return render_template("players/list.html", players=players)


@players_bp.route("/new", methods=["GET", "POST"])
@login_required
@roles_required(User.ROLE_ADMIN, User.ROLE_EDITOR)
def new_player():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip() or None

        if not name:
            flash("Jméno hráče je povinné.", "error")
            return render_template("players/new.html", name=name, email=email)

        if email and Player.query.filter_by(email=email).first():
            flash("Hráč s tímto emailem už existuje.", "error")
            return render_template("players/new.html", name=name, email=email)

        player = Player(name=name, email=email)
        db.session.add(player)
        db.session.commit()
        flash(f"Hráč {name} byl přidán.", "success")
        return redirect(url_for("players.list_players"))

    return render_template("players/new.html", name="", email="")


@players_bp.route("/<int:player_id>")
def show_player(player_id):
    player = Player.query.get_or_404(player_id)
    results = sorted(player.results, key=lambda r: r.tournament.event_date, reverse=True)
    return render_template("players/show.html", player=player, results=results)


@players_bp.route("/<int:player_id>/delete", methods=["POST"])
@login_required
@roles_required(User.ROLE_ADMIN, User.ROLE_EDITOR)
def delete_player(player_id):
    player = Player.query.get_or_404(player_id)
    db.session.delete(player)
    db.session.commit()
    flash(f"Hráč {player.name} byl smazán.", "success")
    return redirect(url_for("players.list_players"))
