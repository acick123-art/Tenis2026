from datetime import date, datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db


class User(UserMixin, db.Model):
    __tablename__ = "users"

    ROLE_ADMIN = "admin"
    ROLE_EDITOR = "editor"
    ROLE_REFEREE = "rozhodci"
    ROLES = (ROLE_ADMIN, ROLE_EDITOR, ROLE_REFEREE)
    ROLE_LABELS = {
        ROLE_ADMIN: "Administrátor",
        ROLE_EDITOR: "Editor",
        ROLE_REFEREE: "Rozhodčí",
    }

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    first_name = db.Column(db.String(120), nullable=False, default="")
    last_name = db.Column(db.String(120), nullable=False, default="")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip() or self.username

    @property
    def role_label(self):
        return self.ROLE_LABELS.get(self.role, self.role)

    @property
    def is_admin(self):
        return self.role == self.ROLE_ADMIN

    @property
    def is_editor(self):
        return self.role == self.ROLE_EDITOR

    @property
    def is_referee(self):
        return self.role == self.ROLE_REFEREE

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"


class Player(db.Model):
    __tablename__ = "players"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=True)
    created_at = db.Column(db.Date, default=date.today, nullable=False)

    results = db.relationship(
        "PlayerTournamentResult",
        back_populates="player",
        cascade="all, delete-orphan",
        foreign_keys="PlayerTournamentResult.player_id",
    )

    @property
    def total_points(self):
        return sum(result.points for result in self.results)

    def __repr__(self):
        return f"<Player {self.name}>"


