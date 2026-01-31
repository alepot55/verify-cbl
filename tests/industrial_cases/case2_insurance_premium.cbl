       IDENTIFICATION DIVISION.
       PROGRAM-ID. INSURANCE-PREMIUM.
      *================================================================*
      * INDUSTRIAL CASE 2: INSURANCE PREMIUM CALCULATION
      * - Base premium with multiple risk factors
      * - Compound interest calculation
      * - Progressive loyalty discounts
      * - Rounding at every step
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-INSURED-CAPITAL      PIC 9(9)V99 VALUE 150000.00.
       01 WS-BASE-RATE            PIC 9V9999  VALUE 0.0285.
       01 WS-AGE-FACTOR           PIC 9V999   VALUE 1.125.
       01 WS-SMOKER-FACTOR        PIC 9V999   VALUE 1.350.
       01 WS-OCCUPATION-FACTOR    PIC 9V999   VALUE 1.080.

       01 WS-CONTRACT-YEARS       PIC 99      VALUE 10.
       01 WS-INTEREST-RATE        PIC 9V9999  VALUE 0.0175.
       01 WS-LOYALTY-DISCOUNT     PIC 9V9999  VALUE 0.0500.
       01 WS-PAYMENT-DISCOUNT     PIC 9V9999  VALUE 0.0250.

       01 WS-BASE-PREMIUM         PIC 9(9)V99.
       01 WS-RISK-PREMIUM         PIC 9(9)V99.
       01 WS-ANNUAL-PREMIUM       PIC 9(9)V99.
       01 WS-YEARLY-INTEREST      PIC 9(9)V99.
       01 WS-GROSS-PREMIUM        PIC 9(9)V99.
       01 WS-TOTAL-DISCOUNTS      PIC 9(9)V99.
       01 WS-FINAL-PREMIUM        PIC 9(9)V99.

       01 WS-COUNTER              PIC 99.
       01 WS-ACCUMULATOR          PIC 9(9)V99.

       PROCEDURE DIVISION.
      * Calculate base premium
           COMPUTE WS-BASE-PREMIUM ROUNDED =
               WS-INSURED-CAPITAL * WS-BASE-RATE.

      * Apply chained risk factors
           COMPUTE WS-RISK-PREMIUM ROUNDED =
               WS-BASE-PREMIUM * WS-AGE-FACTOR
               * WS-SMOKER-FACTOR * WS-OCCUPATION-FACTOR.

      * Calculate compound interest for contract duration
           MOVE WS-RISK-PREMIUM TO WS-ACCUMULATOR.
           PERFORM VARYING WS-COUNTER FROM 1 BY 1
               UNTIL WS-COUNTER > WS-CONTRACT-YEARS
               COMPUTE WS-YEARLY-INTEREST ROUNDED =
                   WS-ACCUMULATOR * WS-INTEREST-RATE
               ADD WS-YEARLY-INTEREST TO WS-ACCUMULATOR ROUNDED
           END-PERFORM.
           MOVE WS-ACCUMULATOR TO WS-GROSS-PREMIUM.

      * Apply discounts
           COMPUTE WS-TOTAL-DISCOUNTS ROUNDED =
               WS-GROSS-PREMIUM * (WS-LOYALTY-DISCOUNT + WS-PAYMENT-DISCOUNT).

           COMPUTE WS-FINAL-PREMIUM ROUNDED =
               WS-GROSS-PREMIUM - WS-TOTAL-DISCOUNTS.

           STOP RUN.
