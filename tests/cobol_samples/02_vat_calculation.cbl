      *----------------------------------------------------------------*
      * TEST CASE 2: VAT/IVA Calculation (22%)
      * Description: Italian VAT calculation - 0.22 cannot be exactly
      *              represented in IEEE 754 floating point
      * Expected: Potential penny drift with float conversion
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. VAT-CALCULATION.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-NET-AMOUNT     PIC 9(7)V99.
       01 WS-VAT-RATE       PIC 9V9(4) VALUE 0.22.
       01 WS-VAT-AMOUNT     PIC 9(7)V99.
       01 WS-GROSS-AMOUNT   PIC 9(8)V99.

       PROCEDURE DIVISION.
      *    Calculate VAT amount
           COMPUTE WS-VAT-AMOUNT ROUNDED = WS-NET-AMOUNT * WS-VAT-RATE.
      *    Calculate gross amount
           COMPUTE WS-GROSS-AMOUNT ROUNDED =
               WS-NET-AMOUNT + WS-VAT-AMOUNT.
      *    Alternative: Calculate gross directly
           COMPUTE WS-GROSS-AMOUNT ROUNDED =
               WS-NET-AMOUNT * 1.22.
           STOP RUN.