class Tournament(db.Model):
    __tablename__ = "tournaments"

    STATUS_DRAFT = "draft"
    STATUS_GROUP_STAGE = "group_stage"
    STATUS_IN_PROGRESS = "in_progress"
    STATUS_COMPLETED = "completed"

    FORMAT_SINGLES = "singles"
    FORMAT_DOUBLES = "doubles"
    FORMATS = (FORMAT_SINGLES, FORMAT_DOUBLES)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    event_date = db.Column(db.Date, default=date.today, nullable=False)
    status = db.Column(db.String(20), default=STATUS_DRAFT, nullable=False)
    format = db.Column(db.String(20), default=FORMAT_SINGLES, nullable=False)
    total_rounds = db.Column(db.Integer, nullable=True)

    # Group (round-robin) stage configuration - both nullable: a tournament
    # can skip the group stage entirely and go straight to the bracket.
    num_groups = db.Column(db.Integer, nullable=True)
    advance_per_group = db.Column(db.Integer, nullable=True, default=2)

    # Set only when the group-stage qualifiers were split into two brackets:
    # the top finishers into the main ("velký") bracket (sized by
    # `total_rounds`, same as a tournament with a single bracket) and the
    # rest into a second, independent "plate"/consolation ("malý") bracket
    # sized by this field. None means there's no plate bracket at all.
    plate_total_rounds = db.Column(db.Integer, nullable=True)

    # Scoring rules for live match scoring (a simplified "race to N points"
    # format, not full tennis games/sets with 15-30-40-advantage).
    points_to_win = db.Column(db.Integer, nullable=False, default=6)
    win_margin = db.Column(db.Integer, nullable=False, default=2)
    tiebreak_enabled = db.Column(db.Boolean, nullable=False, default=True)
    best_of_sets = db.Column(db.Integer, nullable=False, default=1)

    # Public monitor: the group-stage screen can show the ranked standings
    # table, a classic head-to-head grid (rows/cols = teams, cell = their
    # result), or both - flipping back and forth between them unattended on
    # a fixed timer. Showing only one of the two skips the flipping
    # entirely and just displays that one screen statically.
    monitor_show_standings = db.Column(db.Boolean, nullable=False, default=True)
    monitor_show_crosstable = db.Column(db.Boolean, nullable=False, default=False)
    monitor_standings_seconds = db.Column(db.Integer, nullable=False, default=8)
    monitor_crosstable_seconds = db.Column(db.Integer, nullable=False, default=8)

    # Once a bracket exists, the group-stage views above can keep rotating
    # alongside it (their tables/results don't disappear - see
    # tournaments.bracket.html) - this third toggle adds the bracket
    # itself as a rotation candidate on the monitor.
    monitor_show_bracket = db.Column(db.Boolean, nullable=False, default=True)
    monitor_bracket_seconds = db.Column(db.Integer, nullable=False, default=8)

    # A fourth rotation candidate: the final placement table, only ever
    # non-empty once the tournament is actually finished (see
    # PlayerTournamentResult / finalize_tournament in app.bracket).
    monitor_show_results = db.Column(db.Boolean, nullable=False, default=True)
    monitor_results_seconds = db.Column(db.Integer, nullable=False, default=8)

    # A fifth rotation candidate: the group-stage schedule broken down by
    # court (same matches as tournaments/_groups_summary.html's "Rozpis
    # podle kurtů" card), read-only and with finished matches struck
    # through - unlike that admin page, nobody watching the monitor can
    # click a "Skórovat" link.
    monitor_show_schedule = db.Column(db.Boolean, nullable=False, default=False)
    monitor_schedule_seconds = db.Column(db.Integer, nullable=False, default=8)

    entries = db.relationship(
        "TournamentEntry", back_populates="tournament", cascade="all, delete-orphan",
        order_by="TournamentEntry.seed",
    )
    matches = db.relationship(
        "Match", back_populates="tournament", cascade="all, delete-orphan",
        order_by="Match.round, Match.slot",
    )
    results = db.relationship(
        "PlayerTournamentResult", back_populates="tournament", cascade="all, delete-orphan",
    )
    groups = db.relationship(
        "Group", back_populates="tournament", cascade="all, delete-orphan",
        order_by="Group.name",
    )
    courts = db.relationship(
        "Court", back_populates="tournament", cascade="all, delete-orphan",
        order_by="Court.name",
    )
    referee_assignments = db.relationship(
        "TournamentReferee", back_populates="tournament", cascade="all, delete-orphan",
    )

    @property
    def is_doubles(self):
        return self.format == self.FORMAT_DOUBLES

    @property
    def has_group_stage(self):
        return bool(self.groups)

    @property
    def has_plate_bracket(self):
        return bool(self.plate_total_rounds)

    def total_rounds_for(self, bracket_type):
        """How many rounds the given bracket ("main" or "plate") has. Each
        bracket is sized independently since a plate draw usually has far
        fewer entries than the main one."""
        if bracket_type == Match.BRACKET_PLATE:
            return self.plate_total_rounds
        return self.total_rounds

    def matches_in_round(self, round_number, bracket_type=None):
        if bracket_type is None:
            return [m for m in self.matches if m.round == round_number]
        return [m for m in self.matches if m.round == round_number and m.bracket_type == bracket_type]

    def can_be_scored_by(self, user):
        """Admins/editors can score any tournament; a referee only the
        ones they've been explicitly assigned to via TournamentReferee."""
        if not user.is_authenticated:
            return False
        if user.role in (User.ROLE_ADMIN, User.ROLE_EDITOR):
            return True
        if user.role == User.ROLE_REFEREE:
            return any(a.user_id == user.id for a in self.referee_assignments)
        return False

    def __repr__(self):
        return f"<Tournament {self.name}>"


class TournamentReferee(db.Model):
    """Assigns a user with the 'rozhodci' role to a tournament. A referee
    can only score matches for tournaments they're assigned to this way -
    admins and editors aren't scoped by this at all (see
    Tournament.can_be_scored_by)."""

    __tablename__ = "tournament_referees"

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    tournament = db.relationship("Tournament", back_populates="referee_assignments")
    user = db.relationship("User")

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "user_id", name="uq_tournament_referee"),
    )


class Group(db.Model):
    """A round-robin group ('skupina') within a tournament's group stage."""

    __tablename__ = "groups"

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)

    tournament = db.relationship("Tournament", back_populates="groups")
    entries = db.relationship("TournamentEntry", back_populates="group")

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "name", name="uq_group_name"),
    )

    def __repr__(self):
        return f"<Group {self.name}>"


class Court(db.Model):
    """A physical court ('kurt') that matches of a tournament are played on."""

    __tablename__ = "courts"

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)

    tournament = db.relationship("Tournament", back_populates="courts")

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "name", name="uq_court_name"),
    )

    def __repr__(self):
        return f"<Court {self.name}>"


