import secrets
import time
from typing import Annotated, Literal

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, false, func, select, text
from sqlalchemy.orm import Session

from .auth import Actor, digest, require_admin, require_same_origin, require_session, start_session, verify_active_actor
from .db import Connection, LoginIdentity, Membership, OAuthState, SocialAccount, Workspace
from .platforms import Facebook, Grant, ProviderError, TikTok, Tokens

router = APIRouter(prefix='/api', tags=['Connections'])
Platform = Literal['facebook', 'tiktok']
STATE_SECONDS = 600
BROWSER_COOKIE = 'manager_oauth_browser'


class WorkspaceLogin(BaseModel):
    workspace: str = Field(default='internal', max_length=64, pattern=r'^[a-z0-9][a-z0-9-]*$')


def seal(cipher: Fernet, value: str | None) -> str | None:
    return cipher.encrypt(value.encode()).decode() if value else None


def unseal(cipher: Fernet, value: str) -> str:
    try:
        return cipher.decrypt(value.encode()).decode()
    except InvalidToken:
        raise HTTPException(503, 'credential_key_unavailable') from None


def expire_at(seconds: int | None) -> int | None:
    return int(time.time()) + seconds if seconds is not None else None


def store_tokens(connection: Connection, tokens: Tokens, cipher: Fernet) -> None:
    connection.encrypted_access = cipher.encrypt(tokens.access.encode()).decode()
    connection.encrypted_refresh = seal(cipher, tokens.refresh)
    connection.scopes = list(tokens.scopes)
    connection.access_expires_at = expire_at(tokens.expires_in)
    connection.refresh_expires_at = expire_at(tokens.refresh_expires_in)
    connection.needs_reconnect = False


def connector(request: Request, platform: str) -> Facebook | TikTok:
    provider = request.app.state.providers[platform]
    if not provider.available:
        raise HTTPException(503, 'platform_not_configured')
    return provider


def acquire_sqlite_write_lock(db: Session) -> None:
    if db.get_bind().dialect.name == 'sqlite':
        db.execute(text('BEGIN IMMEDIATE'))


def lock_provider_subject(db: Session, platform: str, subject_id: str) -> None:
    if db.get_bind().dialect.name == 'postgresql':
        key = int.from_bytes(bytes.fromhex(digest(f'{platform}:{subject_id}')[:16]), 'big', signed=True)
        db.execute(select(func.pg_advisory_xact_lock(key)))


def save_grant(request: Request, actor: Actor, platform: str, grant: Grant) -> None:
    cipher = request.app.state.cipher
    workspace_id = actor.workspace_id
    with request.app.state.sessions.begin() as db:
        acquire_sqlite_write_lock(db)
        verify_active_actor(db, actor, admin=True)
        lock_provider_subject(db, platform, grant.subject_id)
        db.get(Workspace, workspace_id, with_for_update=True)
        connection = db.scalar(select(Connection).where(
            Connection.workspace_id == workspace_id, Connection.platform == platform, Connection.subject_id == grant.subject_id,
        ).with_for_update())
        if connection is None:
            connection = Connection(workspace_id=workspace_id, platform=platform, subject_id=grant.subject_id)
            db.add(connection)
        connection.display_name = grant.display_name
        store_tokens(connection, grant.tokens, cipher)
        db.flush()
        current_ids = {account.external_id for account in grant.accounts}
        for account in db.scalars(select(SocialAccount).where(SocialAccount.connection_id == connection.id)):
            if account.external_id not in current_ids:
                db.delete(account)
        for granted in grant.accounts:
            account = db.scalar(select(SocialAccount).where(SocialAccount.workspace_id == workspace_id,
                                                           SocialAccount.platform == platform,
                                                           SocialAccount.external_id == granted.external_id))
            if account is None:
                account = SocialAccount(workspace_id=workspace_id, platform=platform, external_id=granted.external_id,
                                        selected=platform == 'tiktok')
                db.add(account)
            elif account.selected and account.connection_id != connection.id:
                continue
            account.connection_id = connection.id
            account.name = granted.name
            account.encrypted_token = seal(cipher, granted.token)
            account.read_permission_denied = False
            account.needs_reconnect = False


def owned_connection(db: Session, workspace_id: str, connection_id: str, *, lock: bool = False) -> Connection:
    query = select(Connection).where(Connection.id == connection_id, Connection.workspace_id == workspace_id)
    connection = db.scalar(query.with_for_update().execution_options(populate_existing=True) if lock else query)
    if connection is None:
        raise HTTPException(404, 'connection_not_found')
    return connection


def read_scope(platform: str) -> str:
    return 'video.list' if platform == 'tiktok' else 'pages_read_engagement'


