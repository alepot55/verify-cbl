"""COBOL COMPUTE statement parser.

This module implements a recursive descent parser for COBOL COMPUTE statements,
producing IR expressions compatible with the SymbolicEngine.

Grammar (simplified COBOL 85 COMPUTE):
    compute_stmt  ::= 'COMPUTE' target ['ROUNDED'] '=' expression '.'
    expression    ::= term (( '+' | '-' ) term)*
    term          ::= power (( '*' | '/' ) power)*
    power         ::= factor ( '**' power )?         # Right-associative
    factor        ::= ( '+' | '-' )? primary
    primary       ::= '(' expression ')' | NUMBER | IDENTIFIER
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
    FunctionCall,
    PrecisionConstraint,
    RangeConstraint,
    RoundingMode,
    RoundingOp,
    UnaryOp,
    UnaryOperator,
    Variable,
)
from verify_cbl.ir.types import NumericType


class TokenType(Enum):
    """Token types for COBOL statement lexer."""

    # Keywords - COMPUTE
    COMPUTE = auto()
    ROUNDED = auto()

    # Keywords - MOVE
    MOVE = auto()
    TO = auto()

    # Keywords - IF/ELSE
    IF = auto()
    THEN = auto()
    ELSE = auto()
    END_IF = auto()

    # Keywords - FUNCTION
    FUNCTION = auto()

    # Keywords - Comparison
    GREATER = auto()
    LESS = auto()
    EQUAL = auto()
    THAN = auto()
    OR = auto()
    AND = auto()
    NOT = auto()

    # Literals
    NUMBER = auto()
    IDENTIFIER = auto()

    # Operators
    PLUS = auto()
    MINUS = auto()
    STAR = auto()
    STARSTAR = auto()  # Exponentiation **
    SLASH = auto()
    LPAREN = auto()
    RPAREN = auto()
    EQUALS = auto()
    DOT = auto()

    # Comparison operators
    GT = auto()  # >
    LT = auto()  # <
    GE = auto()  # >=
    LE = auto()  # <=

    # Control
    EOF = auto()


class Token(NamedTuple):
    """A lexical token with position information."""

    type: TokenType
    value: str
    position: int
    line: int
    column: int


@dataclass
class VariableInfo:
    """Variable metadata from COBOL Data Division.

    Attributes:
        name: The variable identifier (COBOL names are case-insensitive).
        integer_digits: Number of integer digits (from PIC 9(n)).
        decimal_digits: Number of decimal digits (from PIC V99).
        signed: Whether the variable can hold negative values (PIC S9).
    """

    name: str
    integer_digits: int = 9
    decimal_digits: int = 2
    signed: bool = False

    @classmethod
    def from_pic(cls, name: str, pic: str) -> VariableInfo:
        """Parse a COBOL PIC clause into VariableInfo.

        Examples:
            >>> VariableInfo.from_pic("AMOUNT", "9(5)V99")
            VariableInfo(name='AMOUNT', integer_digits=5, decimal_digits=2, signed=False)

            >>> VariableInfo.from_pic("BALANCE", "S9(7)V9(2)")
            VariableInfo(name='BALANCE', integer_digits=7, decimal_digits=2, signed=True)

        Args:
            name: Variable identifier.
            pic: PIC clause string (e.g., "9(5)V99", "S9(7)V9(2)").

        Returns:
            VariableInfo with parsed precision information.

        Raises:
            ValueError: If the PIC clause cannot be parsed.
        """
        pic_upper = pic.upper().replace(" ", "")
        signed = pic_upper.startswith("S")
        if signed:
            pic_upper = pic_upper[1:]

        # Split by V (decimal point)
        parts = pic_upper.split("V")
        if len(parts) > 2:
            msg = f"Invalid PIC clause: multiple V found in '{pic}'"
            raise ValueError(msg)

        integer_part = parts[0] if parts else ""
        decimal_part = parts[1] if len(parts) > 1 else ""

        integer_digits = cls._count_digits(integer_part)
        decimal_digits = cls._count_digits(decimal_part)

        return cls(
            name=name.upper(),
            integer_digits=integer_digits,
            decimal_digits=decimal_digits,
            signed=signed,
        )

    @staticmethod
    def _count_digits(pic_part: str) -> int:
        """Count the number of 9s in a PIC part.

        Handles both explicit (999) and compressed (9(3)) notation.
        """
        if not pic_part:
            return 0

        count = 0
        i = 0
        while i < len(pic_part):
            if pic_part[i] == "9":
                # Check for (n) notation
                if i + 1 < len(pic_part) and pic_part[i + 1] == "(":
                    close_paren = pic_part.find(")", i + 2)
                    if close_paren == -1:
                        msg = f"Unclosed parenthesis in PIC part: '{pic_part}'"
                        raise ValueError(msg)
                    try:
                        repeat = int(pic_part[i + 2 : close_paren])
                    except ValueError as exc:
                        msg = f"Invalid repeat count in PIC: '{pic_part}'"
                        raise ValueError(msg) from exc
                    count += repeat
                    i = close_paren + 1
                else:
                    count += 1
                    i += 1
            else:
                i += 1

        return count

    @property
    def max_value(self) -> Decimal:
        """Maximum value this variable can hold based on PIC bounds.

        Example: PIC 9(5)V99 → max 99999.99
        """
        int_max = Decimal(10) ** self.integer_digits - 1
        dec_max = (Decimal(10) ** self.decimal_digits - 1) / (Decimal(10) ** self.decimal_digits)
        return int_max + dec_max

    @property
    def min_value(self) -> Decimal:
        """Minimum value this variable can hold based on PIC bounds.

        Signed variables can go negative, unsigned start at 0.
        """
        return -self.max_value if self.signed else Decimal(0)

    def to_variable(self) -> Variable:
        """Convert to an IR Variable with appropriate constraints.

        Returns:
            Variable with PrecisionConstraint and RangeConstraint based on PIC.
        """
        max_value = Decimal(10) ** self.integer_digits - Decimal(1) / (
            Decimal(10) ** self.decimal_digits
        )
        min_value = -max_value if self.signed else Decimal(0)

        constraints = (
            PrecisionConstraint(
                integer_digits=self.integer_digits,
                decimal_digits=self.decimal_digits,
            ),
            RangeConstraint(min_value=min_value, max_value=max_value),
        )

        return Variable(
            name=self.name,
            type_=NumericType.DECIMAL,
            constraints=constraints,
        )


@dataclass
class SymbolTable:
    """Simple symbol table simulating COBOL Data Division.

    This class stores variable metadata and creates IR Variables with
    appropriate constraints based on PIC clauses.

    Example:
        >>> symbols = SymbolTable()
        >>> symbols.define("AMOUNT", "9(5)V99")
        >>> symbols.define("RATE", "9V9(4)")
        >>> var = symbols.lookup("AMOUNT")
        >>> var.name
        'AMOUNT'
    """

    _variables: dict[str, VariableInfo] = field(default_factory=dict)

    def define(self, name: str, pic: str) -> VariableInfo:
        """Define a variable with its PIC clause.

        Args:
            name: Variable identifier (case-insensitive).
            pic: PIC clause string (e.g., "9(5)V99").

        Returns:
            The created VariableInfo.

        Raises:
            ValueError: If the variable is already defined or PIC is invalid.
        """
        upper_name = name.upper()
        if upper_name in self._variables:
            msg = f"Variable '{upper_name}' is already defined"
            raise ValueError(msg)

        info = VariableInfo.from_pic(upper_name, pic)
        self._variables[upper_name] = info
        return info

    def define_info(self, info: VariableInfo) -> None:
        """Define a variable using a pre-created VariableInfo.

        Args:
            info: Variable information to register.

        Raises:
            ValueError: If the variable is already defined.
        """
        upper_name = info.name.upper()
        if upper_name in self._variables:
            msg = f"Variable '{upper_name}' is already defined"
            raise ValueError(msg)
        self._variables[upper_name] = info

    def lookup(self, name: str) -> Variable:
        """Look up a variable and return its IR representation.

        Args:
            name: Variable identifier (case-insensitive).

        Returns:
            IR Variable with constraints from PIC clause.

        Raises:
            KeyError: If the variable is not defined.
        """
        upper_name = name.upper()
        if upper_name not in self._variables:
            raise KeyError(f"Undefined variable: '{upper_name}'")
        return self._variables[upper_name].to_variable()

    def get_info(self, name: str) -> VariableInfo:
        """Get the VariableInfo for a defined variable.

        Args:
            name: Variable identifier (case-insensitive).

        Returns:
            VariableInfo metadata.

        Raises:
            KeyError: If the variable is not defined.
        """
        upper_name = name.upper()
        if upper_name not in self._variables:
            raise KeyError(f"Undefined variable: '{upper_name}'")
        return self._variables[upper_name]

    def is_defined(self, name: str) -> bool:
        """Check if a variable is defined.

        Args:
            name: Variable identifier (case-insensitive).

        Returns:
            True if the variable is defined.
        """
        return name.upper() in self._variables

    def all_variables(self) -> list[Variable]:
        """Get all defined variables as IR Variables.

        Returns:
            List of all variables with their constraints.
        """
        return [info.to_variable() for info in self._variables.values()]

    def clear(self) -> None:
        """Remove all variable definitions."""
        self._variables.clear()


class CobolParseError(Exception):
    """Exception raised for COBOL parsing errors.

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


