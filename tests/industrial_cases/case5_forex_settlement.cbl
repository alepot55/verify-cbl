       IDENTIFICATION DIVISION.
       PROGRAM-ID. FOREX-SETTLEMENT.
      *================================================================*
      * CASO INDUSTRIALE 5: SETTLEMENT FOREX MULTI-VALUTA
      * - Conversioni tra valute con tassi a 6 decimali
      * - Spread bid/ask
      * - Commissioni progressive
      * - Settlement T+2 con interessi overnight
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-IMPORTO-EUR        PIC 9(11)V99 VALUE 1500000.00.
       01 WS-TASSO-EUR-USD      PIC 9V999999 VALUE 1.085432.
       01 WS-TASSO-USD-JPY      PIC 999V9999 VALUE 149.8765.
       01 WS-TASSO-EUR-GBP      PIC 9V999999 VALUE 0.856234.

       01 WS-SPREAD-BID         PIC 9V999999 VALUE 0.000150.
       01 WS-SPREAD-ASK         PIC 9V999999 VALUE 0.000175.
       01 WS-COMMISSIONE-BASE   PIC 9V9999   VALUE 0.0015.
       01 WS-COMMISSIONE-EXTRA  PIC 9V9999   VALUE 0.0005.
       01 WS-SOGLIA-EXTRA       PIC 9(9)V99  VALUE 100000.00.
       01 WS-TASSO-OVERNIGHT    PIC 9V999999 VALUE 0.000125.
       01 WS-GIORNI-SETTLEMENT  PIC 9        VALUE 2.

       01 WS-IMPORTO-USD        PIC 9(13)V99.
       01 WS-IMPORTO-JPY        PIC 9(15)V99.
       01 WS-IMPORTO-GBP        PIC 9(11)V99.
       01 WS-TASSO-EFFETTIVO    PIC 9V999999.
       01 WS-COMMISSIONE-TOT    PIC 9(9)V99.
       01 WS-INTERESSE-OVERNIGHT PIC 9(9)V99.
       01 WS-COSTO-TOTALE       PIC 9(9)V99.
       01 WS-NETTO-FINALE       PIC 9(13)V99.
       01 WS-CONTRO-VALORE      PIC 9(15)V99.

       PROCEDURE DIVISION.
      * Calcolo tasso effettivo con spread (ask per acquisto)
           COMPUTE WS-TASSO-EFFETTIVO ROUNDED =
               WS-TASSO-EUR-USD + WS-SPREAD-ASK.

      * Conversione EUR -> USD
           COMPUTE WS-IMPORTO-USD ROUNDED =
               WS-IMPORTO-EUR * WS-TASSO-EFFETTIVO.

      * Calcolo commissione progressiva
           IF WS-IMPORTO-EUR > WS-SOGLIA-EXTRA
               COMPUTE WS-COMMISSIONE-TOT ROUNDED =
                   (WS-SOGLIA-EXTRA * WS-COMMISSIONE-BASE)
                   + ((WS-IMPORTO-EUR - WS-SOGLIA-EXTRA)
                      * (WS-COMMISSIONE-BASE + WS-COMMISSIONE-EXTRA))
           ELSE
               COMPUTE WS-COMMISSIONE-TOT ROUNDED =
                   WS-IMPORTO-EUR * WS-COMMISSIONE-BASE
           END-IF.

      * Interesse overnight per settlement T+2
           COMPUTE WS-INTERESSE-OVERNIGHT ROUNDED =
               WS-IMPORTO-USD * WS-TASSO-OVERNIGHT
               * WS-GIORNI-SETTLEMENT.

      * Costo totale operazione
           COMPUTE WS-COSTO-TOTALE ROUNDED =
               WS-COMMISSIONE-TOT + WS-INTERESSE-OVERNIGHT.

      * Netto finale in USD
           COMPUTE WS-NETTO-FINALE ROUNDED =
               WS-IMPORTO-USD - WS-COSTO-TOTALE.

      * Controvalore in JPY (per triangolazione)
           COMPUTE WS-CONTRO-VALORE ROUNDED =
               WS-NETTO-FINALE * WS-TASSO-USD-JPY.

      * Conversione alternativa EUR -> GBP
           COMPUTE WS-IMPORTO-GBP ROUNDED =
               WS-IMPORTO-EUR * (WS-TASSO-EUR-GBP - WS-SPREAD-BID).

           STOP RUN.
