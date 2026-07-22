from datetime import date

from app.extensions import db


class Player(db.Model):
    __tablename__ = "players"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=True)
    created_at = db.Column(db.Date, default=date.today, nullable=False)

    results = db.relationship(
        "PlayerTournamentResult", back_populates="player", cascade="all, delete-orphan"
    )

    @property
    def total_points(self):
        return sum(result.points for result in self.results)

    def __repr__(self):
        return f"<Player {self.name}>"


class Tournament(db.Model):
    __tablename__ = "tournaments"

    STATUS_DRAFT = "draft"
    STATUS_IN_PROGRESS = "in_progress"
    STATUS_COMPLETED = "completed"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    event_date = db.Column(db.Date, default=date.today, nullable=False)
    status = db.Column(db.String(20), default=STATUS_DRAFT, nullable=False)
    total_rounds = db.Column(db.Integer, nullable=True)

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

    def matches_in_round(self, round_number):
        return [m for m in self.matches if m.round == round_number]

    def __repr__(self):
        return f"<Tournament {self.name}>"


class TournamentEntry(db.Model):
    __tablename__ = "tournament_entries"

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    player_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=False)
    seed = db.Column(db.Integer, nullable=False)

    tournament = db.relationship("Tournament", back_populates="entries")
    player = db.relationship("Player")

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "player_id", name="uq_entry_player"),
    )


class Match(db.Model):
    __tablename__ = "matches"

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    round = db.Column(db.Integer, nullable=False)  # 1 = first round, total_rounds = final
    slot = db.Column(db.Integer, nullable=False)  # position within the round, 0-indexed

    player1_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=True)
    player2_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=True)
    winner_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=True)
    score = db.Column(db.String(120), nullable=True)
    is_bye = db.Column(db.Boolean, default=False, nullable=False)

    tournament = db.relationship("Tournament", back_populates="matches")
    player1 = db.relationship("Player", foreign_keys=[player1_id])
    player2 = db.relationship("Player", foreign_keys=[player2_id])
    winner = db.relationship("Player", foreign_keys=[winner_id])

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "round", "slot", name="uq_match_position"),
    )

    @property
    def is_ready(self):
        return self.player1_id is not None and self.player2_id is not None and self.winner_id is None

    @property
    def loser_id(self):
        if self.winner_id is None:
            return None
        if self.winner_id == self.player1_id:
            return self.player2_id
        return self.player1_id


class PlayerTournamentResult(db.Model):
    __tablename__ = "player_tournament_results"

    id = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey("tournaments.id"), nullable=False)
    player_id = db.Column(db.Integer, db.ForeignKey("players.id"), nullable=False)
    placement = db.Column(db.String(50), nullable=False)  # e.g. "Champion", "Runner-up", "Semifinalist"
    points = db.Column(db.Integer, nullable=False)

    tournament = db.relationship("Tournament", back_populates="results")
    player = db.relationship("Player", back_populates="results")

    __table_args__ = (
        db.UniqueConstraint("tournament_id", "player_id", name="uq_result_player"),
    )
