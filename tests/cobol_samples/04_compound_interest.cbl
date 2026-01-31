      *----------------------------------------------------------------*
      * TEST CASE 4: Compound Interest Calculation
      * Description: A = P * (1 + r)^n formula using exponentiation
      * Expected: Complex precision requirements, potential drift
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. COMPOUND-INTEREST.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-PRINCIPAL      PIC 9(9)V99.
       01 WS-RATE           PIC 9V9(6) VALUE 0.05.
       01 WS-YEARS          PIC 9(2).
       01 WS-GROWTH-FACTOR  PIC 9(3)V9(8).
       01 WS-FINAL-AMOUNT   PIC 9(12)V99.
       01 WS-INTEREST       PIC 9(9)V99.

       PROCEDURE DIVISION.
      *    Calculate growth factor: (1 + rate)^years
           COMPUTE WS-GROWTH-FACTOR ROUNDED = (1 + WS-RATE) ** WS-YEARS.
      *    Calculate final amount
           COMPUTE WS-FINAL-AMOUNT ROUNDED =
               WS-PRINCIPAL * WS-GROWTH-FACTOR.
      *    Calculate interest earned
           COMPUTE WS-INTEREST ROUNDED =
               WS-FINAL-AMOUNT - WS-PRINCIPAL.
      *    Alternative: Direct calculation
           COMPUTE WS-FINAL-AMOUNT ROUNDED =
               WS-PRINCIPAL * (1 + WS-RATE) ** WS-YEARS.
           STOP RUN.
