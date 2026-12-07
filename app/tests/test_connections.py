import json
import logging
import os
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from manager_account.app import create_app
from manager_account.auth import bootstrap_admin
from manager_account.config import Settings
from manager_account.db import Base, Connection, LoginIdentity, LoginSession, Membership, SocialAccount
from manager_account.platforms import ProviderError, provider_json

ORIGIN = 'https://test.example'
ADMIN = {'email': 'admin@example.test', 'password': 'a long test password'}
HEADERS = {'Origin': ORIGIN}


@pytest.fixture
def setup(tmp_path):
    database_url = os.environ.get('TEST_DATABASE_URL')
    settings = Settings(
        _env_file=None,
        database_url=database_url or f'sqlite:///{tmp_path / "test.sqlite3"}',
        token_encryption_key=Fernet.generate_key().decode(),
        base_url=ORIGIN,
        meta_app_id='meta-example',
        meta_app_secret='meta-secret-test',
        meta_login_config_id='',
        meta_sso_config_id='',
        tiktok_client_key='tiktok-example',
        tiktok_client_secret='tiktok-secret-test',
    )
    return settings


@pytest.fixture
def service(setup):
    calls = []

    def provider(request):
        calls.append(request)
        path = request.url.path
        if request.url.host == 'graph.facebook.com':
            if path.endswith('/oauth/access_token'):
                if request.url.params.get('grant_type') == 'fb_exchange_token':
                    return httpx.Response(200, json={'access_token': 'meta-long-token', 'expires_in': 3600})
                return httpx.Response(200, json={'access_token': 'meta-short-token'})
            if path.endswith('/me/permissions') and request.method == 'GET':
                return httpx.Response(200, json={'data': [
                    {'permission': 'pages_show_list', 'status': 'granted'},
                    {'permission': 'pages_read_engagement', 'status': 'granted'},
                    {'permission': 'pages_manage_posts', 'status': 'declined'},
                ]})
            if path.endswith('/me/accounts'):
                if request.url.params.get('after') == 'next-page':
                    return httpx.Response(200, json={'data': [
                        {'id': '2002', 'name': 'Second Page', 'access_token': 'meta-second-token', 'tasks': []},
                    ]})
                return httpx.Response(200, json={
                    'data': [{'id': '2001', 'name': 'Studio Page', 'access_token': 'meta-page-token', 'tasks': ['CREATE_CONTENT']}],
                    'paging': {'next': 'https://unrelated.test/path', 'cursors': {'after': 'next-page'}},
                })
            if path.endswith('/me'):
                return httpx.Response(200, json={'id': '1001', 'name': 'Page Manager'})
            if path.endswith('/2001/published_posts'):
                return httpx.Response(200, json={'data': [
                    {'id': '2001_42', 'message': 'Hello Page', 'created_time': '2026-04-01T08:00:00+0000'},
                ]})
            if path.endswith('/2002/published_posts'):
                return httpx.Response(400, json={'error': {'code': 283}})
        if request.url.host == 'open.tiktokapis.com':
            if path == '/v2/oauth/token/':
                form = parse_qs(request.content.decode())
                if form['grant_type'] == ['refresh_token']:
                    assert form['refresh_token'] == ['tiktok-refresh-old']
                    return httpx.Response(200, json={
                        'access_token': 'tiktok-access-new', 'refresh_token': 'tiktok-refresh-new',
                        'open_id': 'tiktok-example-user', 'scope': 'user.info.basic,video.list',
                        'expires_in': 7200, 'refresh_expires_in': 86400, 'token_type': 'Bearer',
                    })
                return httpx.Response(200, json={
                    'access_token': 'tiktok-access-old', 'refresh_token': 'tiktok-refresh-old',
                    'open_id': 'tiktok-example-user', 'scope': 'user.info.basic,video.list',
                    'expires_in': 7200, 'refresh_expires_in': 86400, 'token_type': 'Bearer',
                })
            if path == '/v2/user/info/':
                return httpx.Response(200, json={'data': {'user': {
                    'open_id': 'tiktok-example-user', 'display_name': 'Studio Creator',
                }}, 'error': {'code': 'ok'}})
            if path == '/v2/video/list/':
                return httpx.Response(200, json={'data': {
                    'videos': [{'id': '987', 'video_description': 'Behind the scenes', 'create_time': 1775030400}],
                    'cursor': 1775030400000, 'has_more': True,
                }, 'error': {'code': 'ok'}})
            if path == '/v2/oauth/revoke/':
                return httpx.Response(200)
        raise AssertionError(f'Unexpected provider request: {request.method} {request.url.host}{path}')

    app = create_app(setup, transport=httpx.MockTransport(provider))
    # TEST_DATABASE_URL must point to an empty, disposable test database.
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
        bootstrap_admin(app.state.engine, 'internal', **ADMIN)
        yield app, client, calls
        if os.environ.get('TEST_DATABASE_URL'):
            Base.metadata.drop_all(app.state.engine)


