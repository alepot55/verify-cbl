"""Java math expression parser.

This module implements a parser for Java-style arithmetic expressions,
producing IR expressions compatible with the SymbolicEngine.

Unlike COBOL, Java doesn't have built-in decimal types or ROUNDED keyword.
The parser defaults to FLOAT64 (IEEE 754 double) semantics to detect
floating-point precision issues that cause penny drift.

Grammar:
    assignment    ::= [type] IDENTIFIER '=' expression ';'?
    expression    ::= term (( '+' | '-' ) term)*
    term          ::= factor (( '*' | '/' | '%' ) factor)*
    factor        ::= ( '+' | '-' )? primary
    primary       ::= '(' expression ')' | NUMBER | IDENTIFIER | method_call
    method_call   ::= IDENTIFIER '(' args ')'
    type          ::= 'double' | 'float' | 'int' | 'long' | 'BigDecimal'
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum, auto
from typing import NamedTuple

from verify_cbl.ir import (
    BinaryOp,
    BinaryOperator,
    Constant,
    Expression,
    RangeConstraint,
    RoundingMode,
    RoundingOp,
    UnaryOp,
    UnaryOperator,
    Variable,
)
from verify_cbl.ir.types import NumericType


class JavaTokenType(Enum):
    """Token types for Java expression lexer."""

    # Type keywords
    DOUBLE = auto()
    FLOAT = auto()
    INT = auto()
    LONG = auto()
    BIGDECIMAL = auto()

    # Math methods
    MATH = auto()
    ROUND = auto()
    FLOOR = auto()
    CEIL = auto()

    # Literals and identifiers
    NUMBER = auto()
    STRING = auto()  # String literal for BigDecimal("1.10")
    IDENTIFIER = auto()

    # Operators
    PLUS = auto()
    MINUS = auto()
    STAR = auto()
    STARSTAR = auto()  # ** for exponentiation
    SLASH = auto()
    PERCENT = auto()
    LPAREN = auto()
    RPAREN = auto()
    EQUALS = auto()
    SEMICOLON = auto()
    COMMA = auto()
    DOT = auto()
    NEW = auto()  # 'new' keyword for new BigDecimal(...)

    # Control
    EOF = auto()


class JavaToken(NamedTuple):
    """A lexical token with position information."""

    type: JavaTokenType
    value: str
    position: int
    line: int
    column: int


class JavaParseError(Exception):
    """Exception raised for Java parsing errors.

    Attributes:
        message: Error description.
        position: Character position in source.
        line: Line number (1-indexed).
        column: Column number (1-indexed).
    """

    def __init__(
        self,
        message: str,
        position: int = 0,
        line: int = 1,
        column: int = 1,
    ) -> None:
        self.message = message
        self.position = position
        self.line = line
        self.column = column
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        return f"Parse error at line {self.line}, column {self.column}: {self.message}"


@dataclass
class JavaVariableInfo:
    """Variable metadata for Java expressions.

    Attributes:
        name: The variable identifier.
        type_: The numeric type (defaults to FLOAT64 for Java double).
        min_value: Optional minimum value constraint.
        max_value: Optional maximum value constraint.
    """

    name: str
    type_: NumericType = NumericType.FLOAT64
    min_value: Decimal | None = None
    max_value: Decimal | None = None

    def to_variable(self) -> Variable:
        """Convert to an IR Variable with optional constraints."""
        constraints: tuple[RangeConstraint, ...] = ()
        if self.min_value is not None and self.max_value is not None:
            constraints = (
                RangeConstraint(min_value=self.min_value, max_value=self.max_value),
            )

        return Variable(
            name=self.name,
            type_=self.type_,
            constraints=constraints,
        )


@dataclass
class JavaSymbolTable:
    """Symbol table for Java variables.

    Unlike COBOL's SymbolTable, this defaults to FLOAT64 types
    since Java primitive arithmetic uses IEEE 754 doubles.
    """

    _variables: dict[str, JavaVariableInfo] = field(default_factory=dict)
    default_type: NumericType = NumericType.FLOAT64

    def define(
        self,
        name: str,
        type_: NumericType | None = None,
        min_value: Decimal | None = None,
        max_value: Decimal | None = None,
    ) -> JavaVariableInfo:
        """Define a variable with optional type and constraints.

        Args:
            name: Variable identifier.
            type_: Numeric type (defaults to FLOAT64).
            min_value: Optional minimum value.
            max_value: Optional maximum value.

        Returns:
            The created JavaVariableInfo.
        """
        if name in self._variables:
            msg = f"Variable '{name}' is already defined"
            raise ValueError(msg)

        info = JavaVariableInfo(
            name=name,
            type_=type_ or self.default_type,
            min_value=min_value,
            max_value=max_value,
        )
        self._variables[name] = info
        return info

    def lookup(self, name: str) -> Variable:
        """Look up a variable and return its IR representation."""
        if name not in self._variables:
            raise KeyError(f"Undefined variable: '{name}'")
        return self._variables[name].to_variable()

    def is_defined(self, name: str) -> bool:
        """Check if a variable is defined."""
        return name in self._variables

    def all_variables(self) -> list[Variable]:
        """Get all defined variables as IR Variables."""
        return [info.to_variable() for info in self._variables.values()]


class _JavaTokenizer:
    """Lexer for Java math expressions."""

    # Keywords
    KEYWORDS: dict[str, JavaTokenType] = {
        "double": JavaTokenType.DOUBLE,
        "float": JavaTokenType.FLOAT,
        "int": JavaTokenType.INT,
        "long": JavaTokenType.LONG,
        "BigDecimal": JavaTokenType.BIGDECIMAL,
        "Math": JavaTokenType.MATH,
        "round": JavaTokenType.ROUND,
        "floor": JavaTokenType.FLOOR,
        "ceil": JavaTokenType.CEIL,
        "new": JavaTokenType.NEW,
    }

    # Operators
    OPERATORS: dict[str, JavaTokenType] = {
        "+": JavaTokenType.PLUS,
        "-": JavaTokenType.MINUS,
        "*": JavaTokenType.STAR,
        "/": JavaTokenType.SLASH,
        "%": JavaTokenType.PERCENT,
        "(": JavaTokenType.LPAREN,
        ")": JavaTokenType.RPAREN,
        "=": JavaTokenType.EQUALS,
        ";": JavaTokenType.SEMICOLON,
        ",": JavaTokenType.COMMA,
        ".": JavaTokenType.DOT,
    }

    # Number pattern: integers, decimals, and Java-style suffixes (d, f, L)
    NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?(?:[dDfFlL])?")

    # Identifier pattern: Java identifiers
    IDENTIFIER_PATTERN = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")

    def __init__(self, source: str) -> None:
        self.source = source
        self.pos = 0
        self.line = 1
        self.column = 1
        self.tokens: list[JavaToken] = []

    def tokenize(self) -> list[JavaToken]:
        """Tokenize the source string."""
        self.tokens = []

        while self.pos < len(self.source):
            self._skip_whitespace()
            if self.pos >= len(self.source):
                break

            char = self.source[self.pos]

            # Check for ** (exponentiation) before single *
            if char == '*' and self.pos + 1 < len(self.source) and self.source[self.pos + 1] == '*':
                self._add_token(JavaTokenType.STARSTAR, "**")
                self._advance()
                self._advance()
                continue

            # Single-character operators
            if char in self.OPERATORS:
                self._add_token(self.OPERATORS[char], char)
                self._advance()
                continue

            # Numbers
            if char.isdigit():
                self._scan_number()
                continue

            # Identifiers and keywords
            if char.isalpha() or char == "_":
                self._scan_identifier()
                continue

            # String literals ("...")
            if char == '"':
                self._scan_string()
                continue

            # Unknown character
            raise JavaParseError(
                f"Unexpected character: '{char}'",
                position=self.pos,
                line=self.line,
                column=self.column,
            )

        self._add_token(JavaTokenType.EOF, "")
        return self.tokens

    def _skip_whitespace(self) -> None:
        """Skip whitespace and track line/column positions."""
        while self.pos < len(self.source) and self.source[self.pos] in " \t\n\r":
            if self.source[self.pos] == "\n":
                self.line += 1
                self.column = 1
            else:
                self.column += 1
            self.pos += 1

    def _advance(self) -> None:
        """Advance position by one character."""
        if self.source[self.pos] == "\n":
            self.line += 1
            self.column = 1
        else:
            self.column += 1
        self.pos += 1

    def _add_token(self, token_type: JavaTokenType, value: str) -> None:
        """Add a token at the current position."""
        self.tokens.append(
            JavaToken(
                type=token_type,
                value=value,
                position=self.pos,
                line=self.line,
                column=self.column,
            )
        )

    def _scan_number(self) -> None:
        """Scan a numeric literal."""
        start_pos = self.pos
        start_line = self.line
        start_column = self.column

        match = self.NUMBER_PATTERN.match(self.source, self.pos)
        if match:
            value = match.group()
            self.tokens.append(
                JavaToken(
                    type=JavaTokenType.NUMBER,
                    value=value,
                    position=start_pos,
                    line=start_line,
                    column=start_column,
                )
            )
            for _ in value:
                self._advance()

    def _scan_identifier(self) -> None:
        """Scan an identifier or keyword."""
        start_pos = self.pos
        start_line = self.line
        start_column = self.column

        match = self.IDENTIFIER_PATTERN.match(self.source, self.pos)
        if match:
            value = match.group()

            # Check if it's a keyword
            if value in self.KEYWORDS:
                token_type = self.KEYWORDS[value]
            else:
                token_type = JavaTokenType.IDENTIFIER

            self.tokens.append(
                JavaToken(
                    type=token_type,
                    value=value,
                    position=start_pos,
                    line=start_line,
                    column=start_column,
                )
            )
            for _ in value:
                self._advance()

    def _scan_string(self) -> None:
        """Scan a string literal (for BigDecimal constructor)."""
        start_pos = self.pos
        start_line = self.line
        start_column = self.column

        # Skip opening quote
        self._advance()

        # Collect characters until closing quote
        value_chars: list[str] = []
        while self.pos < len(self.source) and self.source[self.pos] != '"':
            if self.source[self.pos] == "\n":
                raise JavaParseError(
                    "Unterminated string literal",
                    position=start_pos,
                    line=start_line,
                    column=start_column,
                )
            value_chars.append(self.source[self.pos])
            self._advance()

        if self.pos >= len(self.source):
            raise JavaParseError(
                "Unterminated string literal",
                position=start_pos,
                line=start_line,
                column=start_column,
            )

        # Skip closing quote
        self._advance()

        self.tokens.append(
            JavaToken(
                type=JavaTokenType.STRING,
                value="".join(value_chars),
                position=start_pos,
                line=start_line,
                column=start_column,
            )
        )


@dataclass
class JavaAssignment:
    """Parsed Java assignment result.

    Attributes:
        target: The target variable name (if assignment).
        expression: The IR expression.
        declared_type: The declared type (if any).
    """

    target: str | None
    expression: Expression
    declared_type: NumericType | None = None


class JavaMathParser:
    """Parser for Java math expressions.

    This parser converts Java-style arithmetic expressions into IR
    that can be verified against COBOL expressions by the SymbolicEngine.

    Unlike COBOL, Java uses IEEE 754 floating-point by default, which
    is exactly what we want to detect penny drift issues.

    Example:
        >>> symbols = JavaSymbolTable()
        >>> symbols.define("amount", min_value=Decimal("0.01"), max_value=Decimal("1000"))
        >>>
        >>> parser = JavaMathParser(symbols)
        >>> result = parser.parse("double result = amount * 0.22;")
        >>> result.expression
        (Var(amount:float64) * Const(0.22:float64))
    """

    # Type mapping from Java keywords to NumericType
    TYPE_MAP: dict[JavaTokenType, NumericType] = {
        JavaTokenType.DOUBLE: NumericType.FLOAT64,
        JavaTokenType.FLOAT: NumericType.FLOAT32,
        JavaTokenType.INT: NumericType.INTEGER,
        JavaTokenType.LONG: NumericType.INTEGER,
        JavaTokenType.BIGDECIMAL: NumericType.DECIMAL,
    }

    def __init__(
        self,
        symbol_table: JavaSymbolTable | None = None,
        *,
        default_type: NumericType = NumericType.FLOAT64,
        auto_declare: bool = True,
    ) -> None:
        """Initialize the parser.

        Args:
            symbol_table: Symbol table for variable lookups.
            default_type: Default type for undeclared variables (FLOAT64 for Java).
            auto_declare: If True, automatically declare undefined variables.
        """
        self.symbol_table = symbol_table or JavaSymbolTable(default_type=default_type)
        self.default_type = default_type
        self.auto_declare = auto_declare

        self._tokens: list[JavaToken] = []
        self._current = 0
        self._current_type: NumericType = default_type

    def parse(self, source: str) -> JavaAssignment:
        """Parse a Java expression or assignment.

        Args:
            source: Java expression string.

        Returns:
            JavaAssignment with target, expression, and type info.

        Raises:
            JavaParseError: If the expression cannot be parsed.
        """
        tokenizer = _JavaTokenizer(source)
        self._tokens = tokenizer.tokenize()
        self._current = 0
        self._current_type = self.default_type

        # Check for type declaration
        declared_type = None
        if self._check_type():
            declared_type = self._parse_type()
            self._current_type = declared_type

        # Check for assignment (identifier = ...)
        target = None
        if self._check(JavaTokenType.IDENTIFIER):
            # Peek ahead to see if this is an assignment
            if self._peek_next().type == JavaTokenType.EQUALS:
                target_token = self._advance_token()
                target = target_token.value
                self._expect(JavaTokenType.EQUALS, "Expected '=' in assignment")

        # Parse expression
        expression = self._parse_expression()

        # Optional semicolon
        if self._check(JavaTokenType.SEMICOLON):
            self._advance_token()

        # Anything left was not understood, so the expression is not the whole line
        self._expect(JavaTokenType.EOF, "Unexpected text after the expression")

        return JavaAssignment(
            target=target,
            expression=expression,
            declared_type=declared_type,
        )

    def parse_expression(self, source: str) -> Expression:
        """Parse just an arithmetic expression (without assignment).

        Args:
            source: Arithmetic expression string.

        Returns:
            IR Expression tree.

        Raises:
            JavaParseError: If the expression cannot be parsed.
        """
        result = self.parse(source)
        return result.expression

    def _check_type(self) -> bool:
        """Check if current token is a type keyword."""
        return self._peek().type in self.TYPE_MAP

    def _parse_type(self) -> NumericType:
        """Parse a type keyword and return the corresponding NumericType."""
        token = self._advance_token()
        return self.TYPE_MAP[token.type]

    def _parse_expression(self) -> Expression:
        """Parse: expression ::= term (( '+' | '-' ) term)*"""
        left = self._parse_term()

        while self._check(JavaTokenType.PLUS) or self._check(JavaTokenType.MINUS):
            operator = self._advance_token()
            right = self._parse_term()

            if operator.type == JavaTokenType.PLUS:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.ADD)
            else:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.SUB)

        return left

    def _parse_term(self) -> Expression:
        """Parse: term ::= power (( '*' | '/' | '%' ) power)*"""
        left = self._parse_power()

        while (
            self._check(JavaTokenType.STAR)
            or self._check(JavaTokenType.SLASH)
            or self._check(JavaTokenType.PERCENT)
        ):
            operator = self._advance_token()
            right = self._parse_power()

            if operator.type == JavaTokenType.STAR:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.MUL)
            elif operator.type == JavaTokenType.SLASH:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.DIV)
            else:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.MOD)

        return left

    def _parse_power(self) -> Expression:
        """Parse: power ::= factor ( '**' power )?  (right-associative)"""
        left = self._parse_factor()

        if self._check(JavaTokenType.STARSTAR):
            self._advance_token()
            # Right-associative: recursively parse the right side
            right = self._parse_power()
            return BinaryOp(left=left, right=right, operator=BinaryOperator.POWER)

        return left

    def _parse_factor(self) -> Expression:
        """Parse: factor ::= ( '+' | '-' )? primary"""
        if self._check(JavaTokenType.MINUS):
            self._advance_token()
            operand = self._parse_primary()
            return UnaryOp(operand=operand, operator=UnaryOperator.NEG)

        if self._check(JavaTokenType.PLUS):
            self._advance_token()
            return self._parse_primary()

        return self._parse_primary()

    def _parse_primary(self) -> Expression:
        """Parse: primary ::= '(' expression ')' | NUMBER | STRING | IDENTIFIER | method_call | new_expr"""
        # Parenthesized expression
        if self._check(JavaTokenType.LPAREN):
            self._advance_token()
            expr = self._parse_expression()
            self._expect(JavaTokenType.RPAREN, "Expected ')' after expression")
            return expr

        # Math.round(), Math.floor(), etc.
        if self._check(JavaTokenType.MATH):
            return self._parse_math_method()

        # new BigDecimal("1.10")
        if self._check(JavaTokenType.NEW):
            return self._parse_new_expression()

        # Number literal
        if self._check(JavaTokenType.NUMBER):
            return self._parse_number()

        # String literal (standalone, for BigDecimal("1.10") without 'new')
        if self._check(JavaTokenType.STRING):
            return self._parse_string_as_decimal()

        # BigDecimal(...) constructor call without 'new'
        if self._check(JavaTokenType.BIGDECIMAL):
            return self._parse_bigdecimal_constructor()

        # Type cast: (double), (int), etc.
        if self._check_type():
            # This handles casts like: (double) expr
            # But we've already consumed '(' so this path won't be hit
            # Type casts are handled differently in Java
            pass

        # Identifier (variable reference)
        if self._check(JavaTokenType.IDENTIFIER):
            return self._parse_identifier()

        # Error
        token = self._peek()
        raise JavaParseError(
            f"Expected expression, got '{token.value}' ({token.type.name})",
            position=token.position,
            line=token.line,
            column=token.column,
        )

    def _parse_number(self) -> Constant:
        """Parse a numeric literal."""
        token = self._advance_token()
        value_str = token.value

        # Remove Java type suffixes (d, D, f, F, L, l)
        if value_str[-1] in "dDfFlL":
            # Determine type from suffix
            suffix = value_str[-1].lower()
            value_str = value_str[:-1]
            if suffix == "f":
                num_type = NumericType.FLOAT32
            elif suffix == "l":
                num_type = NumericType.INTEGER
            else:
                num_type = self._current_type
        else:
            num_type = self._current_type

        try:
            value = Decimal(value_str)
        except InvalidOperation as exc:
            raise JavaParseError(
                f"Invalid number: '{token.value}'",
                position=token.position,
                line=token.line,
                column=token.column,
            ) from exc

        return Constant(value=value, type_=num_type)

    def _parse_identifier(self) -> Variable:
        """Parse a variable reference."""
        token = self._advance_token()
        var_name = token.value

        if not self.symbol_table.is_defined(var_name):
            if self.auto_declare:
                self.symbol_table.define(var_name, type_=self._current_type)
            else:
                raise JavaParseError(
                    f"Undefined variable: '{var_name}'",
                    position=token.position,
                    line=token.line,
                    column=token.column,
                )

        return self.symbol_table.lookup(var_name)

    def _parse_new_expression(self) -> Constant:
        """Parse: new BigDecimal("1.10") or new BigDecimal(1.10)"""
        self._expect(JavaTokenType.NEW, "Expected 'new'")

        if not self._check(JavaTokenType.BIGDECIMAL):
            token = self._peek()
            raise JavaParseError(
                f"Expected 'BigDecimal' after 'new', got '{token.value}'",
                position=token.position,
                line=token.line,
                column=token.column,
            )

        return self._parse_bigdecimal_constructor()

    def _parse_bigdecimal_constructor(self) -> Constant:
        """Parse: BigDecimal("1.10") or BigDecimal(1.10)"""
        self._expect(JavaTokenType.BIGDECIMAL, "Expected 'BigDecimal'")
        self._expect(JavaTokenType.LPAREN, "Expected '(' after 'BigDecimal'")

        # The argument can be a string or a number
        if self._check(JavaTokenType.STRING):
            result = self._parse_string_as_decimal()
        elif self._check(JavaTokenType.NUMBER):
            # Parse number but force DECIMAL type
            token = self._advance_token()
            value_str = token.value
            # Remove Java type suffixes
            if value_str[-1] in "dDfFlL":
                value_str = value_str[:-1]
            try:
                value = Decimal(value_str)
            except InvalidOperation as exc:
                raise JavaParseError(
                    f"Invalid BigDecimal value: '{token.value}'",
                    position=token.position,
                    line=token.line,
                    column=token.column,
                ) from exc
            result = Constant(value=value, type_=NumericType.DECIMAL)
        else:
            token = self._peek()
            raise JavaParseError(
                f"Expected string or number in BigDecimal constructor, got '{token.value}'",
                position=token.position,
                line=token.line,
                column=token.column,
            )

        self._expect(JavaTokenType.RPAREN, "Expected ')' after BigDecimal argument")
        return result

    def _parse_string_as_decimal(self) -> Constant:
        """Parse a string literal as a DECIMAL constant."""
        token = self._advance_token()
        value_str = token.value

        try:
            value = Decimal(value_str)
        except InvalidOperation as exc:
            raise JavaParseError(
                f"Invalid decimal string: '{value_str}'",
                position=token.position,
                line=token.line,
                column=token.column,
            ) from exc

        return Constant(value=value, type_=NumericType.DECIMAL)

    def _parse_math_method(self) -> Expression:
        """Parse Math.round(), Math.floor(), Math.ceil(), etc."""
        self._expect(JavaTokenType.MATH, "Expected 'Math'")
        self._expect(JavaTokenType.DOT, "Expected '.' after 'Math'")

        method_token = self._peek()

        if self._check(JavaTokenType.ROUND):
            self._advance_token()
            self._expect(JavaTokenType.LPAREN, "Expected '(' after 'round'")
            arg = self._parse_expression()
            self._expect(JavaTokenType.RPAREN, "Expected ')' after argument")
            # Math.round() returns long, rounds half up
            # For penny detection, we model this as rounding to 0 decimal places
            return RoundingOp(operand=arg, scale=0, mode=RoundingMode.HALF_UP)

        if self._check(JavaTokenType.FLOOR):
            self._advance_token()
            self._expect(JavaTokenType.LPAREN, "Expected '(' after 'floor'")
            arg = self._parse_expression()
            self._expect(JavaTokenType.RPAREN, "Expected ')' after argument")
            return RoundingOp(operand=arg, scale=0, mode=RoundingMode.FLOOR)

        if self._check(JavaTokenType.CEIL):
            self._advance_token()
            self._expect(JavaTokenType.LPAREN, "Expected '(' after 'ceil'")
            arg = self._parse_expression()
            self._expect(JavaTokenType.RPAREN, "Expected ')' after argument")
            return RoundingOp(operand=arg, scale=0, mode=RoundingMode.CEILING)

        raise JavaParseError(
            f"Unknown Math method: '{method_token.value}'",
            position=method_token.position,
            line=method_token.line,
            column=method_token.column,
        )

    def _peek(self) -> JavaToken:
        """Return the current token without advancing."""
        return self._tokens[self._current]

    def _peek_next(self) -> JavaToken:
        """Return the next token without advancing."""
        if self._current + 1 >= len(self._tokens):
            return self._tokens[-1]  # EOF
        return self._tokens[self._current + 1]

    def _check(self, token_type: JavaTokenType) -> bool:
        """Check if current token matches the given type."""
        if self._current >= len(self._tokens):
            return False
        return self._peek().type == token_type

    def _advance_token(self) -> JavaToken:
        """Consume and return the current token."""
        token = self._peek()
        self._current += 1
        return token

    def _expect(self, token_type: JavaTokenType, error_message: str) -> JavaToken:
        """Consume a token of the expected type or raise an error."""
        if not self._check(token_type):
            token = self._peek()
            raise JavaParseError(
                f"{error_message}, got '{token.value}' ({token.type.name})",
                position=token.position,
                line=token.line,
                column=token.column,
            )
        return self._advance_token()


def parse_java_rounding_pattern(source: str, scale: int = 2) -> Expression:
    """Parse common Java rounding patterns for currency.

    Many Java codebases use patterns like:
        Math.round(amount * 100) / 100.0
        Math.floor(amount * 100) / 100.0
        (int)(amount * 100) / 100.0

    This helper recognizes these patterns and converts them to
    proper RoundingOp with the correct scale.

    Args:
        source: Java expression with rounding pattern.
        scale: Decimal scale (default 2 for currency).

    Returns:
        IR Expression with proper rounding semantics.
    """
    parser = JavaMathParser()

    # Try to detect common patterns
    source_lower = source.lower().replace(" ", "")

    # Pattern: Math.round(x * 100) / 100
    if "math.round" in source_lower and "100" in source_lower:
        # Parse the inner expression
        inner_match = re.search(r"Math\.round\((.+?)\s*\*\s*100\)", source, re.IGNORECASE)
        if inner_match:
            inner_expr = parser.parse_expression(inner_match.group(1))
            return RoundingOp(operand=inner_expr, scale=scale, mode=RoundingMode.HALF_UP)

    # Pattern: Math.floor(x * 100) / 100
    if "math.floor" in source_lower and "100" in source_lower:
        inner_match = re.search(r"Math\.floor\((.+?)\s*\*\s*100\)", source, re.IGNORECASE)
        if inner_match:
            inner_expr = parser.parse_expression(inner_match.group(1))
            return RoundingOp(operand=inner_expr, scale=scale, mode=RoundingMode.DOWN)

    # Default: parse as-is
    return parser.parse_expression(source)
