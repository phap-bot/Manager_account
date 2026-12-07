import argparse
from getpass import getpass
from urllib.parse import urlsplit

import uvicorn
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet

from .app import create_app
from .auth import LoginInput, bootstrap_admin
from .config import Settings
from .db import create_database


def main() -> None:
    parser = argparse.ArgumentParser(prog='python -m manager_account')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('generate-key', help='Generate the server token encryption key')
    initialize = commands.add_parser('init-admin', help='Create an initial workspace administrator')
    initialize.add_argument('--email', required=True)
    initialize.add_argument('--workspace', default='internal')
    server = commands.add_parser('serve', help='Serve the backend and the connection screen')
    server.add_argument('--host', default='127.0.0.1')
    server.add_argument('--port', type=int)
    args = parser.parse_args()

    if args.command == 'generate-key':
        print(Fernet.generate_key().decode())
        return

    settings = Settings()
    if args.command == 'serve':
        origin = urlsplit(settings.base_url)
        uvicorn.run(create_app(settings), host=args.host, port=args.port or origin.port or 8000, access_log=False)
        return

    engine = create_database(settings.database_url)
    try:
        credentials = LoginInput(email=args.email, workspace=args.workspace, password=getpass('Admin password: '))
        if credentials.password != getpass('Confirm password: '):
            parser.error('Passwords differ')
        bootstrap_admin(engine, credentials.workspace, credentials.email, credentials.password)
    except (ValueError, VerifyMismatchError):
        parser.error('Could not create admin. Check email, workspace, password length and existing membership.')
    finally:
        engine.dispose()
    print(f'Admin initialized for workspace {credentials.workspace}.')


if __name__ == '__main__':
    main()