def login(client, **overrides):
    response = client.post('/api/auth/login', json={**ADMIN, **overrides}, headers=HEADERS)
    assert response.status_code == 200, response.text


def authorize(client, platform):
    response = client.post(f'/api/platforms/{platform}/authorize', headers=HEADERS)
    assert response.status_code == 200, response.text
    return urlsplit(response.json()['authorization_url'])


def callback(client, platform, state, **params):
    return client.get(f'/api/oauth/{platform}/callback', params={'state': state, **params})


def connect(client, platform):
    state = parse_qs(authorize(client, platform).query)['state'][0]
    response = callback(client, platform, state, code='provider-code')
    assert response.headers['location'] == '/?oauth=connected', response.text
    return client.get('/api/connections').json()[0]


def test_authorize_requires_session_and_same_origin(service):
    _, client, _ = service
    assert client.post('/api/platforms/facebook/authorize', headers=HEADERS).status_code == 401
    login(client)
    response = client.post('/api/platforms/facebook/authorize', headers={'Origin': 'https://other.example'})
    assert response.status_code == 403


def test_backend_exposes_api_without_owning_the_browser_ui(service):
    _, client, _ = service
    assert client.get('/health').json() == {'status': 'ok'}
    assert '/api/auth/session' in client.get('/openapi.json').json()['paths']
    assert client.get('/').status_code == 404
    assert client.get('/connect.js').status_code == 404


def test_callback_binds_state_to_the_original_session_and_consumes_it_once(service):
    _, client, calls = service
    login(client)
    query = parse_qs(authorize(client, 'tiktok').query)
    assert query['redirect_uri'] == ['https://test.example/api/oauth/tiktok/callback']
    state = query['state'][0]
    made_for_session = client.cookies.get('manager_session')
    login(client)
    assert callback(client, 'tiktok', state, code='provider-code').status_code == 400
    assert not calls
    client.cookies.set('manager_session', made_for_session, domain='test.example', path='/')
    assert callback(client, 'facebook', state, code='provider-code').status_code == 400
    assert callback(client, 'tiktok', state, error='access_denied').headers['location'] == '/?oauth=denied'
    assert callback(client, 'tiktok', state, code='provider-code').status_code == 400
    assert not calls


def test_facebook_discovery_persists_only_encrypted_tokens_and_reads_as_the_page(service):
    app, client, calls = service
    login(client)
    connection = connect(client, 'facebook')
    assert [account['name'] for account in connection['accounts']] == ['Second Page', 'Studio Page']
    assert connection['scopes'] == ['pages_read_engagement', 'pages_show_list']
    account = connection['accounts'][1]
    assert account['selected'] is False
    assert client.get(f"/api/accounts/{account['id']}/posts").status_code == 404
    assert client.post(f"/api/accounts/{account['id']}/select", headers=HEADERS).status_code == 200
    result = client.get(f"/api/accounts/{account['id']}/posts")
    assert result.json()['items'][0]['text'] == 'Hello Page'
    assert calls[-1].headers['Authorization'] == 'Bearer meta-page-token'
    assert calls[-1].url.host == 'graph.facebook.com'
    assert 'meta-page-token' not in json.dumps(connection)
    with app.state.sessions() as db:
        saved = db.scalar(select(SocialAccount).where(SocialAccount.external_id == '2001'))
        assert saved.encrypted_token != 'meta-page-token'
        assert app.state.cipher.decrypt(saved.encrypted_token.encode()).decode() == 'meta-page-token'