def account_can_read(account: SocialAccount, connection: Connection, now: int) -> bool:
    if not account.selected or account.needs_reconnect or account.read_permission_denied or connection.needs_reconnect:
        return False
    if read_scope(account.platform) not in connection.scopes:
        return False
    if account.platform == 'facebook':
        return bool(account.encrypted_token)
    return bool((connection.access_expires_at or 0) > now or (connection.refresh_expires_at or 0) > now)


def map_provider_error(error: ProviderError) -> HTTPException:
    status = {'invalid_cursor': 422, 'provider_permission_denied': 403, 'provider_rate_limited': 429,
              'provider_unavailable': 503, 'token_invalid': 409}.get(error.kind, 502)
    return HTTPException(status, 'reconnect_required' if error.kind == 'token_invalid' else error.kind)


def refresh_tiktok(connection: Connection, provider: TikTok, cipher: Fernet) -> str:
    if not connection.encrypted_refresh or (connection.refresh_expires_at or 0) <= int(time.time()):
        raise ProviderError('token_invalid')
    subject, tokens = provider.refresh(unseal(cipher, connection.encrypted_refresh))
    if subject != connection.subject_id:
        raise ProviderError('token_invalid')
    store_tokens(connection, tokens, cipher)
    return tokens.access


def access_token(request: Request, db: Session, connection: Connection, account: SocialAccount,
                 provider: Facebook | TikTok) -> str:
    cipher = request.app.state.cipher
    now = int(time.time())
    if connection.needs_reconnect or account.needs_reconnect:
        raise ProviderError('token_invalid')
    if account.read_permission_denied or read_scope(account.platform) not in connection.scopes:
        raise ProviderError('provider_permission_denied')
    if isinstance(provider, Facebook):
        if not account.encrypted_token:
            raise ProviderError('provider_permission_denied')
        return unseal(cipher, account.encrypted_token)
    if (connection.access_expires_at or 0) <= now + 30:
        if (connection.refresh_expires_at or 0) <= now < (connection.access_expires_at or 0):
            return unseal(cipher, connection.encrypted_access)
        try:
            token = refresh_tiktok(connection, provider, cipher)
        except ProviderError as error:
            if error.kind == 'token_invalid':
                connection.needs_reconnect = True
                db.commit()
            raise
        db.commit()
        if read_scope(account.platform) not in connection.scopes:
            raise ProviderError('provider_permission_denied')
        return token
    return unseal(cipher, connection.encrypted_access)


@router.get('/platforms')
def platforms(request: Request, _actor: Annotated[Actor, Depends(require_session)]) -> dict:
    return {name: {'configured': provider.available, 'login_configured': provider.login_available,
                   'redirect_uri': provider.redirect_uri}
            for name, provider in request.app.state.providers.items()}


def issue_oauth_state(request: Request, platform: Platform, purpose: str, **binding) -> dict:
    provider = connector(request, platform)
    if purpose != 'connect' and not provider.login_available:
        raise HTTPException(503, 'platform_not_configured')
    state = secrets.token_urlsafe(32)
    now = int(time.time())
    with request.app.state.sessions.begin() as db:
        db.execute(delete(OAuthState).where(OAuthState.expires_at <= now))
        db.add(OAuthState(state_digest=digest(state), platform=platform, purpose=purpose,
                          expires_at=now + STATE_SECONDS, **binding))
    return {'authorization_url': provider.authorization_url(state, identity_only=purpose != 'connect')}


@router.post('/platforms/{platform}/authorize', dependencies=[Depends(require_same_origin)])
def start_authorization(platform: Platform, request: Request, actor: Annotated[Actor, Depends(require_admin)]) -> dict:
    return issue_oauth_state(request, platform, 'connect', session_digest=actor.session_digest)


@router.get('/auth/sso')
def login_providers(request: Request) -> dict[str, bool]:
    return {platform: provider.login_available for platform, provider in request.app.state.providers.items()}


@router.get('/auth/identities')
def login_identities(request: Request, actor: Annotated[Actor, Depends(require_session)]) -> list[str]:
    with request.app.state.sessions() as db:
        return list(db.scalars(select(LoginIdentity.platform).where(LoginIdentity.user_id == actor.user_id).distinct()))


@router.post('/auth/identities/{platform}/link', dependencies=[Depends(require_same_origin)])
def start_login_link(platform: Platform, request: Request, actor: Annotated[Actor, Depends(require_session)]) -> dict:
    return issue_oauth_state(request, platform, 'link', session_digest=actor.session_digest)


