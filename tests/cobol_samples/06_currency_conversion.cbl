      *----------------------------------------------------------------*
      * TEST CASE 6: Currency Conversion
      * Description: Exchange rate calculations with varying precision
      *              EUR/USD rate often has 4-6 decimal places
      * Expected: Precision loss in intermediate calculations
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CURRENCY-CONVERSION.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-EUR-AMOUNT     PIC 9(9)V99.
       01 WS-USD-RATE       PIC 9V9(6) VALUE 1.0850.
       01 WS-GBP-RATE       PIC 9V9(6) VALUE 0.8456.
       01 WS-JPY-RATE       PIC 9(3)V9(4) VALUE 160.5000.
       01 WS-USD-AMOUNT     PIC 9(10)V99.
       01 WS-GBP-AMOUNT     PIC 9(9)V99.
       01 WS-JPY-AMOUNT     PIC 9(12).
       01 WS-SPREAD         PIC 9V9(4) VALUE 0.0025.
       01 WS-BUY-RATE       PIC 9V9(6).
       01 WS-SELL-RATE      PIC 9V9(6).

       PROCEDURE DIVISION.
      *    Convert EUR to USD
           COMPUTE WS-USD-AMOUNT ROUNDED =
               WS-EUR-AMOUNT * WS-USD-RATE.
      *    Convert EUR to GBP
           COMPUTE WS-GBP-AMOUNT ROUNDED =
               WS-EUR-AMOUNT * WS-GBP-RATE.
      *    Convert EUR to JPY (no decimals in result)
           COMPUTE WS-JPY-AMOUNT ROUNDED =
               WS-EUR-AMOUNT * WS-JPY-RATE.
      *    Calculate buy/sell rates with spread
           COMPUTE WS-BUY-RATE ROUNDED =
               WS-USD-RATE * (1 - WS-SPREAD).
           COMPUTE WS-SELL-RATE ROUNDED =
               WS-USD-RATE * (1 + WS-SPREAD).
      *    Cross-rate calculation: USD to GBP via EUR
           COMPUTE WS-GBP-AMOUNT ROUNDED =
               (WS-USD-AMOUNT / WS-USD-RATE) * WS-GBP-RATE.
           STOP RUN.
