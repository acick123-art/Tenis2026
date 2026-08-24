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


def sequential_match_order(courts, matches_by_court):
    """Merge each court's own queue (already in play order) into one flat
    list cycling through the courts - first match on court 1, then court
    2, ..., then back to court 1's second match, and so on. This is the
    order matches will actually be played in.
    """
    court_queues = [list(matches_by_court.get(court.id, [])) for court in courts]
    sequential = []
    while any(court_queues):
        for queue in court_queues:
            if queue:
                sequential.append(queue.pop(0))
    return sequential


def _predicted_flat_position(court, order_by_court, court_rank, num_courts):
    """Where a match would land in the cross-court sequential view
    (sequential_match_order) if assigned to `court` right now - that view
    cycles through the courts in rank order one "layer" (order_in_court
    value) at a time, so a court currently holding `order_by_court[court]`
    matches would place a new one at layer index `order_by_court[court]`
    (0-based), i.e. flat position `layer * num_courts + rank`.
    """
    return order_by_court[court.id] * num_courts + court_rank[court.id]


def _pick_court(courts, entry1_id, entry2_id, order_by_court, last_court_of_entry,
                 court_uses_of_entry, court_rank, last_flat_position_of_entry):
    """Choose the best court for a match, preferring (in order):

    1. Whichever courts currently have the shortest queue - this is a
       hard floor, not just a tiebreaker. A court that falls behind stays
       behind on its own: _predicted_flat_position naturally reads a
       lagging court as "further from everyone's last match" too (its
       next slot is a low layer index), so criterion 2 below would keep
       preferring it right back - a feedback loop that can spiral into
       one empty court while another does nearly the whole tournament.
       Keeping courts strictly balanced first closes that loop.
    2. Among those equally-loaded courts, one that wouldn't place either
       entry right next to (or on top of) their own last match in the
       cross-court sequential view - see _predicted_flat_position. Giving
       a pair a bit of breathing room before their next match is the
       primary goal among the load-balanced options, even if it means
       revisiting a court sooner than criterion 3 below would like.
    3. A court whose most recently queued match doesn't already involve
       either of these two entries - avoids sending a team straight back
       onto the very same court, when rest alone doesn't already decide it.
    4. A court neither entry has played on much before - spreads a team
       across different courts over the tournament instead of parking it
       on one.

    None of this beyond criterion 1 is a hard guarantee: with few enough
    courts relative to how many matches share them, sometimes no
    equally-loaded court can avoid forcing a pair back too soon, or back
    onto the same court they just used - this just minimizes how often
    that happens, in the priority order above.
    """
    num_courts = len(courts)
    min_load = min(order_by_court[court.id] for court in courts)

    def score(court):
        overloaded = order_by_court[court.id] > min_load
        predicted_position = _predicted_flat_position(court, order_by_court, court_rank, num_courts)
        too_soon = (
            predicted_position - last_flat_position_of_entry.get(entry1_id, -10**9) <= 1
            or predicted_position - last_flat_position_of_entry.get(entry2_id, -10**9) <= 1
        )
        just_played_here = (
            last_court_of_entry.get(entry1_id) == court.id
            or last_court_of_entry.get(entry2_id) == court.id
        )
        familiarity = (
            court_uses_of_entry.get(entry1_id, {}).get(court.id, 0)
            + court_uses_of_entry.get(entry2_id, {}).get(court.id, 0)
        )
        return (overloaded, too_soon, just_played_here, familiarity)

    return min(courts, key=score)


def build_group_schedule(tournament):
    """Generate round-robin Match rows for every group of `tournament` and
    assign them to courts round by round.

    Beyond just avoiding double-booking an entry within the same round,
    the court assignment also tries to (in this priority order): keep
    every court's queue equally loaded, give a pair that just played some
    breathing room before their next match instead of sending them right
    back out, avoid sending a team straight back onto the same court
    specifically, and spread each entry across different courts instead
    of parking it on one. Matches from different groups are also mixed
    together within each round rather than playing one group's matches
    before the other's.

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

    court_rank = {court.id: i for i, court in enumerate(courts)}
    num_courts = len(courts)

    matches = []
    order_by_court = {court.id: 0 for court in courts}
    last_court_of_entry = {}
    court_uses_of_entry = {}
    last_flat_position_of_entry = {}

    for wave_index in range(max_rounds):
        group_round_pairs = [
            (group.id, group_rounds[group.id][wave_index] if wave_index < len(group_rounds[group.id]) else [])
            for group in groups
        ]
        wave_matches = _interleave_by_group(group_round_pairs)

        for group_id, entry1_id, entry2_id in wave_matches:
            court = _pick_court(
                courts, entry1_id, entry2_id, order_by_court, last_court_of_entry,
                court_uses_of_entry, court_rank, last_flat_position_of_entry,
            )
            flat_position = _predicted_flat_position(court, order_by_court, court_rank, num_courts)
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
            last_flat_position_of_entry[entry1_id] = flat_position
            last_flat_position_of_entry[entry2_id] = flat_position

    db.session.add_all(matches)
    tournament.status = Tournament.STATUS_GROUP_STAGE
    return matches
