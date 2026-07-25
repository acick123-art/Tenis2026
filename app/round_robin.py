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


def _interleave_by_group(group_round_pairs):
    """Merge each group's pairs for one round into a single list, taking
    one match from each group in turn (round-robin over the groups
    themselves) instead of all of one group's matches before the next's.

    `group_round_pairs` is a list of (group_id, [(entry1_id, entry2_id), ...])
    for the round in question. Returns a flat list of (group_id, entry1_id,
    entry2_id) tuples in interleaved order.
    """
    queues = [(group_id, list(pairs)) for group_id, pairs in group_round_pairs]
    merged = []
    while any(queue for _, queue in queues):
        for group_id, queue in queues:
            if queue:
                entry1_id, entry2_id = queue.pop(0)
                merged.append((group_id, entry1_id, entry2_id))
    return merged


def _pick_court(courts, entry1_id, entry2_id, order_by_court, last_court_of_entry, court_uses_of_entry):
    """Choose the best court for a match, preferring (in order):

    1. A court whose most recently queued match doesn't already involve
       either of these two entries - avoids a team being sent straight
       back onto the same court for the very next match with no break.
    2. A court neither entry has played on much before - spreads a team
       across different courts over the tournament instead of parking it
       on one.
    3. Whichever court has the shortest queue so far, to keep court loads
       even.

    Falls back through the list when the top preference can't be
    satisfied by any court (e.g. only one court exists at all).
    """
    def score(court):
        just_played_here = (
            last_court_of_entry.get(entry1_id) == court.id
            or last_court_of_entry.get(entry2_id) == court.id
        )
        familiarity = (
            court_uses_of_entry.get(entry1_id, {}).get(court.id, 0)
            + court_uses_of_entry.get(entry2_id, {}).get(court.id, 0)
        )
        return (just_played_here, familiarity, order_by_court[court.id])

    return min(courts, key=score)


def build_group_schedule(tournament):
    """Generate round-robin Match rows for every group of `tournament` and
    assign them to courts round by round.

    Beyond just avoiding double-booking an entry within the same round,
    the court assignment also tries to: mix the groups together rather
    than playing one group's matches before the other's, spread each
    entry across different courts instead of parking it on one, and avoid
    sending a team straight back onto the same court for the next match
    with no break in between.

    Raises ValueError if the tournament isn't set up for a group stage yet
    (no groups, no courts, or an entry not assigned to any group).
    """
    groups = Group.query.filter_by(tournament_id=tournament.id).order_by(Group.name).all()
    if not groups:
        raise ValueError("Turnaj nemá žádné skupiny.")

    courts = sorted(tournament.courts, key=lambda c: c.name)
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
    last_court_of_entry = {}
    court_uses_of_entry = {}

    for wave_index in range(max_rounds):
        group_round_pairs = [
            (group.id, group_rounds[group.id][wave_index] if wave_index < len(group_rounds[group.id]) else [])
            for group in groups
        ]
        wave_matches = _interleave_by_group(group_round_pairs)

        for group_id, entry1_id, entry2_id in wave_matches:
            court = _pick_court(courts, entry1_id, entry2_id, order_by_court, last_court_of_entry, court_uses_of_entry)
            order_by_court[court.id] += 1
            matches.append(Match(
                tournament_id=tournament.id,
                phase=Match.PHASE_GROUP,
                round=wave_index + 1,
                group_id=group_id,
                court_id=court.id,
                order_in_court=order_by_court[court.id],
                entry1_id=entry1_id,
                entry2_id=entry2_id,
            ))
            last_court_of_entry[entry1_id] = court.id
            last_court_of_entry[entry2_id] = court.id
            for entry_id in (entry1_id, entry2_id):
                uses = court_uses_of_entry.setdefault(entry_id, {})
                uses[court.id] = uses.get(court.id, 0) + 1

    db.session.add_all(matches)
    tournament.status = Tournament.STATUS_GROUP_STAGE
    return matches
