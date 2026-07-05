import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, Column, DateTime, Float, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import settings

Base = declarative_base()


def gen_uuid() -> str:
    return str(uuid.uuid4())


class Video(Base):
    __tablename__ = "videos"

    id = Column(String, primary_key=True, default=gen_uuid)
    title = Column(String, nullable=False)
    description = Column(String, default="")
    tags = Column(String, default="")
    # "private" | "public" - everything (uploads, edits, auto-saved live
    # recordings) is born private; an admin must explicitly publish it.
    visibility = Column(String, nullable=False, default="private")
    original_filename = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    file_size = Column(BigInteger, default=0)
    checksum = Column(String, nullable=True)
    duration = Column(Float, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    fps = Column(Float, nullable=True)
    codec = Column(String, nullable=True)
    bitrate = Column(Integer, nullable=True)
    hls_path = Column(String, nullable=True)
    hls_ready = Column(Boolean, default=False)
    thumbnail_path = Column(String, nullable=True)
    status = Column(String, default="uploading")  # uploading|processing|ready|error
    view_count = Column(Integer, default=0)
    last_viewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=gen_uuid)
    username = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, nullable=False)  # "admin" | "viewer"
    # Forces a password change (via /api/auth/change-password) before the
    # account can perform any admin action - set for the env-seeded admin
    # since its password lives in a shared .env file.
    must_change_password = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class UserSession(Base):
    """Not named `Session` - that name is already used everywhere in this
    codebase for sqlalchemy.orm.Session (the `db: Session = Depends(get_db)`
    convention), and reusing it here would collide."""

    __tablename__ = "user_sessions"

    token = Column(String, primary_key=True)
    user_id = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)


class LiveStream(Base):
    """Per-stream-key visibility setting, independent of whether the key is
    currently broadcasting - lets an admin configure a key's default before
    it's ever live, and the setting survives restarts. A key with no row
    here is "private", the same default new Video rows get."""

    __tablename__ = "live_streams"

    key = Column(String, primary_key=True)
    visibility = Column(String, nullable=False, default="private")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ChunkedUpload(Base):
    __tablename__ = "chunked_uploads"

    upload_id = Column(String, primary_key=True, default=gen_uuid)
    title = Column(String, nullable=True)
    description = Column(String, nullable=True)
    tags = Column(String, nullable=True)
    original_filename = Column(String, nullable=False)
    total_chunks = Column(Integer, nullable=False)
    total_size = Column(BigInteger, nullable=True)
    checksum = Column(String, nullable=True)  # client-provided expected MD5
    temp_dir = Column(String, nullable=False)
    video_id = Column(String, nullable=True)
    status = Column(String, default="uploading")  # uploading|done|error
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


engine = create_engine(
    f"sqlite:///{settings.db_path}",
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def init_db() -> None:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """create_all() only creates missing tables, not missing columns on
    tables that already existed (e.g. `videos` from a pre-Milestone-F DB) -
    so new columns need a one-line ad hoc migration here."""
    with engine.begin() as conn:
        existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(videos)").fetchall()}
        if "visibility" not in existing:
            conn.exec_driver_sql("ALTER TABLE videos ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
