      *----------------------------------------------------------------*
      * TEST CASE 1: Simple Addition/Subtraction
      * Description: Basic arithmetic operations
      * Expected: No penny drift (exact decimal math)
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. SIMPLE-ADDITION.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-AMOUNT-A       PIC 9(5)V99 VALUE 100.50.
       01 WS-AMOUNT-B       PIC 9(5)V99 VALUE 50.25.
       01 WS-RESULT         PIC 9(6)V99.

       PROCEDURE DIVISION.
           COMPUTE WS-RESULT = WS-AMOUNT-A + WS-AMOUNT-B.
           COMPUTE WS-RESULT = WS-AMOUNT-A - WS-AMOUNT-B.
           COMPUTE WS-RESULT ROUNDED = WS-AMOUNT-A + WS-AMOUNT-B + 0.005.
           STOP RUN.
