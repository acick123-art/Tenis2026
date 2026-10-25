"""Single-elimination bracket generation, winner propagation and scoring.

The bracket operates on TournamentEntry rows ("competitors") rather than
Player rows directly, since a competitor is a single player in a singles
tournament but a two-player team in a doubles tournament.
"""

import itertools

from app.extensions import db
from app.models import Match, PlayerTournamentResult, Tournament

CHAMPION_POINTS = 100
CHAMPION_PLACEMENT = "Champion"

# Keyed by "rounds before the final" a losing competitor was eliminated in:
# 0 = lost the final (Runner-up), 1 = lost the semifinal, etc.
POINTS_BY_ROUNDS_BEFORE_FINAL = {
    0: 60,   # Runner-up (lost the final)
    1: 35,   # Semifinalist
    2: 20,   # Quarterfinalist
    3: 10,   # Round of 16
}
DEFAULT_EARLY_ROUND_POINTS = 5

PLACEMENT_NAMES = {
    0: "Runner-up",
    1: "Semifinalist",
    2: "Quarterfinalist",
    3: "Round of 16",
}
DEFAULT_PLACEMENT_NAME = "Early Round"

# When a tournament has a plate bracket, both brackets switch to *fully
# ranked* mode (see build_ranked_bracket) instead of the round-name buckets
# above: every entrant gets an exact, distinct overall placement number
# (1st, 2nd, ... down through however many are in the plate bracket), so a
# plate entrant's points are always strictly below every main-bracket
# entrant's - simple round buckets couldn't guarantee that on their own.
RANK_POINTS_START = 100
RANK_POINTS_STEP = 10
RANK_POINTS_FLOOR = 5


def next_power_of_two(n):
    power = 1
    while power < n:
        power *= 2
    return power


def generate_seeding(size):
    """Standard bracket seeding order (1 = top seed) for a power-of-two draw size.

    e.g. size=8 -> [1, 8, 4, 5, 2, 7, 3, 6], meaning round-1 pairs are
    (1,8), (4,5), (2,7), (3,6).
    """
    seeds = [1]
    while len(seeds) < size:
        new_size = len(seeds) * 2
        seeds = [value for seed in seeds for value in (seed, new_size + 1 - seed)]
    return seeds


def _assign_bracket_courts(tournament, matches, pinned_courts=None):
    """Give every match in one bracket build a court (see
    Tournament.courts), balancing load since later rounds' entries aren't
    known yet at build time - unlike the group stage, where the whole
    schedule is known upfront and courts can be picked with entry-level
    care (avoiding repeats, resting a team - see round_robin.py). Here we
    can only spread matches evenly by count, round by round.

    `pinned_courts` maps specific matches to a fixed court index (0 = the
    tournament's first court by name, 1 = its second, ...), overriding the
    even distribution for them - used to always put the final on the
    first court, the 3rd-place match on the second, and (see
    build_ranked_bracket) every still-unfinished plate-bracket match on
    the third, regardless of load. Does nothing if the tournament has no
    courts configured at all.

    Only touches `matches` - typically just the not-yet-finished ones
    (see recompute_bracket_courts), so an already-settled match sharing a
    court with them isn't renumbered: order_in_court for anything here
    picks up right after whatever's already queued on that same court.
    """
    courts = sorted(tournament.courts, key=lambda c: c.name)
    if not courts:
        return
    pinned_courts = pinned_courts or {}

    # greedily give each remaining match to whichever court currently has
    # the fewest matches so far (counting the pins), rather than a blind
    # round-robin, so a pinned court doesn't end up over its fair share
    load = {court.id: 0 for court in courts}
    for match, court_index in pinned_courts.items():
        court = courts[min(court_index, len(courts) - 1)]
        match.court_id = court.id
        load[court.id] += 1

    remaining = [m for m in matches if m not in pinned_courts]
    remaining.sort(key=lambda m: (m.round, m.slot))
    for match in remaining:
        court = min(courts, key=lambda c: load[c.id])
        match.court_id = court.id
        load[court.id] += 1

    # On a court shared between both brackets (in practice only the plate
    # bracket's own dedicated court, when the main bracket's load-balanced
    # overflow happens to land there too), every plate match is queued
    # ahead of any main-bracket one - so a court doesn't show a main-bracket
    # match as up next until the plate bracket ("malý pavouk") is done with
    # it - rather than just interleaving them by round/slot.
    touched_ids = {m.id for m in matches}
    for court in courts:
        already_queued = [
            m for m in tournament.matches
            if m.phase == Match.PHASE_BRACKET and m.court_id == court.id and m.id not in touched_ids
        ]
        start = max([m.order_in_court or 0 for m in already_queued], default=0)
        court_matches = sorted(
            (m for m in matches if m.court_id == court.id),
            key=lambda m: (0 if m.bracket_type == Match.BRACKET_PLATE else 1, m.round, m.slot),
        )
        for offset, match in enumerate(court_matches, start=1):
            match.order_in_court = start + offset


