from uuid import uuid4

from sqlalchemy import BigInteger, ForeignKey, JSON, String, Text, UniqueConstraint, create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def new_id() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class Workspace(Base):
    __tablename__ = 'workspaces'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(64), unique=True)


class User(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)


class Membership(Base):
    __tablename__ = 'memberships'
    workspace_id: Mapped[str] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))


class LoginSession(Base):
    __tablename__ = 'login_sessions'
    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'))
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)


class OAuthState(Base):
    __tablename__ = 'oauth_states'
    state_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_digest: Mapped[str | None] = mapped_column(ForeignKey('login_sessions.token_digest', ondelete='CASCADE'))
    browser_digest: Mapped[str | None] = mapped_column(String(64))
    workspace_slug: Mapped[str | None] = mapped_column(String(64))
    platform: Mapped[str] = mapped_column(String(16))
    purpose: Mapped[str] = mapped_column(String(16))
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)


class LoginIdentity(Base):
    __tablename__ = 'login_identities'
    platform: Mapped[str] = mapped_column(String(16), primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(150), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))


class Connection(Base):
    __tablename__ = 'connections'
    __table_args__ = (UniqueConstraint('workspace_id', 'platform', 'subject_id'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'))
    platform: Mapped[str] = mapped_column(String(16))
    subject_id: Mapped[str] = mapped_column(String(150))
    display_name: Mapped[str] = mapped_column(Text)
    scopes: Mapped[list[str]] = mapped_column(JSON)
    encrypted_access: Mapped[str] = mapped_column(Text)
    encrypted_refresh: Mapped[str | None] = mapped_column(Text)
    access_expires_at: Mapped[int | None] = mapped_column(BigInteger)
    refresh_expires_at: Mapped[int | None] = mapped_column(BigInteger)
    needs_reconnect: Mapped[bool] = mapped_column(default=False)


class SocialAccount(Base):
    __tablename__ = 'social_accounts'
    __table_args__ = (UniqueConstraint('workspace_id', 'platform', 'external_id'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'))
    connection_id: Mapped[str] = mapped_column(ForeignKey('connections.id', ondelete='CASCADE'), index=True)
    platform: Mapped[str] = mapped_column(String(16))
    external_id: Mapped[str] = mapped_column(String(150))
    name: Mapped[str] = mapped_column(Text)
    encrypted_token: Mapped[str | None] = mapped_column(Text)
    selected: Mapped[bool] = mapped_column(default=False)
    read_permission_denied: Mapped[bool] = mapped_column(default=False)
    needs_reconnect: Mapped[bool] = mapped_column(default=False)


def create_database(url: str) -> Engine:
    parsed = make_url(url)
    engine = create_engine(parsed, pool_pre_ping=True, hide_parameters=True)
    if parsed.get_backend_name() == 'sqlite':
        @event.listens_for(engine, 'connect')
        def enable_foreign_keys(connection, _record):
            connection.execute('PRAGMA foreign_keys = ON')
    return engine


def open_sessions(engine: Engine):
    return sessionmaker(engine, expire_on_commit=False)
