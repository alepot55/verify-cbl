      ******************************************************************
      * CASE 8: MULTI-CURRENCY TRANSACTION
      * Common banking scenario: FX conversion with spread and fees
      * Key challenges:
      * - Mid-rate calculation from bid/ask
      * - Spread application
      * - Commission calculation
      * - Multiple currency conversions
      ******************************************************************
       IDENTIFICATION DIVISION.
       PROGRAM-ID. FXCALC.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-FX-RATES.
           05  WS-EUR-USD-BID       PIC S9(3)V9(6) COMP-3.
           05  WS-EUR-USD-ASK       PIC S9(3)V9(6) COMP-3.
           05  WS-SPREAD-PCT        PIC S9V9(4) COMP-3.
           05  WS-COMMISSION-PCT    PIC S9V9(4) COMP-3.

       01  WS-TRANSACTION.
           05  WS-EUR-AMOUNT        PIC S9(11)V99 COMP-3.
           05  WS-MIN-COMMISSION    PIC S9(5)V99 COMP-3.

       01  WS-CALCULATIONS.
           05  WS-MID-RATE          PIC S9(3)V9(6) COMP-3.
           05  WS-SPREAD-AMOUNT     PIC S9(3)V9(6) COMP-3.
           05  WS-CLIENT-RATE       PIC S9(3)V9(6) COMP-3.
           05  WS-USD-GROSS         PIC S9(13)V99 COMP-3.
           05  WS-COMMISSION        PIC S9(7)V99 COMP-3.
           05  WS-USD-NET           PIC S9(13)V99 COMP-3.

       PROCEDURE DIVISION.
       MAIN-PARA.
      * Initialize: Convert €50,000 to USD
      * Bid: 1.0850, Ask: 1.0870, Spread: 0.50%, Commission: 0.15%
           MOVE 1.085000 TO WS-EUR-USD-BID.
           MOVE 1.087000 TO WS-EUR-USD-ASK.
           MOVE 0.0050 TO WS-SPREAD-PCT.
           MOVE 0.0015 TO WS-COMMISSION-PCT.
           MOVE 50000.00 TO WS-EUR-AMOUNT.
           MOVE 10.00 TO WS-MIN-COMMISSION.

      * Calculate mid-rate
           COMPUTE WS-MID-RATE ROUNDED =
               (WS-EUR-USD-BID + WS-EUR-USD-ASK) / 2.

      * Calculate spread in rate terms (client sells EUR, buys USD)
           COMPUTE WS-SPREAD-AMOUNT ROUNDED =
               WS-MID-RATE * WS-SPREAD-PCT.

      * Calculate client rate (worse than mid by spread)
           COMPUTE WS-CLIENT-RATE =
               WS-MID-RATE - WS-SPREAD-AMOUNT.

      * Calculate gross USD amount
           COMPUTE WS-USD-GROSS ROUNDED =
               WS-EUR-AMOUNT * WS-CLIENT-RATE.

      * Calculate commission
           COMPUTE WS-COMMISSION ROUNDED =
               WS-USD-GROSS * WS-COMMISSION-PCT.

      * Apply minimum commission
           IF WS-COMMISSION < WS-MIN-COMMISSION
               COMPUTE WS-COMMISSION = WS-MIN-COMMISSION
           END-IF.

      * Calculate net USD amount
           COMPUTE WS-USD-NET ROUNDED =
               WS-USD-GROSS - WS-COMMISSION.

           STOP RUN.