class _Tokenizer:
    """Lexer for COBOL statements (COMPUTE, MOVE, IF)."""

    # Keywords (case-insensitive)
    KEYWORDS: dict[str, TokenType] = {
        "COMPUTE": TokenType.COMPUTE,
        "ROUNDED": TokenType.ROUNDED,
        "MOVE": TokenType.MOVE,
        "TO": TokenType.TO,
        "IF": TokenType.IF,
        "THEN": TokenType.THEN,
        "ELSE": TokenType.ELSE,
        "END-IF": TokenType.END_IF,
        "FUNCTION": TokenType.FUNCTION,
        "GREATER": TokenType.GREATER,
        "LESS": TokenType.LESS,
        "EQUAL": TokenType.EQUAL,
        "THAN": TokenType.THAN,
        "OR": TokenType.OR,
        "AND": TokenType.AND,
        "NOT": TokenType.NOT,
    }

    # Single-character operators
    OPERATORS: dict[str, TokenType] = {
        "+": TokenType.PLUS,
        "-": TokenType.MINUS,
        "*": TokenType.STAR,
        "/": TokenType.SLASH,
        "(": TokenType.LPAREN,
        ")": TokenType.RPAREN,
        "=": TokenType.EQUALS,
        ".": TokenType.DOT,
        ">": TokenType.GT,
        "<": TokenType.LT,
    }

    # Number pattern: matches integers and decimals
    NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")

    # Identifier pattern: COBOL names (letters, digits, hyphens, but must start with letter)
    IDENTIFIER_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9\-]*")

    def __init__(self, source: str) -> None:
        self.source = source
        self.pos = 0
        self.line = 1
        self.column = 1
        self.tokens: list[Token] = []

    def tokenize(self) -> list[Token]:
        """Tokenize the source string.

        Returns:
            List of tokens including final EOF.

        Raises:
            CobolParseError: If an invalid character is encountered.
        """
        self.tokens = []

        while self.pos < len(self.source):
            self._skip_whitespace()
            if self.pos >= len(self.source):
                break

            char = self.source[self.pos]

            # Check for two-character operators first
            if self.pos + 1 < len(self.source):
                two_char = self.source[self.pos:self.pos + 2]
                if two_char == "**":
                    self._add_token(TokenType.STARSTAR, "**")
                    self._advance()
                    self._advance()
                    continue
                elif two_char == ">=":
                    self._add_token(TokenType.GE, ">=")
                    self._advance()
                    self._advance()
                    continue
                elif two_char == "<=":
                    self._add_token(TokenType.LE, "<=")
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
            if char.isalpha():
                self._scan_identifier()
                continue

            # Unknown character
            raise CobolParseError(
                f"Unexpected character: '{char}'",
                position=self.pos,
                line=self.line,
                column=self.column,
            )

        # Add EOF
        self._add_token(TokenType.EOF, "")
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

    def _add_token(self, token_type: TokenType, value: str) -> None:
        """Add a token at the current position."""
        self.tokens.append(
            Token(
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
                Token(
                    type=TokenType.NUMBER,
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
            upper_value = value.upper()

            # Check if it's a keyword
            if upper_value in self.KEYWORDS:
                token_type = self.KEYWORDS[upper_value]
            else:
                token_type = TokenType.IDENTIFIER

            self.tokens.append(
                Token(
                    type=token_type,
                    value=upper_value,  # Normalize to uppercase
                    position=start_pos,
                    line=start_line,
                    column=start_column,
                )
            )
            for _ in value:
                self._advance()


@dataclass
class ComputeStatement:
    """Parsed COMPUTE statement result.

    Attributes:
        target: The target variable name.
        expression: The IR expression to compute.
        rounded: Whether ROUNDED was specified.
        rounding_mode: The rounding mode to apply (if rounded).
        scale: The decimal scale for rounding (from target variable).
    """

    target: str
    expression: Expression
    rounded: bool
    rounding_mode: RoundingMode = RoundingMode.HALF_UP
    scale: int = 2


@dataclass
class MoveStatement:
    """Parsed MOVE statement result.

    COBOL: MOVE source TO target.

    For verification, MOVE is treated as an assignment where rounding
    may occur if source and target have different decimal scales.

    Attributes:
        source: Source variable or literal.
        target: Target variable name.
        expression: The IR expression (source with rounding to target scale).
    """

    source: str | Decimal
    target: str
    expression: Expression
    scale: int = 2


class ComparisonOperator(Enum):
    """Comparison operators for IF conditions."""

    EQ = auto()  # =, EQUAL TO
    NE = auto()  # NOT =, NOT EQUAL TO
    GT = auto()  # >, GREATER THAN
    GE = auto()  # >=, GREATER THAN OR EQUAL TO
    LT = auto()  # <, LESS THAN
    LE = auto()  # <=, LESS THAN OR EQUAL TO


@dataclass
class Condition:
    """A comparison condition in an IF statement.

    Attributes:
        left: Left-hand expression.
        operator: Comparison operator.
        right: Right-hand expression.
    """

    left: Expression
    operator: ComparisonOperator
    right: Expression


@dataclass
class IfStatement:
    """Parsed IF statement result.

    COBOL: IF condition THEN statements [ELSE statements] END-IF.

    Attributes:
        condition: The comparison condition.
        then_statements: Statements to execute if condition is true.
        else_statements: Statements to execute if condition is false.
    """

    condition: Condition
    then_statements: list["CobolStatement"]
    else_statements: list["CobolStatement"] = field(default_factory=list)


# Union type for all statement types
CobolStatement = ComputeStatement | MoveStatement | IfStatement


class CobolComputeParser:
    """Recursive descent parser for COBOL COMPUTE statements.

    This parser converts COBOL COMPUTE statements into IR expressions
    that can be verified by the SymbolicEngine.

    Example:
        >>> symbols = SymbolTable()
        >>> symbols.define("IMPORTO", "9(5)V99")
        >>> symbols.define("ALIQUOTA", "9V9(4)")
        >>> symbols.define("TOTALE", "9(7)V99")
        >>>
        >>> parser = CobolComputeParser(symbols)
        >>> result = parser.parse("COMPUTE TOTALE ROUNDED = IMPORTO * ALIQUOTA.")
        >>> result.expression
        round((Var(IMPORTO:decimal) * Var(ALIQUOTA:decimal)), 2, half_up)
    """

    def __init__(
        self,
        symbol_table: SymbolTable | None = None,
        *,
        default_scale: int = 2,
        default_rounding: RoundingMode = RoundingMode.HALF_UP,
        auto_declare: bool = False,
    ) -> None:
        """Initialize the parser.

        Args:
            symbol_table: Symbol table for variable lookups.
            default_scale: Default decimal scale for rounding.
            default_rounding: Default rounding mode for ROUNDED keyword.
            auto_declare: If True, automatically declare undefined variables
                         with default precision.
        """
        self.symbol_table = symbol_table or SymbolTable()
        self.default_scale = default_scale
        self.default_rounding = default_rounding
        self.auto_declare = auto_declare

        self._tokens: list[Token] = []
        self._current = 0

    def parse(self, source: str) -> ComputeStatement:
        """Parse a COMPUTE statement.

        Args:
            source: COBOL COMPUTE statement string.

        Returns:
            ComputeStatement with target, expression, and rounding info.

        Raises:
            CobolParseError: If the statement cannot be parsed.
        """
        # Tokenize
        tokenizer = _Tokenizer(source)
        self._tokens = tokenizer.tokenize()
        self._current = 0

        # Parse: COMPUTE target [ROUNDED] = expression .
        self._expect(TokenType.COMPUTE, "Expected 'COMPUTE' keyword")

        # Target variable
        target_token = self._expect(TokenType.IDENTIFIER, "Expected target variable")
        target_name = target_token.value

        # Skip array subscript if present: ARRAY(INDEX) or ARRAY (INDEX)
        if self._check(TokenType.LPAREN):
            self._skip_subscript()

        # Ensure target is defined
        if not self.symbol_table.is_defined(target_name):
            if self.auto_declare:
                self.symbol_table.define(target_name, "9(9)V99")
            else:
                raise CobolParseError(
                    f"Undefined target variable: '{target_name}'",
                    position=target_token.position,
                    line=target_token.line,
                    column=target_token.column,
                )

        # Get target info for scale
        target_info = self.symbol_table.get_info(target_name)
        scale = target_info.decimal_digits

        # Optional ROUNDED
        rounded = False
        if self._check(TokenType.ROUNDED):
            self._advance_token()
            rounded = True

        # Equals sign
        self._expect(TokenType.EQUALS, "Expected '=' after target")

        # Expression
        expression = self._parse_expression()

        # Apply rounding based on ROUNDED keyword:
        # - With ROUNDED: HALF_UP (banker's rounding)
        # - Without ROUNDED: DOWN (truncation) - COBOL default behavior
        rounding_mode = self.default_rounding if rounded else RoundingMode.DOWN
        expression = RoundingOp(
            operand=expression,
            scale=scale,
            mode=rounding_mode,
        )

        # Terminating period
        self._expect(TokenType.DOT, "Expected '.' at end of statement")

        return ComputeStatement(
            target=target_name,
            expression=expression,
            rounded=rounded,
            rounding_mode=rounding_mode,
            scale=scale,
        )

    def parse_expression(self, source: str) -> Expression:
        """Parse just an arithmetic expression (without COMPUTE wrapper).

        This is useful for parsing Java-like expressions or testing.

        Args:
            source: Arithmetic expression string.

        Returns:
            IR Expression tree.

        Raises:
            CobolParseError: If the expression cannot be parsed.
        """
        tokenizer = _Tokenizer(source)
        self._tokens = tokenizer.tokenize()
        self._current = 0

        expression = self._parse_expression()

        # Ensure we consumed all meaningful tokens
        if not self._check(TokenType.EOF) and not self._check(TokenType.DOT):
            token = self._peek()
            raise CobolParseError(
                f"Unexpected token after expression: '{token.value}'",
                position=token.position,
                line=token.line,
                column=token.column,
            )

        return expression

    def _parse_expression(self) -> Expression:
        """Parse: expression ::= term (( '+' | '-' ) term)*"""
        left = self._parse_term()

        while self._check(TokenType.PLUS) or self._check(TokenType.MINUS):
            operator = self._advance_token()
            right = self._parse_term()

            if operator.type == TokenType.PLUS:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.ADD)
            else:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.SUB)

        return left

    def _parse_term(self) -> Expression:
        """Parse: term ::= power (( '*' | '/' ) power)*"""
        left = self._parse_power()

        while self._check(TokenType.STAR) or self._check(TokenType.SLASH):
            operator = self._advance_token()
            right = self._parse_power()

            if operator.type == TokenType.STAR:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.MUL)
            else:
                left = BinaryOp(left=left, right=right, operator=BinaryOperator.DIV)

        return left

    def _parse_power(self) -> Expression:
        """Parse: power ::= factor ( '**' power )?

        Exponentiation is right-associative: 2**3**2 = 2**(3**2) = 512
        """
        left = self._parse_factor()

        if self._check(TokenType.STARSTAR):
            self._advance_token()
            right = self._parse_power()  # Right-associative: recurse on power
            left = BinaryOp(left=left, right=right, operator=BinaryOperator.POWER)

        return left

    def _parse_factor(self) -> Expression:
        """Parse: factor ::= ( '+' | '-' )? primary"""
        # Handle unary plus/minus
        if self._check(TokenType.MINUS):
            self._advance_token()
            operand = self._parse_primary()
            return UnaryOp(operand=operand, operator=UnaryOperator.NEG)

        if self._check(TokenType.PLUS):
            self._advance_token()
            # Unary plus is a no-op
            return self._parse_primary()

        return self._parse_primary()

    def _parse_primary(self) -> Expression:
        """Parse: primary ::= '(' expression ')' | NUMBER | IDENTIFIER | FUNCTION call"""
        # Parenthesized expression
        if self._check(TokenType.LPAREN):
            self._advance_token()
            expr = self._parse_expression()
            self._expect(TokenType.RPAREN, "Expected ')' after expression")
            return expr

        # FUNCTION call: FUNCTION name(args) or FUNCTION name(arg1 arg2)
        if self._check(TokenType.FUNCTION):
            self._advance_token()
            return self._parse_function_call()

        # Number literal
        if self._check(TokenType.NUMBER):
            token = self._advance_token()
            try:
                value = Decimal(token.value)
            except InvalidOperation as exc:
                raise CobolParseError(
                    f"Invalid number: '{token.value}'",
                    position=token.position,
                    line=token.line,
                    column=token.column,
                ) from exc
            return Constant(value=value, type_=NumericType.DECIMAL)

        # Identifier (variable reference)
        if self._check(TokenType.IDENTIFIER):
            token = self._advance_token()
            var_name = token.value

            # Skip array subscript if present: ARRAY(INDEX) or ARRAY (INDEX)
            if self._check(TokenType.LPAREN):
                self._skip_subscript()

            if not self.symbol_table.is_defined(var_name):
                if self.auto_declare:
                    self.symbol_table.define(var_name, "9(9)V99")
                else:
                    raise CobolParseError(
                        f"Undefined variable: '{var_name}'",
                        position=token.position,
                        line=token.line,
                        column=token.column,
                    )

            return self.symbol_table.lookup(var_name)

        # Error: unexpected token
        token = self._peek()
        raise CobolParseError(
            f"Expected expression, got '{token.value}' ({token.type.name})",
            position=token.position,
            line=token.line,
            column=token.column,
        )

    def _parse_function_call(self) -> FunctionCall:
        """Parse: function_call ::= IDENTIFIER '(' args ')'

        COBOL function arguments are separated by spaces or can be parenthesized.
        Examples:
            FUNCTION NUMVAL(WS-INPUT)
            FUNCTION ANNUITY((RATE / 12) PERIODS)
            FUNCTION ABS(AMOUNT)
        """
        # Function name (must be identifier)
        func_token = self._expect(TokenType.IDENTIFIER, "Expected function name after FUNCTION")
        func_name = func_token.value

        # Opening parenthesis
        self._expect(TokenType.LPAREN, f"Expected '(' after function name {func_name}")

        # Parse arguments (space-separated in COBOL)
        arguments: list[Expression] = []

        while not self._check(TokenType.RPAREN) and not self._check(TokenType.EOF):
            # Each argument can be an expression (possibly parenthesized)
            arg = self._parse_function_argument()
            arguments.append(arg)

        # Closing parenthesis
        self._expect(TokenType.RPAREN, f"Expected ')' after function {func_name} arguments")

        return FunctionCall(function_name=func_name, arguments=tuple(arguments))

    def _parse_function_argument(self) -> Expression:
        """Parse a single function argument.

        Arguments can be:
        - Simple identifiers: VAR-NAME
        - Numbers: 12, 0.05
        - Parenthesized expressions: (RATE / 12)
        - Simple expressions: A + B (until space or closing paren)
        """
        # If it starts with '(', parse parenthesized expression
        if self._check(TokenType.LPAREN):
            self._advance_token()
            expr = self._parse_expression()
            self._expect(TokenType.RPAREN, "Expected ')' in function argument")
            return expr

        # Otherwise, parse a single term (identifier, number, or unary)
        # Don't parse full expressions to avoid consuming the next argument
        return self._parse_single_argument()

    def _parse_single_argument(self) -> Expression:
        """Parse a single non-compound argument: identifier, number, or unary."""
        # Handle unary minus
        if self._check(TokenType.MINUS):
            self._advance_token()
            operand = self._parse_single_argument()
            return UnaryOp(operand=operand, operator=UnaryOperator.NEG)

        # Number literal
        if self._check(TokenType.NUMBER):
            token = self._advance_token()
            try:
                value = Decimal(token.value)
            except InvalidOperation as exc:
                raise CobolParseError(
                    f"Invalid number: '{token.value}'",
                    position=token.position,
                    line=token.line,
                    column=token.column,
                ) from exc
            return Constant(value=value, type_=NumericType.DECIMAL)

        # Identifier (variable reference)
        if self._check(TokenType.IDENTIFIER):
            token = self._advance_token()
            var_name = token.value

            # Skip array subscript if present: ARRAY(INDEX) or ARRAY(ALL)
            if self._check(TokenType.LPAREN):
                self._skip_subscript()

            if not self.symbol_table.is_defined(var_name):
                if self.auto_declare:
                    self.symbol_table.define(var_name, "9(9)V99")
                else:
                    raise CobolParseError(
                        f"Undefined variable: '{var_name}'",
                        position=token.position,
                        line=token.line,
                        column=token.column,
                    )

            return self.symbol_table.lookup(var_name)

        # Nested FUNCTION call
        if self._check(TokenType.FUNCTION):
            self._advance_token()
            return self._parse_function_call()

        token = self._peek()
        raise CobolParseError(
            f"Expected function argument, got '{token.value}' ({token.type.name})",
            position=token.position,
            line=token.line,
            column=token.column,
        )

    def _skip_subscript(self) -> None:
        """Skip an array subscript like (INDEX) or (ALL).

        COBOL arrays use parentheses for subscripts:
        - ARRAY(1)
        - ARRAY(INDEX)
        - ARRAY(ALL)

        For verification purposes, we ignore subscripts since the
        mathematical formula is the same regardless of which element.
        """
        if not self._check(TokenType.LPAREN):
            return

        self._advance_token()  # consume '('

        # Skip everything until matching ')'
        depth = 1
        while depth > 0 and not self._check(TokenType.EOF):
            if self._check(TokenType.LPAREN):
                depth += 1
            elif self._check(TokenType.RPAREN):
                depth -= 1
            self._advance_token()

    def _peek(self) -> Token:
        """Return the current token without advancing."""
        return self._tokens[self._current]

    def _check(self, token_type: TokenType) -> bool:
        """Check if current token matches the given type."""
        if self._current >= len(self._tokens):
            return False
        return self._peek().type == token_type

    def _advance_token(self) -> Token:
        """Consume and return the current token."""
        token = self._peek()
        self._current += 1
        return token

    def _expect(self, token_type: TokenType, error_message: str) -> Token:
        """Consume a token of the expected type or raise an error."""
        if not self._check(token_type):
            token = self._peek()
            raise CobolParseError(
                f"{error_message}, got '{token.value}' ({token.type.name})",
                position=token.position,
                line=token.line,
                column=token.column,
            )
        return self._advance_token()

    def parse_statement(self, source: str) -> CobolStatement:
        """Parse any COBOL statement (COMPUTE, MOVE, or IF).

        Args:
            source: COBOL statement string.

        Returns:
            CobolStatement (ComputeStatement, MoveStatement, or IfStatement).

        Raises:
            CobolParseError: If the statement cannot be parsed.
        """
        tokenizer = _Tokenizer(source)
        self._tokens = tokenizer.tokenize()
        self._current = 0

        # Determine statement type from first token
        if self._check(TokenType.COMPUTE):
            return self._parse_compute_statement()
        elif self._check(TokenType.MOVE):
            return self._parse_move_statement()
        elif self._check(TokenType.IF):
            return self._parse_if_statement()
        else:
            token = self._peek()
            raise CobolParseError(
                f"Expected COMPUTE, MOVE, or IF, got '{token.value}'",
                position=token.position,
                line=token.line,
                column=token.column,
            )

    def _parse_compute_statement(self) -> ComputeStatement:
        """Parse: COMPUTE target [ROUNDED] = expression."""
        self._expect(TokenType.COMPUTE, "Expected 'COMPUTE' keyword")

        target_token = self._expect(TokenType.IDENTIFIER, "Expected target variable")
        target_name = target_token.value

        # Skip array subscript if present: ARRAY(INDEX) or ARRAY (INDEX)
        if self._check(TokenType.LPAREN):
            self._skip_subscript()

        if not self.symbol_table.is_defined(target_name):
            if self.auto_declare:
                self.symbol_table.define(target_name, "9(9)V99")
            else:
                raise CobolParseError(
                    f"Undefined target variable: '{target_name}'",
                    position=target_token.position,
                    line=target_token.line,
                    column=target_token.column,
                )

        target_info = self.symbol_table.get_info(target_name)
        scale = target_info.decimal_digits

        rounded = False
        if self._check(TokenType.ROUNDED):
            self._advance_token()
            rounded = True

        self._expect(TokenType.EQUALS, "Expected '=' after target")
        expression = self._parse_expression()

        rounding_mode = self.default_rounding if rounded else RoundingMode.DOWN
        expression = RoundingOp(
            operand=expression,
            scale=scale,
            mode=rounding_mode,
        )

        self._expect(TokenType.DOT, "Expected '.' at end of statement")

        return ComputeStatement(
            target=target_name,
            expression=expression,
            rounded=rounded,
            rounding_mode=rounding_mode,
            scale=scale,
        )

    def parse_move(self, source: str) -> MoveStatement:
        """Parse a MOVE statement.

        COBOL: MOVE source TO target.

        Args:
            source: COBOL MOVE statement string.

        Returns:
            MoveStatement with source, target, and expression.

        Raises:
            CobolParseError: If the statement cannot be parsed.
        """
        tokenizer = _Tokenizer(source)
        self._tokens = tokenizer.tokenize()
        self._current = 0
        return self._parse_move_statement()

    def _parse_move_statement(self) -> MoveStatement:
        """Parse: MOVE source TO target."""
        self._expect(TokenType.MOVE, "Expected 'MOVE' keyword")

        # Source can be a literal or identifier
        if self._check(TokenType.NUMBER):
            token = self._advance_token()
            source_value: str | Decimal = Decimal(token.value)
            source_expr: Expression = Constant(value=source_value, type_=NumericType.DECIMAL)
        elif self._check(TokenType.IDENTIFIER):
            token = self._advance_token()
            source_value = token.value
            if not self.symbol_table.is_defined(source_value):
                if self.auto_declare:
                    self.symbol_table.define(source_value, "9(9)V99")
                else:
                    raise CobolParseError(
                        f"Undefined source variable: '{source_value}'",
                        position=token.position,
                        line=token.line,
                        column=token.column,
                    )
            source_expr = self.symbol_table.lookup(source_value)
        else:
            token = self._peek()
            raise CobolParseError(
                f"Expected source value, got '{token.value}'",
                position=token.position,
                line=token.line,
                column=token.column,
            )

        self._expect(TokenType.TO, "Expected 'TO' keyword")

        target_token = self._expect(TokenType.IDENTIFIER, "Expected target variable")
        target_name = target_token.value

        if not self.symbol_table.is_defined(target_name):
            if self.auto_declare:
                self.symbol_table.define(target_name, "9(9)V99")
            else:
                raise CobolParseError(
                    f"Undefined target variable: '{target_name}'",
                    position=target_token.position,
                    line=target_token.line,
                    column=target_token.column,
                )

        target_info = self.symbol_table.get_info(target_name)
        scale = target_info.decimal_digits

        # MOVE applies truncation (DOWN) rounding by default
        expression = RoundingOp(
            operand=source_expr,
            scale=scale,
            mode=RoundingMode.DOWN,
        )

        self._expect(TokenType.DOT, "Expected '.' at end of statement")

        return MoveStatement(
            source=source_value,
            target=target_name,
            expression=expression,
            scale=scale,
        )

    def parse_if(self, source: str) -> IfStatement:
        """Parse an IF statement.

        COBOL: IF condition [THEN] statements [ELSE statements] END-IF.

        Args:
            source: COBOL IF statement string.

        Returns:
            IfStatement with condition and branch statements.

        Raises:
            CobolParseError: If the statement cannot be parsed.
        """
        tokenizer = _Tokenizer(source)
        self._tokens = tokenizer.tokenize()
        self._current = 0
        return self._parse_if_statement()

    def _parse_if_statement(self) -> IfStatement:
        """Parse: IF condition [THEN] statements [ELSE statements] END-IF."""
        self._expect(TokenType.IF, "Expected 'IF' keyword")

        condition = self._parse_condition()

        # Optional THEN
        if self._check(TokenType.THEN):
            self._advance_token()

        # Parse THEN branch statements
        then_statements: list[CobolStatement] = []
        while not self._check(TokenType.ELSE) and not self._check(TokenType.END_IF) and not self._check(TokenType.EOF):
            stmt = self._parse_inner_statement()
            if stmt:
                then_statements.append(stmt)

        # Optional ELSE branch
        else_statements: list[CobolStatement] = []
        if self._check(TokenType.ELSE):
            self._advance_token()
            while not self._check(TokenType.END_IF) and not self._check(TokenType.EOF):
                stmt = self._parse_inner_statement()
                if stmt:
                    else_statements.append(stmt)

        self._expect(TokenType.END_IF, "Expected 'END-IF'")

        # Optional period after END-IF
        if self._check(TokenType.DOT):
            self._advance_token()

        return IfStatement(
            condition=condition,
            then_statements=then_statements,
            else_statements=else_statements,
        )

    def _parse_inner_statement(self) -> CobolStatement | None:
        """Parse a statement inside an IF block."""
        if self._check(TokenType.COMPUTE):
            return self._parse_compute_statement()
        elif self._check(TokenType.MOVE):
            return self._parse_move_statement()
        elif self._check(TokenType.IF):
            return self._parse_if_statement()
        return None

    def _parse_condition(self) -> Condition:
        """Parse: condition ::= expression comparison_op expression."""
        left = self._parse_expression()
        op = self._parse_comparison_operator()
        right = self._parse_expression()

        return Condition(left=left, operator=op, right=right)

    def _parse_comparison_operator(self) -> ComparisonOperator:
        """Parse comparison operator (=, >, <, >=, <=, EQUAL TO, etc.)."""
        # Check for NOT prefix
        negated = False
        if self._check(TokenType.NOT):
            self._advance_token()
            negated = True

        op: ComparisonOperator | None = None

        # Symbol operators
        if self._check(TokenType.EQUALS):
            self._advance_token()
            op = ComparisonOperator.EQ
        elif self._check(TokenType.GT):
            self._advance_token()
            op = ComparisonOperator.GT
        elif self._check(TokenType.LT):
            self._advance_token()
            op = ComparisonOperator.LT
        elif self._check(TokenType.GE):
            self._advance_token()
            op = ComparisonOperator.GE
        elif self._check(TokenType.LE):
            self._advance_token()
            op = ComparisonOperator.LE
        # Word operators: GREATER THAN, LESS THAN, EQUAL TO
        elif self._check(TokenType.GREATER):
            self._advance_token()
            if self._check(TokenType.THAN):
                self._advance_token()
            if self._check(TokenType.OR):  # GREATER THAN OR EQUAL TO
                self._advance_token()
                self._expect(TokenType.EQUAL, "Expected 'EQUAL'")
                if self._check(TokenType.TO):
                    self._advance_token()
                op = ComparisonOperator.GE
            else:
                op = ComparisonOperator.GT
        elif self._check(TokenType.LESS):
            self._advance_token()
            if self._check(TokenType.THAN):
                self._advance_token()
            if self._check(TokenType.OR):  # LESS THAN OR EQUAL TO
                self._advance_token()
                self._expect(TokenType.EQUAL, "Expected 'EQUAL'")
                if self._check(TokenType.TO):
                    self._advance_token()
                op = ComparisonOperator.LE
            else:
                op = ComparisonOperator.LT
        elif self._check(TokenType.EQUAL):
            self._advance_token()
            if self._check(TokenType.TO):
                self._advance_token()
            op = ComparisonOperator.EQ

        if op is None:
            token = self._peek()
            raise CobolParseError(
                f"Expected comparison operator, got '{token.value}'",
                position=token.position,
                line=token.line,
                column=token.column,
            )

        # Apply negation
        if negated:
            op = {
                ComparisonOperator.EQ: ComparisonOperator.NE,
                ComparisonOperator.NE: ComparisonOperator.EQ,
                ComparisonOperator.GT: ComparisonOperator.LE,
                ComparisonOperator.GE: ComparisonOperator.LT,
                ComparisonOperator.LT: ComparisonOperator.GE,
                ComparisonOperator.LE: ComparisonOperator.GT,
            }[op]

        return op
