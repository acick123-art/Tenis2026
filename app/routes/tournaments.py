from datetime import date

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import login_required

from app.access_control import roles_required
from app.bracket import bracket_render_groups, build_bracket, recompute_bracket_courts
from app.extensions import db
from app.live_updates import get_tournament_version, notify_referee_dashboards, notify_tournament
from app.models import Court, Group, Match, Player, Tournament, TournamentEntry, TournamentReferee, User
from app.round_robin import build_group_schedule, sequential_match_order
from app.scoring_engine import ScoringError, reset_match_result
from app.standings import build_crosstable, compute_standings, seed_bracket_from_groups

tournaments_bp = Blueprint("tournaments", __name__, url_prefix="/tournaments")

STAFF_ROLES = (User.ROLE_ADMIN, User.ROLE_EDITOR)
ADMIN_ROLES = (User.ROLE_ADMIN,)


@tournaments_bp.route("/")
def list_tournaments():
    tournaments = Tournament.query.order_by(Tournament.event_date.desc()).all()
    return render_template("tournaments/list.html", tournaments=tournaments)


@tournaments_bp.route("/new", methods=["GET", "POST"])
@login_required
@roles_required(*STAFF_ROLES)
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


def _group_stage_context(tournament):
    matches_by_court = {}
    for match in tournament.matches:
        if match.phase != Match.PHASE_GROUP:
            continue
        matches_by_court.setdefault(match.court_id, []).append(match)
    for matches in matches_by_court.values():
        matches.sort(key=lambda m: m.order_in_court)
    courts = sorted(tournament.courts, key=lambda c: c.name)

    # One flat list cycling through the courts in order - Court A's next
    # queued match, then Court B's, then Court C's, then back to Court A's
    # second match, and so on - instead of grouping by court or by round.
    matches_sequential = sequential_match_order(courts, matches_by_court)

    groups = sorted(tournament.groups, key=lambda g: g.name)
    standings_by_group = {group.id: compute_standings(group) for group in groups}
    crosstables_by_group = {group.id: build_crosstable(group) for group in groups}
    all_group_matches_finished = not any(
        m.phase == Match.PHASE_GROUP and m.winner_entry_id is None for m in tournament.matches
    )
    total_qualifiers = sum(
        min(tournament.advance_per_group or 2, len(group.entries)) for group in groups
    )
    smallest_group_size = min((len(group.entries) for group in groups), default=0)
    return {
        "courts": courts,
        "groups": groups,
        "matches_by_court": matches_by_court,
        "matches_sequential": matches_sequential,
        "standings_by_group": standings_by_group,
        "crosstables_by_group": crosstables_by_group,
        "all_group_matches_finished": all_group_matches_finished,
        "smallest_group_size": smallest_group_size,
        "total_qualifiers": total_qualifiers,
    }


def _bracket_context(tournament):
    def rounds_for(bracket_type):
        rounds = {}
        for match in tournament.matches:
            if match.phase != Match.PHASE_BRACKET or match.bracket_type != bracket_type:
                continue
            rounds.setdefault(match.round, []).append(match)
        for matches in rounds.values():
            matches.sort(key=lambda m: m.slot)
        return rounds

    # A plate bracket always means both brackets are fully ranked (see
    # seed_bracket_from_groups/build_ranked_bracket) - a round can then hold
    # several different placement matches at once (a final, a 3rd-place
    # match, ...), so each match card is labeled individually instead of
    # relying on one Finále/Semifinále-style heading per round column.
    ranked = tournament.has_plate_bracket
    bracket_sections = [
        {"label": Match.BRACKET_LABELS[Match.BRACKET_MAIN], "monitor_label": "Velké finále",
         "rounds": rounds_for(Match.BRACKET_MAIN), "total_rounds": tournament.total_rounds, "ranked": ranked,
         "render_groups": bracket_render_groups(tournament, Match.BRACKET_MAIN) if ranked else []},
    ]
    if tournament.has_plate_bracket:
        bracket_sections.append({
            "label": Match.BRACKET_LABELS[Match.BRACKET_PLATE], "monitor_label": "Malé finále",
            "rounds": rounds_for(Match.BRACKET_PLATE), "total_rounds": tournament.plate_total_rounds,
            "ranked": ranked, "render_groups": bracket_render_groups(tournament, Match.BRACKET_PLATE),
        })

    results = sorted(tournament.results, key=lambda r: r.points, reverse=True)

    # The monitor's results slide shows one row per team, not per player,
    # and prefers a doubles entry's team name over the players' names (with
    # the names kept underneath, smaller, only when there's a team name to
    # show alongside) - resolved by matching each result back to the entry
    # it was credited from, since PlayerTournamentResult only stores player
    # ids, not the entry itself.
    entries_by_players = {}
    for entry in tournament.entries:
        key = frozenset(pid for pid in (entry.player_id, entry.partner_id) if pid is not None)
        entries_by_players[key] = entry

    monitor_results = []
    for result in results:
        if result.partner_id and result.player_id >= result.partner_id:
            continue
        key = frozenset(pid for pid in (result.player_id, result.partner_id) if pid is not None)
        entry = entries_by_players.get(key)
        if entry and entry.team_name:
            main_name, sub_name = entry.team_name, entry.players_label
        elif result.partner:
            main_name, sub_name = f"{result.player.name} / {result.partner.name}", None
        else:
            main_name, sub_name = result.player.name, None
        monitor_results.append({"placement": result.placement, "main_name": main_name, "sub_name": sub_name})

    return {"bracket_sections": bracket_sections, "results": results, "monitor_results": monitor_results}


