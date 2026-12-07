import hmac
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlencode

import httpx

from .config import Settings

FACEBOOK_SCOPES = ('pages_show_list', 'pages_read_engagement')
TIKTOK_SCOPES = ('user.info.basic', 'video.list')


class ProviderError(Exception):
    def __init__(self, kind: str):
        self.kind = kind
        super().__init__(kind)


@dataclass(frozen=True)
class Tokens:
    access: str
    scopes: tuple[str, ...]
    expires_in: int | None = None
    refresh: str | None = None
    refresh_expires_in: int | None = None


@dataclass(frozen=True)
class Account:
    external_id: str
    name: str
    token: str | None = None


@dataclass(frozen=True)
class Grant:
    subject_id: str
    display_name: str
    tokens: Tokens
    accounts: list[Account]


def object_response(value) -> dict:
    if not isinstance(value, dict):
        raise ProviderError('invalid_provider_response')
    return value


def string_field(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ProviderError('invalid_provider_response')
    return value


def list_field(data: dict, key: str) -> list[dict]:
    value = data.get(key)
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ProviderError('invalid_provider_response')
    return value


def duration(payload: dict, key: str, *, optional: bool = False) -> int | None:
    value = payload.get(key)
    if value is None and optional:
        return None
    if type(value) is not int or not 0 <= value <= 2**31 - 1:
        raise ProviderError('invalid_provider_response')
    return value


def provider_json(http: httpx.Client, method: str, url: str, *, allow_empty: bool = False, **kwargs) -> dict:
    try:
        response = http.request(method, url, **kwargs)
    except httpx.RequestError:
        raise ProviderError('provider_unavailable') from None
    if response.status_code == 429:
        raise ProviderError('provider_rate_limited')
    if response.status_code >= 500:
        raise ProviderError('provider_unavailable')
    if allow_empty and response.is_success and not response.content:
        return {}
    try:
        payload = response.json()
    except ValueError:
        raise ProviderError('invalid_provider_response') from None
    if payload is True and response.is_success:
        return {'success': True}
    payload = object_response(payload)
    error = payload.get('error')
    code = error.get('code') if isinstance(error, dict) else error
    if response.is_success and (error is None or code == 'ok'):
        return payload
    if code in (10, 200, 283, 294, 'scope_not_authorized', 'scope_permission_missed') or response.status_code == 403:
        raise ProviderError('provider_permission_denied')
    if code in (190, 'access_token_invalid', 'invalid_grant', 'invalid_token') or response.status_code == 401:
        raise ProviderError('token_invalid')
    raise ProviderError('provider_rejected_request')


def bearer(token: str) -> dict[str, str]:
    return {'Authorization': f'Bearer {token}'}


def graph_cursor(payload: dict) -> str | None:
    paging = object_response(payload.get('paging', {}))
    if not paging.get('next'):
        return None
    return string_field(object_response(paging.get('cursors')), 'after')


class Facebook:
    def __init__(self, settings: Settings, http: httpx.Client):
        self.settings = settings
        self.http = http
        self.root = f'https://graph.facebook.com/{settings.meta_graph_version}'
        self.redirect_uri = settings.callback_url('facebook')
        self.secret = settings.meta_app_secret.get_secret_value()

    @property
    def available(self) -> bool:
        return bool(self.settings.meta_app_id and self.secret)

    @property
    def login_available(self) -> bool:
        channel_config = self.settings.meta_login_config_id
        login_config = self.settings.meta_sso_config_id
        return self.available and (not channel_config or bool(login_config and login_config != channel_config))

    def authorization_url(self, state: str, *, identity_only: bool = False) -> str:
        params = {'client_id': self.settings.meta_app_id, 'redirect_uri': self.redirect_uri,
                  'response_type': 'code', 'state': state}
        config_id = self.settings.meta_sso_config_id if identity_only else self.settings.meta_login_config_id
        if config_id:
            params['config_id'] = config_id
        else:
            params['scope'] = 'public_profile' if identity_only else ','.join(FACEBOOK_SCOPES)
            if not identity_only:
                params['auth_type'] = 'rerequest'
        return f'https://www.facebook.com/{self.settings.meta_graph_version}/dialog/oauth?{urlencode(params)}'

    def graph(self, method: str, path: str, token: str, **params) -> dict:
        proof = hmac.digest(self.secret.encode(), token.encode(), 'sha256').hex()
        return provider_json(self.http, method, f'{self.root}/{path}', headers=bearer(token),
                             params={**params, 'appsecret_proof': proof})

    def exchange_token(self, **params) -> dict:
        return provider_json(self.http, 'GET', f'{self.root}/oauth/access_token', params={
            'client_id': self.settings.meta_app_id, 'client_secret': self.secret, **params,
        })

    def short_token(self, code: str) -> str:
        initial = self.exchange_token(redirect_uri=self.redirect_uri, code=code)
        return string_field(initial, 'access_token')

    def identify(self, code: str) -> str:
        identity = self.graph('GET', 'me', self.short_token(code), fields='id')
        return string_field(identity, 'id')

    def exchange(self, code: str) -> Grant:
        extended = self.exchange_token(grant_type='fb_exchange_token', fb_exchange_token=self.short_token(code))
        token = string_field(extended, 'access_token')
        identity = self.graph('GET', 'me', token, fields='id,name')
        permissions = self.graph('GET', 'me/permissions', token)
        scopes = tuple(sorted({string_field(row, 'permission') for row in list_field(permissions, 'data')
                               if row.get('status') == 'granted'}))
        accounts = self.discover_pages(token) if 'pages_show_list' in scopes else []
        return Grant(string_field(identity, 'id'), string_field(identity, 'name'),
                     Tokens(token, scopes, duration(extended, 'expires_in', optional=True)), accounts)

    def discover_pages(self, token: str) -> list[Account]:
        accounts = {}
        seen = set()
        cursor = None
        while True:
            params = {'fields': 'id,name,access_token', 'limit': 100}
            if cursor:
                params['after'] = cursor
            payload = self.graph('GET', 'me/accounts', token, **params)
            for row in list_field(payload, 'data'):
                account_id = string_field(row, 'id')
                if not re.fullmatch(r'[0-9]{1,40}', account_id):
                    raise ProviderError('invalid_provider_response')
                page_token = string_field(row, 'access_token') if row.get('access_token') is not None else None
                accounts[account_id] = Account(account_id, string_field(row, 'name'), page_token)
            cursor = graph_cursor(payload)
            if cursor is None:
                return list(accounts.values())
            if cursor in seen or len(seen) >= 19:
                raise ProviderError('provider_pagination_limit')
            seen.add(cursor)

    def posts(self, external_id: str, token: str, cursor: str | None, limit: int) -> dict:
        params = {'fields': 'id,message,created_time,permalink_url', 'limit': limit}
        if cursor:
            params['after'] = cursor
        payload = self.graph('GET', f'{external_id}/published_posts', token, **params)
        return {'items': [
            {'external_id': string_field(row, 'id'), 'text': row.get('message', ''),
             'published_at': row.get('created_time'), 'url': row.get('permalink_url')}
            for row in list_field(payload, 'data')
        ], 'next_cursor': graph_cursor(payload)}

    def revoke(self, token: str) -> None:
        result = self.graph('DELETE', 'me/permissions', token)
        if result.get('success') is not True:
            raise ProviderError('provider_rejected_request')


class TikTok:
    root = 'https://open.tiktokapis.com/v2'

    def __init__(self, settings: Settings, http: httpx.Client):
        self.settings = settings
        self.http = http
        self.redirect_uri = settings.callback_url('tiktok')
        self.client_key = settings.tiktok_client_key
        self.secret = settings.tiktok_client_secret.get_secret_value()

    @property
    def available(self) -> bool:
        return bool(self.client_key and self.secret and self.redirect_uri.startswith('https://'))

    @property
    def login_available(self) -> bool:
        return self.available

    def authorization_url(self, state: str, *, identity_only: bool = False) -> str:
        params = {'client_key': self.client_key, 'redirect_uri': self.redirect_uri, 'response_type': 'code',
                  'scope': 'user.info.basic' if identity_only else ','.join(TIKTOK_SCOPES), 'state': state}
        return f'https://www.tiktok.com/v2/auth/authorize/?{urlencode(params)}'

    def token_request(self, **params) -> tuple[str, Tokens]:
        payload = provider_json(self.http, 'POST', f'{self.root}/oauth/token/', data={
            'client_key': self.client_key, 'client_secret': self.secret, **params,
        })
        scopes = tuple(sorted({item.strip() for item in string_field(payload, 'scope').split(',') if item.strip()}))
        return string_field(payload, 'open_id'), Tokens(
            string_field(payload, 'access_token'), scopes, duration(payload, 'expires_in'),
            string_field(payload, 'refresh_token'), duration(payload, 'refresh_expires_in'),
        )

    def exchange_code(self, code: str) -> tuple[str, Tokens]:
        return self.token_request(grant_type='authorization_code', code=code, redirect_uri=self.redirect_uri)

    def identify(self, code: str) -> str:
        subject, tokens = self.exchange_code(code)
        if 'user.info.basic' not in tokens.scopes:
            raise ProviderError('provider_permission_denied')
        return subject

    def exchange(self, code: str) -> Grant:
        subject, tokens = self.exchange_code(code)
        if 'user.info.basic' in tokens.scopes:
            payload = provider_json(self.http, 'GET', f'{self.root}/user/info/', headers=bearer(tokens.access),
                                    params={'fields': 'open_id,display_name'})
            profile = object_response(object_response(payload.get('data')).get('user'))
            if string_field(profile, 'open_id') != subject:
                raise ProviderError('invalid_provider_response')
            name = string_field(profile, 'display_name')
        else:
            name = 'TikTok account'
        return Grant(subject, name, tokens, [Account(subject, name)])

    def refresh(self, refresh_token: str) -> tuple[str, Tokens]:
        return self.token_request(grant_type='refresh_token', refresh_token=refresh_token)

    def posts(self, _external_id: str, token: str, cursor: str | None, limit: int) -> dict:
        body = {'max_count': limit}
        if cursor is not None:
            if not re.fullmatch(r'[0-9]{1,18}', cursor):
                raise ProviderError('invalid_cursor')
            body['cursor'] = int(cursor)
        payload = provider_json(self.http, 'POST', f'{self.root}/video/list/', headers=bearer(token), json=body,
                                params={'fields': 'id,title,video_description,create_time,share_url'})
        data = object_response(payload.get('data'))
        items = []
        for row in list_field(data, 'videos'):
            created = row.get('create_time')
            try:
                published = datetime.fromtimestamp(created, UTC).isoformat() if type(created) is int else None
            except (ValueError, OSError, OverflowError):
                raise ProviderError('invalid_provider_response') from None
            items.append({'external_id': string_field(row, 'id'),
                          'text': row.get('video_description') or row.get('title') or '',
                          'published_at': published, 'url': row.get('share_url')})
        next_cursor = data.get('cursor') if data.get('has_more') else None
        if data.get('has_more') and (type(next_cursor) is not int or next_cursor < 0):
            raise ProviderError('invalid_provider_response')
        return {'items': items, 'next_cursor': str(next_cursor) if next_cursor is not None else None}

    def revoke(self, token: str) -> None:
        provider_json(self.http, 'POST', f'{self.root}/oauth/revoke/', allow_empty=True, data={
            'client_key': self.client_key, 'client_secret': self.secret, 'token': token,
        })
