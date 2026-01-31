import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * CASO INDUSTRIALE 1: CALCOLO BUSTA PAGA COMPLESSA
 * VERSIONE CORRETTA - usa BigDecimal con HALF_UP
 * Equivalente al COBOL ROUNDED
 */
public class PayrollComplexCorrect {

    public static BigDecimal calculate() {
        // Input values
        BigDecimal oreOrdinarie = new BigDecimal("160.00");
        BigDecimal oreStraordinario = new BigDecimal("23.50");
        BigDecimal tariffaOraria = new BigDecimal("18.75");
        BigDecimal moltiplicatoreStr = new BigDecimal("1.50");
        BigDecimal bonusProduzione = new BigDecimal("325.00");

        BigDecimal aliquotaIrpef = new BigDecimal("0.2300");
        BigDecimal aliquotaInps = new BigDecimal("0.0919");
        BigDecimal aliquotaInail = new BigDecimal("0.0035");

        // Calcoli con BigDecimal e HALF_UP (CORRETTO!)
        BigDecimal lordoOrdinario = oreOrdinarie
            .multiply(tariffaOraria)
            .setScale(2, RoundingMode.HALF_UP);

        BigDecimal lordoStraord = oreStraordinario
            .multiply(tariffaOraria)
            .multiply(moltiplicatoreStr)
            .setScale(2, RoundingMode.HALF_UP);

        BigDecimal lordoTotale = lordoOrdinario
            .add(lordoStraord)
            .add(bonusProduzione)
            .setScale(2, RoundingMode.HALF_UP);

        BigDecimal inps = lordoTotale
            .multiply(aliquotaInps)
            .setScale(2, RoundingMode.HALF_UP);

        BigDecimal inail = lordoTotale
            .multiply(aliquotaInail)
            .setScale(2, RoundingMode.HALF_UP);

        BigDecimal imponibile = lordoTotale
            .subtract(inps)
            .subtract(inail)
            .setScale(2, RoundingMode.HALF_UP);

        BigDecimal irpef = imponibile
            .multiply(aliquotaIrpef)
            .setScale(2, RoundingMode.HALF_UP);

        BigDecimal netto = imponibile
            .subtract(irpef)
            .setScale(2, RoundingMode.HALF_UP);

        return netto;
    }
}