@router.post('/auth/sso/{platform}/start', dependencies=[Depends(require_same_origin)])
def start_provider_login(platform: Platform, payload: WorkspaceLogin, request: Request, response: Response) -> dict:
    nonce = request.cookies.get(BROWSER_COOKIE, '')
    if not 32 <= len(nonce) <= 100:
        nonce = secrets.token_urlsafe(32)
    result = issue_oauth_state(request, platform, 'signin', browser_digest=digest(nonce), workspace_slug=payload.workspace)
    response.set_cookie(BROWSER_COOKIE, nonce, max_age=STATE_SECONDS, httponly=True, samesite='lax',
                        secure=request.app.state.settings.base_url.startswith('https://'))
    return result


def link_identity(request: Request, platform: Platform, subject_id: str, actor: Actor) -> str:
    with request.app.state.sessions.begin() as db:
        acquire_sqlite_write_lock(db)
        verify_active_actor(db, actor)
        lock_provider_subject(db, platform, subject_id)
        identity = db.get(LoginIdentity, (platform, subject_id))
        if identity is None:
            db.add(LoginIdentity(platform=platform, subject_id=subject_id, user_id=actor.user_id))
        elif identity.user_id != actor.user_id:
            return 'sso_identity_in_use'
    return 'sso_linked'


def complete_provider_login(request: Request, platform: Platform, subject_id: str, workspace_slug: str) -> RedirectResponse:
    with request.app.state.sessions.begin() as db:
        identity = db.get(LoginIdentity, (platform, subject_id))
        if identity is None:
            return RedirectResponse('/?oauth=sso_not_linked', status_code=303)
        member = db.execute(select(Workspace.id, Membership.user_id)
                            .join(Membership, Membership.workspace_id == Workspace.id)
                            .where(Workspace.slug == workspace_slug, Membership.user_id == identity.user_id)).one_or_none()
        if member is None:
            return RedirectResponse('/?oauth=sso_not_linked', status_code=303)
        redirect = RedirectResponse('/?oauth=signed_in', status_code=303)
        start_session(db, request, redirect, member.id, member.user_id)
        return redirect


@router.get('/oauth/{platform}/callback')
def finish_authorization(platform: Platform, request: Request,
                         state: Annotated[str, Query(min_length=32, max_length=128)],
                         code: Annotated[str | None, Query(max_length=4096)] = None,
                         error: Annotated[str | None, Query(max_length=100)] = None) -> RedirectResponse:
    try:
        actor = require_session(request)
    except HTTPException as failure:
        if failure.status_code != 401:
            raise
        actor = None
    nonce = request.cookies.get(BROWSER_COOKIE, '')
    browser_match = ((OAuthState.purpose == 'signin') & (OAuthState.browser_digest == digest(nonce))
                     if 32 <= len(nonce) <= 100 else false())
    session_match = ((OAuthState.purpose.in_(('connect', 'link'))) & (OAuthState.session_digest == actor.session_digest)
                     if actor else false())
    with request.app.state.sessions.begin() as db:
        consumed = db.execute(delete(OAuthState).where(
            OAuthState.state_digest == digest(state), OAuthState.platform == platform,
            OAuthState.expires_at > int(time.time()), browser_match | session_match,
        ).returning(OAuthState.purpose, OAuthState.workspace_slug)).one_or_none()
    if consumed is None:
        raise HTTPException(400, 'invalid_oauth_state')
    if error is not None or not code:
        return RedirectResponse('/?oauth=denied', status_code=303)
    try:
        provider = connector(request, platform)
        if consumed.purpose == 'signin':
            return complete_provider_login(request, platform, provider.identify(code), consumed.workspace_slug)
        if actor is None:
            raise HTTPException(400, 'invalid_oauth_state')
        if consumed.purpose == 'link':
            result = link_identity(request, platform, provider.identify(code), actor)
            return RedirectResponse(f'/?oauth={result}', status_code=303)
        if actor.role != 'admin':
            raise HTTPException(403, 'admin_required')
        grant = provider.exchange(code)
    except ProviderError as failure:
        return RedirectResponse(f'/?oauth={failure.kind}', status_code=303)
    save_grant(request, actor, platform, grant)
    return RedirectResponse('/?oauth=connected', status_code=303)


