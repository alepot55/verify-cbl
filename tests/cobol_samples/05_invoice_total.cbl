      *----------------------------------------------------------------*
      * TEST CASE 5: Invoice Total with Discount and Tax
      * Description: Complex calculation with multiple steps
      *              (price * qty - discount) * (1 + tax)
      * Expected: Order of operations critical for accuracy
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. INVOICE-TOTAL.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-UNIT-PRICE     PIC 9(5)V99.
       01 WS-QUANTITY       PIC 9(4).
       01 WS-DISCOUNT-PCT   PIC 9V99 VALUE 0.10.
       01 WS-TAX-RATE       PIC 9V9(4) VALUE 0.22.
       01 WS-SUBTOTAL       PIC 9(9)V99.
       01 WS-DISCOUNT-AMT   PIC 9(7)V99.
       01 WS-NET-TOTAL      PIC 9(9)V99.
       01 WS-TAX-AMOUNT     PIC 9(7)V99.
       01 WS-GRAND-TOTAL    PIC 9(10)V99.

       PROCEDURE DIVISION.
      *    Calculate subtotal
           COMPUTE WS-SUBTOTAL ROUNDED = WS-UNIT-PRICE * WS-QUANTITY.
      *    Calculate discount
           COMPUTE WS-DISCOUNT-AMT ROUNDED =
               WS-SUBTOTAL * WS-DISCOUNT-PCT.
      *    Calculate net after discount
           COMPUTE WS-NET-TOTAL ROUNDED =
               WS-SUBTOTAL - WS-DISCOUNT-AMT.
      *    Calculate tax
           COMPUTE WS-TAX-AMOUNT ROUNDED = WS-NET-TOTAL * WS-TAX-RATE.
      *    Calculate grand total
           COMPUTE WS-GRAND-TOTAL ROUNDED =
               WS-NET-TOTAL + WS-TAX-AMOUNT.
      *    Alternative: Single complex expression
           COMPUTE WS-GRAND-TOTAL ROUNDED =
               (WS-UNIT-PRICE * WS-QUANTITY) *
               (1 - WS-DISCOUNT-PCT) * (1 + WS-TAX-RATE).
           STOP RUN.