def test_tiktok_refresh_rotation_is_persisted_before_reading_videos(service):
    app, client, calls = service
    login(client)
    connection = connect(client, 'tiktok')
    with app.state.sessions.begin() as db:
        db.get(Connection, connection['id']).access_expires_at = 1
    account_id = connection['accounts'][0]['id']
    result = client.get(f'/api/accounts/{account_id}/posts').json()
    assert result['items'][0]['text'] == 'Behind the scenes'
    assert result['next_cursor'] == '1775030400000'
    assert calls[-1].headers['Authorization'] == 'Bearer tiktok-access-new'
    with app.state.sessions() as db:
        grant = db.get(Connection, connection['id'])
        assert app.state.cipher.decrypt(grant.encrypted_refresh.encode()).decode() == 'tiktok-refresh-new'
    assert client.get(f'/api/accounts/{account_id}/posts').status_code == 200
    assert len([call for call in calls if call.url.path == '/v2/oauth/token/']) == 2


def test_unselected_facebook_pages_are_hidden_from_editors(service):
    app, client, _ = service
    login(client)
    grant = connect(client, 'facebook')
    selected, pending = grant['accounts']
    assert client.post(f"/api/accounts/{selected['id']}/select", headers=HEADERS).status_code == 200
    with app.state.sessions.begin() as db:
        db.scalar(select(Membership)).role = 'editor'
    accounts = client.get('/api/connections').json()[0]['accounts']
    assert [account['id'] for account in accounts] == [selected['id']]
    assert client.get(f"/api/accounts/{pending['id']}/posts").status_code == 404


def test_provider_401_lacking_scope_is_a_permission_error():
    def unauthorized(_request):
        return httpx.Response(401, json={'data': {}, 'error': {'code': 'scope_not_authorized'}})

    with httpx.Client(transport=httpx.MockTransport(unauthorized)) as http:
        with pytest.raises(ProviderError, match='provider_permission_denied'):
            provider_json(http, 'POST', 'https://open.tiktokapis.com/v2/video/list/')


def test_meta_oauth_credentials_are_excluded_from_info_logs(service, caplog):
    _, client, _ = service
    login(client)
    with caplog.at_level(logging.INFO, logger='httpx'):
        connect(client, 'facebook')
    assert 'graph.facebook.com/v27.0/oauth/access_token' in caplog.text
    assert all(value not in caplog.text for value in ('meta-secret-test', 'provider-code', 'meta-short-token'))


def test_provider_denial_removes_read_capability_for_the_page(service):
    _, client, calls = service
    login(client)
    denied, readable = connect(client, 'facebook')['accounts']
    for account in (denied, readable):
        client.post(f"/api/accounts/{account['id']}/select", headers=HEADERS)
    path = f"/api/accounts/{denied['id']}/posts"
    assert client.get(path).status_code == 403
    previous_calls = len(calls)
    assert client.get(path).status_code == 403
    assert len(calls) == previous_calls
    accounts = client.get('/api/connections').json()[0]['accounts']
    assert [account['can_read_posts'] for account in accounts] == [False, True]


def test_repeated_invalid_logins_are_throttled(service):
    _, client, _ = service
    for _ in range(12):
        response = client.post('/api/auth/login', json={**ADMIN, 'password': 'wrong'}, headers=HEADERS)
        assert response.status_code == 401
    response = client.post('/api/auth/login', json=ADMIN, headers=HEADERS)
    assert response.status_code == 429
    assert int(response.headers['Retry-After']) > 0


def test_shared_provider_grant_is_revoked_only_after_last_workspace_disconnects(service):
    app, client, calls = service
    login(client)
    first = connect(client, 'tiktok')
    bootstrap_admin(app.state.engine, 'elsewhere', **ADMIN)
    login(client, workspace='elsewhere')
    second = connect(client, 'tiktok')
    assert client.post(f"/api/connections/{second['id']}/disconnect", headers=HEADERS).json() == {'provider_revoked': False}
    login(client)
    assert client.post(f"/api/connections/{first['id']}/disconnect", headers=HEADERS).json() == {'provider_revoked': True}
    assert sum(call.url.path == '/v2/oauth/revoke/' for call in calls) == 1


def test_workspaces_cannot_read_or_disconnect_each_others_connections(service):
    app, client, calls = service
    login(client)
    connection = connect(client, 'tiktok')
    count = len(calls)
    bootstrap_admin(app.state.engine, 'elsewhere', **ADMIN)
    login(client, workspace='elsewhere')
    assert client.get('/api/connections').json() == []
    assert client.get(f"/api/accounts/{connection['accounts'][0]['id']}/posts").status_code == 404
    assert client.post(f"/api/connections/{connection['id']}/disconnect", headers=HEADERS).status_code == 404
    assert len(calls) == count


