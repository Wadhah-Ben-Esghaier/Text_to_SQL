import argparse
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from cli_display import format_ast, format_results
from db import DATABASE_PATH, query_cursor, read_schema, run_query, run_query_with_columns
from Lexer import LexerError
from llm import LLMError
from ollama_client import OllamaClient
from pipeline import ask
from parser import ParserError, parse_sql


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description='Parse SQL or run it on the Chinook database.')
    cli.add_argument('command', choices=('parse', 'run', 'ask'))
    cli.add_argument('sql', help='a single SQL query, or a question for ask')
    cli.add_argument('--pretty', action='store_true', help='format output for a live demonstration')
    cli.add_argument('--model', default='qwen2.5:0.5b', help='Ollama model used by ask')
    cli.add_argument('--timeout', type=float, default=120.0, help='Ollama timeout in seconds')
    cli.add_argument('--attempts', type=int, default=2,
                     help='model calls for ask: a refused query is sent back once by default')
    args = cli.parse_args(argv)
    source_sql = args.sql

    def show_sql(sql: str) -> None:
        nonlocal source_sql
        source_sql = sql
        print('SQL proposé :', flush=True)
        print(sql, flush=True)

    def show_refusal(sql: str, error: Exception) -> None:
        print(f'Refusé, renvoyé au modèle : {error}', flush=True)

    try:
        if args.command == 'ask':
            if not args.sql.strip():
                raise ValueError('The question must not be empty.')
            if args.attempts < 1:
                raise ValueError('--attempts must be at least 1.')
            llm = OllamaClient(model=args.model, timeout=args.timeout)
            result = ask(
                args.sql, llm, read_schema(DATABASE_PATH),
                run=run_query_with_columns, on_sql=show_sql,
                attempts=args.attempts, on_refused=show_refusal,
            )
            if args.pretty:
                print(format_results(result.columns, result.rows))
            else:
                for row in result.rows:
                    print('\t'.join('NULL' if value is None else str(value) for value in row))
        elif args.command == 'parse':
            query = parse_sql(args.sql)
            print(format_ast(query) if args.pretty else query)
        elif args.pretty:
            with query_cursor(args.sql) as cursor:
                headers = [column[0] for column in cursor.description]
                print(format_results(headers, cursor.fetchall()))
        else:
            for row in run_query(args.sql):
                print('\t'.join('NULL' if value is None else str(value) for value in row))
    except (ParserError, ValueError) as error:
        label = 'Refused' if args.command in ('run', 'ask') else type(error).__name__
        if args.pretty:
            if args.command in ('run', 'ask'):
                label = 'Requête refusée avant exécution'
            else:
                label = 'Erreur de syntaxe' if isinstance(error, ParserError) else 'Erreur lexicale'
            print(label, file=sys.stderr)
            if isinstance(error, (ParserError, LexerError)):
                source_line = source_sql.split('\n')[error.line - 1].rstrip('\r')
                prefix = source_line[:error.column - 1].expandtabs(4)
                print(source_line.expandtabs(4), file=sys.stderr)
                print(' ' * len(prefix) + '^', file=sys.stderr)
            print(error, file=sys.stderr)
        else:
            print(f'{label}: {error}', file=sys.stderr)
        return 1
    except LLMError as error:
        print(f"Ollama error: {error}", file=sys.stderr)
        return 1
    except sqlite3.Error as error:
        label = 'Erreur SQLite' if args.pretty else 'SQLite error'
        print(f'{label}: {error}', file=sys.stderr)
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())
