      *----------------------------------------------------------------*
      * TEST CASE 7: Payroll Deductions
      * Description: Salary calculations with multiple deductions
      *              (IRPEF, INPS, pension contributions)
      * Expected: Accumulated rounding errors across deductions
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYROLL-DEDUCTION.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-GROSS-SALARY   PIC 9(7)V99.
       01 WS-IRPEF-RATE     PIC 9V99 VALUE 0.23.
       01 WS-INPS-RATE      PIC 9V9(4) VALUE 0.0919.
       01 WS-PENSION-RATE   PIC 9V99 VALUE 0.05.
       01 WS-IRPEF-DEDUCT   PIC 9(6)V99.
       01 WS-INPS-DEDUCT    PIC 9(5)V99.
       01 WS-PENSION-DEDUCT PIC 9(5)V99.
       01 WS-TOTAL-DEDUCT   PIC 9(6)V99.
       01 WS-NET-SALARY     PIC 9(7)V99.
       01 WS-TAXABLE-BASE   PIC 9(7)V99.

       PROCEDURE DIVISION.
      *    Calculate taxable base (gross - pension)
           COMPUTE WS-PENSION-DEDUCT ROUNDED =
               WS-GROSS-SALARY * WS-PENSION-RATE.
           COMPUTE WS-TAXABLE-BASE =
               WS-GROSS-SALARY - WS-PENSION-DEDUCT.
      *    Calculate IRPEF (income tax)
           COMPUTE WS-IRPEF-DEDUCT ROUNDED =
               WS-TAXABLE-BASE * WS-IRPEF-RATE.
      *    Calculate INPS (social security)
           COMPUTE WS-INPS-DEDUCT ROUNDED =
               WS-GROSS-SALARY * WS-INPS-RATE.
      *    Calculate total deductions
           COMPUTE WS-TOTAL-DEDUCT ROUNDED =
               WS-IRPEF-DEDUCT + WS-INPS-DEDUCT + WS-PENSION-DEDUCT.
      *    Calculate net salary
           COMPUTE WS-NET-SALARY ROUNDED =
               WS-GROSS-SALARY - WS-TOTAL-DEDUCT.
      *    Alternative: Direct net calculation
           COMPUTE WS-NET-SALARY ROUNDED =
               WS-GROSS-SALARY * (1 - WS-IRPEF-RATE - WS-INPS-RATE
               - WS-PENSION-RATE).
           STOP RUN.
