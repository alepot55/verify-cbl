      ******************************************************************
      * CASE 6: DAILY INTEREST CALCULATION
      * Common banking scenario: Calculate accrued interest on deposit
      * Key challenges:
      * - Division by 365 (day count convention)
      * - Multiple rounding points
      * - Accumulated interest over periods
      ******************************************************************
       IDENTIFICATION DIVISION.
       PROGRAM-ID. INTCALC.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-INPUT-DATA.
           05  WS-PRINCIPAL         PIC S9(11)V99 COMP-3.
           05  WS-ANNUAL-RATE       PIC S9(3)V9(6) COMP-3.
           05  WS-NUM-DAYS          PIC S9(3) COMP-3.

       01  WS-CALCULATIONS.
           05  WS-DAILY-RATE        PIC S9(3)V9(8) COMP-3.
           05  WS-DAILY-INTEREST    PIC S9(9)V99 COMP-3.
           05  WS-TOTAL-INTEREST    PIC S9(11)V99 COMP-3.
           05  WS-FINAL-BALANCE     PIC S9(13)V99 COMP-3.

       PROCEDURE DIVISION.
       MAIN-PARA.
      * Initialize test values: $100,000 at 5.25% for 30 days
           MOVE 100000.00 TO WS-PRINCIPAL.
           MOVE 0.0525 TO WS-ANNUAL-RATE.
           MOVE 30 TO WS-NUM-DAYS.

      * Calculate daily rate (ACT/365 convention)
           COMPUTE WS-DAILY-RATE = WS-ANNUAL-RATE / 365.

      * Calculate daily interest amount
           COMPUTE WS-DAILY-INTEREST ROUNDED =
               WS-PRINCIPAL * WS-DAILY-RATE.

      * Calculate total interest for the period
           COMPUTE WS-TOTAL-INTEREST ROUNDED =
               WS-DAILY-INTEREST * WS-NUM-DAYS.

      * Calculate final balance
           COMPUTE WS-FINAL-BALANCE =
               WS-PRINCIPAL + WS-TOTAL-INTEREST.

           STOP RUN.
