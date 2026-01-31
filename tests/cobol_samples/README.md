# COBOL Test Programs

This directory contains representative COBOL COMPUTE statements for testing
the verify-cbl engine. Each file represents a common pattern in financial
COBOL applications.

## Test Cases

1. **simple_addition.cbl** - Basic addition/subtraction
2. **vat_calculation.cbl** - IVA/VAT tax calculation (22%)
3. **division_by_3.cbl** - Division producing repeating decimals
4. **compound_interest.cbl** - Interest calculation with exponentiation
5. **invoice_total.cbl** - Complex invoice with discount and tax
6. **currency_conversion.cbl** - Exchange rate calculations
7. **payroll_deduction.cbl** - Salary deductions (tax, pension, etc.)
8. **loan_payment.cbl** - Monthly loan payment calculation
9. **inventory_value.cbl** - Stock valuation with markup
10. **commission_calc.cbl** - Sales commission with tiers

## Running Tests

```bash
python -m pytest tests/test_cobol_samples.py -v
```