@router.get('/connections')
def list_connections(request: Request, actor: Annotated[Actor, Depends(require_session)]) -> list[dict]:
    now = int(time.time())
    with request.app.state.sessions() as db:
        grants = db.scalars(select(Connection).where(Connection.workspace_id == actor.workspace_id)
                            .order_by(Connection.platform, Connection.display_name)).all()
        accounts = db.scalars(select(SocialAccount).where(SocialAccount.workspace_id == actor.workspace_id)
                              .order_by(SocialAccount.name, SocialAccount.external_id)).all()
        by_connection = {}
        for account in accounts:
            if account.selected or actor.role == 'admin':
                by_connection.setdefault(account.connection_id, []).append(account)
        return [{
            'id': grant.id, 'platform': grant.platform, 'name': grant.display_name, 'scopes': grant.scopes,
            'needs_reconnect': grant.needs_reconnect or (grant.platform == 'tiktok'
                and max(grant.access_expires_at or 0, grant.refresh_expires_at or 0) <= now),
            'accounts': [{'id': account.id, 'name': account.name, 'external_id': account.external_id,
                          'selected': account.selected, 'can_read_posts': account_can_read(account, grant, now),
                          'needs_reconnect': account.needs_reconnect}
                         for account in by_connection.get(grant.id, [])],
        } for grant in grants if actor.role == 'admin' or grant.id in by_connection]


@router.post('/accounts/{account_id}/select', dependencies=[Depends(require_same_origin)])
def select_account(account_id: str, request: Request, actor: Annotated[Actor, Depends(require_admin)]) -> dict:
    with request.app.state.sessions.begin() as db:
        acquire_sqlite_write_lock(db)
        account = db.scalar(select(SocialAccount).where(
            SocialAccount.id == account_id, SocialAccount.workspace_id == actor.workspace_id,
        ).with_for_update())
        if account is None:
            raise HTTPException(404, 'account_not_found')
        account.selected = True
    return {'selected': True}


@router.get('/accounts/{account_id}/posts')
def read_posts(account_id: str, request: Request, actor: Annotated[Actor, Depends(require_session)],
               cursor: Annotated[str | None, Query(max_length=2048)] = None,
               limit: Annotated[int, Query(ge=1, le=20)] = 10) -> dict:
    try:
        with request.app.state.sessions.begin() as db:
            acquire_sqlite_write_lock(db)
            account = db.scalar(select(SocialAccount).where(SocialAccount.id == account_id,
                                                            SocialAccount.workspace_id == actor.workspace_id,
                                                            SocialAccount.selected.is_(True)))
            if account is None:
                raise HTTPException(404, 'account_not_found')
            connection = owned_connection(db, actor.workspace_id, account.connection_id, lock=True)
            provider = connector(request, account.platform)
            token = access_token(request, db, connection, account, provider)
        try:
            return provider.posts(account.external_id, token, cursor, limit)
        except ProviderError as error:
            if error.kind in {'token_invalid', 'provider_permission_denied'}:
                with request.app.state.sessions.begin() as db:
                    acquire_sqlite_write_lock(db)
                    grant = db.get(Connection, connection.id, with_for_update=True)
                    if grant:
                        saved = db.get(SocialAccount, account.id, with_for_update=True)
                        unchanged = saved and saved.connection_id == grant.id and (
                            saved.encrypted_token == account.encrypted_token if account.platform == 'facebook'
                            else grant.encrypted_access == connection.encrypted_access
                        )
                        if unchanged and error.kind == 'provider_permission_denied':
                            saved.read_permission_denied = True
                        elif unchanged and account.platform == 'facebook':
                            saved.needs_reconnect = True
                        elif unchanged:
                            # Recover a remotely expired TikTok access token on the next read.
                            grant.access_expires_at = 0
            raise
    except ProviderError as error:
        raise map_provider_error(error) from None


@router.post('/connections/{connection_id}/disconnect', dependencies=[Depends(require_same_origin)])
def disconnect(connection_id: str, request: Request, actor: Annotated[Actor, Depends(require_admin)]) -> dict:
    with request.app.state.sessions.begin() as db:
        acquire_sqlite_write_lock(db)
        identity = owned_connection(db, actor.workspace_id, connection_id)
        lock_provider_subject(db, identity.platform, identity.subject_id)
        grant = owned_connection(db, actor.workspace_id, connection_id, lock=True)
        shared = db.scalar(select(Connection.id).where(Connection.platform == grant.platform,
                                                       Connection.subject_id == grant.subject_id,
                                                       Connection.id != grant.id).limit(1))
        revoked = False
        if shared is None:
            try:
                provider = connector(request, grant.platform)
                cipher = request.app.state.cipher
                if isinstance(provider, TikTok) and (grant.access_expires_at or 0) <= int(time.time()):
                    token = refresh_tiktok(grant, provider, cipher)
                else:
                    token = unseal(cipher, grant.encrypted_access)
                provider.revoke(token)
                revoked = True
            except (ProviderError, HTTPException):
                pass  # Local credentials can be deleted even when remote revocation is unavailable.
        db.delete(grant)
    return {'provider_revoked': revoked}
