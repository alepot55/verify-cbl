       IDENTIFICATION DIVISION.
       PROGRAM-ID. INSURANCE-PREMIUM.
      *================================================================*
      * CASO INDUSTRIALE 2: CALCOLO PREMIO ASSICURATIVO
      * - Premio base con fattori di rischio multipli
      * - Calcolo interesse composto
      * - Sconti progressivi per anzianità
      * - Arrotondamenti su ogni step
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-CAPITALE-ASSICURATO PIC 9(9)V99 VALUE 150000.00.
       01 WS-TASSO-BASE          PIC 9V9999  VALUE 0.0285.
       01 WS-FATTORE-ETA         PIC 9V999   VALUE 1.125.
       01 WS-FATTORE-FUMATORE    PIC 9V999   VALUE 1.350.
       01 WS-FATTORE-PROFESSIONE PIC 9V999   VALUE 1.080.

       01 WS-ANNI-CONTRATTO      PIC 99      VALUE 10.
       01 WS-TASSO-INTERESSE     PIC 9V9999  VALUE 0.0175.
       01 WS-SCONTO-FEDELTA      PIC 9V9999  VALUE 0.0500.
       01 WS-SCONTO-PAGAMENTO    PIC 9V9999  VALUE 0.0250.

       01 WS-PREMIO-BASE         PIC 9(9)V99.
       01 WS-PREMIO-RISCHIO      PIC 9(9)V99.
       01 WS-PREMIO-ANNUO        PIC 9(9)V99.
       01 WS-INTERESSE-ANNO      PIC 9(9)V99.
       01 WS-PREMIO-LORDO        PIC 9(9)V99.
       01 WS-TOTALE-SCONTI       PIC 9(9)V99.
       01 WS-PREMIO-FINALE       PIC 9(9)V99.

       01 WS-COUNTER             PIC 99.
       01 WS-ACCUMULATORE        PIC 9(9)V99.

       PROCEDURE DIVISION.
      * Calcolo premio base
           COMPUTE WS-PREMIO-BASE ROUNDED =
               WS-CAPITALE-ASSICURATO * WS-TASSO-BASE.

      * Applicazione fattori di rischio concatenati
           COMPUTE WS-PREMIO-RISCHIO ROUNDED =
               WS-PREMIO-BASE * WS-FATTORE-ETA
               * WS-FATTORE-FUMATORE * WS-FATTORE-PROFESSIONE.

      * Calcolo interesse composto per durata contratto
           MOVE WS-PREMIO-RISCHIO TO WS-ACCUMULATORE.
           PERFORM VARYING WS-COUNTER FROM 1 BY 1
               UNTIL WS-COUNTER > WS-ANNI-CONTRATTO
               COMPUTE WS-INTERESSE-ANNO ROUNDED =
                   WS-ACCUMULATORE * WS-TASSO-INTERESSE
               ADD WS-INTERESSE-ANNO TO WS-ACCUMULATORE ROUNDED
           END-PERFORM.
           MOVE WS-ACCUMULATORE TO WS-PREMIO-LORDO.

      * Applicazione sconti
           COMPUTE WS-TOTALE-SCONTI ROUNDED =
               WS-PREMIO-LORDO * (WS-SCONTO-FEDELTA + WS-SCONTO-PAGAMENTO).

           COMPUTE WS-PREMIO-FINALE ROUNDED =
               WS-PREMIO-LORDO - WS-TOTALE-SCONTI.

           STOP RUN.
