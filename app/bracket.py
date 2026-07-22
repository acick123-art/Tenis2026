"""Single-elimination bracket generation, winner propagation and scoring.

The bracket operates on TournamentEntry rows ("competitors") rather than
Player rows directly, since a competitor is a single player in a singles
tournament but a two-player team in a doubles tournament.
"""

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


def build_bracket(tournament, entries):
    """Create all Match rows for a tournament given entries ordered by seed (best first)."""
    n = len(entries)
    if n < 2:
        raise ValueError("A bracket needs at least 2 entries")

    size = next_power_of_two(n)
    total_rounds = size.bit_length() - 1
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
                entry1_id=e1.id if e1 else None,
                entry2_id=e2.id if e2 else None,
                is_bye=(e1 is None) != (e2 is None),
            )
            round1_matches.append(match)
        db.session.add_all(round1_matches)

        for r in range(2, total_rounds + 1):
            count = size // (2 ** r)
            db.session.add_all(Match(tournament=tournament, round=r, slot=slot) for slot in range(count))

    db.session.flush()

    for match in round1_matches:
        if match.is_bye:
            winner_entry_id = match.entry1_id or match.entry2_id
            advance_winner(tournament, match, winner_entry_id)


def _get_match(tournament, round_number, slot):
    for match in tournament.matches:
        if match.round == round_number and match.slot == slot:
            return match
    return None


def get_match(tournament, round_number, slot):
    """Public lookup of a bracket match by (round, slot), used by the scoring engine."""
    return _get_match(tournament, round_number, slot)


def advance_winner(tournament, match, winner_entry_id):
    """Record the winner of `match` and, unless it's the final, seed them into the next round."""
    match.winner_entry_id = winner_entry_id

    if match.round == tournament.total_rounds:
        return

    next_match = _get_match(tournament, match.round + 1, match.slot // 2)
    if next_match is None:
        return

    if match.slot % 2 == 0:
        next_match.entry1_id = winner_entry_id
    else:
        next_match.entry2_id = winner_entry_id


def retract_winner(tournament, match):
    """Undo a previously recorded bracket winner, reverting any propagation
    into the next round and any tournament completion it caused.

    Raises ValueError if the next match already progressed (started or has
    its own winner), since retracting would silently corrupt its state.
    """
    if match.winner_entry_id is None:
        return

    if match.round == tournament.total_rounds:
        if tournament.status == Tournament.STATUS_COMPLETED:
            PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).delete()
            tournament.status = Tournament.STATUS_IN_PROGRESS
    else:
        next_match = _get_match(tournament, match.round + 1, match.slot // 2)
        if next_match is not None:
            if next_match.started or next_match.winner_entry_id is not None:
                raise ValueError("Vítěz už postoupil do zápasu, který začal nebo skončil.")
            if match.slot % 2 == 0:
                next_match.entry1_id = None
            else:
                next_match.entry2_id = None

    match.winner_entry_id = None


def is_tournament_complete(tournament):
    final = _get_match(tournament, tournament.total_rounds, 0)
    return final is not None and final.winner_entry_id is not None


def _determine_placements(tournament):
    total_rounds = tournament.total_rounds
    champion_entry_id = None
    exit_round = {}  # entry_id -> round number in which they were eliminated

    for match in tournament.matches:
        if match.winner_entry_id is None or match.loser_entry_id is None:
            if match.round == tournament.total_rounds and match.winner_entry_id is not None:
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


def finalize_tournament(tournament):
    """Compute placements/points for every entrant once the final has a winner."""
    champion_entry_id, exit_round = _determine_placements(tournament)
    total_rounds = tournament.total_rounds
    entries_by_id = {entry.id: entry for entry in tournament.entries}

    PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).delete()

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

    db.session.add_all(results)
    tournament.status = Tournament.STATUS_COMPLETED
