/* MorningAI — Mini-helper localizzazione & valuta */
(() => {
  const DICT = {
    it: {
      hub: "Hub",
      settings: "Impostazioni",
      save: "Salva",
      cancel: "Annulla",
      skip: "Salta",
      next: "Avanti",
      back: "Indietro",
      finish: "Completa setup",
    },
    en: {
      hub: "Hub",
      settings: "Settings",
      save: "Save",
      cancel: "Cancel",
      skip: "Skip",
      next: "Next",
      back: "Back",
      finish: "Finish setup",
    },
  };
  const SYMBOLS = { EUR: "€", USD: "$", GBP: "£", CHF: "CHF " };
  let curLocale = "it";
  let curCurrency = "EUR";

  window.MorningI18n = {
    setConfig({ locale, currency } = {}) {
      if (locale && DICT[locale]) curLocale = locale;
      if (currency && SYMBOLS[currency]) curCurrency = currency;
    },
    t(key, fallback) {
      return (DICT[curLocale] && DICT[curLocale][key]) || fallback || key;
    },
    formatMoney(val) {
      const n = Number(val || 0);
      const sym = SYMBOLS[curCurrency] || "€";
      return curCurrency === "CHF" ? `${sym}${n.toFixed(2)}` : `${n.toFixed(2)} ${sym}`;
    },
  };
})();
