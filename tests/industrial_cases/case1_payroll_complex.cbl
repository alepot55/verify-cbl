       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYROLL-COMPLEX.
      *================================================================*
      * CASO INDUSTRIALE 1: CALCOLO BUSTA PAGA COMPLESSA
      * - Calcolo lordo con straordinari e bonus
      * - Detrazioni progressive IRPEF
      * - Contributi previdenziali
      * - Arrotondamenti multipli concatenati
      *================================================================*
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-ORE-ORDINARIE      PIC 9(3)V99 VALUE 160.00.
       01 WS-ORE-STRAORDINARIO  PIC 9(3)V99 VALUE 23.50.
       01 WS-TARIFFA-ORARIA     PIC 9(3)V99 VALUE 18.75.
       01 WS-MOLTIPLICATORE-STR PIC 9V99    VALUE 1.50.
       01 WS-BONUS-PRODUZIONE   PIC 9(5)V99 VALUE 325.00.

       01 WS-ALIQUOTA-IRPEF     PIC 9V9999  VALUE 0.2300.
       01 WS-ALIQUOTA-INPS      PIC 9V9999  VALUE 0.0919.
       01 WS-ALIQUOTA-INAIL     PIC 9V9999  VALUE 0.0035.

       01 WS-LORDO-ORDINARIO    PIC 9(7)V99.
       01 WS-LORDO-STRAORD      PIC 9(7)V99.
       01 WS-LORDO-TOTALE       PIC 9(7)V99.
       01 WS-IMPONIBILE         PIC 9(7)V99.
       01 WS-IRPEF              PIC 9(7)V99.
       01 WS-INPS               PIC 9(7)V99.
       01 WS-INAIL              PIC 9(7)V99.
       01 WS-NETTO              PIC 9(7)V99.

       PROCEDURE DIVISION.
           COMPUTE WS-LORDO-ORDINARIO ROUNDED =
               WS-ORE-ORDINARIE * WS-TARIFFA-ORARIA.

           COMPUTE WS-LORDO-STRAORD ROUNDED =
               WS-ORE-STRAORDINARIO * WS-TARIFFA-ORARIA
               * WS-MOLTIPLICATORE-STR.

           COMPUTE WS-LORDO-TOTALE ROUNDED =
               WS-LORDO-ORDINARIO + WS-LORDO-STRAORD
               + WS-BONUS-PRODUZIONE.

           COMPUTE WS-INPS ROUNDED =
               WS-LORDO-TOTALE * WS-ALIQUOTA-INPS.

           COMPUTE WS-INAIL ROUNDED =
               WS-LORDO-TOTALE * WS-ALIQUOTA-INAIL.

           COMPUTE WS-IMPONIBILE ROUNDED =
               WS-LORDO-TOTALE - WS-INPS - WS-INAIL.

           COMPUTE WS-IRPEF ROUNDED =
               WS-IMPONIBILE * WS-ALIQUOTA-IRPEF.

           COMPUTE WS-NETTO ROUNDED =
               WS-IMPONIBILE - WS-IRPEF.

           STOP RUN.
