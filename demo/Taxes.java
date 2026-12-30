class Taxes {
    private static final BigDecimal LIMIT = new BigDecimal("28000");

    static BigDecimal calculateTax(BigDecimal income) {
        if (income.compareTo(LIMIT) > 0) {
            BigDecimal gross = LIMIT.multiply(new BigDecimal("0.23"));
            return gross.add(income.subtract(LIMIT).multiply(new BigDecimal("0.35")))
                .setScale(2, RoundingMode.HALF_EVEN);
        }
        return income.multiply(new BigDecimal("0.23")).setScale(2, RoundingMode.HALF_UP);
    }
}
