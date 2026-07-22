"""Group-stage standings and seeding the elimination bracket from them.

This is the piece the legacy PHP app never had: it computed group
standings for display, but the playoff bracket ("pavouk") was always
built by hand in Excel and pasted in as a static export. Here,
`seed_bracket_from_groups` builds it automatically from the same
standings the group tables are computed from.
"""

from app.bracket import build_bracket
from app.models import Match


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


def seed_bracket_from_groups(tournament, advance_per_group=None):
    """Take the top `advance_per_group` finishers of every group and seed
    them into a fresh single-elimination bracket.

    Seeding order: all group winners (in group-name order), then all
    runners-up, and so on. Combined with the standard bracket seeding
    formula this keeps group-mates apart in round 1 for the common
    power-of-two case, but isn't a general guarantee for uneven group
    sizes or byes - a full group-stage-rematch-avoidance draw is out of
    scope here.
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

    build_bracket(tournament, seeded_entries)
    return seeded_entries
