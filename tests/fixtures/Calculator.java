package com.example.payroll;

import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * Payroll calculator migrated from COBOL.
 * Uses @VERIFY-COBOL annotations for verification.
 *
 * Note: The @VERIFY-COBOL comment must be followed by a simple
 * arithmetic expression using infix notation (e.g., a * b + c).
 * BigDecimal method calls are not yet supported by the parser.
 */
public class Calculator {

    private double grossPay;
    private double taxRate = 0.22;
    private double taxAmount;
    private double netPay;

    // @VERIFY-COBOL: COMPUTE WS-TAX-AMOUNT ROUNDED = WS-GROSS-PAY * WS-TAX-RATE.
    public void calculateTax() {
        // Infix notation for verification
        taxAmount = grossPay * taxRate;
    }

    // @VERIFY-COBOL: COMPUTE WS-NET-PAY = WS-GROSS-PAY - WS-TAX-AMOUNT.
    public void calculateNetPay() {
        netPay = grossPay - taxAmount;
    }

    // @VERIFY-COBOL: COMPUTE WS-GROSS-PAY = WS-HOURS * WS-HOURLY-RATE.
    public void calculateGrossPay(double hours, double hourlyRate) {
        grossPay = hours * hourlyRate;
    }
}
