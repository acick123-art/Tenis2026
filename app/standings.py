"""Group-stage standings and seeding the elimination bracket from them.

This is the piece the legacy PHP app never had: it computed group
standings for display, but the playoff bracket ("pavouk") was always
built by hand in Excel and pasted in as a static export. Here,
`seed_bracket_from_groups` builds it automatically from the same
standings the group tables are computed from.
"""

from app.bracket import build_bracket, build_ranked_bracket, recompute_bracket_courts
from app.models import Match
from app.scoring_engine import get_score_summary


def compute_standings(group):
    """Rank every entry of `group` by: wins, then point difference, then
    points scored - ties broken deterministically by seed so every entry
    gets a distinct rank (the legacy app's ranking could silently give two
    tied teams the same place).

    Only finished group-stage matches count.
    """
    rows = {
        entry.id: {
            "entry": entry,
            "matches_played": 0,
            "wins": 0,
            "losses": 0,
            "points_won": 0,
            "points_lost": 0,
        }
        for entry in group.entries
    }

    matches = Match.query.filter_by(group_id=group.id, phase=Match.PHASE_GROUP).all()
    for match in matches:
        if match.winner_entry_id is None:
            continue
        if match.entry1_id not in rows or match.entry2_id not in rows:
            continue

        entry1_points = sum(s.entry1_points for s in match.sets)
        entry2_points = sum(s.entry2_points for s in match.sets)

        row1, row2 = rows[match.entry1_id], rows[match.entry2_id]
        row1["matches_played"] += 1
        row2["matches_played"] += 1
        row1["points_won"] += entry1_points
        row1["points_lost"] += entry2_points
        row2["points_won"] += entry2_points
        row2["points_lost"] += entry1_points

        if match.winner_entry_id == match.entry1_id:
            row1["wins"] += 1
            row2["losses"] += 1
        else:
            row2["wins"] += 1
            row1["losses"] += 1

    result_rows = list(rows.values())
    for row in result_rows:
        row["point_diff"] = row["points_won"] - row["points_lost"]

    result_rows.sort(key=lambda r: (-r["wins"], -r["point_diff"], -r["points_won"], r["entry"].seed))
    for rank, row in enumerate(result_rows, start=1):
        row["rank"] = rank

    return result_rows


def _crosstable_cell(match, viewpoint_entry_id):
    """The head-to-head cell for `match` as seen from `viewpoint_entry_id`.

    A match can be finished two ways: point-by-point through the live
    scoring engine (leaves finalized `MatchSet` rows behind) or as a single
    typed-in result via the "zapsat ručně" form (just sets `winner_entry_id`
    and an optional free-text `score` string, no sets/points at all). Both
    need to render something sensible here.
    """
    summary = get_score_summary(match)
    own_is_entry1 = match.entry1_id == viewpoint_entry_id

    if summary["sets"]:
        if own_is_entry1:
            own = sum(s["entry1_points"] for s in summary["sets"]) + summary["current_entry1_points"]
            opp = sum(s["entry2_points"] for s in summary["sets"]) + summary["current_entry2_points"]
        else:
            own = sum(s["entry2_points"] for s in summary["sets"]) + summary["current_entry2_points"]
            opp = sum(s["entry1_points"] for s in summary["sets"]) + summary["current_entry1_points"]
        return {"self": False, "score": f"{own}:{opp}", "in_progress": not match.is_finished}

    if match.is_finished:
        # Manually recorded result - no per-set numbers to draw from, so
        # fall back to whatever free-text score was typed in (the same
        # string from both sides, since it can't be reliably inverted).
        return {"self": False, "score": match.score or "✓", "in_progress": False}

    if match.started:
        # Live engine, first set still in progress with zero completed sets yet.
        entry1_points, entry2_points = summary["current_entry1_points"], summary["current_entry2_points"]
        own, opp = (entry1_points, entry2_points) if own_is_entry1 else (entry2_points, entry1_points)
        return {"self": False, "score": f"{own}:{opp}", "in_progress": True}

    return {"self": False, "score": None, "in_progress": False}


