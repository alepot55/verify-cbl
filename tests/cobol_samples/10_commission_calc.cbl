      *----------------------------------------------------------------*
      * TEST CASE 10: Sales Commission with Tiered Rates
      * Description: Commission calculation with multiple thresholds
      *              Different rates for different sales levels
      * Expected: Boundary conditions and rate transitions
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. COMMISSION-CALC.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-SALES-AMOUNT   PIC 9(9)V99.
       01 WS-TIER1-LIMIT    PIC 9(7)V99 VALUE 10000.00.
       01 WS-TIER2-LIMIT    PIC 9(7)V99 VALUE 50000.00.
       01 WS-TIER1-RATE     PIC 9V99 VALUE 0.05.
       01 WS-TIER2-RATE     PIC 9V99 VALUE 0.08.
       01 WS-TIER3-RATE     PIC 9V99 VALUE 0.12.
       01 WS-TIER1-COMM     PIC 9(6)V99.
       01 WS-TIER2-COMM     PIC 9(6)V99.
       01 WS-TIER3-COMM     PIC 9(7)V99.
       01 WS-TOTAL-COMM     PIC 9(7)V99.
       01 WS-BONUS-PCT      PIC 9V99 VALUE 0.10.
       01 WS-BONUS-AMT      PIC 9(6)V99.
       01 WS-FINAL-COMM     PIC 9(7)V99.

       PROCEDURE DIVISION.
      *    Calculate Tier 1 commission (first 10K at 5%)
           COMPUTE WS-TIER1-COMM ROUNDED =
               WS-TIER1-LIMIT * WS-TIER1-RATE.
      *    Calculate Tier 2 commission (10K-50K at 8%)
           COMPUTE WS-TIER2-COMM ROUNDED =
               (WS-TIER2-LIMIT - WS-TIER1-LIMIT) * WS-TIER2-RATE.
      *    Calculate Tier 3 commission (above 50K at 12%)
           COMPUTE WS-TIER3-COMM ROUNDED =
               (WS-SALES-AMOUNT - WS-TIER2-LIMIT) * WS-TIER3-RATE.
      *    Calculate total commission
           COMPUTE WS-TOTAL-COMM ROUNDED =
               WS-TIER1-COMM + WS-TIER2-COMM + WS-TIER3-COMM.
      *    Calculate bonus (10% of commission if sales > 100K)
           COMPUTE WS-BONUS-AMT ROUNDED =
               WS-TOTAL-COMM * WS-BONUS-PCT.
      *    Calculate final commission
           COMPUTE WS-FINAL-COMM ROUNDED =
               WS-TOTAL-COMM + WS-BONUS-AMT.
      *    Alternative: Effective rate calculation
           COMPUTE WS-FINAL-COMM ROUNDED =
               WS-SALES-AMOUNT * (WS-TOTAL-COMM / WS-SALES-AMOUNT)
               * (1 + WS-BONUS-PCT).
           STOP RUN.
