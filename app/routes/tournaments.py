from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from app.bracket import build_bracket, advance_winner, finalize_tournament, is_tournament_complete
from app.extensions import db
from app.models import Match, Player, Tournament, TournamentEntry

tournaments_bp = Blueprint("tournaments", __name__, url_prefix="/tournaments")


@tournaments_bp.route("/")
def list_tournaments():
    tournaments = Tournament.query.order_by(Tournament.event_date.desc()).all()
    return render_template("tournaments/list.html", tournaments=tournaments)


@tournaments_bp.route("/new", methods=["GET", "POST"])
def new_tournament():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        event_date_raw = request.form.get("event_date", "").strip()
        tournament_format = request.form.get("format", Tournament.FORMAT_SINGLES)

        if not name:
            flash("Název turnaje je povinný.", "error")
            return render_template("tournaments/new.html", name=name, event_date=event_date_raw, format=tournament_format)

        if tournament_format not in Tournament.FORMATS:
            flash("Neplatný formát turnaje.", "error")
            return render_template("tournaments/new.html", name=name, event_date=event_date_raw, format=tournament_format)

        try:
            event_date = date.fromisoformat(event_date_raw) if event_date_raw else date.today()
        except ValueError:
            flash("Neplatné datum.", "error")
            return render_template("tournaments/new.html", name=name, event_date=event_date_raw, format=tournament_format)

        tournament = Tournament(name=name, event_date=event_date, format=tournament_format)
        db.session.add(tournament)
        db.session.commit()
        flash(f"Turnaj {name} byl vytvořen.", "success")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    return render_template("tournaments/new.html", name="", event_date="", format=Tournament.FORMAT_SINGLES)


@tournaments_bp.route("/<int:tournament_id>")
def show_tournament(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)

    if tournament.status == Tournament.STATUS_DRAFT:
        entered_player_ids = set()
        for entry in tournament.entries:
            entered_player_ids.update(entry.player_ids)
        available_players = (
            Player.query.filter(~Player.id.in_(entered_player_ids)).order_by(Player.name).all()
            if entered_player_ids else Player.query.order_by(Player.name).all()
        )
        return render_template(
            "tournaments/draft.html", tournament=tournament, available_players=available_players
        )

    rounds = {}
    for match in tournament.matches:
        rounds.setdefault(match.round, []).append(match)
    for matches in rounds.values():
        matches.sort(key=lambda m: m.slot)

    results = sorted(tournament.results, key=lambda r: r.points, reverse=True)

    return render_template(
        "tournaments/bracket.html",
        tournament=tournament,
        rounds=rounds,
        results=results,
    )


@tournaments_bp.route("/<int:tournament_id>/entries", methods=["POST"])
def add_entry(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Turnaj už byl zahájen.")

    player_id = request.form.get("player_id", type=int)
    player = Player.query.get_or_404(player_id)

    entered_player_ids = set()
    for entry in tournament.entries:
        entered_player_ids.update(entry.player_ids)

    partner = None
    if tournament.is_doubles:
        partner_id = request.form.get("partner_id", type=int)
        if not partner_id:
            flash("Pro čtyřhru je potřeba vybrat oba hráče týmu.", "error")
            return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))
        if partner_id == player_id:
            flash("Hráč a jeho parťák musí být dva různí lidé.", "error")
            return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))
        partner = Player.query.get_or_404(partner_id)

        if partner.id in entered_player_ids:
            flash(f"{partner.name} je v turnaji už zapsán/a.", "error")
            return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    if player.id in entered_player_ids:
        flash(f"{player.name} je v turnaji už zapsán/a.", "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    next_seed = len(tournament.entries) + 1
    entry = TournamentEntry(
        tournament_id=tournament.id,
        player_id=player.id,
        partner_id=partner.id if partner else None,
        seed=next_seed,
    )
    db.session.add(entry)
    db.session.commit()
    flash(f"{entry.display_name} byl(a) přidán(a) do turnaje (nasazení {next_seed}).", "success")
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/entries/<int:entry_id>/delete", methods=["POST"])
def delete_entry(tournament_id, entry_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Turnaj už byl zahájen.")

    entry = TournamentEntry.query.filter_by(id=entry_id, tournament_id=tournament.id).first_or_404()
    db.session.delete(entry)
    db.session.flush()

    # Re-number seeds so they stay contiguous starting at 1.
    remaining = TournamentEntry.query.filter_by(tournament_id=tournament.id).order_by(TournamentEntry.seed).all()
    for index, remaining_entry in enumerate(remaining, start=1):
        remaining_entry.seed = index

    db.session.commit()
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/generate", methods=["POST"])
def generate_bracket(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Pavouk už byl vygenerován.")

    entries = sorted(tournament.entries, key=lambda e: e.seed)
    if len(entries) < 2:
        flash("Pro vygenerování pavouku je potřeba alespoň 2 přihlášky.", "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    build_bracket(tournament, entries)
    db.session.commit()
    flash("Pavouk byl vygenerován.", "success")
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/matches/<int:match_id>/result", methods=["POST"])
def record_result(tournament_id, match_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    match = Match.query.filter_by(id=match_id, tournament_id=tournament.id).first_or_404()

    if not match.is_ready:
        abort(400, "Tento zápas ještě nelze zapsat.")

    winner_entry_id = request.form.get("winner_entry_id", type=int)
    if winner_entry_id not in (match.entry1_id, match.entry2_id):
        flash("Vítěz musí být jeden z hráčů/týmů zápasu.", "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    score = request.form.get("score", "").strip() or None
    match.score = score
    advance_winner(tournament, match, winner_entry_id)

    if is_tournament_complete(tournament):
        finalize_tournament(tournament)
        flash("Turnaj byl dokončen a body byly připsány do žebříčku.", "success")

    db.session.commit()
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/delete", methods=["POST"])
def delete_tournament(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    db.session.delete(tournament)
    db.session.commit()
    flash(f"Turnaj {tournament.name} byl smazán.", "success")
    return redirect(url_for("tournaments.list_tournaments"))