class TournamentEntry(db.Model):
    """A single competitor in a tournament's bracket: one player (singles)
    or a pair of players forming a team (doubles)."""

    __tablename__ = "tournament_entries"

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    player_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=False)
    partner_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=True)
    seed = db.Column(db.Integer, nullable=False)
    group_id = db.Column(db.Integer, db.ForeignKey("groups.id"), nullable=True)
    team_name = db.Column(db.String(120), nullable=True)

    tournament = db.relationship("Tournament", back_populates="entries")
    player = db.relationship("Player", foreign_keys=[player_id])
    partner = db.relationship("Player", foreign_keys=[partner_id])
    group = db.relationship("Group", back_populates="entries")

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "player_id", name="uq_entry_player"),
    )

    @property
    def player_ids(self):
        ids = [self.player_id]
        if self.partner_id:
            ids.append(self.partner_id)
        return ids

    @property
    def players_label(self):
        if self.partner:
            return f"{self.player.name} / {self.partner.name}"
        return self.player.name

    @property
    def display_name(self):
        if self.team_name:
            return f"{self.team_name} ({self.players_label})"
        return self.players_label

    @property
    def short_label(self):
        """Team name if one was set, else the player names - without
        combining both like `display_name` does. Used where space is
        tight (e.g. the crosstable grid) and showing both would clutter.
        """
        return self.team_name or self.players_label


class Match(db.Model):
    __tablename__ = "matches"

    PHASE_GROUP = "group"
    PHASE_BRACKET = "bracket"

    # Which of a tournament's (up to two) elimination brackets a bracket-phase
    # match belongs to. Meaningless for group-phase matches, which just carry
    # the default. See Tournament.plate_total_rounds for how a plate bracket
    # comes to exist at all.
    BRACKET_MAIN = "main"
    BRACKET_PLATE = "plate"
    BRACKET_LABELS = {BRACKET_MAIN: "Velký pavouk", BRACKET_PLATE: "Malý pavouk"}

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    phase = db.Column(db.String(20), nullable=False, default=PHASE_BRACKET)
    bracket_type = db.Column(db.String(20), nullable=False, default=BRACKET_MAIN)

    # Bracket-phase addressing: round 1 = first round, total_rounds = final;
    # slot = position within the round (0-indexed). Round/slot are only
    # unique together within one bracket_type, since the main and plate
    # brackets are numbered independently.
    # Group-phase: round = round-robin round number within the group; slot unused.
    round = db.Column(db.Integer, nullable=False)
    slot = db.Column(db.Integer, nullable=True)

    group_id = db.Column(db.Integer, db.ForeignKey("groups.id"), nullable=True)
    court_id = db.Column(db.Integer, db.ForeignKey("courts.id"), nullable=True)
    order_in_court = db.Column(db.Integer, nullable=True)  # play sequence on that court

    entry1_id = db.Column(db.Integer, db.ForeignKey("tournament_entries.id"), nullable=True)
    entry2_id = db.Column(db.Integer, db.ForeignKey("tournament_entries.id"), nullable=True)
    winner_entry_id = db.Column(db.Integer, db.ForeignKey("tournament_entries.id"), nullable=True)
    score = db.Column(db.String(120), nullable=True)
    is_bye = db.Column(db.Boolean, default=False, nullable=False)
    started = db.Column(db.Boolean, default=False, nullable=False)

    # Only used by a "fully ranked" bracket (see build_ranked_bracket): the
    # range of final tournament placements this match's two sides are
    # fighting over. A "leaf" match (rank_range_high - rank_range_low == 1)
    # settles both sides' exact placement outright; any other match just
    # routes its winner/loser on to further matches within their own,
    # narrowing placement range. Plain single-elimination matches (no
    # placement bracket) leave both of these null.
    rank_range_low = db.Column(db.Integer, nullable=True)
    rank_range_high = db.Column(db.Integer, nullable=True)

    # Where this match's winner/loser go next in a ranked bracket - unlike
    # plain single elimination, the LOSER also keeps playing (for a worse
    # placement) instead of being simply eliminated. *_fills_entry1 records
    # which side of that next match this result fills in, so undoing a
    # result can clear the exact right slot again.
    next_match_win_id = db.Column(db.Integer, db.ForeignKey("matches.id"), nullable=True)
    next_match_lose_id = db.Column(db.Integer, db.ForeignKey("matches.id"), nullable=True)
    win_fills_entry1 = db.Column(db.Boolean, nullable=True)
    lose_fills_entry1 = db.Column(db.Boolean, nullable=True)

    tournament = db.relationship("Tournament", back_populates="matches")
    group = db.relationship("Group")
    court = db.relationship("Court")
    entry1 = db.relationship("TournamentEntry", foreign_keys=[entry1_id])
    entry2 = db.relationship("TournamentEntry", foreign_keys=[entry2_id])
    winner = db.relationship("TournamentEntry", foreign_keys=[winner_entry_id])
    sets = db.relationship(
        "MatchSet", back_populates="match", cascade="all, delete-orphan",
        order_by="MatchSet.set_number",
    )
    points = db.relationship(
        "Point", back_populates="match", cascade="all, delete-orphan",
        order_by="Point.id",
    )

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "round", "slot", "bracket_type", name="uq_match_position"),
    )

    @property
    def is_ready(self):
        return self.entry1_id is not None and self.entry2_id is not None and self.winner_entry_id is None

    @property
    def is_finished(self):
        return self.winner_entry_id is not None

    @property
    def live_score(self):
        """(entry1_points, entry2_points) for the set currently being played,
        or None if this match isn't live right now (not started yet, or
        already finished) - for read-only display (monitor/bracket pages)
        of a match's in-progress score, not for scoring logic itself."""
        if not self.started or self.is_finished:
            return None
        set_number = len(self.sets) + 1
        entry1_points = sum(1 for p in self.points if p.set_number == set_number and p.entry_id == self.entry1_id)
        entry2_points = sum(1 for p in self.points if p.set_number == set_number and p.entry_id == self.entry2_id)
        return entry1_points, entry2_points

    @property
    def is_ranked(self):
        """True for a match that's part of a fully ranked (placement) bracket."""
        return self.rank_range_low is not None

    @property
    def is_placement_leaf(self):
        """True if this match directly decides both sides' exact final
        placement (winner = rank_range_low, loser = rank_range_high),
        as opposed to just routing the winner/loser on to further matches."""
        return self.is_ranked and self.rank_range_high - self.rank_range_low == 1

    @property
    def rank_label(self):
        """Human-readable Czech label for what a fully ranked bracket match
        is being played for - None outside that mode (see is_ranked)."""
        if not self.is_ranked:
            return None
        if self.is_placement_leaf:
            if self.rank_range_low == 1:
                return "Finále"
            return f"O {self.rank_range_low}. místo"
        return f"O umístění {self.rank_range_low}.–{self.rank_range_high}."

    @property
    def loser_entry_id(self):
        if self.winner_entry_id is None:
            return None
        if self.winner_entry_id == self.entry1_id:
            return self.entry2_id
        return self.entry1_id


