"""Check a closed database backup or recover to a NEW file; never overwrite."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.backup import check_recovery_source, file_sha256, restore_snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description='Проверка резервной копии и восстановление в НОВЫЙ файл базы')
    parser.add_argument('--backup', type=Path, required=True, help='Закрытая резервная копия SQLite')
    parser.add_argument('--destination', type=Path, help='Новый файл базы; без этого параметра — только проверка')
    parser.add_argument('--expected-sha256', help='Ожидаемая контрольная сумма исходной копии, если сохранена отдельно')
    args = parser.parse_args(argv)
    try:
        if args.destination is None:
            check = check_recovery_source(args.backup, expected_sha256=args.expected_sha256)
            result = {'mode':'verify', 'schema_version':check.schema_version,
                      'tables':len(check.table_counts), 'rows':sum(check.table_counts.values()),
                      'sha256':file_sha256(args.backup)}
        else:
            manifest = restore_snapshot(args.backup, args.destination, expected_sha256=args.expected_sha256)
            result = {'mode':'restore', 'schema_version':manifest.schema_version,
                      'tables':len(manifest.table_counts), 'rows':sum(manifest.table_counts.values()),
                      'sha256':manifest.sha256}
    except FileExistsError:
        print('Восстановление отменено: файл назначения уже существует. Укажите новый путь.',file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, ValueError):
        print('Проверка или восстановление не выполнены. Проверьте целостность и совместимость копии, '
              'контрольную сумму, доступ к папке и отсутствие активных журналов SQLite. '
              'Существующие файлы назначения не перезаписываются.',file=sys.stderr)
        return 1
    print(json.dumps(result,ensure_ascii=False))
    return 0


if __name__ == '__main__':raise SystemExit(main())
