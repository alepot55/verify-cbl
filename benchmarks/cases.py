"""
Benchmark Test Cases.

Realistic COBOL COMPUTE statements for testing penny drift detection.
Each case specifies:
- id: Unique identifier
- category: Type of calculation
- cobol: COBOL COMPUTE statement
- vars: Variable definitions (NAME:PIC format)
- expected_drift: Whether penny drift is expected
- description: Human-readable description
"""

BENCHMARK_CASES = [
    # Category 1: Simple arithmetic (should be equivalent with same rounding)
    {
        "id": "simple_001",
        "category": "simple_arithmetic",
        "cobol": "COMPUTE WS-RESULT = WS-A + WS-B.",
        "vars": "WS-A:9(5)V99,WS-B:9(5)V99,WS-RESULT:9(6)V99",
        "expected_drift": False,
        "description": "Simple addition",
    },
    {
        "id": "simple_002",
        "category": "simple_arithmetic",
        "cobol": "COMPUTE WS-RESULT = WS-A - WS-B.",
        "vars": "WS-A:9(5)V99,WS-B:9(5)V99,WS-RESULT:9(6)V99",
        "expected_drift": False,
        "description": "Simple subtraction",
    },
    {
        "id": "simple_003",
        "category": "simple_arithmetic",
        "cobol": "COMPUTE WS-RESULT = WS-A + WS-B + WS-C.",
        "vars": "WS-A:9(5)V99,WS-B:9(5)V99,WS-C:9(5)V99,WS-RESULT:9(7)V99",
        "expected_drift": False,
        "description": "Multiple addition",
    },
    # Category 2: Multiplication with rates (potential drift)
    {
        "id": "mult_001",
        "category": "multiplication",
        "cobol": "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
        "vars": "WS-AMOUNT:9(7)V99,WS-TAX:9(6)V99",
        "expected_drift": True,
        "description": "VAT 22% calculation",
    },
    {
        "id": "mult_002",
        "category": "multiplication",
        "cobol": "COMPUTE WS-INTEREST ROUNDED = WS-PRINCIPAL * 0.05.",
        "vars": "WS-PRINCIPAL:9(9)V99,WS-INTEREST:9(7)V99",
        "expected_drift": True,
        "description": "5% interest calculation",
    },
    {
        "id": "mult_003",
        "category": "multiplication",
        "cobol": "COMPUTE WS-DISCOUNT ROUNDED = WS-PRICE * 0.15.",
        "vars": "WS-PRICE:9(5)V99,WS-DISCOUNT:9(5)V99",
        "expected_drift": True,
        "description": "15% discount",
    },
    {
        "id": "mult_004",
        "category": "multiplication",
        "cobol": "COMPUTE WS-COMM ROUNDED = WS-SALES * 0.075.",
        "vars": "WS-SALES:9(9)V99,WS-COMM:9(7)V99",
        "expected_drift": True,
        "description": "7.5% commission",
    },
    {
        "id": "mult_005",
        "category": "multiplication",
        "cobol": "COMPUTE WS-FEE ROUNDED = WS-AMOUNT * 0.0025.",
        "vars": "WS-AMOUNT:9(9)V99,WS-FEE:9(5)V99",
        "expected_drift": True,
        "description": "0.25% transaction fee",
    },
    # Category 3: Division (high drift risk - repeating decimals)
    {
        "id": "div_001",
        "category": "division",
        "cobol": "COMPUTE WS-SHARE ROUNDED = WS-TOTAL / 3.",
        "vars": "WS-TOTAL:9(7)V99,WS-SHARE:9(7)V99",
        "expected_drift": True,
        "description": "Division by 3",
    },
    {
        "id": "div_002",
        "category": "division",
        "cobol": "COMPUTE WS-SHARE ROUNDED = WS-TOTAL / 7.",
        "vars": "WS-TOTAL:9(7)V99,WS-SHARE:9(7)V99",
        "expected_drift": True,
        "description": "Division by 7",
    },
    {
        "id": "div_003",
        "category": "division",
        "cobol": "COMPUTE WS-DAILY ROUNDED = WS-ANNUAL / 365.",
        "vars": "WS-ANNUAL:9(9)V99,WS-DAILY:9(5)V99",
        "expected_drift": True,
        "description": "Annual to daily rate",
    },
    {
        "id": "div_004",
        "category": "division",
        "cobol": "COMPUTE WS-MONTHLY ROUNDED = WS-ANNUAL / 12.",
        "vars": "WS-ANNUAL:9(9)V99,WS-MONTHLY:9(7)V99",
        "expected_drift": True,
        "description": "Annual to monthly",
    },
    {
        "id": "div_005",
        "category": "division",
        "cobol": "COMPUTE WS-AVG ROUNDED = WS-SUM / WS-COUNT.",
        "vars": "WS-SUM:9(9)V99,WS-COUNT:9(4),WS-AVG:9(7)V99",
        "expected_drift": True,
        "description": "Average calculation",
    },
    # Category 4: Complex expressions
    {
        "id": "complex_001",
        "category": "complex",
        "cobol": "COMPUTE WS-TOTAL ROUNDED = (WS-PRICE * WS-QTY) - WS-DISCOUNT.",
        "vars": "WS-PRICE:9(5)V99,WS-QTY:9(4),WS-DISCOUNT:9(5)V99,WS-TOTAL:9(9)V99",
        "expected_drift": False,
        "description": "Price * qty - discount",
    },
    {
        "id": "complex_002",
        "category": "complex",
        "cobol": "COMPUTE WS-NET ROUNDED = WS-GROSS * (1 - WS-TAX-RATE).",
        "vars": "WS-GROSS:9(7)V99,WS-TAX-RATE:9V99,WS-NET:9(7)V99",
        "expected_drift": True,
        "description": "Net after tax",
    },
    {
        "id": "complex_003",
        "category": "complex",
        "cobol": "COMPUTE WS-TOTAL ROUNDED = WS-BASE + (WS-BASE * WS-RATE).",
        "vars": "WS-BASE:9(7)V99,WS-RATE:9V9(4),WS-TOTAL:9(8)V99",
        "expected_drift": True,
        "description": "Base plus interest",
    },
    {
        "id": "complex_004",
        "category": "complex",
        "cobol": "COMPUTE WS-FINAL ROUNDED = (WS-A + WS-B) / (WS-C + WS-D).",
        "vars": "WS-A:9(5)V99,WS-B:9(5)V99,WS-C:9(5)V99,WS-D:9(5)V99,WS-FINAL:9(7)V99",
        "expected_drift": True,
        "description": "Sum divided by sum",
    },
    {
        "id": "complex_005",
        "category": "complex",
        "cobol": "COMPUTE WS-PROFIT ROUNDED = WS-REVENUE - WS-COST - WS-TAX.",
        "vars": "WS-REVENUE:9(9)V99,WS-COST:9(9)V99,WS-TAX:9(7)V99,WS-PROFIT:9(9)V99",
        "expected_drift": False,
        "description": "Profit calculation",
    },
    # Category 5: Financial formulas
    {
        "id": "finance_001",
        "category": "financial",
        "cobol": "COMPUTE WS-INTEREST ROUNDED = WS-PRINCIPAL * WS-RATE * WS-DAYS / 365.",
        "vars": "WS-PRINCIPAL:9(9)V99,WS-RATE:9V9(6),WS-DAYS:9(3),WS-INTEREST:9(7)V99",
        "expected_drift": True,
        "description": "Simple interest",
    },
    {
        "id": "finance_002",
        "category": "financial",
        "cobol": "COMPUTE WS-FV ROUNDED = WS-PV * (1 + WS-RATE) ** WS-PERIODS.",
        "vars": "WS-PV:9(9)V99,WS-RATE:9V9(6),WS-PERIODS:9(2),WS-FV:9(12)V99",
        "expected_drift": True,
        "description": "Future value",
    },
    {
        "id": "finance_003",
        "category": "financial",
        "cobol": "COMPUTE WS-USD ROUNDED = WS-EUR * WS-FX-RATE.",
        "vars": "WS-EUR:9(9)V99,WS-FX-RATE:9V9(6),WS-USD:9(10)V99",
        "expected_drift": True,
        "description": "Currency conversion",
    },
    {
        "id": "finance_004",
        "category": "financial",
        "cobol": "COMPUTE WS-MARGIN ROUNDED = (WS-SELL - WS-COST) / WS-SELL.",
        "vars": "WS-SELL:9(7)V99,WS-COST:9(7)V99,WS-MARGIN:9V9(4)",
        "expected_drift": True,
        "description": "Profit margin %",
    },
    {
        "id": "finance_005",
        "category": "financial",
        "cobol": "COMPUTE WS-APY ROUNDED = (1 + WS-APR / 12) ** 12 - 1.",
        "vars": "WS-APR:9V9(6),WS-APY:9V9(6)",
        "expected_drift": True,
        "description": "APR to APY conversion",
    },
    # Category 6: Payroll calculations
    {
        "id": "payroll_001",
        "category": "payroll",
        "cobol": "COMPUTE WS-IRPEF ROUNDED = WS-TAXABLE * 0.23.",
        "vars": "WS-TAXABLE:9(7)V99,WS-IRPEF:9(6)V99",
        "expected_drift": True,
        "description": "IRPEF 23%",
    },
    {
        "id": "payroll_002",
        "category": "payroll",
        "cobol": "COMPUTE WS-INPS ROUNDED = WS-GROSS * 0.0919.",
        "vars": "WS-GROSS:9(7)V99,WS-INPS:9(5)V99",
        "expected_drift": True,
        "description": "INPS contribution",
    },
    {
        "id": "payroll_003",
        "category": "payroll",
        "cobol": "COMPUTE WS-NET ROUNDED = WS-GROSS - WS-IRPEF - WS-INPS.",
        "vars": "WS-GROSS:9(7)V99,WS-IRPEF:9(6)V99,WS-INPS:9(5)V99,WS-NET:9(7)V99",
        "expected_drift": False,
        "description": "Net salary",
    },
    {
        "id": "payroll_004",
        "category": "payroll",
        "cobol": "COMPUTE WS-OVERTIME ROUNDED = WS-HOURLY * 1.5 * WS-HOURS.",
        "vars": "WS-HOURLY:9(3)V99,WS-HOURS:9(2)V9,WS-OVERTIME:9(5)V99",
        "expected_drift": True,
        "description": "Overtime pay",
    },
    {
        "id": "payroll_005",
        "category": "payroll",
        "cobol": "COMPUTE WS-BONUS ROUNDED = WS-SALARY * WS-PERF-FACTOR / 100.",
        "vars": "WS-SALARY:9(7)V99,WS-PERF-FACTOR:9(3),WS-BONUS:9(5)V99",
        "expected_drift": True,
        "description": "Performance bonus",
    },
    # Category 7: Insurance calculations
    {
        "id": "insurance_001",
        "category": "insurance",
        "cobol": "COMPUTE WS-PREMIUM ROUNDED = WS-INSURED * WS-RATE / 1000.",
        "vars": "WS-INSURED:9(9)V99,WS-RATE:9(3)V99,WS-PREMIUM:9(7)V99",
        "expected_drift": True,
        "description": "Insurance premium",
    },
    {
        "id": "insurance_002",
        "category": "insurance",
        "cobol": "COMPUTE WS-CLAIM ROUNDED = WS-DAMAGE - WS-DEDUCTIBLE.",
        "vars": "WS-DAMAGE:9(7)V99,WS-DEDUCTIBLE:9(5)V99,WS-CLAIM:9(7)V99",
        "expected_drift": False,
        "description": "Claim after deductible",
    },
    {
        "id": "insurance_003",
        "category": "insurance",
        "cobol": "COMPUTE WS-PAYOUT ROUNDED = WS-CLAIM * WS-COVERAGE-PCT.",
        "vars": "WS-CLAIM:9(7)V99,WS-COVERAGE-PCT:9V99,WS-PAYOUT:9(7)V99",
        "expected_drift": True,
        "description": "Insurance payout",
    },
    # Category 8: Inventory/retail
    {
        "id": "retail_001",
        "category": "retail",
        "cobol": "COMPUTE WS-SELL-PRICE ROUNDED = WS-COST * (1 + WS-MARKUP).",
        "vars": "WS-COST:9(5)V99,WS-MARKUP:9V99,WS-SELL-PRICE:9(6)V99",
        "expected_drift": True,
        "description": "Markup pricing",
    },
    {
        "id": "retail_002",
        "category": "retail",
        "cobol": "COMPUTE WS-SALE-PRICE ROUNDED = WS-ORIG * (1 - WS-DISCOUNT).",
        "vars": "WS-ORIG:9(5)V99,WS-DISCOUNT:9V99,WS-SALE-PRICE:9(5)V99",
        "expected_drift": True,
        "description": "Sale discount",
    },
    {
        "id": "retail_003",
        "category": "retail",
        "cobol": "COMPUTE WS-UNIT-COST ROUNDED = WS-TOTAL-COST / WS-UNITS.",
        "vars": "WS-TOTAL-COST:9(9)V99,WS-UNITS:9(6),WS-UNIT-COST:9(5)V9(4)",
        "expected_drift": True,
        "description": "Unit cost calculation",
    },
    {
        "id": "retail_004",
        "category": "retail",
        "cobol": "COMPUTE WS-STOCK-VALUE ROUNDED = WS-QTY * WS-AVG-COST.",
        "vars": "WS-QTY:9(6),WS-AVG-COST:9(5)V9(4),WS-STOCK-VALUE:9(12)V99",
        "expected_drift": True,
        "description": "Inventory value",
    },
    # Category 9: Truncation (non-ROUNDED)
    {
        "id": "trunc_001",
        "category": "truncation",
        "cobol": "COMPUTE WS-RESULT = WS-AMOUNT / 3.",
        "vars": "WS-AMOUNT:9(7)V99,WS-RESULT:9(7)V99",
        "expected_drift": False,
        "description": "Truncation div by 3",
    },
    {
        "id": "trunc_002",
        "category": "truncation",
        "cobol": "COMPUTE WS-RESULT = WS-A * 0.333.",
        "vars": "WS-A:9(7)V99,WS-RESULT:9(7)V99",
        "expected_drift": False,
        "description": "Truncation mult 0.333",
    },
    # Category 10: Edge cases
    {
        "id": "edge_001",
        "category": "edge",
        "cobol": "COMPUTE WS-RESULT ROUNDED = WS-A * 0.",
        "vars": "WS-A:9(7)V99,WS-RESULT:9(7)V99",
        "expected_drift": False,
        "description": "Multiply by zero",
    },
    {
        "id": "edge_002",
        "category": "edge",
        "cobol": "COMPUTE WS-RESULT ROUNDED = WS-A / 1.",
        "vars": "WS-A:9(7)V99,WS-RESULT:9(7)V99",
        "expected_drift": False,
        "description": "Divide by one",
    },
    {
        "id": "edge_003",
        "category": "edge",
        "cobol": "COMPUTE WS-RESULT ROUNDED = WS-A ** 2.",
        "vars": "WS-A:9(3)V99,WS-RESULT:9(7)V99",
        "expected_drift": True,
        "description": "Square operation",
    },
    {
        "id": "edge_004",
        "category": "edge",
        "cobol": "COMPUTE WS-RESULT ROUNDED = -WS-A + WS-B.",
        "vars": "WS-A:9(5)V99,WS-B:9(5)V99,WS-RESULT:S9(6)V99",
        "expected_drift": False,
        "description": "Unary minus",
    },
    {
        "id": "edge_005",
        "category": "edge",
        "cobol": "COMPUTE WS-RESULT ROUNDED = ((WS-A + WS-B) * WS-C) / WS-D.",
        "vars": "WS-A:9(3)V99,WS-B:9(3)V99,WS-C:9(3)V99,WS-D:9(3)V99,WS-RESULT:9(7)V99",
        "expected_drift": True,
        "description": "Nested parentheses",
    },
]


def get_cases_by_category(category: str) -> list[dict]:
    """Get all benchmark cases for a specific category."""
    return [c for c in BENCHMARK_CASES if c["category"] == category]


def get_drift_cases() -> list[dict]:
    """Get all cases where drift is expected."""
    return [c for c in BENCHMARK_CASES if c["expected_drift"]]


def get_no_drift_cases() -> list[dict]:
    """Get all cases where no drift is expected."""
    return [c for c in BENCHMARK_CASES if not c["expected_drift"]]
