"""An answer says whether Z3 settled it or random inputs did."""

from decimal import Decimal

import pytest

from verify_cbl import (
    CobolComputeParser,
    NumericType,
    RangeConstraint,
    RoundingMode,
    RoundingOp,
    SymbolTable,
    Variable,
)
from verify_cbl.engine import HybridEngine
from verify_cbl.engine.fuzzing import RoundingFuzzer
from verify_cbl.reporting import VerificationMethod


@pytest.fixture
def pair():
    symbols = SymbolTable()
    symbols.define("AMOUNT", "9(5)V99")
    symbols.define("TAX", "9(5)V99")
    parser = CobolComputeParser(symbols)
    rounded = parser.parse("COMPUTE TAX ROUNDED = AMOUNT * 0.22.").expression
    cut = RoundingOp(operand=rounded.operand, scale=2, mode=RoundingMode.DOWN)
    cents = RangeConstraint(
        min_value=Decimal("0.01"), max_value=Decimal("100.00"), decimal_places=2
    )
    amount = Variable(name="AMOUNT", type_=NumericType.DECIMAL, constraints=[cents])
    return rounded, cut, [amount]


@pytest.mark.parametrize("same", [True, False])
def test_random_inputs_are_not_called_a_proof(pair, same):
    rounded, cut, inputs = pair
    result = RoundingFuzzer(num_iterations=500).verify_equivalence(
        rounded, rounded if same else cut, inputs
    )
    assert result.is_equivalent is same
    assert result.method is VerificationMethod.FUZZING
    assert result.fuzzing_iterations == 500


def test_hybrid_engine_reports_the_method_it_used(pair):
    rounded, cut, inputs = pair
    engine = HybridEngine()
    result = engine.verify_equivalence(rounded, cut, inputs)
    sampled = engine.stats["fuzzing_fallback"] > 0
    assert not result.is_equivalent
    assert result.method is (VerificationMethod.FUZZING if sampled else VerificationMethod.FORMAL)
