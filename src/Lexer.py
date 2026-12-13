"""Split a SQL query into typed tokens (type, value, line, column).

The lexer reads ASCII only outside string literals, as SQLite does for keywords,
numbers and separators: Unicode digits ('²', '٣'), letters such as 'ı' or 'ſ',
and separators such as '\\x0b' are refused with their position, instead of being
read differently by the guard and by SQLite. String literals keep any character
except NUL, which SQLite cannot receive inside a query.
"""

import string

PONCTUATION = {',', '(', ')', ';', '.', '*'}
OPERATORS = {'=', '<', '>', '<=', '>=', '<>'}

# Exactly what SQLite treats as whitespace; str.isspace() also accepts '\x0b'.
SEPARATORS = frozenset(' \t\n\r\f')
# str.isdigit() also accepts '²' and '٣', which SQLite does not read as digits.
DIGITS = frozenset(string.digits)
NAME_CHARS = frozenset(string.ascii_letters + string.digits + '_')

KEYWORDS = {
    'SELECT', 'DISTINCT', 'FROM', 'AS',
    'INNER', 'JOIN', 'ON',
    # Reserved to reject unsupported joins instead of treating them as aliases.
    'LEFT', 'RIGHT', 'FULL', 'OUTER', 'CROSS', 'NATURAL',
    'WHERE', 'AND', 'IS', 'NOT', 'NULL',
    'GROUP', 'BY', 'HAVING',
    'ORDER', 'ASC', 'DESC',
    'LIMIT', 'COUNT', 'SUM', 'AVG'
}


class LexerError(ValueError):
    """Raised on a character the grammar does not accept; carries its position."""

    def __init__(self, message: str, line: int, column: int):
        self.line = line
        self.column = column
        super().__init__(f"{message} at line {line}, column {column}")


def word_token(value: str, line: int, column: int) -> tuple:
    """Return the token of a complete word: a keyword or an identifier.

    The word only contains ASCII characters, so upper() cannot turn 'ı' or 'ſ'
    into a keyword letter.
    """
    token_type = 'KEYWORD' if value.upper() in KEYWORDS else 'IDENTIFIER'
    return (token_type, value, line, column)


def tokenize(input_str: str) -> list:
    """
    Tokenizes the input string into a list of typed tokens.
    Each token contains its type, value, line and column.
    """
    tokens = []
    current_token = ''
    i = 0
    line = 1
    column = 1

    def flush_word():
        nonlocal current_token
        if current_token:
            tokens.append(word_token(current_token, line, column - len(current_token)))
            current_token = ''

    while i < len(input_str):
        char = input_str[i]

        # Ignore whitespace
        if char in SEPARATORS:
            flush_word()

            if char == '\n':
                line += 1
                column = 1
            else:
                column += 1

            i += 1
            continue

        # Handle strings
        if char == "'":
            flush_word()

            start_line = line
            start_column = column
            string_value = ''
            i += 1
            column += 1

            while i < len(input_str):
                char = input_str[i]

                if char == "'":
                    # Escaped quote: ''
                    if i + 1 < len(input_str) and input_str[i + 1] == "'":
                        string_value += "'"
                        i += 2
                        column += 2
                    else:
                        i += 1
                        column += 1
                        break
                elif char == '\x00':
                    raise LexerError("NUL character inside a string", line, column)
                else:
                    string_value += char
                    if char == '\n':
                        line += 1
                        column = 1
                    else:
                        column += 1
                    i += 1
            else:
                raise LexerError("Unterminated string", start_line, start_column)

            tokens.append(('STRING', string_value, start_line, start_column))
            continue

        # Handle punctuation
        if char in PONCTUATION:
            flush_word()

            tokens.append(('PUNCTUATION', char, line, column))
            i += 1
            column += 1
            continue

        # Handle operators (longest operator first)
        if char in {'=', '<', '>'}:
            flush_word()

            operator = char

            if i + 1 < len(input_str):      #Regarde si l'opérateur global est composé de deux opérateurs (ex <=)
                pair = char + input_str[i + 1]
                if pair in OPERATORS:
                    operator = pair

            tokens.append(('OPERATOR', operator, line, column))
            i += len(operator)
            column += len(operator)
            continue

        # Handle numbers (including negative numbers)
        if not current_token and (
            char in DIGITS
            or (char == '-' and i + 1 < len(input_str) and input_str[i + 1] in DIGITS)
        ):
            start_column = column
            number = char
            i += 1
            column += 1

            while i < len(input_str) and input_str[i] in DIGITS:   #Regarde si c'est un nombre composé de plusieurs chiffre ou un négatif
                number += input_str[i]
                i += 1
                column += 1

            # Decimal part
            if i < len(input_str) and input_str[i] == '.':     #Regarde si c'est un nb décimal
                if i + 1 < len(input_str) and input_str[i + 1] in DIGITS:
                    number += '.'
                    i += 1
                    column += 1

                    while i < len(input_str) and input_str[i] in DIGITS:
                        number += input_str[i]
                        i += 1
                        column += 1

            tokens.append(('NUMBER', number, line, start_column))
            continue

        # Build the current token (identifier or keyword)
        if char in NAME_CHARS:
            current_token += char
            i += 1
            column += 1
            continue

        # Unknown character
        raise LexerError(f"Unexpected character {char!r}", line, column)

    # Flush the final token
    flush_word()

    tokens.append(('EOF', '', line, column))
    return tokens
