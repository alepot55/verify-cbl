      *----------------------------------------------------------------*
      * TEST CASE 9: Inventory Valuation with Markup
      * Description: Stock value calculation with cost and markup
      *              Weighted average cost method
      * Expected: Precision issues in unit cost calculations
      *----------------------------------------------------------------*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. INVENTORY-VALUE.

       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-OLD-QTY        PIC 9(6).
       01 WS-OLD-COST       PIC 9(9)V99.
       01 WS-NEW-QTY        PIC 9(6).
       01 WS-NEW-COST       PIC 9(9)V99.
       01 WS-TOTAL-QTY      PIC 9(7).
       01 WS-TOTAL-COST     PIC 9(10)V99.
       01 WS-AVG-UNIT-COST  PIC 9(5)V9(4).
       01 WS-MARKUP-PCT     PIC 9V99 VALUE 0.35.
       01 WS-SELL-PRICE     PIC 9(6)V99.
       01 WS-INVENTORY-VAL  PIC 9(12)V99.
       01 WS-PROFIT-MARGIN  PIC 9(10)V99.

       PROCEDURE DIVISION.
      *    Calculate total quantity
           COMPUTE WS-TOTAL-QTY = WS-OLD-QTY + WS-NEW-QTY.
      *    Calculate total cost
           COMPUTE WS-TOTAL-COST ROUNDED =
               WS-OLD-COST + WS-NEW-COST.
      *    Calculate weighted average unit cost
           COMPUTE WS-AVG-UNIT-COST ROUNDED =
               WS-TOTAL-COST / WS-TOTAL-QTY.
      *    Calculate selling price with markup
           COMPUTE WS-SELL-PRICE ROUNDED =
               WS-AVG-UNIT-COST * (1 + WS-MARKUP-PCT).
      *    Calculate total inventory value at cost
           COMPUTE WS-INVENTORY-VAL ROUNDED =
               WS-TOTAL-QTY * WS-AVG-UNIT-COST.
      *    Calculate potential profit margin
           COMPUTE WS-PROFIT-MARGIN ROUNDED =
               (WS-SELL-PRICE - WS-AVG-UNIT-COST) * WS-TOTAL-QTY.
      *    Verify: inventory + margin = total selling value
           COMPUTE WS-INVENTORY-VAL ROUNDED =
               WS-TOTAL-QTY * WS-SELL-PRICE - WS-PROFIT-MARGIN.
           STOP RUN.
