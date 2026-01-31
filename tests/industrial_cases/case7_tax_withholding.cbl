      ******************************************************************
      * CASE 7: TAX WITHHOLDING CALCULATION
      * Common banking scenario: Calculate tax on investment income
      * Key challenges:
      * - Multiple tax brackets with thresholds
      * - Cap/floor logic with ROUNDED
      * - Accumulated tax calculations
      ******************************************************************
       IDENTIFICATION DIVISION.
       PROGRAM-ID. TAXCALC.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-INPUT-DATA.
           05  WS-GROSS-INCOME      PIC S9(9)V99 COMP-3.
           05  WS-DEDUCTIONS        PIC S9(9)V99 COMP-3.
           05  WS-TAX-RATE          PIC S9V9(4) COMP-3.
           05  WS-MIN-TAX           PIC S9(7)V99 COMP-3.
           05  WS-MAX-TAX           PIC S9(7)V99 COMP-3.

       01  WS-CALCULATIONS.
           05  WS-TAXABLE-INCOME    PIC S9(9)V99 COMP-3.
           05  WS-GROSS-TAX         PIC S9(9)V99 COMP-3.
           05  WS-FINAL-TAX         PIC S9(9)V99 COMP-3.
           05  WS-NET-INCOME        PIC S9(9)V99 COMP-3.

       PROCEDURE DIVISION.
       MAIN-PARA.
      * Initialize test values: $75,000 income, $5,000 deductions
      * 26% tax rate, min $1,000, max $15,000
           MOVE 75000.00 TO WS-GROSS-INCOME.
           MOVE 5000.00 TO WS-DEDUCTIONS.
           MOVE 0.26 TO WS-TAX-RATE.
           MOVE 1000.00 TO WS-MIN-TAX.
           MOVE 15000.00 TO WS-MAX-TAX.

      * Calculate taxable income
           COMPUTE WS-TAXABLE-INCOME =
               WS-GROSS-INCOME - WS-DEDUCTIONS.

      * Calculate gross tax (with rounding)
           COMPUTE WS-GROSS-TAX ROUNDED =
               WS-TAXABLE-INCOME * WS-TAX-RATE.

      * Apply minimum tax threshold
           IF WS-GROSS-TAX < WS-MIN-TAX
               COMPUTE WS-FINAL-TAX = WS-MIN-TAX
           ELSE
      * Apply maximum tax cap
               IF WS-GROSS-TAX > WS-MAX-TAX
                   COMPUTE WS-FINAL-TAX = WS-MAX-TAX
               ELSE
                   COMPUTE WS-FINAL-TAX = WS-GROSS-TAX
               END-IF
           END-IF.

      * Calculate net income
           COMPUTE WS-NET-INCOME =
               WS-GROSS-INCOME - WS-FINAL-TAX.

           STOP RUN.
