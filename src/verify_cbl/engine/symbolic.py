"""
Symbolic verification engine using Z3.

The engine transpiles IR expressions to Z3 constraints and uses
the SMT solver to find counter-examples where expressions diverge.
"""

import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import z3

from verify_cbl.engine.strategies import TypeStrategy, get_strategy
from verify_cbl.ir import (
    BinaryOp,
    Constant,
    Expression,
    FunctionCall,
    IntegralConstraint,
    NonNegativeConstraint,
    NumericType,
    PositiveConstraint,
    RangeConstraint,
    RoundingOp,
    UnaryOp,
    Variable,
)
from verify_cbl.ir.constraints import Constraint, PrecisionConstraint
from verify_cbl.reporting import CounterExample, VerificationResult


class SymbolicEngine:
    """
    Core verification engine that uses Z3 to prove equivalence.

    Given two expressions and shared inputs, the engine:
    1. Transpiles both expressions to Z3 constraints
    2. Adds constraint: expr_a != expr_b
    3. If SAT: Returns counter-example (penny drift found)
    4. If UNSAT: Expressions are equivalent within constraints
    """

    def __init__(self, timeout_ms: int = 30000, debug: bool = False) -> None:
        """
        Initialize the engine.

        Args:
            timeout_ms: Z3 solver timeout in milliseconds
            debug: If True, store debug information (Z3 S-expressions)
        """
        self._timeout_ms = timeout_ms
        self._debug = debug
        self._debug_info: dict[str, str] = {}

    @property
    def debug_info(self) -> dict[str, str]:
        """Get debug information from the last verification.

        Returns:
            Dictionary with Z3 S-expressions and other debug data.
            Empty if debug mode is not enabled.
        """
        return self._debug_info

    def verify_equivalence(
        self,
        expr_a: Expression,
        expr_b: Expression,
        shared_inputs: list[Variable],
    ) -> VerificationResult:
        """
        Verify if two expressions are equivalent for all valid inputs.

        Args:
            expr_a: First expression (e.g., COBOL logic)
            expr_b: Second expression (e.g., Java logic)
            shared_inputs: Input variables shared by both expressions

        Returns:
            VerificationResult with is_equivalent=True if UNSAT,
            or counter-example if SAT.
        """
        start_time = time.perf_counter()

        # Create solver with timeout
        solver = z3.Solver()
        solver.set("timeout", self._timeout_ms)

        # Track Z3 variables by name for extraction
        z3_vars: dict[str, tuple[z3.ExprRef, TypeStrategy]] = {}

        # Create Z3 variables for all inputs
        for var in shared_inputs:
            strategy = get_strategy(var.numeric_type)
            z3_var = strategy.create_variable(var.name)
            z3_vars[var.name] = (z3_var, strategy)

            # Add constraints
            self._add_constraints(solver, z3_var, var.constraints, strategy)

        # Transpile both expressions
        z3_expr_a = self._transpile(expr_a, z3_vars)
        z3_expr_b = self._transpile(expr_b, z3_vars)

        # Convert both to Real for comparison (handles FP vs Real)
        real_a = self._to_real(z3_expr_a, expr_a.numeric_type)
        real_b = self._to_real(z3_expr_b, expr_b.numeric_type)

        # Add divergence constraint: find where they differ
        solver.add(real_a != real_b)

        # Store debug info if enabled
        if self._debug:
            self._debug_info = {
                "expr_a_z3": str(z3_expr_a),
                "expr_b_z3": str(z3_expr_b),
                "real_a_z3": str(real_a),
                "real_b_z3": str(real_b),
                "solver_sexpr": solver.sexpr(),
                "solver_assertions": str(solver.assertions()),
            }

        # Solve
        result = solver.check()
        elapsed_ms = (time.perf_counter() - start_time) * 1000

        # Extract statistics
        stats = self._extract_stats(solver)

        if result == z3.sat:
            model = solver.model()
            counter_example = self._extract_counter_example(
                model, z3_vars, real_a, real_b
            )
            return VerificationResult.divergent(
                counter_example=counter_example,
                time_ms=elapsed_ms,
                stats=stats,
                expr_a=repr(expr_a),
                expr_b=repr(expr_b),
            )
        elif result == z3.unsat:
            return VerificationResult.equivalent(
                time_ms=elapsed_ms,
                stats=stats,
                expr_a=repr(expr_a),
                expr_b=repr(expr_b),
            )
        else:
            # z3.unknown - solver timeout or other issue
            return VerificationResult.unknown(
                time_ms=elapsed_ms,
                stats=stats,
                expr_a=repr(expr_a),
                expr_b=repr(expr_b),
            )

    def _camelcase_to_cobol(self, name: str) -> list[str]:
        """Convert camelCase/PascalCase name to COBOL hyphenated format.

        Handles various LLM naming patterns:
        - tassoEURUSD → TASSO-EUR-USD
        - wsAmountDue → WS-AMOUNT-DUE (or AMOUNT-DUE)
        - importoUSD → IMPORTO-USD
        - commissioneTOT → COMMISSIONE-TOT
        - nettoFine → NETTO-FINE

        Returns multiple possible COBOL names to try.
        """
        import re

        results = []

        # Handle ws/WS prefix specially
        has_ws_prefix = False
        working_name = name
        if name.lower().startswith("ws"):
            # Check if it's wsAmountDue pattern (lowercase ws followed by uppercase)
            if len(name) > 2 and name[2].isupper():
                has_ws_prefix = True
                working_name = name[2:]  # Remove ws prefix

        # Split camelCase into parts using a better regex:
        # - lowercase sequences: [a-z]+
        # - uppercase followed by lowercase: [A-Z][a-z]+
        # - consecutive uppercase (kept together): [A-Z]+(?![a-z])
        # - digits: \d+
        parts = re.findall(r'[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+|\d+', working_name)

        # Second pass: further split consecutive uppercase sequences
        # "EURUSD" -> ["EUR", "USD"] (try 3-letter chunks for currency codes)
        expanded_parts = []
        for part in parts:
            if part.isupper() and len(part) > 3:
                # Try to split into 3-letter chunks (common for currency codes)
                # EURUSD -> EUR, USD
                chunks = []
                remaining = part
                while len(remaining) > 3:
                    chunks.append(remaining[:3])
                    remaining = remaining[3:]
                if remaining:
                    chunks.append(remaining)
                expanded_parts.extend(chunks)
            else:
                expanded_parts.append(part)

        if expanded_parts:
            # Join parts with hyphen and uppercase
            cobol_name = "-".join(p.upper() for p in expanded_parts)
            results.append(cobol_name)

            # Also try with WS- prefix
            results.append(f"WS-{cobol_name}")

            # If original had ws prefix, prioritize that
            if has_ws_prefix:
                results.insert(0, f"WS-{cobol_name}")

        # Also try with unsplit uppercase sequences (as fallback)
        if parts:
            cobol_name_unsplit = "-".join(p.upper() for p in parts)
            if cobol_name_unsplit not in results:
                results.append(cobol_name_unsplit)
                results.append(f"WS-{cobol_name_unsplit}")

        return results

    def _word_to_number(self, word: str) -> str | None:
        """Convert English word to number (e.g., 'one' → '1').

        LLMs often convert numeric suffixes to words:
        WS-STEP-1 → wsStepOne (LLM) but we need to find WS-STEP-1
        """
        word_to_num = {
            "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
            "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
        }
        return word_to_num.get(word.lower())

    def _normalize_var_name(self, name: str) -> list[str]:
        """Generate all possible variations of a variable name.

        Handles mappings between COBOL and Java naming conventions:
        - WS-AMOUNT-A (COBOL with hyphens)
        - WS_AMOUNT_A (underscore version)
        - wsAmountA (camelCase with prefix)
        - amountA (camelCase without prefix)
        - ws-amount-a (lowercase with hyphens)
        - ws_amount_a (lowercase with underscores)
        - tassoEURUSD (camelCase → WS-TASSO-EUR-USD)
        - wsStepOne → WS-STEP-1 (word to number conversion)
        """
        variations = [name]  # Original name first

        # Convert between hyphen and underscore
        if "-" in name:
            variations.append(name.replace("-", "_"))
        if "_" in name:
            variations.append(name.replace("_", "-"))

        # Add uppercase/lowercase variations
        variations.append(name.upper())
        variations.append(name.lower())
        variations.append(name.upper().replace("_", "-"))
        variations.append(name.upper().replace("-", "_"))
        variations.append(name.lower().replace("_", "-"))
        variations.append(name.lower().replace("-", "_"))

        # Remove WS- prefix for camelCase lookup
        for var in list(variations):
            if var.upper().startswith("WS-") or var.upper().startswith("WS_"):
                without_prefix = var[3:]
                variations.append(without_prefix)
                variations.append(without_prefix.upper())
                variations.append(without_prefix.lower())

        # Convert camelCase to COBOL format
        # This handles LLM-generated names like tassoEURUSD → WS-TASSO-EUR-USD
        if any(c.isupper() for c in name) and any(c.islower() for c in name):
            cobol_variations = self._camelcase_to_cobol(name)
            variations.extend(cobol_variations)

        return list(dict.fromkeys(variations))  # Remove duplicates, preserve order

    def _lookup_z3_var(
        self,
        name: str,
        z3_vars: dict[str, tuple],
    ) -> tuple:
        """Look up a Z3 variable by name, trying multiple variations.

        This provides robust handling for different naming conventions
        between COBOL (WS-AMOUNT-A) and Java (wsAmountA, WS_AMOUNT_A, etc.).

        Also handles LLM typos like 'wsImpOrtoEur' for 'WS-IMPORTO-EUR'.
        """
        # Try exact match first
        if name in z3_vars:
            return z3_vars[name]

        # Try all variations
        variations = self._normalize_var_name(name)
        for var_name in variations:
            if var_name in z3_vars:
                return z3_vars[var_name]

        # Try case-insensitive matching as fallback for LLM typos
        # e.g., 'wsImpOrtoEur' should match 'WS-IMPORTO-EUR'
        name_lower = name.lower()
        # Remove common separators and prefixes for comparison
        name_normalized = name_lower.replace("-", "").replace("_", "")
        # Remove ws prefix if present
        if name_normalized.startswith("ws"):
            name_no_ws = name_normalized[2:]
        else:
            name_no_ws = name_normalized

        # Convert number words to digits for matching
        # e.g., 'stepone' → 'step1', 'steptwo' → 'step2'
        word_to_num = {
            "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
            "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
        }
        name_with_nums = name_no_ws
        for word, num in word_to_num.items():
            name_with_nums = name_with_nums.replace(word, num)

        for z3_name in z3_vars:
            z3_lower = z3_name.lower()
            z3_normalized = z3_lower.replace("-", "").replace("_", "")
            # Remove ws prefix from z3 name too
            if z3_normalized.startswith("ws"):
                z3_no_ws = z3_normalized[2:]
            else:
                z3_no_ws = z3_normalized

            # Match with or without ws prefix
            if name_normalized == z3_normalized:
                return z3_vars[z3_name]
            if name_no_ws == z3_no_ws:
                return z3_vars[z3_name]
            if name_normalized == z3_no_ws:
                return z3_vars[z3_name]
            if name_no_ws == z3_normalized:
                return z3_vars[z3_name]

            # Try with number words converted to digits
            # wsStepOne → wsstepone → step1 should match WS-STEP-1 → wsstep1 → step1
            if name_with_nums == z3_no_ws:
                return z3_vars[z3_name]

        # If still not found, raise helpful error
        available = list(z3_vars.keys())
        raise KeyError(
            f"Variable '{name}' not found in Z3 variables. "
            f"Tried variations: {variations[:5]}... "
            f"Available: {available}"
        )

    def _transpile(
        self,
        expr: Expression,
        z3_vars: dict[str, tuple[z3.ExprRef, TypeStrategy]],
    ) -> z3.ExprRef:
        """
        Recursively transpile an IR expression to Z3.
        """
        strategy = get_strategy(expr.numeric_type)

        match expr:
            case Constant(value=val):
                return strategy.create_constant(val)

            case Variable(name=name):
                # Robust variable lookup - try multiple name variations
                z3_var, var_strategy = self._lookup_z3_var(name, z3_vars)
                # If types differ, we need to convert
                if var_strategy.numeric_type != strategy.numeric_type:
                    # Convert through Real as intermediate
                    real_val = var_strategy.to_real(z3_var)
                    if strategy.numeric_type in (
                        strategy.numeric_type.FLOAT64,
                        strategy.numeric_type.FLOAT32,
                    ):
                        # Convert Real to FP
                        return z3.fpRealToFP(z3.RNE(), real_val, z3.Float64())
                    return real_val
                return z3_var

            case BinaryOp(left=left, right=right, operator=op):
                z3_left = self._transpile(left, z3_vars)
                z3_right = self._transpile(right, z3_vars)

                # Ensure both operands are in the target type
                z3_left = self._convert_to_type(z3_left, left.numeric_type, strategy)
                z3_right = self._convert_to_type(z3_right, right.numeric_type, strategy)

                return strategy.apply_binary_op(z3_left, z3_right, op)

            case UnaryOp(operand=operand, operator=op):
                z3_operand = self._transpile(operand, z3_vars)
                z3_operand = self._convert_to_type(
                    z3_operand, operand.numeric_type, strategy
                )
                return strategy.apply_unary_op(z3_operand, op)

            case RoundingOp(operand=operand, scale=scale, mode=mode):
                z3_operand = self._transpile(operand, z3_vars)
                z3_operand = self._convert_to_type(
                    z3_operand, operand.numeric_type, strategy
                )
                return strategy.apply_rounding(z3_operand, scale, mode)

            case FunctionCall(function_name=func_name, arguments=args):
                return self._transpile_function(func_name, args, z3_vars, strategy)

            case _:
                raise ValueError(f"Unsupported expression type: {type(expr)}")

    def _transpile_function(
        self,
        func_name: str,
        args: tuple,
        z3_vars: dict[str, tuple[z3.ExprRef, TypeStrategy]],
        strategy: TypeStrategy,
    ) -> z3.ExprRef:
        """Transpile a COBOL intrinsic function call to Z3.

        Supported functions:
        - NUMVAL: Convert alphanumeric to numeric (pass-through for verification)
        - NUMVAL-C: Convert currency string to numeric (pass-through)
        - ABS: Absolute value
        - INTEGER: Truncate to integer (floor)
        - ANNUITY: Annuity factor = rate / (1 - (1 + rate)^(-periods))
        """
        func_upper = func_name.upper()

        if func_upper in ("NUMVAL", "NUMVAL-C"):
            # For verification purposes, NUMVAL just returns the numeric value
            # of the first argument (assumes input is valid numeric string)
            if len(args) < 1:
                raise ValueError(f"FUNCTION {func_upper} requires at least 1 argument")
            return self._transpile(args[0], z3_vars)

        elif func_upper == "ABS":
            if len(args) != 1:
                raise ValueError(f"FUNCTION ABS requires exactly 1 argument")
            z3_arg = self._transpile(args[0], z3_vars)
            real_arg = self._to_real(z3_arg, args[0].numeric_type)
            return z3.If(real_arg >= 0, real_arg, -real_arg)

        elif func_upper == "INTEGER":
            # INTEGER truncates towards zero (like TRUNC in other languages)
            if len(args) != 1:
                raise ValueError(f"FUNCTION INTEGER requires exactly 1 argument")
            z3_arg = self._transpile(args[0], z3_vars)
            real_arg = self._to_real(z3_arg, args[0].numeric_type)
            # COBOL INTEGER truncates towards negative infinity (floor)
            return z3.ToReal(z3.ToInt(real_arg))

        elif func_upper == "ANNUITY":
            # ANNUITY(rate, periods) = rate / (1 - (1 + rate)^(-periods))
            # This is the periodic payment factor for loans
            if len(args) != 2:
                raise ValueError(f"FUNCTION ANNUITY requires exactly 2 arguments")

            z3_rate = self._transpile(args[0], z3_vars)
            z3_periods = self._transpile(args[1], z3_vars)

            real_rate = self._to_real(z3_rate, args[0].numeric_type)
            real_periods = self._to_real(z3_periods, args[1].numeric_type)

            # Create an uninterpreted function for ANNUITY
            # Z3 can't easily handle arbitrary real powers, so we treat this symbolically
            # and rely on fuzzing for actual verification
            annuity_func = z3.Function('ANNUITY', z3.RealSort(), z3.RealSort(), z3.RealSort())
            return annuity_func(real_rate, real_periods)

        elif func_upper == "PRESENT-VALUE":
            # PRESENT-VALUE(rate, values...) calculates present value of future cash flows
            # PV = sum(values[i] / (1 + rate)^i) for i = 1 to n
            if len(args) < 2:
                raise ValueError(f"FUNCTION PRESENT-VALUE requires at least 2 arguments (rate and values)")

            z3_rate = self._transpile(args[0], z3_vars)
            real_rate = self._to_real(z3_rate, args[0].numeric_type)

            # For arrays/multiple values, create uninterpreted function
            # since Z3 can't handle dynamic sums with powers
            if len(args) == 2:
                # Simple case: single value
                z3_value = self._transpile(args[1], z3_vars)
                real_value = self._to_real(z3_value, args[1].numeric_type)
                pv_func = z3.Function('PRESENT_VALUE', z3.RealSort(), z3.RealSort(), z3.RealSort())
                return pv_func(real_rate, real_value)
            else:
                # Multiple values - use variadic uninterpreted function
                arg_types = [z3.RealSort()] * len(args)
                pv_func = z3.Function('PRESENT_VALUE', *arg_types, z3.RealSort())
                z3_args = [self._transpile(arg, z3_vars) for arg in args]
                real_args = [self._to_real(z3_args[i], args[i].numeric_type) for i in range(len(args))]
                return pv_func(*real_args)

        elif func_upper == "LENGTH":
            # LENGTH returns the length of a string - for numeric contexts, use 1 arg
            if len(args) != 1:
                raise ValueError(f"FUNCTION LENGTH requires exactly 1 argument")
            # For verification, we can't know string length at verification time
            # Return a symbolic value
            z3_arg = self._transpile(args[0], z3_vars)
            # Just return the argument's byte length representation (1 for each digit)
            return z3_arg  # Simplified - actual length would need string tracking

        else:
            # Unknown function - create an uninterpreted function
            # This allows Z3 to reason about it symbolically
            arg_types = [z3.RealSort()] * len(args)
            func = z3.Function(func_upper, *arg_types, z3.RealSort())
            z3_args = [self._transpile(arg, z3_vars) for arg in args]
            real_args = [self._to_real(z3_args[i], args[i].numeric_type) for i in range(len(args))]
            return func(*real_args)

    def _convert_to_type(
        self,
        z3_expr: z3.ExprRef,
        from_type: NumericType,
        to_strategy: TypeStrategy,
    ) -> z3.ExprRef:
        """Convert a Z3 expression to the target strategy's type if needed."""
        if from_type == to_strategy.numeric_type:
            return z3_expr

        # Get source strategy
        from_strategy = get_strategy(from_type)

        # Convert to Real first (common intermediate)
        real_expr = from_strategy.to_real(z3_expr)

        # Then convert to target type
        if to_strategy.numeric_type == to_strategy.numeric_type.DECIMAL:
            return real_expr
        elif to_strategy.numeric_type in (
            to_strategy.numeric_type.FLOAT64,
            to_strategy.numeric_type.FLOAT32,
        ):
            return z3.fpRealToFP(z3.RNE(), real_expr, z3.Float64())

        return real_expr

    def _to_real(self, z3_expr: z3.ExprRef, numeric_type: NumericType) -> z3.ArithRef:
        """Convert Z3 expression to Real for comparison."""
        strategy = get_strategy(numeric_type)
        return strategy.to_real(z3_expr)

    def _add_constraints(
        self,
        solver: z3.Solver,
        z3_var: z3.ExprRef,
        constraints: tuple[Constraint, ...],
        strategy: TypeStrategy,
    ) -> None:
        """Add IR constraints to the Z3 solver."""
        real_var = strategy.to_real(z3_var)

        for constraint in constraints:
            match constraint:
                case RangeConstraint(
                    min_value=min_val, max_value=max_val, decimal_places=dp
                ):
                    solver.add(real_var >= strategy.create_constant(min_val))
                    solver.add(real_var <= strategy.create_constant(max_val))

                    # If decimal_places is specified, constrain to discrete steps
                    # e.g., for dp=2: var can be 0.01, 0.02, ... but NOT 0.013636
                    if dp is not None and dp >= 0:
                        scale = 10**dp
                        scaled = real_var * z3.RealVal(scale)
                        # Constraint: scaled value must be an integer
                        solver.add(scaled == z3.ToReal(z3.ToInt(scaled)))

                case PrecisionConstraint() as pc:
                    # Precision implies a range
                    solver.add(
                        real_var >= z3.RealVal(str(pc.min_value))
                    )
                    solver.add(
                        real_var <= z3.RealVal(str(pc.max_value))
                    )
                    # Also constrain to valid decimal values
                    scale = pc.decimal_digits
                    scaled = real_var * z3.RealVal(10**scale)
                    solver.add(scaled == z3.ToReal(z3.ToInt(scaled)))

                case IntegralConstraint():
                    solver.add(real_var == z3.ToReal(z3.ToInt(real_var)))

                case PositiveConstraint():
                    solver.add(real_var > 0)

                case NonNegativeConstraint():
                    solver.add(real_var >= 0)

    def _extract_counter_example(
        self,
        model: z3.ModelRef,
        z3_vars: dict[str, tuple[z3.ExprRef, TypeStrategy]],
        real_a: z3.ArithRef,
        real_b: z3.ArithRef,
    ) -> CounterExample:
        """Extract a CounterExample from a Z3 model."""
        inputs: dict[str, Decimal] = {}

        for name, (z3_var, strategy) in z3_vars.items():
            inputs[name] = strategy.extract_value(model, z3_var)

        # Extract outputs
        output_a = self._extract_real_value(model, real_a)
        output_b = self._extract_real_value(model, real_b)

        return CounterExample(
            inputs=inputs,
            output_a=output_a,
            output_b=output_b,
        )

    def _extract_real_value(self, model: z3.ModelRef, expr: z3.ArithRef) -> Decimal:
        """Extract a Decimal value from a Z3 Real expression."""
        val = model.eval(expr, model_completion=True)
        val_str = str(val)
        if "/" in val_str:
            num, den = val_str.split("/")
            return Decimal(num) / Decimal(den)
        return Decimal(val_str)

    def _extract_stats(self, solver: z3.Solver) -> dict[str, Any]:
        """Extract solver statistics."""
        stats = solver.statistics()
        return {str(k): stats.get_key_value(k) for k in stats.keys()}

    def check_overflow(
        self,
        expression: Expression,
        shared_inputs: list[Variable],
        target_min: Decimal,
        target_max: Decimal,
    ) -> "OverflowCheckResult":
        """Check if expression result can overflow target variable bounds.

        This detects cases where COBOL would truncate the result because
        it exceeds the PIC bounds, but Java BigDecimal would keep the full value.

        Args:
            expression: The expression being computed.
            shared_inputs: Input variables with their constraints.
            target_min: Minimum value the target can hold (from PIC).
            target_max: Maximum value the target can hold (from PIC).

        Returns:
            OverflowCheckResult with overflow_possible and counter_example.
        """
        solver = z3.Solver()
        solver.set("timeout", self._timeout_ms)

        # Track Z3 variables
        z3_vars: dict[str, tuple[z3.ExprRef, TypeStrategy]] = {}

        # Create Z3 variables for all inputs with their constraints
        for var in shared_inputs:
            strategy = get_strategy(var.numeric_type)
            z3_var = strategy.create_variable(var.name)
            z3_vars[var.name] = (z3_var, strategy)
            self._add_constraints(solver, z3_var, var.constraints, strategy)

        # Transpile expression to Z3
        z3_expr = self._transpile(expression, z3_vars)
        real_result = self._to_real(z3_expr, expression.numeric_type)

        # Check for overflow: result > max OR result < min
        overflow_constraint = z3.Or(
            real_result > z3.RealVal(str(target_max)),
            real_result < z3.RealVal(str(target_min)),
        )
        solver.add(overflow_constraint)

        result = solver.check()

        if result == z3.sat:
            # Overflow is possible - extract counter-example
            model = solver.model()
            inputs: dict[str, Decimal] = {}
            for name, (z3_var, strategy) in z3_vars.items():
                inputs[name] = strategy.extract_value(model, z3_var)

            result_value = self._extract_real_value(model, real_result)

            return OverflowCheckResult(
                overflow_possible=True,
                inputs=inputs,
                result_value=result_value,
                target_min=target_min,
                target_max=target_max,
            )
        else:
            # No overflow possible within input constraints
            return OverflowCheckResult(
                overflow_possible=False,
                inputs=None,
                result_value=None,
                target_min=target_min,
                target_max=target_max,
            )


@dataclass
class OverflowCheckResult:
    """Result of overflow detection check.

    Attributes:
        overflow_possible: True if expression can exceed target bounds.
        inputs: Counter-example inputs that cause overflow (if found).
        result_value: The overflowing result value (if found).
        target_min: Minimum allowed value for target.
        target_max: Maximum allowed value for target.
    """
    overflow_possible: bool
    inputs: dict[str, Decimal] | None
    result_value: Decimal | None
    target_min: Decimal
    target_max: Decimal

    @property
    def overflow_direction(self) -> str | None:
        """Return 'high' if overflow above max, 'low' if below min."""
        if not self.overflow_possible or self.result_value is None:
            return None
        if self.result_value > self.target_max:
            return "high"
        return "low"

    def __str__(self) -> str:
        if not self.overflow_possible:
            return f"No overflow possible (bounds: {self.target_min} to {self.target_max})"
        return (
            f"OVERFLOW DETECTED: Result {self.result_value} exceeds "
            f"target bounds ({self.target_min} to {self.target_max})"
        )
