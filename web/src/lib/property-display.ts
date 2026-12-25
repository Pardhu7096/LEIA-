const currency = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});

export const formatPrice = (price: number) => currency.format(price);
const number = new Intl.NumberFormat("en-IN");
export const formatNumber = (value: number) => number.format(value);