class MatchSet(db.Model):
    """A finalized set's result within a Match (supports best-of-N sets)."""

    __tablename__ = "match_sets"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.Integer, db.ForeignKey("matches.id"), nullable=False)
    set_number = db.Column(db.Integer, nullable=False)
    entry1_points = db.Column(db.Integer, nullable=False)
    entry2_points = db.Column(db.Integer, nullable=False)
    winner_entry_id = db.Column(db.Integer, db.ForeignKey("tournament_entries.id"), nullable=False)

    match = db.relationship("Match", back_populates="sets")
    winner = db.relationship("TournamentEntry")

    __table_args__ = (
        db.UniqueConstraint("match_id", "set_number", name="uq_matchset_number"),
    )


class Point(db.Model):
    """A single point scored, part of the live/in-progress set of a Match.

    Kept as an append-only log (rather than just incrementing a counter) so
    the referee can undo the last point unambiguously, even across a set
    boundary.
    """

    __tablename__ = "points"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.Integer, db.ForeignKey("matches.id"), nullable=False)
    set_number = db.Column(db.Integer, nullable=False)
    entry_id = db.Column(db.Integer, db.ForeignKey("tournament_entries.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    match = db.relationship("Match", back_populates="points")
    entry = db.relationship("TournamentEntry")


class PlayerTournamentResult(db.Model):
    __tablename__ = "player_tournament_results"

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    player_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=False)
    partner_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=True)
    placement = db.Column(db.String(50), nullable=False)  # e.g. "Champion", "Runner-up", "Semifinalist"
    points = db.Column(db.Integer, nullable=False)

    tournament = db.relationship("Tournament", back_populates="results")
    player = db.relationship("Player", back_populates="results", foreign_keys=[player_id])
    partner = db.relationship("Player", foreign_keys=[partner_id])

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "player_id", name="uq_result_player"),
    )
