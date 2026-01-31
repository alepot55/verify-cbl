       IDENTIFICATION DIVISION.
       PROGRAM-ID. FOREX-SETTLEMENT.
      *================================================================*
      * INDUSTRIAL CASE 5: MULTI-CURRENCY FOREX SETTLEMENT
      * - Currency conversions with 6-decimal rates
      * - Bid/ask spread
      * - Progressive commissions
      * - T+2 settlement with overnight interest
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-AMOUNT-EUR          PIC 9(11)V99 VALUE 1500000.00.
       01 WS-RATE-EUR-USD        PIC 9V999999 VALUE 1.085432.
       01 WS-RATE-USD-JPY        PIC 999V9999 VALUE 149.8765.
       01 WS-RATE-EUR-GBP        PIC 9V999999 VALUE 0.856234.

       01 WS-SPREAD-BID          PIC 9V999999 VALUE 0.000150.
       01 WS-SPREAD-ASK          PIC 9V999999 VALUE 0.000175.
       01 WS-BASE-COMMISSION     PIC 9V9999   VALUE 0.0015.
       01 WS-EXTRA-COMMISSION    PIC 9V9999   VALUE 0.0005.
       01 WS-EXTRA-THRESHOLD     PIC 9(9)V99  VALUE 100000.00.
       01 WS-OVERNIGHT-RATE      PIC 9V999999 VALUE 0.000125.
       01 WS-SETTLEMENT-DAYS     PIC 9        VALUE 2.

       01 WS-AMOUNT-USD          PIC 9(13)V99.
       01 WS-AMOUNT-JPY          PIC 9(15)V99.
       01 WS-AMOUNT-GBP          PIC 9(11)V99.
       01 WS-EFFECTIVE-RATE      PIC 9V999999.
       01 WS-TOTAL-COMMISSION    PIC 9(9)V99.
       01 WS-OVERNIGHT-INTEREST  PIC 9(9)V99.
       01 WS-TOTAL-COST          PIC 9(9)V99.
       01 WS-NET-FINAL           PIC 9(13)V99.
       01 WS-COUNTER-VALUE       PIC 9(15)V99.

       PROCEDURE DIVISION.
      * Calculate effective rate with spread (ask for buy)
           COMPUTE WS-EFFECTIVE-RATE ROUNDED =
               WS-RATE-EUR-USD + WS-SPREAD-ASK.

      * Convert EUR -> USD
           COMPUTE WS-AMOUNT-USD ROUNDED =
               WS-AMOUNT-EUR * WS-EFFECTIVE-RATE.

      * Calculate progressive commission
           IF WS-AMOUNT-EUR > WS-EXTRA-THRESHOLD
               COMPUTE WS-TOTAL-COMMISSION ROUNDED =
                   (WS-EXTRA-THRESHOLD * WS-BASE-COMMISSION)
                   + ((WS-AMOUNT-EUR - WS-EXTRA-THRESHOLD)
                      * (WS-BASE-COMMISSION + WS-EXTRA-COMMISSION))
           ELSE
               COMPUTE WS-TOTAL-COMMISSION ROUNDED =
                   WS-AMOUNT-EUR * WS-BASE-COMMISSION
           END-IF.

      * Overnight interest for T+2 settlement
           COMPUTE WS-OVERNIGHT-INTEREST ROUNDED =
               WS-AMOUNT-USD * WS-OVERNIGHT-RATE
               * WS-SETTLEMENT-DAYS.

      * Total transaction cost
           COMPUTE WS-TOTAL-COST ROUNDED =
               WS-TOTAL-COMMISSION + WS-OVERNIGHT-INTEREST.

      * Final net amount in USD
           COMPUTE WS-NET-FINAL ROUNDED =
               WS-AMOUNT-USD - WS-TOTAL-COST.

      * Counter value in JPY (for triangulation)
           COMPUTE WS-COUNTER-VALUE ROUNDED =
               WS-NET-FINAL * WS-RATE-USD-JPY.

      * Alternative conversion EUR -> GBP
           COMPUTE WS-AMOUNT-GBP ROUNDED =
               WS-AMOUNT-EUR * (WS-RATE-EUR-GBP - WS-SPREAD-BID).

           STOP RUN.
