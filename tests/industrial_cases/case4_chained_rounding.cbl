       IDENTIFICATION DIVISION.
       PROGRAM-ID. CHAINED-ROUNDING-NIGHTMARE.
      *================================================================*
      * INDUSTRIAL CASE 4: THE WORST CASE - MAXIMUM PENNY DRIFT
      * - Chained calculations with rounding at every step
      * - Values that generate .5 (critical rounding case)
      * - Successive divisions that accumulate error
      * - Mix of operations that amplify drift
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
      * Values chosen to generate .5 and maximize penny drift
       01 WS-VAL-A              PIC 9(5)V99 VALUE 12345.67.
       01 WS-VAL-B              PIC 9(5)V99 VALUE 3.00.
       01 WS-VAL-C              PIC 9(5)V99 VALUE 7.00.
       01 WS-VAL-D              PIC 9V9999  VALUE 0.1555.
       01 WS-VAL-E              PIC 9V9999  VALUE 0.0335.

      * Intermediate results (each step rounds!)
       01 WS-STEP-1             PIC 9(9)V99.
       01 WS-STEP-2             PIC 9(9)V99.
       01 WS-STEP-3             PIC 9(9)V99.
       01 WS-STEP-4             PIC 9(9)V99.
       01 WS-STEP-5             PIC 9(9)V99.
       01 WS-STEP-6             PIC 9(9)V99.
       01 WS-STEP-7             PIC 9(9)V99.
       01 WS-STEP-8             PIC 9(9)V99.
       01 WS-FINAL              PIC 9(9)V99.

       PROCEDURE DIVISION.
      * Step 1: Division that generates long decimals
           COMPUTE WS-STEP-1 ROUNDED = WS-VAL-A / WS-VAL-B.
      * 12345.67 / 3 = 4115.223333... -> 4115.22

      * Step 2: Multiplication by critical factor
           COMPUTE WS-STEP-2 ROUNDED = WS-STEP-1 * WS-VAL-D.
      * 4115.22 * 0.1555 = 639.916710 -> 639.92

      * Step 3: Another problematic division
           COMPUTE WS-STEP-3 ROUNDED = WS-STEP-2 / WS-VAL-C.
      * 639.92 / 7 = 91.417142857... -> 91.42

      * Step 4: Addition that can generate carry
           COMPUTE WS-STEP-4 ROUNDED = WS-STEP-3 + WS-STEP-1.
      * 91.42 + 4115.22 = 4206.64

      * Step 5: Multiplication by another factor
           COMPUTE WS-STEP-5 ROUNDED = WS-STEP-4 * WS-VAL-E.
      * 4206.64 * 0.0335 = 140.922440 -> 140.92

      * Step 6: Subtraction that can generate borrow
           COMPUTE WS-STEP-6 ROUNDED = WS-STEP-2 - WS-STEP-5.
      * 639.92 - 140.92 = 499.00

      * Step 7: Division by small value (amplifies error)
           COMPUTE WS-STEP-7 ROUNDED = WS-STEP-6 / WS-VAL-D.
      * 499.00 / 0.1555 = 3209.003215... -> 3209.00

      * Step 8: Complex final calculation
           COMPUTE WS-STEP-8 ROUNDED =
               (WS-STEP-7 * WS-VAL-D) + (WS-STEP-3 * WS-VAL-E)
               - (WS-STEP-1 / WS-VAL-C).

      * Final: accumulation of all roundings
           COMPUTE WS-FINAL ROUNDED =
               WS-STEP-8 + WS-STEP-6 - WS-STEP-5 + WS-STEP-3.

           STOP RUN.
