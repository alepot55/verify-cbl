       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYROLL-COMPLEX.
      *================================================================*
      * INDUSTRIAL CASE 1: COMPLEX PAYROLL CALCULATION
      * - Gross calculation with overtime and bonuses
      * - Progressive income tax deductions
      * - Social security contributions
      * - Multiple chained roundings
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-REGULAR-HOURS       PIC 9(3)V99 VALUE 160.00.
       01 WS-OVERTIME-HOURS      PIC 9(3)V99 VALUE 23.50.
       01 WS-HOURLY-RATE         PIC 9(3)V99 VALUE 18.75.
       01 WS-OVERTIME-MULTIPLIER PIC 9V99    VALUE 1.50.
       01 WS-PRODUCTION-BONUS    PIC 9(5)V99 VALUE 325.00.

       01 WS-INCOME-TAX-RATE     PIC 9V9999  VALUE 0.2300.
       01 WS-SOCIAL-SEC-RATE     PIC 9V9999  VALUE 0.0919.
       01 WS-INSURANCE-RATE      PIC 9V9999  VALUE 0.0035.

       01 WS-REGULAR-GROSS       PIC 9(7)V99.
       01 WS-OVERTIME-GROSS      PIC 9(7)V99.
       01 WS-TOTAL-GROSS         PIC 9(7)V99.
       01 WS-TAXABLE-INCOME      PIC 9(7)V99.
       01 WS-INCOME-TAX          PIC 9(7)V99.
       01 WS-SOCIAL-SECURITY     PIC 9(7)V99.
       01 WS-INSURANCE           PIC 9(7)V99.
       01 WS-NET-PAY             PIC 9(7)V99.

       PROCEDURE DIVISION.
           COMPUTE WS-REGULAR-GROSS ROUNDED =
               WS-REGULAR-HOURS * WS-HOURLY-RATE.

           COMPUTE WS-OVERTIME-GROSS ROUNDED =
               WS-OVERTIME-HOURS * WS-HOURLY-RATE
               * WS-OVERTIME-MULTIPLIER.

           COMPUTE WS-TOTAL-GROSS ROUNDED =
               WS-REGULAR-GROSS + WS-OVERTIME-GROSS
               + WS-PRODUCTION-BONUS.

           COMPUTE WS-SOCIAL-SECURITY ROUNDED =
               WS-TOTAL-GROSS * WS-SOCIAL-SEC-RATE.

           COMPUTE WS-INSURANCE ROUNDED =
               WS-TOTAL-GROSS * WS-INSURANCE-RATE.

           COMPUTE WS-TAXABLE-INCOME ROUNDED =
               WS-TOTAL-GROSS - WS-SOCIAL-SECURITY - WS-INSURANCE.

           COMPUTE WS-INCOME-TAX ROUNDED =
               WS-TAXABLE-INCOME * WS-INCOME-TAX-RATE.

           COMPUTE WS-NET-PAY ROUNDED =
               WS-TAXABLE-INCOME - WS-INCOME-TAX.

           STOP RUN.
