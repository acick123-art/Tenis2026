"""Round-robin group-stage scheduling: pairing generation and court assignment.

Replaces the legacy PHP app's ad-hoc, goto-based rotation script (which used
a phantom "team 0" placeholder for byes and could walk off the end of its
arrays for certain group sizes) with the standard circle method.
"""

from app.extensions import db
from app.models import Group, Match, Tournament


def generate_round_robin_rounds(entry_ids):
    """Pair up `entry_ids` so each entry plays every other exactly once.

    Returns a list of rounds; each round is a list of (a, b) id tuples.
    If there's an odd number of entries, one sits out (has a bye) each round.
    Uses the standard "circle method": fix the first entry, rotate the rest.
    """
    ids = list(entry_ids)
    if len(ids) < 2:
        return []

    has_bye = len(ids) % 2 == 1
    if has_bye:
        ids.append(None)  # placeholder "bye slot", not a real entry

    n = len(ids)
    fixed = ids[0]
    rotating = ids[1:]
    rounds = []

    for _ in range(n - 1):
        current = [fixed] + rotating
        pairs = []
        for i in range(n // 2):
            a, b = current[i], current[n - 1 - i]
            if a is not None and b is not None:
                pairs.append((a, b))
        rounds.append(pairs)
        rotating = [rotating[-1]] + rotating[:-1]

    return rounds


def build_group_schedule(tournament):
    """Generate round-robin Match rows for every group of `tournament` and
    assign them to courts wave-by-wave so no entry is ever double-booked
    across courts within the same wave.

    Raises ValueError if the tournament isn't set up for a group stage yet
    (no groups, no courts, or an entry not assigned to any group).
    """
    groups = Group.query.filter_by(tournament_id=tournament.id).order_by(Group.name).all()
    if not groups:
        raise ValueError("Turnaj nemá žádné skupiny.")

    courts = tournament.courts
    if not courts:
        raise ValueError("Turnaj nemá žádné kurty.")

    unassigned = [e for e in tournament.entries if e.group_id is None]
    if unassigned:
        raise ValueError("Všechny přihlášky musí mít přiřazenou skupinu.")

    group_rounds = {}
    for group in groups:
        entry_ids = [e.id for e in tournament.entries if e.group_id == group.id]
        group_rounds[group.id] = generate_round_robin_rounds(entry_ids)

    max_rounds = max((len(rounds) for rounds in group_rounds.values()), default=0)

    matches = []
    order_by_court = {court.id: 0 for court in courts}
    court_cycle_index = 0

    for wave_index in range(max_rounds):
        wave_matches = []
        for group in groups:
            rounds = group_rounds[group.id]
            if wave_index < len(rounds):
                for entry1_id, entry2_id in rounds[wave_index]:
                    wave_matches.append((group.id, wave_index + 1, entry1_id, entry2_id))

        for group_id, round_number, entry1_id, entry2_id in wave_matches:
            court = courts[court_cycle_index % len(courts)]
            court_cycle_index += 1
            order_by_court[court.id] += 1
            matches.append(Match(
                tournament_id=tournament.id,
                phase=Match.PHASE_GROUP,
                round=round_number,
                group_id=group_id,
                court_id=court.id,
                order_in_court=order_by_court[court.id],
                entry1_id=entry1_id,
                entry2_id=entry2_id,
            ))

    db.session.add_all(matches)
    tournament.status = Tournament.STATUS_GROUP_STAGE
    return matches
