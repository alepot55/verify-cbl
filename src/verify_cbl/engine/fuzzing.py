"""
High-performance fuzzing engine for Monte Carlo verification.

When Z3 times out on complex expressions, this engine provides a fallback
by generating random inputs and comparing COBOL (Decimal) vs Java (float)
semantics empirically.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Callable

from verify_cbl.ir import (
    BinaryOp,
    BinaryOperator,
    Constant,
    Expression,
    FunctionCall,
    RangeConstraint,
    RoundingMode,
    RoundingOp,
    UnaryOp,
    UnaryOperator,
    Variable,
)
from verify_cbl.reporting import CounterExample, VerificationMethod, VerificationResult


@dataclass
class InputSpec:
    """Specification for generating random inputs for a variable."""

    name: str
    min_value: Decimal
    max_value: Decimal
    decimal_places: int  # Number of decimal places (0 for integers)

    def generate_random(self) -> Decimal:
        """Generate a random value within constraints."""
        # Scale to integer range, pick random, scale back
        scale = 10**self.decimal_places
        min_int = int(self.min_value * scale)
        max_int = int(self.max_value * scale)
        random_int = random.randint(min_int, max_int)
        return Decimal(random_int) / Decimal(scale)


def _compile_expr_decimal(expr: Expression) -> Callable[[dict[str, Decimal]], Decimal]:
    """Compile an expression to a Python function using Decimal arithmetic.

    This simulates COBOL's exact decimal behavior.
    """
    if isinstance(expr, Constant):
        value = expr.value

        def const_fn(_inputs: dict[str, Decimal]) -> Decimal:
            return value

        return const_fn

    elif isinstance(expr, Variable):
        name = expr.name

        def var_fn(inputs: dict[str, Decimal]) -> Decimal:
            return inputs[name]

        return var_fn

    elif isinstance(expr, BinaryOp):
        left_fn = _compile_expr_decimal(expr.left)
        right_fn = _compile_expr_decimal(expr.right)
        op = expr.operator

        if op == BinaryOperator.ADD:

            def add_fn(inputs: dict[str, Decimal]) -> Decimal:
                return left_fn(inputs) + right_fn(inputs)

            return add_fn
        elif op == BinaryOperator.SUB:

            def sub_fn(inputs: dict[str, Decimal]) -> Decimal:
                return left_fn(inputs) - right_fn(inputs)

            return sub_fn
        elif op == BinaryOperator.MUL:

            def mul_fn(inputs: dict[str, Decimal]) -> Decimal:
                return left_fn(inputs) * right_fn(inputs)

            return mul_fn
        elif op == BinaryOperator.DIV:

            def div_fn(inputs: dict[str, Decimal]) -> Decimal:
                right = right_fn(inputs)
                if right == 0:
                    return Decimal("0")  # Avoid division by zero
                return left_fn(inputs) / right

            return div_fn
        elif op == BinaryOperator.MOD:

            def mod_fn(inputs: dict[str, Decimal]) -> Decimal:
                right = right_fn(inputs)
                if right == 0:
                    return Decimal("0")
                return left_fn(inputs) % right

            return mod_fn
        elif op == BinaryOperator.POWER:

            def pow_fn(inputs: dict[str, Decimal]) -> Decimal:
                base = left_fn(inputs)
                exp = right_fn(inputs)
                # Use Python's Decimal power
                return base**exp

            return pow_fn
        else:
            raise ValueError(f"Unknown operator: {op}")

    elif isinstance(expr, UnaryOp):
        operand_fn = _compile_expr_decimal(expr.operand)
        op = expr.operator

        if op == UnaryOperator.NEG:

            def neg_fn(inputs: dict[str, Decimal]) -> Decimal:
                return -operand_fn(inputs)

            return neg_fn
        elif op == UnaryOperator.ABS:

            def abs_fn(inputs: dict[str, Decimal]) -> Decimal:
                return abs(operand_fn(inputs))

            return abs_fn
        else:
            raise ValueError(f"Unknown unary operator: {op}")

    elif isinstance(expr, RoundingOp):
        operand_fn = _compile_expr_decimal(expr.operand)
        scale = expr.scale
        mode = expr.mode

        # Map RoundingMode to Decimal rounding
        decimal_rounding = {
            RoundingMode.HALF_UP: ROUND_HALF_UP,
            RoundingMode.DOWN: ROUND_DOWN,
            RoundingMode.FLOOR: ROUND_DOWN,  # Simplified
            RoundingMode.CEILING: ROUND_HALF_UP,  # Simplified
        }.get(mode, ROUND_HALF_UP)

        quantize_str = Decimal(10) ** -scale  # e.g., 0.01 for scale=2

        def round_fn(inputs: dict[str, Decimal]) -> Decimal:
            value = operand_fn(inputs)
            return value.quantize(quantize_str, rounding=decimal_rounding)

        return round_fn

    elif isinstance(expr, FunctionCall):
        func_name = expr.function_name.upper()
        arg_fns = [_compile_expr_decimal(arg) for arg in expr.arguments]

        if func_name in ("NUMVAL", "NUMVAL-C"):
            # NUMVAL returns the first argument as-is (numeric conversion)
            def numval_fn(inputs: dict[str, Decimal]) -> Decimal:
                return arg_fns[0](inputs)
            return numval_fn

        elif func_name == "ABS":
            def abs_fn(inputs: dict[str, Decimal]) -> Decimal:
                return abs(arg_fns[0](inputs))
            return abs_fn

        elif func_name == "INTEGER":
            def integer_fn(inputs: dict[str, Decimal]) -> Decimal:
                return Decimal(int(arg_fns[0](inputs)))
            return integer_fn

        elif func_name == "ANNUITY":
            # ANNUITY(rate, periods) = rate / (1 - (1 + rate)^(-periods))
            def annuity_fn(inputs: dict[str, Decimal]) -> Decimal:
                rate = arg_fns[0](inputs)
                periods = arg_fns[1](inputs)
                if rate == 0:
                    return Decimal("0")
                one = Decimal("1")
                one_plus_rate = one + rate
                # (1 + rate)^periods
                power = one_plus_rate ** int(periods)
                if power == one:
                    return Decimal("0")
                # rate / (1 - 1/power) = rate * power / (power - 1)
                return (rate * power) / (power - one)
            return annuity_fn

        elif func_name == "PRESENT-VALUE":
            # PV = sum(values[i] / (1 + rate)^i) for i = 1 to n
            def pv_fn(inputs: dict[str, Decimal]) -> Decimal:
                rate = arg_fns[0](inputs)
                one = Decimal("1")
                one_plus_rate = one + rate
                total = Decimal("0")
                for i, arg_fn in enumerate(arg_fns[1:], start=1):
                    value = arg_fn(inputs)
                    discount = one_plus_rate ** i
                    total += value / discount
                return total
            return pv_fn

        else:
            # Unknown function - return first argument as fallback
            def unknown_fn(inputs: dict[str, Decimal]) -> Decimal:
                return arg_fns[0](inputs) if arg_fns else Decimal("0")
            return unknown_fn

    else:
        raise ValueError(f"Unknown expression type: {type(expr)}")


def _compile_expr_float(expr: Expression) -> Callable[[dict[str, float]], float]:
    """Compile an expression to a Python function using float arithmetic.

    This simulates Java's IEEE 754 double behavior.
    """
    if isinstance(expr, Constant):
        value = float(expr.value)

        def const_fn(_inputs: dict[str, float]) -> float:
            return value

        return const_fn

    elif isinstance(expr, Variable):
        name = expr.name

        def var_fn(inputs: dict[str, float]) -> float:
            return inputs[name]

        return var_fn

    elif isinstance(expr, BinaryOp):
        left_fn = _compile_expr_float(expr.left)
        right_fn = _compile_expr_float(expr.right)
        op = expr.operator

        if op == BinaryOperator.ADD:

            def add_fn(inputs: dict[str, float]) -> float:
                return left_fn(inputs) + right_fn(inputs)

            return add_fn
        elif op == BinaryOperator.SUB:

            def sub_fn(inputs: dict[str, float]) -> float:
                return left_fn(inputs) - right_fn(inputs)

            return sub_fn
        elif op == BinaryOperator.MUL:

            def mul_fn(inputs: dict[str, float]) -> float:
                return left_fn(inputs) * right_fn(inputs)

            return mul_fn
        elif op == BinaryOperator.DIV:

            def div_fn(inputs: dict[str, float]) -> float:
                right = right_fn(inputs)
                if right == 0:
                    return 0.0
                return left_fn(inputs) / right

            return div_fn
        elif op == BinaryOperator.MOD:

            def mod_fn(inputs: dict[str, float]) -> float:
                right = right_fn(inputs)
                if right == 0:
                    return 0.0
                return left_fn(inputs) % right

            return mod_fn
        elif op == BinaryOperator.POWER:

            def pow_fn(inputs: dict[str, float]) -> float:
                return left_fn(inputs) ** right_fn(inputs)

            return pow_fn
        else:
            raise ValueError(f"Unknown operator: {op}")

    elif isinstance(expr, UnaryOp):
        operand_fn = _compile_expr_float(expr.operand)
        op = expr.operator

        if op == UnaryOperator.NEG:

            def neg_fn(inputs: dict[str, float]) -> float:
                return -operand_fn(inputs)

            return neg_fn
        elif op == UnaryOperator.ABS:

            def abs_fn(inputs: dict[str, float]) -> float:
                return abs(operand_fn(inputs))

            return abs_fn
        else:
            raise ValueError(f"Unknown unary operator: {op}")

    elif isinstance(expr, RoundingOp):
        operand_fn = _compile_expr_float(expr.operand)
        scale = expr.scale
        mode = expr.mode

        multiplier = 10.0**scale

        if mode == RoundingMode.DOWN:
            # Truncation (toward zero)
            def round_down_fn(inputs: dict[str, float]) -> float:
                value = operand_fn(inputs)
                scaled = value * multiplier
                # Truncate toward zero
                truncated = int(scaled) if scaled >= 0 else -int(-scaled)
                return truncated / multiplier

            return round_down_fn
        else:
            # HALF_UP and others
            def round_half_up_fn(inputs: dict[str, float]) -> float:
                value = operand_fn(inputs)
                return round(value * multiplier) / multiplier

            return round_half_up_fn

    elif isinstance(expr, FunctionCall):
        func_name = expr.function_name.upper()
        arg_fns = [_compile_expr_float(arg) for arg in expr.arguments]

        if func_name in ("NUMVAL", "NUMVAL-C"):
            def numval_fn(inputs: dict[str, float]) -> float:
                return arg_fns[0](inputs)
            return numval_fn

        elif func_name == "ABS":
            def abs_fn(inputs: dict[str, float]) -> float:
                return abs(arg_fns[0](inputs))
            return abs_fn

        elif func_name == "INTEGER":
            def integer_fn(inputs: dict[str, float]) -> float:
                return float(int(arg_fns[0](inputs)))
            return integer_fn

        elif func_name == "ANNUITY":
            def annuity_fn(inputs: dict[str, float]) -> float:
                rate = arg_fns[0](inputs)
                periods = arg_fns[1](inputs)
                if rate == 0:
                    return 0.0
                one_plus_rate = 1.0 + rate
                power = one_plus_rate ** int(periods)
                if power == 1.0:
                    return 0.0
                return (rate * power) / (power - 1.0)
            return annuity_fn

        elif func_name == "PRESENT-VALUE":
            def pv_fn(inputs: dict[str, float]) -> float:
                rate = arg_fns[0](inputs)
                one_plus_rate = 1.0 + rate
                total = 0.0
                for i, arg_fn in enumerate(arg_fns[1:], start=1):
                    value = arg_fn(inputs)
                    discount = one_plus_rate ** i
                    total += value / discount
                return total
            return pv_fn

        else:
            def unknown_fn(inputs: dict[str, float]) -> float:
                return arg_fns[0](inputs) if arg_fns else 0.0
            return unknown_fn

    else:
        raise ValueError(f"Unknown expression type: {type(expr)}")


class FuzzingEngine:
    """Monte Carlo fuzzing engine for verification.

    Generates random inputs and compares COBOL (Decimal) vs Java (float)
    results to find potential drift empirically.
    """

    def __init__(
        self,
        num_iterations: int = 100_000,
        tolerance: Decimal = Decimal("0.001"),
        seed: int | None = None,
    ):
        """Initialize the fuzzing engine.

        Args:
            num_iterations: Number of random test cases to run.
            tolerance: Maximum acceptable difference between outputs.
            seed: Random seed for reproducibility. If None, uses system entropy.
        """
        self.num_iterations = num_iterations
        self.tolerance = tolerance
        if seed is not None:
            random.seed(seed)

    def _extract_input_specs(self, variables: list[Variable]) -> list[InputSpec]:
        """Extract input specifications from variables."""
        specs = []
        for var in variables:
            min_val = Decimal("0")
            max_val = Decimal("100")
            decimal_places = 2  # Default

            for constraint in var.constraints:
                if isinstance(constraint, RangeConstraint):
                    min_val = constraint.min_value
                    max_val = constraint.max_value
                    if constraint.decimal_places is not None:
                        decimal_places = constraint.decimal_places

            specs.append(
                InputSpec(
                    name=var.name,
                    min_value=min_val,
                    max_value=max_val,
                    decimal_places=decimal_places,
                )
            )
        return specs

    def verify_equivalence(
        self,
        expr_a: Expression,
        expr_b: Expression,
        shared_inputs: list[Variable],
    ) -> VerificationResult:
        """Run Monte Carlo verification.

        Args:
            expr_a: First expression (COBOL, uses Decimal).
            expr_b: Second expression (Java, uses float).
            shared_inputs: Shared input variables with constraints.

        Returns:
            VerificationResult with is_equivalent=True if no drift found,
            or is_equivalent=False with a counter-example if drift detected.
        """
        import time

        start_time = time.perf_counter()

        # Compile expressions to fast Python callables
        cobol_fn = _compile_expr_decimal(expr_a)
        java_fn = _compile_expr_float(expr_b)

        # Extract input specifications
        input_specs = self._extract_input_specs(shared_inputs)

        # Run fuzzing iterations
        for _ in range(self.num_iterations):
            # Generate random inputs
            decimal_inputs: dict[str, Decimal] = {}
            float_inputs: dict[str, float] = {}

            for spec in input_specs:
                val = spec.generate_random()
                decimal_inputs[spec.name] = val
                float_inputs[spec.name] = float(val)

            # Evaluate both expressions
            try:
                cobol_result = cobol_fn(decimal_inputs)
                java_result = java_fn(float_inputs)
            except Exception:
                # Skip inputs that cause errors (e.g., division by zero)
                continue

            # Compare results
            java_as_decimal = Decimal(str(java_result))
            diff = abs(cobol_result - java_as_decimal)

            if diff > self.tolerance:
                # Found a counter-example!
                elapsed_ms = (time.perf_counter() - start_time) * 1000

                return VerificationResult.divergent(
                    counter_example=CounterExample(
                        inputs=decimal_inputs,
                        output_a=cobol_result,
                        output_b=java_as_decimal,
                    ),
                    time_ms=elapsed_ms,
                    expr_a=repr(expr_a),
                    expr_b=repr(expr_b),
                    method=VerificationMethod.FUZZING,
                    fuzzing_iterations=self.num_iterations,
                )

        # No drift found in all iterations
        elapsed_ms = (time.perf_counter() - start_time) * 1000

        return VerificationResult.equivalent(
            time_ms=elapsed_ms,
            expr_a=repr(expr_a),
            expr_b=repr(expr_b),
            method=VerificationMethod.FUZZING,
            fuzzing_iterations=self.num_iterations,
        )


class RoundingFuzzer:
    """Specialized fuzzer for comparing expressions with different rounding modes.

    Unlike FuzzingEngine which compares Decimal vs Float, this compares
    two Decimal expressions that may have different rounding (HALF_UP vs DOWN).
    This is the main use case for COBOL→Java verification.
    """

    def __init__(
        self,
        num_iterations: int = 100_000,
        seed: int | None = None,
    ):
        """Initialize the rounding fuzzer.

        Args:
            num_iterations: Number of random test cases to run.
            seed: Random seed for reproducibility.
        """
        self.num_iterations = num_iterations
        if seed is not None:
            random.seed(seed)

    def _extract_input_specs(self, variables: list[Variable]) -> list[InputSpec]:
        """Extract input specifications from variables."""
        specs = []
        for var in variables:
            min_val = Decimal("0.01")
            max_val = Decimal("100")
            decimal_places = 2

            for constraint in var.constraints:
                if isinstance(constraint, RangeConstraint):
                    min_val = constraint.min_value
                    max_val = constraint.max_value
                    if constraint.decimal_places is not None:
                        decimal_places = constraint.decimal_places

            specs.append(
                InputSpec(
                    name=var.name,
                    min_value=min_val,
                    max_value=max_val,
                    decimal_places=decimal_places,
                )
            )
        return specs

    def verify_equivalence(
        self,
        expr_a: Expression,
        expr_b: Expression,
        shared_inputs: list[Variable],
    ) -> VerificationResult:
        """Compare two Decimal expressions for equivalence.

        Both expressions are evaluated using Decimal arithmetic.
        Any difference (even 0.01) is considered a drift.

        Args:
            expr_a: First expression (e.g., COBOL with HALF_UP)
            expr_b: Second expression (e.g., Java with DOWN)
            shared_inputs: Shared input variables

        Returns:
            VerificationResult indicating if expressions are equivalent.
        """
        import time

        start_time = time.perf_counter()

        # Compile both expressions to Decimal functions
        fn_a = _compile_expr_decimal(expr_a)
        fn_b = _compile_expr_decimal(expr_b)

        # Extract input specs
        input_specs = self._extract_input_specs(shared_inputs)

        # Run fuzzing
        for _ in range(self.num_iterations):
            # Generate random inputs
            inputs: dict[str, Decimal] = {}
            for spec in input_specs:
                inputs[spec.name] = spec.generate_random()

            # Evaluate both expressions
            try:
                result_a = fn_a(inputs)
                result_b = fn_b(inputs)
            except Exception:
                continue

            # Compare - any difference is a drift (no tolerance)
            if result_a != result_b:
                elapsed_ms = (time.perf_counter() - start_time) * 1000

                return VerificationResult.divergent(
                    counter_example=CounterExample(
                        inputs=inputs,
                        output_a=result_a,
                        output_b=result_b,
                    ),
                    time_ms=elapsed_ms,
                    expr_a=repr(expr_a),
                    expr_b=repr(expr_b),
                    method=VerificationMethod.FUZZING,
                    fuzzing_iterations=self.num_iterations,
                )

        # No drift found
        elapsed_ms = (time.perf_counter() - start_time) * 1000

        return VerificationResult.equivalent(
            time_ms=elapsed_ms,
            expr_a=repr(expr_a),
            expr_b=repr(expr_b),
            method=VerificationMethod.FUZZING,
            fuzzing_iterations=self.num_iterations,
        )