def _pinned_courts_for(tournament, bracket_type, all_matches):
    """The fixed court-index assignments (see _assign_bracket_courts) that
    always apply to one bracket_type's matches, whether it's being built
    fresh or recomputed later (see recompute_bracket_courts): the plate
    ("malý pavouk") bracket goes entirely to the third court; the main
    bracket's final goes to the first and, in fully ranked ("velký a malý
    pavouk") mode, its 3rd-place match to the second.
    """
    if bracket_type == Match.BRACKET_PLATE:
        return {match: 2 for match in all_matches}

    pinned_courts = {}
    if any(m.is_ranked for m in all_matches):
        final_match = next((m for m in all_matches if m.rank_range_low == 1 and m.is_placement_leaf), None)
        third_place_match = next((m for m in all_matches if m.rank_range_low == 3 and m.is_placement_leaf), None)
    else:
        final_match = next((m for m in all_matches if m.round == tournament.total_rounds_for(bracket_type)), None)
        third_place_match = None
    if final_match is not None:
        pinned_courts[final_match] = 0
    if third_place_match is not None:
        pinned_courts[third_place_match] = 1
    return pinned_courts


def recompute_bracket_courts(tournament):
    """Re-run the current court-pinning rules (_pinned_courts_for) against
    a bracket that was already built. Only touches matches that don't have
    a winner yet: a match that's already been played keeps the court it
    was actually played on (and its place in that court's queue) exactly
    as is - only entries, results and live scores are always left alone,
    regardless. Useful after courts were added/renamed, or after the
    pinning rules themselves changed, without having to rebuild the
    bracket from scratch and lose everything already played.

    In particular, once every one of the plate bracket's matches has a
    winner, nothing pins its dedicated court anymore: that court simply
    rejoins the ordinary load-balanced pool for whatever main-bracket
    matches are still unplayed, instead of sitting reserved and unused for
    a plate bracket that's already finished.

    Both brackets are assigned together in one pass (rather than one
    call per bracket_type) so that load-balancing accounts for both at
    once, and so that a court shared between them (see
    _assign_bracket_courts) gets one coherent play order instead of two
    independently-numbered ones.
    """
    unfinished = [
        m for m in tournament.matches if m.phase == Match.PHASE_BRACKET and m.winner_entry_id is None
    ]
    if not unfinished:
        return

    pinned_courts = {}
    for bracket_type in (Match.BRACKET_MAIN, Match.BRACKET_PLATE):
        bracket_matches = [m for m in unfinished if m.bracket_type == bracket_type]
        if bracket_matches:
            pinned_courts.update(_pinned_courts_for(tournament, bracket_type, bracket_matches))
    _assign_bracket_courts(tournament, unfinished, pinned_courts)


