import hashlib
import math
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .db import Base, LoginSession, Membership, User, Workspace, open_sessions

COOKIE_NAME = 'manager_session'
SESSION_SECONDS = 8 * 60 * 60
password_hasher = PasswordHasher()
dummy_hash = password_hasher.hash(secrets.token_urlsafe(32))
router = APIRouter(prefix='/api/auth', tags=['Session'])


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class Actor:
    session_digest: str
    workspace_id: str
    user_id: str
    email: str
    workspace: str
    role: str


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)
    workspace: str = Field(default='internal', max_length=64, pattern=r'^[a-z0-9][a-z0-9-]*$')


class SessionInfo(BaseModel):
    email: str
    workspace: str
    role: Literal['admin', 'editor']


class LoginAttempts:
    def __init__(self) -> None:
        self.by_host: OrderedDict[str, tuple[float, int]] = OrderedDict()
        self.lock = Lock()

    def allow(self, host: str) -> None:
        now = time.monotonic()
        with self.lock:
            while self.by_host and next(iter(self.by_host.values()))[0] <= now:
                self.by_host.popitem(last=False)
            expires, count = self.by_host.get(host, (now + 60, 0))
            if count >= 12 or (count == 0 and len(self.by_host) >= 2048):
                raise HTTPException(429, 'login_rate_limited', headers={'Retry-After': str(math.ceil(expires - now))})
            self.by_host[host] = (expires, count + 1)


def bootstrap_admin(engine: Engine, workspace_slug: str, email: str, password: str) -> None:
    email = email.strip().lower()
    if '@' not in email or not 3 <= len(email) <= 320 or not 12 <= len(password) <= 256:
        raise ValueError('Provide a valid email and a password of 12–256 characters')
    Base.metadata.create_all(engine)
    with open_sessions(engine).begin() as db:
        workspace = db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
        if workspace is None:
            workspace = Workspace(slug=workspace_slug)
            db.add(workspace)
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, password_hash=password_hasher.hash(password))
            db.add(user)
        else:
            try:
                password_hasher.verify(user.password_hash, password)
            except VerifyMismatchError:
                raise ValueError('The existing user must authorize the new membership') from None
        db.flush()
        if db.get(Membership, (workspace.id, user.id)) is not None:
            raise ValueError('This account already has access to the workspace')
        db.add(Membership(workspace_id=workspace.id, user_id=user.id, role='admin'))


def require_same_origin(request: Request) -> None:
    if request.headers.get('origin') != request.app.state.settings.base_url:
        raise HTTPException(403, 'invalid_origin')


def require_session(request: Request) -> Actor:
    token = request.cookies.get(COOKIE_NAME, '')
    if not token or len(token) > 100:
        raise HTTPException(401, 'login_required')
    with request.app.state.sessions() as db:
        row = db.execute(
            select(LoginSession, User.email, Workspace.slug, Membership.role)
            .join(User, User.id == LoginSession.user_id)
            .join(Workspace, Workspace.id == LoginSession.workspace_id)
            .join(Membership, (Membership.user_id == User.id) & (Membership.workspace_id == Workspace.id))
            .where(LoginSession.token_digest == digest(token), LoginSession.expires_at > int(time.time()))
        ).one_or_none()
        if row is None:
            raise HTTPException(401, 'login_required')
        session, email, slug, role = row
        return Actor(session.token_digest, session.workspace_id, session.user_id, email, slug, role)


def start_session(db: Session, request: Request, response: Response, workspace_id: str, user_id: str) -> None:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    db.add(LoginSession(token_digest=digest(token), workspace_id=workspace_id, user_id=user_id,
                        expires_at=now + SESSION_SECONDS))
    response.set_cookie(COOKIE_NAME, token, max_age=SESSION_SECONDS, httponly=True, samesite='lax',
                        secure=request.app.state.settings.base_url.startswith('https://'))


def require_admin(actor: Annotated[Actor, Depends(require_session)]) -> Actor:
    if actor.role != 'admin':
        raise HTTPException(403, 'admin_required')
    return actor


def verify_active_actor(db: Session, actor: Actor, *, admin: bool = False) -> None:
    login_session = db.get(LoginSession, actor.session_digest, with_for_update=True)
    if login_session is None or login_session.expires_at <= int(time.time()):
        raise HTTPException(401, 'login_required')
    membership = db.get(Membership, (actor.workspace_id, actor.user_id), with_for_update=True)
    if membership is None:
        raise HTTPException(401, 'login_required')
    if admin and membership.role != 'admin':
        raise HTTPException(403, 'admin_required')


@router.post('/login', dependencies=[Depends(require_same_origin)])
def login(payload: LoginInput, request: Request, response: Response) -> SessionInfo:
    request.app.state.login_attempts.allow(request.client.host if request.client else 'unknown')
    with request.app.state.sessions.begin() as db:
        row = db.execute(
            select(User, Workspace, Membership.role)
            .join(Membership, Membership.user_id == User.id)
            .join(Workspace, Workspace.id == Membership.workspace_id)
            .where(User.email == payload.email.strip().lower(), Workspace.slug == payload.workspace)
        ).one_or_none()
        try:
            password_hasher.verify(row.User.password_hash if row else dummy_hash, payload.password)
        except VerifyMismatchError:
            raise HTTPException(401, 'invalid_credentials') from None
        if row is None:
            raise HTTPException(401, 'invalid_credentials')
        user, workspace, role = row
        if password_hasher.check_needs_rehash(user.password_hash):
            user.password_hash = password_hasher.hash(payload.password)
        start_session(db, request, response, workspace.id, user.id)
        return SessionInfo(email=user.email, workspace=workspace.slug, role=role)


@router.get('/session')
def current_session(actor: Annotated[Actor, Depends(require_session)]) -> SessionInfo:
    return SessionInfo(email=actor.email, workspace=actor.workspace, role=actor.role)


@router.post('/logout', dependencies=[Depends(require_same_origin)], status_code=204)
def logout(request: Request, actor: Annotated[Actor, Depends(require_session)]) -> Response:
    with request.app.state.sessions.begin() as db:
        db.execute(delete(LoginSession).where(LoginSession.token_digest == actor.session_digest))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, httponly=True, samesite='lax',
                           secure=request.app.state.settings.base_url.startswith('https://'))
    return response
