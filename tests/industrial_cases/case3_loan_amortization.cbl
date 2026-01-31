       IDENTIFICATION DIVISION.
       PROGRAM-ID. LOAN-AMORTIZATION.
      *================================================================*
      * INDUSTRIAL CASE 3: BANK LOAN AMORTIZATION
      * - French amortization schedule
      * - Fixed monthly payment calculation
      * - Principal and interest components
      * - Fees and insurance costs
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-LOAN-PRINCIPAL       PIC 9(9)V99 VALUE 250000.00.
       01 WS-ANNUAL-RATE          PIC 9V9999  VALUE 0.0375.
       01 WS-MONTHLY-RATE         PIC 9V999999.
       01 WS-DURATION-MONTHS      PIC 999     VALUE 240.
       01 WS-ORIGINATION-FEE      PIC 9(5)V99 VALUE 1500.00.
       01 WS-APPRAISAL-FEE        PIC 9(5)V99 VALUE 350.00.
       01 WS-ANNUAL-INSURANCE     PIC 9(5)V99 VALUE 480.00.

       01 WS-MONTHLY-PAYMENT      PIC 9(7)V99.
       01 WS-TOTAL-INTEREST       PIC 9(9)V99.
       01 WS-TOTAL-REPAID         PIC 9(9)V99.
       01 WS-FINAL-AMOUNT         PIC 9(9)V99.
       01 WS-APR                  PIC 9V9999.

       01 WS-NUMERATOR            PIC 9(15)V999999.
       01 WS-DENOMINATOR          PIC 9(15)V999999.
       01 WS-FACTOR               PIC 9(5)V999999.
       01 WS-POWER                PIC 9(15)V999999.

       01 WS-PRINCIPAL-PORTION    PIC 9(7)V99.
       01 WS-INTEREST-PORTION     PIC 9(7)V99.
       01 WS-REMAINING-BALANCE    PIC 9(9)V99.
       01 WS-COUNTER              PIC 999.

       PROCEDURE DIVISION.
      * Calculate monthly rate
           COMPUTE WS-MONTHLY-RATE ROUNDED =
               WS-ANNUAL-RATE / 12.

      * Calculate factor (1 + i)^n
           COMPUTE WS-POWER = 1.
           PERFORM VARYING WS-COUNTER FROM 1 BY 1
               UNTIL WS-COUNTER > WS-DURATION-MONTHS
               COMPUTE WS-POWER ROUNDED =
                   WS-POWER * (1 + WS-MONTHLY-RATE)
           END-PERFORM.

      * Payment formula: C * i * (1+i)^n / ((1+i)^n - 1)
           COMPUTE WS-NUMERATOR ROUNDED =
               WS-LOAN-PRINCIPAL * WS-MONTHLY-RATE * WS-POWER.

           COMPUTE WS-DENOMINATOR ROUNDED =
               WS-POWER - 1.

           COMPUTE WS-MONTHLY-PAYMENT ROUNDED =
               WS-NUMERATOR / WS-DENOMINATOR.

      * Calculate totals
           COMPUTE WS-TOTAL-REPAID ROUNDED =
               WS-MONTHLY-PAYMENT * WS-DURATION-MONTHS.

           COMPUTE WS-TOTAL-INTEREST ROUNDED =
               WS-TOTAL-REPAID - WS-LOAN-PRINCIPAL.

      * Calculate final amount with fees
           COMPUTE WS-FINAL-AMOUNT ROUNDED =
               WS-TOTAL-REPAID + WS-ORIGINATION-FEE
               + WS-APPRAISAL-FEE
               + (WS-ANNUAL-INSURANCE * (WS-DURATION-MONTHS / 12)).

      * Calculate approximate APR
           COMPUTE WS-APR ROUNDED =
               ((WS-FINAL-AMOUNT - WS-LOAN-PRINCIPAL)
               / WS-LOAN-PRINCIPAL)
               / (WS-DURATION-MONTHS / 12).

           STOP RUN.