def build_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN):
    """Create all Match rows for one of a tournament's brackets, given
    entries ordered by seed (best first). A tournament can have this called
    twice - once for the main bracket, once for a plate/consolation one
    (see Tournament.plate_total_rounds) - each independently sized and
    numbered from round 1."""
    n = len(entries)
    if n < 2:
        raise ValueError("A bracket needs at least 2 entries")

    size = next_power_of_two(n)
    total_rounds = size.bit_length() - 1
    if bracket_type == Match.BRACKET_PLATE:
        tournament.plate_total_rounds = total_rounds
    else:
        tournament.total_rounds = total_rounds
    tournament.status = Tournament.STATUS_IN_PROGRESS

    seeding = generate_seeding(size)
    seed_to_entry = {i + 1: entries[i] for i in range(n)}
    bracket_slots = [seed_to_entry.get(seed) for seed in seeding]

    with db.session.no_autoflush:
        round1_matches = []
        for slot in range(size // 2):
            e1 = bracket_slots[2 * slot]
            e2 = bracket_slots[2 * slot + 1]
            match = Match(
                tournament=tournament,
                round=1,
                slot=slot,
                bracket_type=bracket_type,
                entry1_id=e1.id if e1 else None,
                entry2_id=e2.id if e2 else None,
                is_bye=(e1 is None) != (e2 is None),
            )
            round1_matches.append(match)
        db.session.add_all(round1_matches)

        later_matches = []
        for r in range(2, total_rounds + 1):
            count = size // (2 ** r)
            later_matches.extend(
                Match(tournament=tournament, round=r, slot=slot, bracket_type=bracket_type)
                for slot in range(count)
            )
        db.session.add_all(later_matches)

    db.session.flush()

    all_matches = round1_matches + later_matches
    pinned_courts = _pinned_courts_for(tournament, bracket_type, all_matches) if bracket_type == Match.BRACKET_MAIN else {}
    _assign_bracket_courts(tournament, all_matches, pinned_courts)

    for match in round1_matches:
        if match.is_bye:
            winner_entry_id = match.entry1_id or match.entry2_id
            advance_winner(tournament, match, winner_entry_id)


# Marks a bracket slot that will eventually hold a real entry once some
# not-yet-played match decides it - as opposed to plain `None`, which means
# the slot is *permanently* empty (padding beyond the real entry count,
# e.g. one side of a first-round bye) and will never be filled by anyone.
# The distinction matters once byes reach beyond round 1: a bracket sparse
# enough (say 5 entries in an 8-slot bracket) can leave a placement match
# with only one side ever able to be real - genuinely PENDING who that is,
# but never a second competitor - and that has to auto-resolve the moment
# the real side becomes known, exactly like an ordinary bye, rather than
# sit around waiting for a live score that can never come.
_PENDING = object()


def _build_ranked_tier(tournament, entries, bracket_type, round_number, rank_low, slot_counter):
    """Recursively build one "tier" of a fully ranked bracket: `entries` (a
    power-of-two-length list of TournamentEntry / None / _PENDING) get
    paired up into len(entries)/2 matches at `round_number`, each fighting
    over the placement range [rank_low, rank_low + len(entries) - 1].

    A pairing with one side permanently empty is a bye: it resolves
    immediately if the other side is already known, or is created anyway
    (marked is_bye) and left to auto-resolve later, once whatever match
    decides its one real side finishes (see advance_ranked_result). A
    pairing with two potentially-real sides is left for live scoring, and
    gets wired (via next_match_win_id/next_match_lose_id) to whichever
    match the winner/loser continues to next - the loser goes on to fight
    for a placement within the *worse* half of this tier's range instead
    of being simply eliminated.

    Once len(entries) == 2 this tier's single match (if any) directly
    decides both exact placements on its own - see Match.is_placement_leaf.
    Returns this tier's own matches (None for a pairing with no real
    entrants at all), so the caller can wire its own matches into them.
    """
    size = len(entries)
    matches = []
    winners = []
    losers = []

    for i in range(size // 2):
        a, b = entries[2 * i], entries[2 * i + 1]
        if a is None and b is None:
            matches.append(None)
            winners.append(None)
            losers.append(None)
            continue

        is_bye = (a is None) != (b is None)
        known_winner = None
        if is_bye:
            other = a if a is not None else b
            if other is not _PENDING:
                known_winner = other

        match = Match(
            tournament=tournament,
            phase=Match.PHASE_BRACKET,
            bracket_type=bracket_type,
            round=round_number,
            slot=next(slot_counter),
            entry1_id=a.id if (a is not None and a is not _PENDING) else None,
            entry2_id=b.id if (b is not None and b is not _PENDING) else None,
            is_bye=is_bye,
            rank_range_low=rank_low,
            rank_range_high=rank_low + size - 1,
        )
        db.session.add(match)
        matches.append(match)

        if known_winner is not None:
            match.winner_entry_id = known_winner.id
            winners.append(known_winner)
            losers.append(None)
        elif is_bye:
            # one side permanently empty, the other still pending - can't
            # resolve yet, but will the instant that pending side is known.
            winners.append(_PENDING)
            losers.append(None)
        else:
            winners.append(_PENDING)
            losers.append(_PENDING)

    db.session.flush()

    if size == 2:
        return matches

    next_round = round_number + 1
    winner_matches = _build_ranked_tier(tournament, winners, bracket_type, next_round, rank_low, slot_counter)
    loser_matches = _build_ranked_tier(
        tournament, losers, bracket_type, next_round, rank_low + size // 2, slot_counter
    )

    for i, match in enumerate(matches):
        if match is None:
            continue
        fills_entry1 = i % 2 == 0
        w_target = winner_matches[i // 2]
        if w_target is not None:
            match.next_match_win_id = w_target.id
            match.win_fills_entry1 = fills_entry1
        l_target = loser_matches[i // 2]
        if l_target is not None:
            match.next_match_lose_id = l_target.id
            match.lose_fills_entry1 = fills_entry1

    return matches


def build_ranked_bracket(tournament, entries, bracket_type=Match.BRACKET_MAIN, rank_offset=1):
    """Build a fully ranked bracket for `entries` (seeded, best first): every
    entrant ends up with an exact, distinct final placement from
    `rank_offset` to `rank_offset + len(entries) - 1`, not just a
    winner - see _build_ranked_tier for how. Used for the "velký a malý
    pavouk" mode instead of plain build_bracket.
    """
    n = len(entries)
    if n < 2:
        raise ValueError("A bracket needs at least 2 entries")

    size = next_power_of_two(n)
    total_rounds = size.bit_length() - 1
    if bracket_type == Match.BRACKET_PLATE:
        tournament.plate_total_rounds = total_rounds
    else:
        tournament.total_rounds = total_rounds
    tournament.status = Tournament.STATUS_IN_PROGRESS

    seeding = generate_seeding(size)
    seed_to_entry = {i + 1: entries[i] for i in range(n)}
    padded_entries = [seed_to_entry.get(seed) for seed in seeding]

    slot_counter = itertools.count()
    with db.session.no_autoflush:
        _build_ranked_tier(tournament, padded_entries, bracket_type, 1, rank_offset, slot_counter)

    db.session.flush()
    all_matches = [
        m for m in tournament.matches if m.phase == Match.PHASE_BRACKET and m.bracket_type == bracket_type
    ]
    pinned_courts = _pinned_courts_for(tournament, bracket_type, all_matches)
    _assign_bracket_courts(tournament, all_matches, pinned_courts)


def _fill_ranked_slot(tournament, target, entry_id, fills_entry1):
    """Fill one side of a downstream ranked-bracket match, then - if that
    was a structural bye (its other side permanently empty) whose one real
    side just became known - immediately auto-resolve it too, cascading
    further if that in turn completes another such bye."""
    if fills_entry1:
        target.entry1_id = entry_id
    else:
        target.entry2_id = entry_id

    if target.is_bye and target.winner_entry_id is None:
        known_entry_id = target.entry1_id if target.entry1_id is not None else target.entry2_id
        if known_entry_id is not None:
            advance_ranked_result(tournament, target, known_entry_id)


def advance_ranked_result(tournament, match, winner_entry_id):
    """Record the winner of a fully-ranked-bracket match and route both the
    winner and the loser on to whatever match they play next (unless this
    was already a placement leaf, in which case both are already exactly
    placed - see Match.is_placement_leaf)."""
    loser_entry_id = match.entry2_id if winner_entry_id == match.entry1_id else match.entry1_id
    match.winner_entry_id = winner_entry_id

    if match.next_match_win_id is not None:
        target = db.session.get(Match, match.next_match_win_id)
        _fill_ranked_slot(tournament, target, winner_entry_id, match.win_fills_entry1)

    if match.next_match_lose_id is not None:
        target = db.session.get(Match, match.next_match_lose_id)
        _fill_ranked_slot(tournament, target, loser_entry_id, match.lose_fills_entry1)


def retract_ranked_result(tournament, match):
    """Undo a previously recorded result in a fully ranked bracket,
    reverting propagation into both the winner's and the loser's next
    match. Raises ValueError if either of those already progressed."""
    if match.winner_entry_id is None:
        return

    win_target = db.session.get(Match, match.next_match_win_id) if match.next_match_win_id else None
    lose_target = db.session.get(Match, match.next_match_lose_id) if match.next_match_lose_id else None
    for target in (win_target, lose_target):
        if target is not None and (target.started or target.winner_entry_id is not None):
            raise ValueError("Výsledek už postoupil do zápasu, který začal nebo skončil.")

    if match.is_placement_leaf and tournament.status == Tournament.STATUS_COMPLETED:
        PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).delete()
        tournament.status = Tournament.STATUS_IN_PROGRESS

    if win_target is not None:
        if match.win_fills_entry1:
            win_target.entry1_id = None
        else:
            win_target.entry2_id = None
    if lose_target is not None:
        if match.lose_fills_entry1:
            lose_target.entry1_id = None
        else:
            lose_target.entry2_id = None

    match.winner_entry_id = None


def _bracket_is_ranked(tournament, bracket_type):
    """Whether this bracket_type's matches were built by build_ranked_bracket
    (every match carries a rank_range) rather than plain build_bracket -
    every match within one bracket_type is consistently one or the other,
    so checking any single one of them is representative."""
    for match in tournament.matches:
        if match.phase == Match.PHASE_BRACKET and match.bracket_type == bracket_type:
            return match.is_ranked
    return False


def _is_ranked_bracket_complete(tournament, bracket_type):
    for match in tournament.matches:
        if match.phase != Match.PHASE_BRACKET or match.bracket_type != bracket_type:
            continue
        if match.is_placement_leaf and match.winner_entry_id is None:
            return False
    return True


def _ranked_placements(tournament, bracket_type):
    """entry_id -> exact final placement number, read off every finished
    placement-leaf match of this bracket."""
    placements = {}
    for match in tournament.matches:
        if match.phase != Match.PHASE_BRACKET or match.bracket_type != bracket_type:
            continue
        if not match.is_placement_leaf or match.winner_entry_id is None:
            continue
        placements[match.winner_entry_id] = match.rank_range_low
        if match.loser_entry_id is not None:
            placements[match.loser_entry_id] = match.rank_range_high
    return placements


def bracket_render_groups(tournament, bracket_type):
    """Partition a fully ranked bracket_type's matches into displayable
    "groups" for a classic bracket-tree diagram (see monitor_bracket.html):
    one nested win/lose tree per distinct rank_range_low, e.g. for an
    8-entry main draw - the round1/semis/final chain (all sharing
    rank_range_low=1), the 3rd-place match on its own (rank_range_low=3),
    and the 5th/7th-place mini-bracket (rank_range_low=5) as a separate
    small tree.

    Every match's *own* two rank_range_low siblings are exactly the two
    matches whose winner/loser feeds it (found via next_match_win_id /
    next_match_lose_id) - a match reached from a *different*
    rank_range_low (e.g. the semifinals feeding the 3rd-place match via
    their losers) is deliberately left un-recursed-into: those semifinals
    are already being drawn as part of the rank_range_low=1 tree, so this
    is what keeps a diagram from drawing the same match box twice.

    Returns a list of {"rank_range_low": int, "node": node} dicts sorted
    by rank_range_low ascending (index 0 is the bracket's own headline
    tree - "Velké/Malé finále"). Each node is {"match": Match, "children":
    [node, ...]} with 0 or 2 children.
    """
    matches = [
        m for m in tournament.matches
        if m.phase == Match.PHASE_BRACKET and m.bracket_type == bracket_type and m.is_ranked
    ]

    feeders_of = {}
    for m in matches:
        for target_id in (m.next_match_win_id, m.next_match_lose_id):
            if target_id is not None:
                feeders_of.setdefault(target_id, []).append(m)
    for feeders in feeders_of.values():
        feeders.sort(key=lambda m: m.slot)

    def build_node(match):
        children = [
            build_node(feeder) for feeder in feeders_of.get(match.id, [])
            if feeder.rank_range_low == match.rank_range_low
        ]
        return {"match": match, "children": children}

    by_low = {}
    for m in matches:
        by_low.setdefault(m.rank_range_low, []).append(m)

    groups = []
    for low, group_matches in by_low.items():
        root = max(group_matches, key=lambda m: m.round)
        groups.append({"rank_range_low": low, "node": build_node(root)})

    groups.sort(key=lambda g: g["rank_range_low"])
    return groups


def points_for_rank(rank):
    return max(RANK_POINTS_START - (rank - 1) * RANK_POINTS_STEP, RANK_POINTS_FLOOR)


def ordinal_placement_name(rank):
    return f"{rank}. místo"


def _get_match(tournament, round_number, slot, bracket_type):
    for match in tournament.matches:
        if match.round == round_number and match.slot == slot and match.bracket_type == bracket_type:
            return match
    return None


def get_match(tournament, round_number, slot, bracket_type=Match.BRACKET_MAIN):
    """Public lookup of a bracket match by (round, slot) within one bracket, used by the scoring engine."""
    return _get_match(tournament, round_number, slot, bracket_type)


def advance_winner(tournament, match, winner_entry_id):
    """Record the winner of `match` and, unless it's the final of its own
    bracket, seed them into the next round of that same bracket."""
    match.winner_entry_id = winner_entry_id

    if match.round == tournament.total_rounds_for(match.bracket_type):
        return

    next_match = _get_match(tournament, match.round + 1, match.slot // 2, match.bracket_type)
    if next_match is None:
        return

    if match.slot % 2 == 0:
        next_match.entry1_id = winner_entry_id
    else:
        next_match.entry2_id = winner_entry_id


def retract_winner(tournament, match):
    """Undo a previously recorded bracket winner, reverting any propagation
    into the next round (of the same bracket) and any tournament completion
    it caused.

    Raises ValueError if the next match already progressed (started or has
    its own winner), since retracting would silently corrupt its state.
    """
    if match.winner_entry_id is None:
        return

    if match.round == tournament.total_rounds_for(match.bracket_type):
        if tournament.status == Tournament.STATUS_COMPLETED:
            PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).delete()
            tournament.status = Tournament.STATUS_IN_PROGRESS
    else:
        next_match = _get_match(tournament, match.round + 1, match.slot // 2, match.bracket_type)
        if next_match is not None:
            if next_match.started or next_match.winner_entry_id is not None:
                raise ValueError("Vítěz už postoupil do zápasu, který začal nebo skončil.")
            if match.slot % 2 == 0:
                next_match.entry1_id = None
            else:
                next_match.entry2_id = None

    match.winner_entry_id = None


def is_tournament_complete(tournament):
    """True once every match that decides a final placement has a winner:
    for a plain single bracket, just its final; for a fully ranked one
    (see build_ranked_bracket) - always the case for a "velký a malý
    pavouk" tournament - every placement-leaf match, and of both brackets
    too if there's a plate one, since finishing the tournament computes
    rankings/points from both at once."""
    if _bracket_is_ranked(tournament, Match.BRACKET_MAIN):
        if not _is_ranked_bracket_complete(tournament, Match.BRACKET_MAIN):
            return False
        if tournament.has_plate_bracket and not _is_ranked_bracket_complete(tournament, Match.BRACKET_PLATE):
            return False
        return True

    main_final = _get_match(tournament, tournament.total_rounds, 0, Match.BRACKET_MAIN)
    return main_final is not None and main_final.winner_entry_id is not None


def _determine_placements(tournament, bracket_type, total_rounds):
    champion_entry_id = None
    exit_round = {}  # entry_id -> round number in which they were eliminated

    for match in tournament.matches:
        if match.phase != Match.PHASE_BRACKET or match.bracket_type != bracket_type:
            continue
        if match.winner_entry_id is None or match.loser_entry_id is None:
            if match.round == total_rounds and match.winner_entry_id is not None:
                champion_entry_id = match.winner_entry_id
            continue
        if match.round == total_rounds:
            champion_entry_id = match.winner_entry_id
        exit_round[match.loser_entry_id] = match.round

    return champion_entry_id, exit_round


def points_for_rounds_before_final(rounds_before_final):
    return POINTS_BY_ROUNDS_BEFORE_FINAL.get(rounds_before_final, DEFAULT_EARLY_ROUND_POINTS)


def placement_name(rounds_before_final):
    return PLACEMENT_NAMES.get(rounds_before_final, DEFAULT_PLACEMENT_NAME)


def _result_rows_for_entry(tournament, entry, placement, points):
    """A team entry credits the placement/points to every player on the team."""
    rows = [PlayerTournamentResult(
        tournament_id=tournament.id,
        player_id=entry.player_id,
        partner_id=entry.partner_id,
        placement=placement,
        points=points,
    )]
    if entry.partner_id:
        rows.append(PlayerTournamentResult(
            tournament_id=tournament.id,
            player_id=entry.partner_id,
            partner_id=entry.player_id,
            placement=placement,
            points=points,
        ))
    return rows


def _placement_results_for_bracket(tournament, entries_by_id, total_rounds):
    champion_entry_id, exit_round = _determine_placements(tournament, Match.BRACKET_MAIN, total_rounds)

    results = []
    if champion_entry_id is not None:
        champion_entry = entries_by_id[champion_entry_id]
        results.extend(_result_rows_for_entry(tournament, champion_entry, CHAMPION_PLACEMENT, CHAMPION_POINTS))

    for entry_id, lost_round in exit_round.items():
        entry = entries_by_id[entry_id]
        rounds_before_final = total_rounds - lost_round
        placement = placement_name(rounds_before_final)
        points = points_for_rounds_before_final(rounds_before_final)
        results.extend(_result_rows_for_entry(tournament, entry, placement, points))

    return results


def _ranked_result_rows(tournament, entries_by_id, placements):
    results = []
    for entry_id, rank in placements.items():
        entry = entries_by_id[entry_id]
        results.extend(
            _result_rows_for_entry(tournament, entry, ordinal_placement_name(rank), points_for_rank(rank))
        )
    return results


def finalize_tournament(tournament):
    """Compute placements/points for every entrant once every match that
    decides one has a winner (see is_tournament_complete)."""
    entries_by_id = {entry.id: entry for entry in tournament.entries}

    PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).delete()

    if _bracket_is_ranked(tournament, Match.BRACKET_MAIN):
        placements = _ranked_placements(tournament, Match.BRACKET_MAIN)
        if tournament.has_plate_bracket:
            placements.update(_ranked_placements(tournament, Match.BRACKET_PLATE))
        results = _ranked_result_rows(tournament, entries_by_id, placements)
    else:
        results = _placement_results_for_bracket(tournament, entries_by_id, tournament.total_rounds)

    db.session.add_all(results)
    tournament.status = Tournament.STATUS_COMPLETED
