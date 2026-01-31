       IDENTIFICATION DIVISION.
       PROGRAM-ID. LOAN-AMORTIZATION.
      *================================================================*
      * CASO INDUSTRIALE 3: AMMORTAMENTO MUTUO BANCARIO
      * - Piano ammortamento alla francese
      * - Calcolo rata costante
      * - Quote capitale e interessi
      * - Spese accessorie e assicurazione
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-CAPITALE-MUTUO      PIC 9(9)V99 VALUE 250000.00.
       01 WS-TASSO-ANNUO         PIC 9V9999  VALUE 0.0375.
       01 WS-TASSO-MENSILE       PIC 9V999999.
       01 WS-DURATA-MESI         PIC 999     VALUE 240.
       01 WS-SPESE-ISTRUTTORIA   PIC 9(5)V99 VALUE 1500.00.
       01 WS-SPESE-PERIZIA       PIC 9(5)V99 VALUE 350.00.
       01 WS-ASSICURAZIONE-ANNO  PIC 9(5)V99 VALUE 480.00.

       01 WS-RATA-MENSILE        PIC 9(7)V99.
       01 WS-TOTALE-INTERESSI    PIC 9(9)V99.
       01 WS-TOTALE-RESTITUITO   PIC 9(9)V99.
       01 WS-MONTANTE-FINALE     PIC 9(9)V99.
       01 WS-TAEG                PIC 9V9999.

       01 WS-NUMERATORE          PIC 9(15)V999999.
       01 WS-DENOMINATORE        PIC 9(15)V999999.
       01 WS-FATTORE             PIC 9(5)V999999.
       01 WS-POTENZA             PIC 9(15)V999999.

       01 WS-QUOTA-CAPITALE      PIC 9(7)V99.
       01 WS-QUOTA-INTERESSI     PIC 9(7)V99.
       01 WS-DEBITO-RESIDUO      PIC 9(9)V99.
       01 WS-COUNTER             PIC 999.

       PROCEDURE DIVISION.
      * Calcolo tasso mensile
           COMPUTE WS-TASSO-MENSILE ROUNDED =
               WS-TASSO-ANNUO / 12.

      * Calcolo fattore (1 + i)^n
           COMPUTE WS-POTENZA = 1.
           PERFORM VARYING WS-COUNTER FROM 1 BY 1
               UNTIL WS-COUNTER > WS-DURATA-MESI
               COMPUTE WS-POTENZA ROUNDED =
                   WS-POTENZA * (1 + WS-TASSO-MENSILE)
           END-PERFORM.

      * Formula rata: C * i * (1+i)^n / ((1+i)^n - 1)
           COMPUTE WS-NUMERATORE ROUNDED =
               WS-CAPITALE-MUTUO * WS-TASSO-MENSILE * WS-POTENZA.

           COMPUTE WS-DENOMINATORE ROUNDED =
               WS-POTENZA - 1.

           COMPUTE WS-RATA-MENSILE ROUNDED =
               WS-NUMERATORE / WS-DENOMINATORE.

      * Calcolo totali
           COMPUTE WS-TOTALE-RESTITUITO ROUNDED =
               WS-RATA-MENSILE * WS-DURATA-MESI.

           COMPUTE WS-TOTALE-INTERESSI ROUNDED =
               WS-TOTALE-RESTITUITO - WS-CAPITALE-MUTUO.

      * Calcolo montante finale con spese accessorie
           COMPUTE WS-MONTANTE-FINALE ROUNDED =
               WS-TOTALE-RESTITUITO + WS-SPESE-ISTRUTTORIA
               + WS-SPESE-PERIZIA
               + (WS-ASSICURAZIONE-ANNO * (WS-DURATA-MESI / 12)).

      * Calcolo TAEG approssimato
           COMPUTE WS-TAEG ROUNDED =
               ((WS-MONTANTE-FINALE - WS-CAPITALE-MUTUO)
               / WS-CAPITALE-MUTUO)
               / (WS-DURATA-MESI / 12).

           STOP RUN.
