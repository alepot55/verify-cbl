      *----------------------------------------------------------------*
      * TEST CASE 3: Division by 3 (Repeating Decimal)
      * Description: Splitting amount among 3 beneficiaries
      *              1/3 = 0.333... is a repeating decimal
      * Expected: Penny drift due to rounding mode differences
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. DIVISION-BY-THREE.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-TOTAL-AMOUNT   PIC 9(7)V99.
       01 WS-NUM-BENE       PIC 9(2) VALUE 3.
       01 WS-SHARE-AMOUNT   PIC 9(7)V99.
       01 WS-REMAINDER      PIC 9(5)V99.

       PROCEDURE DIVISION.
      *    Split evenly (with ROUNDED for HALF_UP)
           COMPUTE WS-SHARE-AMOUNT ROUNDED =
               WS-TOTAL-AMOUNT / WS-NUM-BENE.
      *    Split evenly (without ROUNDED for truncation)
           COMPUTE WS-SHARE-AMOUNT =
               WS-TOTAL-AMOUNT / WS-NUM-BENE.
      *    Calculate remainder
           COMPUTE WS-REMAINDER =
               WS-TOTAL-AMOUNT - (WS-SHARE-AMOUNT * WS-NUM-BENE).
           STOP RUN.
