"""Offline profile backup/recovery. Close the app before create/restore."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import sys
import zipfile

if __package__ in (None,''):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from runtime.profile_backup import create_profile_backup,verify_profile_backup,restore_profile_backup


def main(argv=None):
    parser=argparse.ArgumentParser(description='Полный профиль: база и настройки; токены защищены учётной записью Windows. Закройте приложение перед созданием/восстановлением.')
    commands=parser.add_subparsers(dest='command',required=True)
    create=commands.add_parser('create',help='Создать новый архив профиля')
    create.add_argument('--data-dir',type=Path,required=True);create.add_argument('--destination',type=Path,required=True)
    for mode in ['verify','restore']:
        command=commands.add_parser(mode,help='Проверить архив' if mode=='verify' else 'Восстановить в НОВУЮ папку')
        command.add_argument('--archive',type=Path,required=True)
        command.add_argument('--without-secrets',action='store_true',help='Явно удалить токены и выключить сетевые обновления; для переноса без ключей Windows')
        if mode=='restore':command.add_argument('--destination',type=Path,required=True)
    args=parser.parse_args(argv)
    try:
        if args.command=='create':result=create_profile_backup(args.data_dir,args.destination)
        elif args.command=='verify':result=verify_profile_backup(args.archive,without_secrets=args.without_secrets)
        else:result=restore_profile_backup(args.archive,args.destination,without_secrets=args.without_secrets)
    except FileExistsError:
        print('Назначение уже существует. Выберите новый файл архива или новую папку профиля.',file=sys.stderr);return 1
    except (OSError,ValueError,sqlite3.Error,zipfile.BadZipFile,RuntimeError,NotImplementedError):
        print('Операция не выполнена. Проверьте архив, доступ к папке и исходную учётную запись Windows. '
              'Для переноса данных без токенов предусмотрен явный параметр --without-secrets. '
              'Существующий профиль не заменяется.',file=sys.stderr);return 1
    print(json.dumps({'mode':args.command,**asdict(result)},ensure_ascii=False))
    return 0


if __name__=='__main__':raise SystemExit(main())
