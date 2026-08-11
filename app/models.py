from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class Series(Base):
    __tablename__ = "series"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    publisher: Mapped[str | None] = mapped_column(String(120), nullable=True)
    year_text: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cover_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    episodes: Mapped[list["Episode"]] = relationship(back_populates="series", cascade="all, delete-orphan")


class Episode(Base):
    __tablename__ = "episodes"
    __table_args__ = (UniqueConstraint("series_id", "source_key", name="uq_episode_source_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("series.id"), index=True)
    source_key: Mapped[str] = mapped_column(Text)
    episode_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    detected_title: Mapped[str] = mapped_column(String(500))
    manual_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    manual_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(120), nullable=True)
    year_text: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cover_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    heard: Mapped[bool] = mapped_column(Boolean, default=False)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    wishlist: Mapped[bool] = mapped_column(Boolean, default=False)
    personal_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recognition_status: Mapped[str] = mapped_column(String(40), default="review")
    confidence: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    series: Mapped[Series] = relationship(back_populates="episodes")
    tracks: Mapped[list["Track"]] = relationship(back_populates="episode", cascade="all, delete-orphan")
    media_items: Mapped[list["MediaItem"]] = relationship(back_populates="episode", cascade="all, delete-orphan")

    @property
    def display_number(self) -> str | None:
        return self.manual_number or self.episode_number

    @property
    def display_title(self) -> str:
        return self.manual_title or self.detected_title


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (UniqueConstraint("original_path", name="uq_track_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id"), index=True)
    original_path: Mapped[str] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(String(500))
    extension: Mapped[str] = mapped_column(String(20))
    track_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    track_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    part_label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    episode: Mapped[Episode] = relationship(back_populates="tracks")

    @property
    def sort_key(self) -> tuple[bool, int, str]:
        """Sortiert gemischte nummerierte und unnummerierte Tracks stabil."""
        return self.track_number is None, self.track_number or 0, self.filename.casefold()


class MediaItem(Base):
    """Ein Besitzstatus je Medium. Später auf mehrere Exemplare erweiterbar."""

    __tablename__ = "media_items"
    __table_args__ = (UniqueConstraint("episode_id", "medium", name="uq_episode_medium"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    episode_id: Mapped[int] = mapped_column(ForeignKey("episodes.id"), index=True)
    medium: Mapped[str] = mapped_column(String(20))  # digital, mc, lp, cd
    owned: Mapped[bool] = mapped_column(Boolean, default=False)
    condition: Mapped[str | None] = mapped_column(String(80), nullable=True)
    edition: Mapped[str | None] = mapped_column(String(160), nullable=True)
    storage_location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    episode: Mapped[Episode] = relationship(back_populates="media_items")


class ImportRun(Base):
    __tablename__ = "import_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str | None] = mapped_column(String(500), nullable=True)
    encoding: Mapped[str] = mapped_column(String(40))
    imported_tracks: Mapped[int] = mapped_column(Integer, default=0)
    skipped_tracks: Mapped[int] = mapped_column(Integer, default=0)
    created_episodes: Mapped[int] = mapped_column(Integer, default=0)
    detected_covers: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ReferenceEpisode(Base):
    """Offizielle Katalogdaten bleiben getrennt vom privaten Bestand."""

    __tablename__ = "reference_episodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_name: Mapped[str] = mapped_column(String(255), index=True)
    episode_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    official_title: Mapped[str] = mapped_column(String(500))
    publisher: Mapped[str | None] = mapped_column(String(120), nullable=True)
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Cover(Base):
    """Gefundene Coverdatei mit Zuordnung und Herkunft."""

    __tablename__ = "covers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id"), index=True, nullable=True)
    episode_id: Mapped[int | None] = mapped_column(ForeignKey("episodes.id"), index=True, nullable=True)
    path: Mapped[str] = mapped_column(Text, unique=True)
    kind: Mapped[str] = mapped_column(String(30), default="front")
    source: Mapped[str] = mapped_column(String(30), default="filesystem")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class LearningRule(Base):
    """Vom Nutzer bestätigte Normalisierungsregel für spätere Importe."""

    __tablename__ = "learning_rules"
    __table_args__ = (UniqueConstraint("rule_type", "pattern", name="uq_learning_rule"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rule_type: Mapped[str] = mapped_column(String(50), index=True)
    pattern: Mapped[str] = mapped_column(String(500))
    replacement: Mapped[str] = mapped_column(String(500))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AppSetting(Base):
    """Lokale Anwendungseinstellungen, getrennt von den Sammlungsdaten."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow,
                                                  onupdate=datetime.utcnow)


class FolderMediaStatus(Base):
    """Einfacher Besitzstatus für einen tatsächlichen Datei- oder Ordnerpfad."""

    __tablename__ = "folder_media_status"

    path_key: Mapped[str] = mapped_column(Text, primary_key=True)
    mc: Mapped[bool] = mapped_column(Boolean, default=False)
    lp: Mapped[bool] = mapped_column(Boolean, default=False)
    cd: Mapped[bool] = mapped_column(Boolean, default=False)
    cover_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedded_cover_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedded_cover_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow,
                                                  onupdate=datetime.utcnow)
