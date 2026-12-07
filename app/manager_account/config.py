from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_prefix='MANAGER_', extra='ignore', hide_input_in_errors=True)

    base_url: str = 'http://localhost:8000'
    database_url: str = 'sqlite:///./manager.sqlite3'
    token_encryption_key: SecretStr
    meta_app_id: str = ''
    meta_app_secret: SecretStr = SecretStr('')
    meta_graph_version: str = Field(default='v27.0', pattern=r'^v\d+\.\d+$')
    meta_login_config_id: str = ''
    meta_sso_config_id: str = ''
    tiktok_client_key: str = ''
    tiktok_client_secret: SecretStr = SecretStr('')

    @field_validator('base_url')
    @classmethod
    def validate_origin(cls, value: str) -> str:
        url = urlsplit(value)
        loopback = url.hostname in {'localhost', '127.0.0.1'}
        if (
            not url.hostname or ':' in url.hostname or url.username or url.password or url.path not in {'', '/'}
            or url.query or url.fragment or (url.scheme != 'https' and not (url.scheme == 'http' and loopback))
        ):
            raise ValueError('Use an HTTPS origin or an HTTP loopback origin, without a path')
        port = url.port
        authority = url.hostname
        default_port = 443 if url.scheme == 'https' else 80
        if port is not None and port != default_port:
            authority = f'{authority}:{port}'
        return f'{url.scheme}://{authority}'

    @field_validator('token_encryption_key')
    @classmethod
    def validate_key(cls, value: SecretStr) -> SecretStr:
        try:
            Fernet(value.get_secret_value().encode())
        except (ValueError, TypeError):
            raise ValueError('Set a valid Fernet encryption key in MANAGER_TOKEN_ENCRYPTION_KEY') from None
        return value

    def callback_url(self, platform: str) -> str:
        return f'{self.base_url}/api/oauth/{platform}/callback'
