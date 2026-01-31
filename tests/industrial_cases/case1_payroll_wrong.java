import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * CASO INDUSTRIALE 1: CALCOLO BUSTA PAGA COMPLESSA
 * VERSIONE CON ERRORE - usa double invece di BigDecimal
 * Questo causerà penny drift nei calcoli concatenati
 */
public class PayrollComplex {

    public static BigDecimal calculate() {
        // Input values
        double oreOrdinarie = 160.00;
        double oreStraordinario = 23.50;
        double tariffaOraria = 18.75;
        double moltiplicatoreStr = 1.50;
        double bonusProduzione = 325.00;

        double aliquotaIrpef = 0.2300;
        double aliquotaInps = 0.0919;
        double aliquotaInail = 0.0035;

        // Calcoli con double (ERRORE!)
        double lordoOrdinario = Math.round(oreOrdinarie * tariffaOraria * 100.0) / 100.0;
        double lordoStraord = Math.round(oreStraordinario * tariffaOraria * moltiplicatoreStr * 100.0) / 100.0;
        double lordoTotale = Math.round((lordoOrdinario + lordoStraord + bonusProduzione) * 100.0) / 100.0;

        double inps = Math.round(lordoTotale * aliquotaInps * 100.0) / 100.0;
        double inail = Math.round(lordoTotale * aliquotaInail * 100.0) / 100.0;
        double imponibile = Math.round((lordoTotale - inps - inail) * 100.0) / 100.0;

        double irpef = Math.round(imponibile * aliquotaIrpef * 100.0) / 100.0;
        double netto = Math.round((imponibile - irpef) * 100.0) / 100.0;

        return BigDecimal.valueOf(netto);
    }
}