def build_crosstable(group):
    """Head-to-head grid for a group: rows and columns are its entries,
    each cell the two entries' score - the "classic table" format from the
    legacy app, as opposed to the plain ranked list `compute_standings`
    produces on its own.

    Row/column order is fixed to however entries first joined the group
    (TournamentEntry.seed) rather than the current standings rank: with
    live results coming in, re-sorting the whole grid every time someone's
    rank shifts would make it hard to track "who's this row again" -  the
    up-to-date rank is still shown as a value in its own column, it just
    doesn't reorder the table.

    A cell stays blank until the match has actually been played (round-robin
    scheduling creates every pairing's Match row upfront, so "the row
    exists" alone doesn't mean anything happened yet).
    """
    rows = sorted(compute_standings(group), key=lambda r: r["entry"].seed)
    entry_ids = [row["entry"].id for row in rows]

    matches_by_pair = {}
    matches = Match.query.filter_by(group_id=group.id, phase=Match.PHASE_GROUP).all()
    for match in matches:
        if match.entry1_id not in entry_ids or match.entry2_id not in entry_ids:
            continue
        matches_by_pair[(match.entry1_id, match.entry2_id)] = match
        matches_by_pair[(match.entry2_id, match.entry1_id)] = match

    grid = []
    for row in rows:
        cells = []
        for opponent_id in entry_ids:
            if opponent_id == row["entry"].id:
                cells.append({"self": True})
                continue

            match = matches_by_pair.get((row["entry"].id, opponent_id))
            if match is None:
                cells.append({"self": False, "score": None, "in_progress": False})
            else:
                cells.append(_crosstable_cell(match, row["entry"].id))
        grid.append({"row": row, "cells": cells})

    return {"entries": [row["entry"] for row in rows], "grid": grid}


def seed_bracket_from_groups(tournament, main_per_group=None, plate_per_group=0):
    """Take the top finishers of every group and seed them into a fresh
    bracket - or, when `plate_per_group` is given, into two: the top
    `main_per_group` of every group into the main ("velký") bracket, and
    the next `plate_per_group` of every group into a second, independent
    plate ("malý") bracket, instead of just dropping out of the
    tournament. Leave `plate_per_group` at its default (0) for the
    traditional single-bracket behaviour.

    Seeding order within each bracket: all group winners (in group-name
    order), then all runners-up, and so on. Combined with the standard
    bracket seeding formula this keeps group-mates apart in round 1 for
    the common power-of-two case, but isn't a general guarantee for uneven
    group sizes or byes - a full group-stage-rematch-avoidance draw is out
    of scope here.

    With a plate bracket, both brackets become fully ranked (see
    build_ranked_bracket): every entrant gets an exact, distinct overall
    placement - the main bracket's N entrants place 1st..Nth, the plate
    bracket's continue on from N+1st. Without one, the main bracket stays
    the simpler "how many rounds did you survive" placement buckets.
    """
    groups = sorted(tournament.groups, key=lambda g: g.name)
    if not groups:
        raise ValueError("Turnaj nemá žádné skupiny.")

    unfinished = Match.query.filter_by(
        tournament_id=tournament.id, phase=Match.PHASE_GROUP, winner_entry_id=None
    ).count()
    if unfinished:
        raise ValueError("Ve skupinách jsou ještě nedohrané zápasy.")

    main_n = main_per_group if main_per_group is not None else (tournament.advance_per_group or 2)
    plate_n = plate_per_group or 0

    standings_by_group = {group.id: compute_standings(group) for group in groups}

    def entries_for_ranks(rank_start, rank_count):
        picked = []
        for rank_index in range(rank_start, rank_start + rank_count):
            for group in groups:
                standings = standings_by_group[group.id]
                if rank_index < len(standings):
                    picked.append(standings[rank_index]["entry"])
        return picked

    main_entries = entries_for_ranks(0, main_n)
    if len(main_entries) < 2:
        raise ValueError("Ze skupin nepostupuje dost týmů pro pavouk.")

    if plate_n <= 0:
        build_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN)
        return main_entries

    plate_entries = entries_for_ranks(main_n, plate_n)
    if len(plate_entries) == 1:
        raise ValueError("Do malého pavouka by postoupil jen 1 tým - uprav počty postupujících.")
    if not plate_entries:
        raise ValueError("Do malého pavouka nepostupuje žádný tým - uprav počty postupujících.")

    build_ranked_bracket(tournament, main_entries, bracket_type=Match.BRACKET_MAIN, rank_offset=1)
    build_ranked_bracket(
        tournament, plate_entries, bracket_type=Match.BRACKET_PLATE, rank_offset=len(main_entries) + 1
    )
    # Each build_ranked_bracket call above already assigned courts for its
    # own bracket in isolation; re-run it once more across both together so
    # a court shared between them (see _assign_bracket_courts) ends up with
    # one coherent, combined play order instead of two independent ones.
    recompute_bracket_courts(tournament)
    return main_entries + plate_entries
