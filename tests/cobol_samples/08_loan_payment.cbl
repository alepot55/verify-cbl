      *----------------------------------------------------------------*
      * TEST CASE 8: Loan Monthly Payment (Amortization)
      * Description: PMT formula: P * r * (1+r)^n / ((1+r)^n - 1)
      *              Complex formula with exponentiation
      * Expected: High sensitivity to rounding in exponential terms
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. LOAN-PAYMENT.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-PRINCIPAL      PIC 9(9)V99.
       01 WS-ANNUAL-RATE    PIC 9V9(6) VALUE 0.0375.
       01 WS-MONTHLY-RATE   PIC 9V9(8).
       01 WS-TERM-MONTHS    PIC 9(3) VALUE 360.
       01 WS-POWER-FACTOR   PIC 9(3)V9(10).
       01 WS-NUMERATOR      PIC 9(12)V9(8).
       01 WS-DENOMINATOR    PIC 9(6)V9(10).
       01 WS-MONTHLY-PMT    PIC 9(7)V99.
       01 WS-TOTAL-INTEREST PIC 9(10)V99.
       01 WS-TOTAL-PAID     PIC 9(10)V99.

       PROCEDURE DIVISION.
      *    Calculate monthly rate
           COMPUTE WS-MONTHLY-RATE ROUNDED = WS-ANNUAL-RATE / 12.
      *    Calculate (1 + r)^n
           COMPUTE WS-POWER-FACTOR ROUNDED =
               (1 + WS-MONTHLY-RATE) ** WS-TERM-MONTHS.
      *    Calculate numerator: P * r * (1+r)^n
           COMPUTE WS-NUMERATOR ROUNDED =
               WS-PRINCIPAL * WS-MONTHLY-RATE * WS-POWER-FACTOR.
      *    Calculate denominator: (1+r)^n - 1
           COMPUTE WS-DENOMINATOR ROUNDED =
               WS-POWER-FACTOR - 1.
      *    Calculate monthly payment
           COMPUTE WS-MONTHLY-PMT ROUNDED =
               WS-NUMERATOR / WS-DENOMINATOR.
      *    Calculate total paid and interest
           COMPUTE WS-TOTAL-PAID ROUNDED =
               WS-MONTHLY-PMT * WS-TERM-MONTHS.
           COMPUTE WS-TOTAL-INTEREST ROUNDED =
               WS-TOTAL-PAID - WS-PRINCIPAL.
      *    Alternative: Single expression (complex)
           COMPUTE WS-MONTHLY-PMT ROUNDED =
               (WS-PRINCIPAL * WS-MONTHLY-RATE *
                (1 + WS-MONTHLY-RATE) ** WS-TERM-MONTHS) /
               ((1 + WS-MONTHLY-RATE) ** WS-TERM-MONTHS - 1).
           STOP RUN.