def _available_referees(tournament):
    assigned_user_ids = {a.user_id for a in tournament.referee_assignments}
    query = User.query.filter_by(role=User.ROLE_REFEREE)
    if assigned_user_ids:
        query = query.filter(~User.id.in_(assigned_user_ids))
    return query.order_by(User.username).all()


@tournaments_bp.route("/<int:tournament_id>")
def show_tournament(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    available_referees = _available_referees(tournament)
    tournament_version = get_tournament_version(tournament.id)

    if tournament.status == Tournament.STATUS_DRAFT:
        entered_player_ids = set()
        for entry in tournament.entries:
            entered_player_ids.update(entry.player_ids)
        available_players = (
            Player.query.filter(~Player.id.in_(entered_player_ids)).order_by(Player.name).all()
            if entered_player_ids else Player.query.order_by(Player.name).all()
        )
        return render_template(
            "tournaments/draft.html", tournament=tournament, available_players=available_players,
            available_referees=available_referees, tournament_version=tournament_version,
        )

    if tournament.status == Tournament.STATUS_GROUP_STAGE:
        return render_template(
            "tournaments/groups.html", tournament=tournament, available_referees=available_referees,
            tournament_version=tournament_version, **_group_stage_context(tournament),
        )

    group_stage_summary = _group_stage_context(tournament) if tournament.has_group_stage else {}
    return render_template(
        "tournaments/bracket.html", tournament=tournament, available_referees=available_referees,
        tournament_version=tournament_version, **_bracket_context(tournament), **group_stage_summary,
    )


@tournaments_bp.route("/<int:tournament_id>/monitor")
def monitor(tournament_id):
    tournament = Tournament.query.get(tournament_id)
    if tournament is None:
        # A deleted tournament's public monitor is told to reload (see
        # delete_tournament / _live_reload_socket.html) - show a clear
        # screen instead of a bare 404 so an unattended display doesn't
        # just sit on whatever it last happened to render.
        return render_template("tournaments/monitor_deleted.html"), 404

    tournament_version = get_tournament_version(tournament.id)

    if tournament.status == Tournament.STATUS_GROUP_STAGE:
        return render_template(
            "tournaments/monitor_groups.html", tournament=tournament, tournament_version=tournament_version,
            **_group_stage_context(tournament)
        )

    if tournament.status in (Tournament.STATUS_IN_PROGRESS, Tournament.STATUS_COMPLETED):
        context = _bracket_context(tournament)
        if tournament.has_group_stage:
            context.update(_group_stage_context(tournament))
        return render_template(
            "tournaments/monitor_bracket.html", tournament=tournament, tournament_version=tournament_version,
            **context
        )

    return render_template(
        "tournaments/monitor_pending.html", tournament=tournament, tournament_version=tournament_version
    )


@tournaments_bp.route("/<int:tournament_id>/monitor/version")
def monitor_version_check(tournament_id):
    """Polled by _live_reload_socket.html right after it connects - see
    that template for why a tournament_update event alone isn't enough to
    guarantee the page catches up. Used by both the public monitor and the
    admin tournament page."""
    return jsonify({"version": get_tournament_version(tournament_id)})


@tournaments_bp.route("/<int:tournament_id>/print/teams")
@login_required
@roles_required(*STAFF_ROLES)
def print_teams(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    return render_template("print/teams.html", tournament=tournament)


@tournaments_bp.route("/<int:tournament_id>/print/schedule")
@login_required
@roles_required(*STAFF_ROLES)
def print_schedule(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if not tournament.has_group_stage:
        abort(404)
    return render_template("print/schedule.html", tournament=tournament, **_group_stage_context(tournament))


@tournaments_bp.route("/<int:tournament_id>/print/standings")
@login_required
@roles_required(*STAFF_ROLES)
def print_standings(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if not tournament.has_group_stage:
        abort(404)
    return render_template("print/standings.html", tournament=tournament, **_group_stage_context(tournament))


@tournaments_bp.route("/<int:tournament_id>/print/crosstable")
@login_required
@roles_required(*STAFF_ROLES)
def print_crosstable(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if not tournament.has_group_stage:
        abort(404)
    return render_template("print/crosstable.html", tournament=tournament, **_group_stage_context(tournament))


@tournaments_bp.route("/<int:tournament_id>/print/bracket")
@login_required
@roles_required(*STAFF_ROLES)
def print_bracket(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status not in (Tournament.STATUS_IN_PROGRESS, Tournament.STATUS_COMPLETED):
        abort(404)
    return render_template("print/bracket.html", tournament=tournament, **_bracket_context(tournament))


@tournaments_bp.route("/<int:tournament_id>/print/results")
@login_required
@roles_required(*STAFF_ROLES)
def print_results(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_COMPLETED:
        abort(404)
    return render_template("print/results.html", tournament=tournament, **_bracket_context(tournament))


@tournaments_bp.route("/<int:tournament_id>/print")
@login_required
@roles_required(*STAFF_ROLES)
def print_full(tournament_id):
    """The combined printout (schedule, standings, crosstable, teams,
    bracket, final results) - only offered once the tournament is actually
    over, unlike the individual sections above which are each printable as
    soon as they have real content."""
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_COMPLETED:
        abort(400, "Kompletní tisk je dostupný až po dokončení turnaje.")
    context = _bracket_context(tournament)
    if tournament.has_group_stage:
        context.update(_group_stage_context(tournament))
    return render_template("print/full.html", tournament=tournament, **context)


MONITOR_SECONDS_MIN = 2
MONITOR_SECONDS_MAX = 300


@tournaments_bp.route("/<int:tournament_id>/monitor-settings", methods=["GET", "POST"])
@login_required
@roles_required(*STAFF_ROLES)
def monitor_settings(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)

    if request.method == "POST":
        show_standings = request.form.get("monitor_show_standings") == "on"
        show_crosstable = request.form.get("monitor_show_crosstable") == "on"
        show_bracket = request.form.get("monitor_show_bracket") == "on"
        show_results = request.form.get("monitor_show_results") == "on"
        show_schedule = request.form.get("monitor_show_schedule") == "on"
        standings_seconds = request.form.get("monitor_standings_seconds", type=int)
        crosstable_seconds = request.form.get("monitor_crosstable_seconds", type=int)
        bracket_seconds = request.form.get("monitor_bracket_seconds", type=int)
        results_seconds = request.form.get("monitor_results_seconds", type=int)
        schedule_seconds = request.form.get("monitor_schedule_seconds", type=int)

        # Reflect what was actually submitted back into the (uncommitted)
        # tournament object so a rejected form redisplays the attempted
        # values instead of silently reverting to whatever was saved
        # before - otherwise an unchecked box you just unchecked appears
        # checked again, looking like the click didn't register.
        tournament.monitor_show_standings = show_standings
        tournament.monitor_show_crosstable = show_crosstable
        tournament.monitor_show_bracket = show_bracket
        tournament.monitor_show_results = show_results
        tournament.monitor_show_schedule = show_schedule
        if standings_seconds is not None:
            tournament.monitor_standings_seconds = standings_seconds
        if crosstable_seconds is not None:
            tournament.monitor_crosstable_seconds = crosstable_seconds
        if bracket_seconds is not None:
            tournament.monitor_bracket_seconds = bracket_seconds
        if results_seconds is not None:
            tournament.monitor_results_seconds = results_seconds
        if schedule_seconds is not None:
            tournament.monitor_schedule_seconds = schedule_seconds

        if not show_standings and not show_crosstable and not show_bracket and not show_results and not show_schedule:
            flash(
                "Aspoň jedno zobrazení (tabulka pořadí, křížová tabulka, rozpis podle kurtů, "
                "pavouk nebo výsledky) musí zůstat zapnuté.",
                "error",
            )
            return render_template("tournaments/monitor_settings.html", tournament=tournament)
        if standings_seconds is None or not (MONITOR_SECONDS_MIN <= standings_seconds <= MONITOR_SECONDS_MAX):
            flash(f"Doba zobrazení tabulky pořadí musí být {MONITOR_SECONDS_MIN}–{MONITOR_SECONDS_MAX} sekund.", "error")
            return render_template("tournaments/monitor_settings.html", tournament=tournament)
        if crosstable_seconds is None or not (MONITOR_SECONDS_MIN <= crosstable_seconds <= MONITOR_SECONDS_MAX):
            flash(f"Doba zobrazení klasické tabulky musí být {MONITOR_SECONDS_MIN}–{MONITOR_SECONDS_MAX} sekund.", "error")
            return render_template("tournaments/monitor_settings.html", tournament=tournament)
        if bracket_seconds is None or not (MONITOR_SECONDS_MIN <= bracket_seconds <= MONITOR_SECONDS_MAX):
            flash(f"Doba zobrazení pavouka musí být {MONITOR_SECONDS_MIN}–{MONITOR_SECONDS_MAX} sekund.", "error")
            return render_template("tournaments/monitor_settings.html", tournament=tournament)
        if results_seconds is None or not (MONITOR_SECONDS_MIN <= results_seconds <= MONITOR_SECONDS_MAX):
            flash(f"Doba zobrazení výsledků turnaje musí být {MONITOR_SECONDS_MIN}–{MONITOR_SECONDS_MAX} sekund.", "error")
            return render_template("tournaments/monitor_settings.html", tournament=tournament)
        if schedule_seconds is None or not (MONITOR_SECONDS_MIN <= schedule_seconds <= MONITOR_SECONDS_MAX):
            flash(f"Doba zobrazení rozpisu podle kurtů musí být {MONITOR_SECONDS_MIN}–{MONITOR_SECONDS_MAX} sekund.", "error")
            return render_template("tournaments/monitor_settings.html", tournament=tournament)

        tournament.monitor_show_standings = show_standings
        tournament.monitor_show_crosstable = show_crosstable
        tournament.monitor_show_bracket = show_bracket
        tournament.monitor_show_results = show_results
        tournament.monitor_show_schedule = show_schedule
        tournament.monitor_standings_seconds = standings_seconds
        tournament.monitor_crosstable_seconds = crosstable_seconds
        tournament.monitor_bracket_seconds = bracket_seconds
        tournament.monitor_results_seconds = results_seconds
        tournament.monitor_schedule_seconds = schedule_seconds
        db.session.commit()
        notify_tournament(tournament.id)
        flash("Nastavení monitoru bylo uloženo.", "success")
        return redirect(url_for("tournaments.monitor_settings", tournament_id=tournament.id))

    return render_template("tournaments/monitor_settings.html", tournament=tournament)


def _redirect_to_draft(tournament, anchor=None):
    # Every draft-page action (add/remove a court, group or entry) redirects
    # back to this same page. Without an anchor the browser scrolls to the
    # top on each redirect, which feels like the page "jumping" whenever you
    # make several changes in a row - the anchor keeps you at the card you
    # were just working in.
    url = url_for("tournaments.show_tournament", tournament_id=tournament.id)
    if anchor:
        url = f"{url}#{anchor}"
    return redirect(url)


def _team_name_taken(tournament, team_name, exclude_entry_id=None):
    query = TournamentEntry.query.filter(
        TournamentEntry.tournament_id == tournament.id,
        db.func.lower(TournamentEntry.team_name) == team_name.lower(),
    )
    if exclude_entry_id is not None:
        query = query.filter(TournamentEntry.id != exclude_entry_id)
    return query.first() is not None


@tournaments_bp.route("/<int:tournament_id>/entries", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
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
    team_name = None
    if tournament.is_doubles:
        partner_id = request.form.get("partner_id", type=int)
        if not partner_id:
            flash("Pro čtyřhru je potřeba vybrat oba hráče týmu.", "error")
            return _redirect_to_draft(tournament, "entries-card")
        if partner_id == player_id:
            flash("Hráč a jeho parťák musí být dva různí lidé.", "error")
            return _redirect_to_draft(tournament, "entries-card")
        partner = Player.query.get_or_404(partner_id)

        if partner.id in entered_player_ids:
            flash(f"{partner.name} je v turnaji už zapsán/a.", "error")
            return _redirect_to_draft(tournament, "entries-card")

        team_name = request.form.get("team_name", "").strip() or None
        if team_name and _team_name_taken(tournament, team_name):
            flash(f"Název týmu „{team_name}“ už je v turnaji použitý.", "error")
            return _redirect_to_draft(tournament, "entries-card")

    if player.id in entered_player_ids:
        flash(f"{player.name} je v turnaji už zapsán/a.", "error")
        return _redirect_to_draft(tournament, "entries-card")

    group_id = request.form.get("group_id", type=int)
    if group_id is not None:
        group = Group.query.filter_by(id=group_id, tournament_id=tournament.id).first()
        if group is None:
            flash("Neplatná skupina.", "error")
            return _redirect_to_draft(tournament, "entries-card")

    next_seed = len(tournament.entries) + 1
    entry = TournamentEntry(
        tournament_id=tournament.id,
        player_id=player.id,
        partner_id=partner.id if partner else None,
        team_name=team_name,
        seed=next_seed,
        group_id=group_id,
    )
    db.session.add(entry)
    db.session.commit()
    flash(f"{entry.display_name} byl(a) přidán(a) do turnaje (nasazení {next_seed}).", "success")
    return _redirect_to_draft(tournament, "entries-card")


@tournaments_bp.route("/<int:tournament_id>/entries/<int:entry_id>/group", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def set_entry_group(tournament_id, entry_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Turnaj už byl zahájen.")

    entry = TournamentEntry.query.filter_by(id=entry_id, tournament_id=tournament.id).first_or_404()
    group_id = request.form.get("group_id", type=int)
    if group_id:
        group = Group.query.filter_by(id=group_id, tournament_id=tournament.id).first()
        if group is None:
            flash("Neplatná skupina.", "error")
            return _redirect_to_draft(tournament, "entries-card")
        entry.group_id = group.id
    else:
        entry.group_id = None

    db.session.commit()
    return _redirect_to_draft(tournament, "entries-card")


@tournaments_bp.route("/<int:tournament_id>/entries/<int:entry_id>/team-name", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def set_entry_team_name(tournament_id, entry_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if not tournament.is_doubles:
        abort(400, "Název týmu lze nastavit jen u čtyřhry.")

    # Only the team name is editable once the tournament is under way - who's
    # playing (the players behind an entry) is locked as soon as matches
    # start referencing that entry, but renaming the team is purely cosmetic.
    entry = TournamentEntry.query.filter_by(id=entry_id, tournament_id=tournament.id).first_or_404()
    team_name = request.form.get("team_name", "").strip() or None

    if team_name and _team_name_taken(tournament, team_name, exclude_entry_id=entry.id):
        flash(f"Název týmu „{team_name}“ už je v turnaji použitý.", "error")
        return _redirect_to_draft(tournament, "entries-card")

    entry.team_name = team_name
    db.session.commit()
    flash("Název týmu byl uložen.", "success")
    return _redirect_to_draft(tournament, "entries-card")


@tournaments_bp.route("/<int:tournament_id>/entries/<int:entry_id>/delete", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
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
    return _redirect_to_draft(tournament, "entries-card")


@tournaments_bp.route("/<int:tournament_id>/groups", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def add_group(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Turnaj už byl zahájen.")

    name = request.form.get("name", "").strip()
    if not name:
        flash("Název skupiny je povinný.", "error")
        return _redirect_to_draft(tournament, "groups-card")

    if Group.query.filter_by(tournament_id=tournament.id, name=name).first():
        flash(f"Skupina „{name}“ už v turnaji existuje.", "error")
        return _redirect_to_draft(tournament, "groups-card")

    db.session.add(Group(tournament_id=tournament.id, name=name))
    db.session.commit()
    flash(f"Skupina „{name}“ byla přidána.", "success")
    return _redirect_to_draft(tournament, "groups-card")


@tournaments_bp.route("/<int:tournament_id>/groups/<int:group_id>/delete", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def delete_group(tournament_id, group_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Turnaj už byl zahájen.")

    group = Group.query.filter_by(id=group_id, tournament_id=tournament.id).first_or_404()
    db.session.delete(group)
    db.session.commit()
    flash(f"Skupina „{group.name}“ byla smazána.", "success")
    return _redirect_to_draft(tournament, "groups-card")


@tournaments_bp.route("/<int:tournament_id>/courts", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def add_court(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Turnaj už byl zahájen.")

    name = request.form.get("name", "").strip()
    if not name:
        flash("Název kurtu je povinný.", "error")
        return _redirect_to_draft(tournament, "courts-card")

    if Court.query.filter_by(tournament_id=tournament.id, name=name).first():
        flash(f"Kurt „{name}“ už v turnaji existuje.", "error")
        return _redirect_to_draft(tournament, "courts-card")

    db.session.add(Court(tournament_id=tournament.id, name=name))
    db.session.commit()
    flash(f"Kurt „{name}“ byl přidán.", "success")
    return _redirect_to_draft(tournament, "courts-card")


@tournaments_bp.route("/<int:tournament_id>/courts/<int:court_id>/delete", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def delete_court(tournament_id, court_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Turnaj už byl zahájen.")

    court = Court.query.filter_by(id=court_id, tournament_id=tournament.id).first_or_404()
    db.session.delete(court)
    db.session.commit()
    flash(f"Kurt „{court.name}“ byl smazán.", "success")
    return _redirect_to_draft(tournament, "courts-card")


@tournaments_bp.route("/<int:tournament_id>/referees", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def add_referee(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)

    user_id = request.form.get("user_id", type=int)
    user = User.query.filter_by(id=user_id, role=User.ROLE_REFEREE).first()
    if user is None:
        flash("Neplatný rozhodčí.", "error")
        return _redirect_to_draft(tournament, "referees-card")

    if TournamentReferee.query.filter_by(tournament_id=tournament.id, user_id=user.id).first():
        flash(f"{user.full_name} už je k turnaji přiřazen(a).", "error")
        return _redirect_to_draft(tournament, "referees-card")

    db.session.add(TournamentReferee(tournament_id=tournament.id, user_id=user.id))
    db.session.commit()
    notify_referee_dashboards()
    flash(f"{user.full_name} byl(a) přiřazen(a) jako rozhodčí.", "success")
    return _redirect_to_draft(tournament, "referees-card")


@tournaments_bp.route("/<int:tournament_id>/referees/<int:referee_id>/delete", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def delete_referee(tournament_id, referee_id):
    tournament = Tournament.query.get_or_404(tournament_id)

    assignment = TournamentReferee.query.filter_by(id=referee_id, tournament_id=tournament.id).first_or_404()
    user_name = assignment.user.full_name
    db.session.delete(assignment)
    db.session.commit()
    notify_referee_dashboards()
    flash(f"{user_name} byl(a) odebrán(a) jako rozhodčí.", "success")
    return _redirect_to_draft(tournament, "referees-card")


@tournaments_bp.route("/<int:tournament_id>/groups/schedule", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def generate_group_schedule(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Rozpis skupin už byl vygenerován.")
    if not tournament.referee_assignments:
        flash("Před vygenerováním rozpisu je potřeba přiřadit aspoň jednoho rozhodčího.", "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    try:
        build_group_schedule(tournament)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    db.session.commit()
    notify_tournament(tournament.id)
    notify_referee_dashboards()
    flash("Rozpis skupinové fáze byl vygenerován.", "success")
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/bracket/from-groups", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def generate_bracket_from_groups(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_GROUP_STAGE:
        abort(400, "Turnaj není ve skupinové fázi.")
    if not tournament.referee_assignments:
        flash("Před vygenerováním pavouku je potřeba přiřadit aspoň jednoho rozhodčího.", "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    main_per_group = request.form.get("main_per_group", type=int)
    plate_per_group = request.form.get("plate_per_group", type=int) or 0

    try:
        seed_bracket_from_groups(tournament, main_per_group=main_per_group, plate_per_group=plate_per_group)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    db.session.commit()
    notify_tournament(tournament.id)
    notify_referee_dashboards()
    if tournament.has_plate_bracket:
        flash("Velký i malý pavouk byly vygenerovány z výsledků skupin.", "success")
    else:
        flash("Pavouk byl vygenerován z výsledků skupin.", "success")
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/generate", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def generate_bracket(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    if tournament.status != Tournament.STATUS_DRAFT:
        abort(400, "Pavouk už byl vygenerován.")
    if tournament.groups:
        abort(400, "Turnaj má skupiny - nejprve vygeneruj rozpis skupin.")
    if not tournament.referee_assignments:
        flash("Před vygenerováním pavouku je potřeba přiřadit aspoň jednoho rozhodčího.", "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    entries = sorted(tournament.entries, key=lambda e: e.seed)
    if len(entries) < 2:
        flash("Pro vygenerování pavouku je potřeba alespoň 2 přihlášky.", "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    build_bracket(tournament, entries)
    db.session.commit()
    notify_tournament(tournament.id)
    notify_referee_dashboards()
    flash("Pavouk byl vygenerován.", "success")
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/bracket/recompute-courts", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def recompute_bracket_courts_route(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    has_bracket = Match.query.filter_by(tournament_id=tournament.id, phase=Match.PHASE_BRACKET).first() is not None
    if not has_bracket:
        abort(400, "Turnaj zatím nemá vygenerovaný pavouk.")

    recompute_bracket_courts(tournament)
    db.session.commit()
    notify_tournament(tournament.id)
    notify_referee_dashboards()
    flash("Kurty pavouku byly přepočítány.", "success")
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/matches/<int:match_id>/reset-result", methods=["POST"])
@login_required
@roles_required(*ADMIN_ROLES)
def reset_match_result_route(tournament_id, match_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    match = Match.query.filter_by(id=match_id, tournament_id=tournament.id).first_or_404()

    # Group-stage standings/crosstable are computed live from Match/MatchSet
    # data, so correcting a group match reflects immediately - but only
    # while still in the group stage. Once a bracket has been generated
    # from these standings, its seeding is already fixed; correcting an
    # older group result wouldn't retroactively reshuffle it, which would
    # be misleading, so that's blocked rather than silently half-applied.
    if match.phase == Match.PHASE_GROUP and tournament.status != Tournament.STATUS_GROUP_STAGE:
        flash(
            "Výsledek téhle skupinové fáze už nejde opravit - z jejích výsledků byl "
            "mezitím vygenerován pavouk.",
            "error",
        )
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    try:
        reset_match_result(match)
        db.session.commit()
    except ScoringError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))

    notify_tournament(tournament.id)
    notify_referee_dashboards()
    flash("Výsledek zápasu byl zrušen - zápas je teď možné znovu odehrát.", "success")
    return redirect(url_for("tournaments.show_tournament", tournament_id=tournament.id))


@tournaments_bp.route("/<int:tournament_id>/delete", methods=["POST"])
@login_required
@roles_required(*STAFF_ROLES)
def delete_tournament(tournament_id):
    tournament = Tournament.query.get_or_404(tournament_id)
    name = tournament.name
    tournament_id = tournament.id
    db.session.delete(tournament)
    db.session.commit()
    # Tells any open public monitor for this tournament to reload right away
    # instead of sitting forever on its last rendered state (e.g. a bracket
    # from a tournament that no longer exists) - the monitor route below
    # then shows a "deleted" screen once it reloads. Referee dashboards are
    # told too, since a deleted tournament's matches must disappear from
    # them as well. This has to happen *after* the commit above - a client
    # reloading in response can otherwise still find the tournament there
    # (not yet actually deleted) and render as if nothing happened, with no
    # second notification ever coming to correct it.
    notify_tournament(tournament_id)
    notify_referee_dashboards()
    flash(f"Turnaj {name} byl smazán.", "success")
    return redirect(url_for("tournaments.list_tournaments"))
