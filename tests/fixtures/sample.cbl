       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYROLL-CALC.
       AUTHOR. VERIFY-CBL-TEST.
      *
       DATA DIVISION.
       WORKING-STORAGE SECTION.
      *
      * Employee amounts
       01  WS-EMPLOYEE-DATA.
           05  WS-GROSS-PAY       PIC 9(7)V99.
           05  WS-TAX-RATE        PIC V9(4)     VALUE 0.22.
           05  WS-TAX-AMOUNT      PIC 9(7)V99.
           05  WS-NET-PAY         PIC 9(7)V99.
      *
      * Calculation fields
       01  WS-CALC-FIELDS.
           05  WS-HOURS           PIC 9(3).
           05  WS-HOURLY-RATE     PIC 9(5)V99.
           05  WS-OVERTIME-RATE   PIC 9(5)V99.
           05  WS-OVERTIME-HOURS  PIC 9(3).
      *
      * Totals
       77  WS-TOTAL-AMOUNT        PIC S9(9)V99.
       77  WS-COUNTER             PIC 9(5) COMP-3.
      *
       PROCEDURE DIVISION.
       MAIN-PARA.
           COMPUTE WS-GROSS-PAY = WS-HOURS * WS-HOURLY-RATE.
           COMPUTE WS-TAX-AMOUNT ROUNDED = WS-GROSS-PAY * WS-TAX-RATE.
           COMPUTE WS-NET-PAY = WS-GROSS-PAY - WS-TAX-AMOUNT.
           STOP RUN.
