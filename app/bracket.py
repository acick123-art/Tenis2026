"""Single-elimination bracket generation, winner propagation and scoring."""

from app.extensions import db
from app.models import Match, PlayerTournamentResult, Tournament

CHAMPION_POINTS = 100
CHAMPION_PLACEMENT = "Champion"

# Keyed by "rounds before the final" a losing player was eliminated in:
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


def build_bracket(tournament, players):
    """Create all Match rows for a tournament given players ordered by seed (best first)."""
    n = len(players)
    if n < 2:
        raise ValueError("A bracket needs at least 2 players")

    size = next_power_of_two(n)
    total_rounds = size.bit_length() - 1
    tournament.total_rounds = total_rounds
    tournament.status = Tournament.STATUS_IN_PROGRESS

    seeding = generate_seeding(size)
    seed_to_player = {i + 1: players[i] for i in range(n)}
    bracket_slots = [seed_to_player.get(seed) for seed in seeding]

    with db.session.no_autoflush:
        round1_matches = []
        for slot in range(size // 2):
            p1 = bracket_slots[2 * slot]
            p2 = bracket_slots[2 * slot + 1]
            match = Match(
                tournament=tournament,
                round=1,
                slot=slot,
                player1_id=p1.id if p1 else None,
                player2_id=p2.id if p2 else None,
                is_bye=(p1 is None) != (p2 is None),
            )
            round1_matches.append(match)
        db.session.add_all(round1_matches)

        for r in range(2, total_rounds + 1):
            count = size // (2 ** r)
            db.session.add_all(Match(tournament=tournament, round=r, slot=slot) for slot in range(count))

    db.session.flush()

    for match in round1_matches:
        if match.is_bye:
            winner_id = match.player1_id or match.player2_id
            advance_winner(tournament, match, winner_id)


def _get_match(tournament, round_number, slot):
    for match in tournament.matches:
        if match.round == round_number and match.slot == slot:
            return match
    return None


def advance_winner(tournament, match, winner_id):
    """Record the winner of `match` and, unless it's the final, seed them into the next round."""
    match.winner_id = winner_id

    if match.round == tournament.total_rounds:
        return

    next_match = _get_match(tournament, match.round + 1, match.slot // 2)
    if next_match is None:
        return

    if match.slot % 2 == 0:
        next_match.player1_id = winner_id
    else:
        next_match.player2_id = winner_id


def is_tournament_complete(tournament):
    final = _get_match(tournament, tournament.total_rounds, 0)
    return final is not None and final.winner_id is not None


def _determine_placements(tournament):
    total_rounds = tournament.total_rounds
    champion_id = None
    exit_round = {}  # player_id -> round number in which they were eliminated

    for match in tournament.matches:
        if match.winner_id is None or match.loser_id is None:
            if match.round == tournament.total_rounds and match.winner_id is not None:
                champion_id = match.winner_id
            continue
        if match.round == total_rounds:
            champion_id = match.winner_id
        exit_round[match.loser_id] = match.round

    return champion_id, exit_round


def points_for_rounds_before_final(rounds_before_final):
    return POINTS_BY_ROUNDS_BEFORE_FINAL.get(rounds_before_final, DEFAULT_EARLY_ROUND_POINTS)


def placement_name(rounds_before_final):
    return PLACEMENT_NAMES.get(rounds_before_final, DEFAULT_PLACEMENT_NAME)


def finalize_tournament(tournament):
    """Compute placements/points for every entrant once the final has a winner."""
    champion_id, exit_round = _determine_placements(tournament)
    total_rounds = tournament.total_rounds

    PlayerTournamentResult.query.filter_by(tournament_id=tournament.id).delete()

    results = []
    if champion_id is not None:
        results.append(PlayerTournamentResult(
            tournament_id=tournament.id,
            player_id=champion_id,
            placement=CHAMPION_PLACEMENT,
            points=CHAMPION_POINTS,
        ))

    for player_id, lost_round in exit_round.items():
        rounds_before_final = total_rounds - lost_round
        results.append(PlayerTournamentResult(
            tournament_id=tournament.id,
            player_id=player_id,
            placement=placement_name(rounds_before_final),
            points=points_for_rounds_before_final(rounds_before_final),
        ))

    db.session.add_all(results)
    tournament.status = Tournament.STATUS_COMPLETED