def test_tiktok_disconnect_revokes_and_removes_the_local_grant(service):
    app, client, calls = service
    login(client)
    connection = connect(client, 'tiktok')
    with app.state.sessions.begin() as db:
        db.get(Connection, connection['id']).access_expires_at = 1
    response = client.post(f"/api/connections/{connection['id']}/disconnect", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {'provider_revoked': True}
    assert calls[-1].url.path == '/v2/oauth/revoke/'
    assert parse_qs(calls[-1].content.decode())['token'] == ['tiktok-access-new']
    assert client.get('/api/connections').json() == []
    assert client.get(f"/api/accounts/{connection['accounts'][0]['id']}/posts").status_code == 404


@pytest.mark.parametrize(('platform', 'scope'), [('facebook', 'public_profile'), ('tiktok', 'user.info.basic')])
def test_linked_provider_can_sign_in_without_granting_channel_access(service, platform, scope):
    _, client, _ = service
    login(client)
    linked = client.post(f'/api/auth/identities/{platform}/link', headers=HEADERS)
    assert linked.status_code == 200
    link_query = parse_qs(urlsplit(linked.json()['authorization_url']).query)
    assert link_query['scope'] == [scope]
    assert callback(client, platform, link_query['state'][0], code='provider-code').headers['location'] == '/?oauth=sso_linked'
    assert client.post('/api/auth/logout', headers=HEADERS).status_code == 204
    start = client.post(f'/api/auth/sso/{platform}/start', json={'workspace': 'internal'}, headers=HEADERS)
    state = parse_qs(urlsplit(start.json()['authorization_url']).query)['state'][0]
    result = callback(client, platform, state, code='provider-code')
    assert result.headers['location'] == '/?oauth=signed_in'
    assert client.get('/api/auth/session').json() == {'email': ADMIN['email'], 'workspace': 'internal', 'role': 'admin'}
    assert client.get('/api/connections').json() == []


def test_sso_state_needs_original_browser_and_unlinked_account_cannot_join(service):
    _, client, calls = service
    start = client.post('/api/auth/sso/tiktok/start', json={'workspace': 'internal'}, headers=HEADERS)
    assert start.status_code == 200
    state = parse_qs(urlsplit(start.json()['authorization_url']).query)['state'][0]
    nonce = client.cookies.get('manager_oauth_browser')
    client.cookies.clear()
    assert callback(client, 'tiktok', state, code='provider-code').status_code == 400
    assert not calls
    client.cookies.set('manager_oauth_browser', nonce, domain='test.example', path='/')
    assert callback(client, 'tiktok', state, code='provider-code').headers['location'] == '/?oauth=sso_not_linked'
    assert client.get('/api/auth/session').status_code == 401


def test_meta_business_page_config_is_not_reused_for_workspace_login(service):
    app, client, _ = service
    app.state.settings.meta_login_config_id = 'pages-config'
    login(client)
    assert client.get('/api/auth/sso').json()['facebook'] is False
    path = '/api/auth/identities/facebook/link'
    assert client.post(path, headers=HEADERS).status_code == 503
    app.state.settings.meta_sso_config_id = 'profile-config'
    link = client.post(path, headers=HEADERS).json()['authorization_url']
    assert parse_qs(urlsplit(link).query)['config_id'] == ['profile-config']
    assert parse_qs(authorize(client, 'facebook').query)['config_id'] == ['pages-config']


def test_login_identity_is_not_added_if_the_session_ends_during_exchange(service, monkeypatch):
    app, client, _ = service
    login(client)
    result = client.post('/api/auth/identities/tiktok/link', headers=HEADERS).json()
    state = parse_qs(urlsplit(result['authorization_url']).query)['state'][0]
    provider = app.state.providers['tiktok']
    original_identify = provider.identify

    def identify_after_logout(code):
        subject = original_identify(code)
        with app.state.sessions.begin() as db:
            db.execute(delete(LoginSession))
        return subject

    monkeypatch.setattr(provider, 'identify', identify_after_logout)
    assert callback(client, 'tiktok', state, code='provider-code').status_code == 401
    with app.state.sessions() as db:
        assert db.scalar(select(LoginIdentity)) is None
