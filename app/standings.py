"""Group-stage standings and seeding the elimination bracket from them.

This is the piece the legacy PHP app never had: it computed group
standings for display, but the playoff bracket ("pavouk") was always
built by hand in Excel and pasted in as a static export. Here,
`seed_bracket_from_groups` builds it automatically from the same
standings the group tables are computed from.
"""

from app.bracket import build_bracket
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


def seed_bracket_from_groups(tournament, advance_per_group=None, main_bracket_size=None):
    """Take the top `advance_per_group` finishers of every group and seed
    them into a fresh single-elimination bracket.

    Seeding order: all group winners (in group-name order), then all
    runners-up, and so on. Combined with the standard bracket seeding
    formula this keeps group-mates apart in round 1 for the common
    power-of-two case, but isn't a general guarantee for uneven group
    sizes or byes - a full group-stage-rematch-avoidance draw is out of
    scope here.

    If `main_bracket_size` is given and smaller than the total number of
    qualifiers, only the top `main_bracket_size` of them (by that same
    seeding order) go into the main ("velký") bracket - the rest are seeded
    into a second, independent plate/consolation ("malý") bracket instead
    of just dropping out of the tournament. Leave it None (or >= the total
    qualifier count) for the traditional single-bracket behaviour.
    """
    groups = sorted(tournament.groups, key=lambda g: g.name)
    if not groups:
        raise ValueError("Turnaj nemá žádné skupiny.")

    unfinished = Match.query.filter_by(
        tournament_id=tournament.id, phase=Match.PHASE_GROUP, winner_entry_id=None
    ).count()
    if unfinished:
        raise ValueError("Ve skupinách jsou ještě nedohrané zápasy.")

    n = advance_per_group or tournament.advance_per_group or 2

    seeded_entries = []
    for rank_index in range(n):
        for group in groups:
            standings = compute_standings(group)
            if rank_index < len(standings):
                seeded_entries.append(standings[rank_index]["entry"])

    if len(seeded_entries) < 2:
        raise ValueError("Ze skupin nepostupuje dost týmů pro pavouk.")

    if main_bracket_size is None or main_bracket_size >= len(seeded_entries):
        build_bracket(tournament, seeded_entries, bracket_type=Match.BRACKET_MAIN)
        return seeded_entries

    if main_bracket_size < 2:
        raise ValueError("Velký pavouk musí mít aspoň 2 týmy.")

    plate_entries = seeded_entries[main_bracket_size:]
    if len(plate_entries) == 1:
        raise ValueError(
            "Do malého pavouka by zbyl jen 1 tým - uprav počet týmů pro velký pavouk."
        )

    build_bracket(tournament, seeded_entries[:main_bracket_size], bracket_type=Match.BRACKET_MAIN)
    build_bracket(tournament, plate_entries, bracket_type=Match.BRACKET_PLATE)
    return seeded_entries
