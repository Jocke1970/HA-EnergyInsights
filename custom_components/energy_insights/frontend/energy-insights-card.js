const ENERGY_INSIGHTS_CARD_VERSION = "2027.1.0b6";

// A dashboard may still use the old IDs after a registry migration, or vice versa.
const ENERGY_INSIGHTS_ALIASES = {
  "sensor.energy_insights_statistik": "sensor.statistik",
  "sensor.statistik": "sensor.energy_insights_statistik",
  "select.energy_insights_period": "select.period",
  "select.period": "select.energy_insights_period",
};

function energyInsightsEntity(hass, entityId) {
  return hass?.states?.[entityId] ?? hass?.states?.[ENERGY_INSIGHTS_ALIASES[entityId]];
}

const EI_LABELS = {
  off: ["Avstängd", "Off"],
  incomplete: ["Ofullständigt underlag", "Incomplete data"],
  estimated: ["Uppskattad", "Estimated"],
  calculated: ["Beräknad", "Calculated"],
  ok: ["OK", "OK"],
  error: ["Recorder-fel", "Recorder error"],
  waiting: ["Väntar på data", "Waiting for data"],
  direct: ["Direktavtal", "Direct"],
  submeter: ["Undermätning", "Submeter"],
  spot: ["Spotpris", "Spot"],
  fixed: ["Fast pris", "Fixed price"],
  monthly_average_spot: ["Automatiskt månadsmedelspotpris", "Automatic monthly average spot price"],
  recorder: ["Recorder", "Recorder"],
  nordpool_daily: ["Nord Pool dygn", "Nord Pool daily"],
  nordpool_hourly: ["Nord Pool intervall", "Nord Pool hourly"],
  recorder_sum_delta: ["Differens i Recorder-summa", "Recorder sum difference"],
  nordpool: ["Nord Pool", "Nord Pool"],
  automatic: ["Tidsvägt områdespris", "Time-weighted area price"],
  variable_cost: ["Rörlig elhandelskostnad", "Variable retail fee"],
  dated: ["Daterat belopp", "Dated rate"],
  carried_preliminary: ["Tidigare preliminärt belopp", "Previous preliminary rate"],
  carried_invoiced: ["Tidigare fakturerat belopp", "Previous invoiced rate"],
  variable_carried: ["Senast kända rörliga kostnad", "Last known variable fee"],
  preliminary_variable: ["Preliminär rörlig kostnad", "Preliminary variable fee"],
  site_demand: ["Fastighetens effektfaktura", "Property demand invoice"],
  demand_pending: ["Preliminära effekttoppar", "Provisional peaks"],
  demand_interval: ["Ofullständiga effektintervall", "Incomplete demand intervals"],
  demand_coverage: ["Otillräckligt toppunderlag", "Insufficient peak data"],
  transfer_interval: ["Otillräcklig tidsupplösning", "Insufficient transfer resolution"],
  "grid.window": ["Tidsfönster", "Time window"],
  "grid.demand_sek_kw": ["Effektpris", "Demand rate"],
  "grid.peak_count": ["Antal effekttoppar", "Peak count"],
  "grid.interval_minutes": ["Effektintervall", "Demand interval"],
  "grid.one_peak_per_day": ["Dygnsregel för effekt", "Daily peak policy"],
  "retail.variable_sek_kwh": ["Rörlig elhandelskostnad", "Variable retail fee"],
  "monthly.site_demand_gross_sek": ["Fastighetens effektavgift", "Property demand charge"],
  monthly_variable: ["Rörligt månadspris", "Variable monthly price"],
  preliminary: ["Preliminärt", "Preliminary"],
  invoiced: ["Fakturerat", "Invoiced"],
  standard: ["Ordinarie", "Standard"],
  regional: ["Regional nedsättning", "Regional reduction"],
  manual: ["Manuell", "Manual"],
  retail: ["Elhandel", "Retail"],
  grid: ["Elnät", "Grid"],
  billing: ["Debitering", "Billing"],
  tax: ["Energiskatt", "Energy tax"],
  monthly: ["Månadspris", "Monthly price"],
  meter: ["Elmätare", "Meter"],
  spot_source: ["Spotpriskälla", "Spot price source"],
  demand: ["Effektavgift", "Demand charge"],
  retail_fixed: ["Fast elhandelsavgift", "Fixed retail fee"],
  grid_fixed: ["Fast elnätsavgift", "Fixed grid fee"],
  "billing.mode": ["Debiteringsform", "Billing method"],
  "billing.measured_energy_share_percent": ["Debiterad energiandel", "Billed energy share"],
  "billing.retail_fixed": ["Andel av elhandelsavgiften", "Retail fee share"],
  "billing.grid_fixed": ["Andel av elnätsavgiften", "Grid fee share"],
  included: ["Inkl. moms", "Incl. VAT"],
  excluded: ["Exkl. moms", "Excl. VAT"],
  "retail.price_vat_basis": ["Momsgrund för spotpriskälla", "Spot sensor VAT basis"],
  "retail.vat_basis": ["Momsgrund för elhandel", "Retail VAT basis"],
  "grid.vat_basis": ["Momsgrund för elnät", "Grid VAT basis"],
  "grid.transfer_sek_kwh": ["Överföringsavgift", "Transfer fee"],
  "retail.markup_sek_kwh": ["Påslag eller rabatt", "Markup or discount"],
  "retail.fixed_price_sek_kwh": ["Fast elpris", "Fixed energy price"],
  "retail.price_model": ["Prismodell", "Price model"],
  "retail.price_entity": ["Prissensor", "Price sensor"],
  "tax.tax_mode": ["Skatteval", "Energy tax setting"],
  energy_gap: ["Luckor i mätvärden", "Missing meter readings"],
  price_gap: ["Luckor i prisdata", "Missing prices"],
  energy_unit: ["Okänd energienhet", "Unknown energy unit"],
  price_unit: ["Okänd prisenhet", "Unknown price unit"],
  waiting_for_recorder: ["Väntar på Recorder", "Waiting for Recorder"],
  cost_history_unavailable: ["Kostnadshistorik saknas", "Cost history unavailable"],
  spot_interval: ["Grova prisintervall", "Coarse spot intervals"],
  manual_energy: ["Manuell energikorrigering", "Manual energy adjustment"],
  correction_basis: ["Korrigeringens underlag avviker", "Correction basis mismatch"],
  energy_split: ["Fördelad förbrukning", "Consumption split across intervals"],
  preliminary_monthly_price: ["Preliminärt månadspris", "Preliminary monthly price"],
};

class EnergyInsightsElement extends HTMLElement {
  get _locale() {
    const lang = this._hass?.locale?.language || this._hass?.language || "sv";
    return lang.startsWith("sv") ? "sv-SE" : "en-GB";
  }

  _t(sv, en) {
    return this._locale === "sv-SE" ? sv : en;
  }

  _label(key) {
    if (/^tax\.rate\.\d{4}$/.test(key)) return this._label("tax") + " " + key.slice(-4);
    const alias = { "monthly.rate": "monthly", "grid.monthly_fee_sek": "grid_fixed",
      "retail.monthly_fee_sek": "retail_fixed" };
    const pair = EI_LABELS[alias[key] || key];
    return Array.isArray(pair) ? this._t(...pair) : this._t("Okänd", "Unknown");
  }

  _valid(value) {
    return Number.isFinite(this._number(value));
  }

  _unit(value, unit = "kr", decimals = 2) {
    return this._valid(value) ? this._formatNumber(value, decimals) + " " + unit : "–";
  }

  _usable(cost, value) {
    return ["calculated", "estimated"].includes(cost?.status) && this._valid(value);
  }

  _months(attrs) {
    const months = new Map();
    for (const [source, data] of [["legacy", attrs.monthly_history], ["ce", attrs.cost_history]]) {
      for (const row of Array.isArray(data) ? data : []) {
        if (!/^\d{4}-(0[1-9]|1[012])$/.test(row?.month)) continue;
        months.set(row.month, { month: row.month, ...months.get(row.month), [source]: row });
      }
    }
    return [...months.values()].sort((a, b) => a.month.localeCompare(b.month));
  }

  _currentMonth(attrs) {
    if (attrs.current_month) return attrs.current_month;
    return new Date().toLocaleDateString("sv-SE", {
      year: "numeric", month: "2-digit", timeZone: this._hass?.config?.time_zone,
    });
  }

  _escape(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  _number(value) {
    if (typeof value !== "number" && (typeof value !== "string" || !value.trim())) return NaN;
    const number = Number(value);
    return Number.isFinite(number) ? number : NaN;
  }

  _formatNumber(value, decimals = 2, minimum = 0) {
    const number = this._number(value);
    if (!Number.isFinite(number)) return "–";
    this._formats ??= {};
    const key = this._locale + decimals + "/" + minimum;
    this._formats[key] ??= new Intl.NumberFormat(this._locale, { minimumFractionDigits: minimum, maximumFractionDigits: decimals });
    return this._formats[key].format(number);
  }

}

class EnergyInsightsCard extends EnergyInsightsElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._signature = "";
    this._basis = "gross";
    this._expanded = { meter: false, costs: false, quality: false, stats: false, prices: false, history: false };
    this.shadowRoot.addEventListener("click", (event) => this._handleClick(event));
    this.shadowRoot.addEventListener("change", (event) => this._handleChange(event));
  }

  setConfig(config) {
    if (!config) throw new Error("Energy Insights card configuration is required");
    this._config = {
      title: "Energy Insights",
      period_entity: "select.energy_insights_period",
      statistics_entity: "sensor.energy_insights_statistik",
      show_price_records: true,
      stats_expanded: false,
      price_records_expanded: false,
      history_expanded: false,
      ...config,
    };
    this._expanded = {
      meter: false,
      costs: false,
      quality: false,
      stats: Boolean(this._config.stats_expanded),
      prices: Boolean(this._config.price_records_expanded),
      history: Boolean(this._config.history_expanded),
    };
    this._signature = "";
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const next = this._stateSignature();
    if (next !== this._signature) {
      this._signature = next;
      this._render();
    }
  }

  static getStubConfig() {
    return {
      period_entity: "select.energy_insights_period",
      statistics_entity: "sensor.energy_insights_statistik",
      show_price_records: true,
      stats_expanded: false,
      price_records_expanded: false,
      history_expanded: false,
    };
  }

  getCardSize() {
    let size = 6;
    if (this._expanded?.costs) size += 8;
    if (this._expanded?.quality) size += 7;
    if (this._expanded?.meter) size += 6;
    if (this._expanded?.stats) size += 3;
    if (this._config?.show_price_records !== false && this._expanded?.prices) size += 4;
    if (this._expanded?.history) size += 9;
    return size;
  }

  _entity(entityId) {
    return energyInsightsEntity(this._hass, entityId);
  }

  _stateSignature() {
    if (!this._hass || !this._config) return "";
    const period = this._entity(this._config.period_entity);
    const stats = this._entity(this._config.statistics_entity);
    return [
      period?.state,
      period?.last_updated,
      JSON.stringify(period?.attributes?.options || []),
      stats?.state,
      stats?.last_updated,
      this._locale,
      this._hass.config?.time_zone,
      stats?.last_updated ? "" : JSON.stringify(stats?.attributes),
    ].join("|");
  }

  _date(value) {
    if (!value) return null;
    const raw = String(value);
    const normalized = /^\d{4}-\d{2}-\d{2}$/.test(raw) ? raw + "T12:00:00" : raw.replace(" ", "T");
    const date = new Date(normalized);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  _formatDate(value, withYear = false) {
    const date = this._date(value);
    if (!date) return value ? String(value) : "–";
    return date.toLocaleDateString(this._locale, {
      day: "2-digit",
      month: "2-digit",
      ...(withYear ? { year: "numeric" } : {}),
    });
  }

  _formatDateTime(value) {
    const date = this._date(value);
    if (!date) return value ? String(value) : "–";
    return (
      date.toLocaleDateString(this._locale, { year: "numeric", day: "2-digit", month: "2-digit" }) +
      " " +
      date.toLocaleTimeString(this._locale, { hour: "2-digit", minute: "2-digit" })
    );
  }

  _formatUpdated(value) {
    const date = this._date(value);
    if (!date) return "";
    return date.toLocaleTimeString(this._locale, { hour: "2-digit", minute: "2-digit" });
  }

  _periodLabel(period) {
    const value = String(period || "");
    if (/^\d{4}-\d{2}$/.test(value)) {
      const parts = value.split("-").map(Number);
      const label = new Date(parts[0], parts[1] - 1, 1, 12).toLocaleDateString(this._locale, {
        month: "long",
        year: "numeric",
      });
      return label.charAt(0).toUpperCase() + label.slice(1);
    }
    const attrs = this._entity(this._config.statistics_entity)?.attributes || {};
    if (value === this._currentMonth(attrs).slice(0, 4)) {
      return value + this._t(" · Hittills", " · To date");
    }
    return value || "Period";
  }

  _periodRange(attrs) {
    const start = this._date(attrs?.period_start);
    const end = this._date(attrs?.period_end);
    if (!start || !end) return "";

    const options = { timeZone: this._hass.config?.time_zone, day: "numeric", month: "short" };
    const last = new Date(end.getTime() - 1); // Exclusive backend boundary.
    const today = new Date().toLocaleDateString(this._locale, { timeZone: options.timeZone });
    const endText = last.toLocaleDateString(this._locale, { timeZone: options.timeZone }) === today
      ? this._t("idag", "today") : last.toLocaleDateString(this._locale, options);
    return start.toLocaleDateString(this._locale, options) + " – " + endText;
  }

  _priceBasis(attrs) {
    const vat = this._number(attrs.price_vat_rate);
    if (Number.isFinite(vat) && vat > 0) {
      return this._t("Inkl. ", "Incl. ") + this._formatNumber(vat * 100, 1) + this._t(" % moms", "% VAT");
    }
    if (Number.isFinite(vat) && vat === 0) return this._t("Exkl. moms", "Excl. VAT");
    return this._t("Enligt vald prissensor", "From price sensor");
  }

  _moreInfoButton(className, inner) {
    return '<button class="' + className + '" type="button" data-action="more-info">' + inner + "</button>";
  }

  _stat(icon, label, value, meta, tone = "neutral") {
    return this._moreInfoButton(
      "stat tone-" + tone,
      '<span class="stat-icon"><ha-icon icon="' + icon + '"></ha-icon></span>' +
        '<span class="stat-copy">' +
          '<span class="stat-label">' + this._escape(label) + "</span>" +
          '<strong class="stat-value">' + this._escape(value) + "</strong>" +
          (meta ? '<span class="stat-meta">' + this._escape(meta) + "</span>" : "") +
        "</span>"
    );
  }

  _record(kind, value, time) {
    const low = kind === "low";
    const numeric = this._number(value);
    const valueText = Number.isFinite(numeric)
      ? this._formatNumber(numeric, 3) + " kr/kWh"
      : "–";
    return this._moreInfoButton(
      "record " + (low ? "low" : "high"),
      '<span class="record-icon"><ha-icon icon="' + (low ? "mdi:arrow-down" : "mdi:arrow-up") + '"></ha-icon></span>' +
        '<span class="record-copy">' +
          '<span class="record-label">' + (low ? this._t("Lägst", "Lowest") : this._t("Högst", "Highest")) + "</span>" +
          '<strong>' + this._escape(valueText) + "</strong>" +
          '<span class="record-time">' + this._escape(this._formatDateTime(time)) + "</span>" +
        "</span>"
    );
  }

  _archiveRow(attrs) {
    return Array.isArray(attrs.monthly_history)
      ? attrs.monthly_history.find(row => row?.month === attrs.period && row.archive_status)
      : null;
  }

  _archiveDetails(attrs) {
    const row = this._archiveRow(attrs);
    if (!row) return "";
    const t = this._t.bind(this);
    const fields = [
      ["max_day_kwh", t("Högsta dygn", "Highest day")],
      ["min_day_kwh", t("Lägsta dygn", "Lowest day")],
      ["peak_power_kw", t("Toppeffekt", "Peak power")],
      ["min_net_price_sek_kwh", t("Lägsta pris", "Lowest price")],
      ["max_net_price_sek_kwh", t("Högsta pris", "Highest price")],
    ];
    return this._row(t("Månadsarkiv", "Monthly archive"), row.archive_status === "partial"
        ? t("Partiellt", "Partial") : t("Komplett", "Complete"), "subtotal") +
      this._row(t("Verifierad förbrukning", "Verified usage"), this._unit(row.energy_kwh, "kWh", 3)) +
      this._row(t("Verifierat legacy-brutto", "Verified legacy gross"), this._unit(row.cost_gross_sek)) +
      this._row(t("Verifierat legacy-netto", "Verified legacy net"), this._unit(row.cost_net_sek)) +
      fields.map(([key,label]) => {
        const quality = row.field_quality?.[key];
        if (quality === "unknown") return this._row(label, t("Okänt", "Unknown"));
        if (quality === "observed") return this._row(label, t("Observerad av tracker", "Tracker observation"));
        return "";
      }).join("");
  }

  _statsSummary(attrs) {
    return (
      this._formatNumber(attrs.average_kwh_per_day, 2) + this._t(" kWh/dag · ", " kWh/day · ") +
      (this._archiveRow(attrs)?.field_quality?.peak_power_kw === "observed" ? "tracker " : this._t("topp ", "peak ")) + this._unit(attrs.peak_power_kw, "kW")
    );
  }

  _priceSummary(attrs) {
    return (
      this._formatNumber(attrs.price_low_month_sek_kwh, 3) + "–" +
      this._formatNumber(attrs.price_high_month_sek_kwh, 3) + " kr/kWh"
    );
  }

  _accordion(section, eyebrow, title, summary, body, badges = "") {
    const expanded = Boolean(this._expanded?.[section]);
    return (
      '<section class="accordion ' + (expanded ? "open" : "") + '">' +
        '<button class="accordion-head" type="button" data-action="toggle-section" data-section="' + section + '" aria-expanded="' + expanded + '">' +
          '<span class="accordion-title">' +
            '<span class="eyebrow">' + this._escape(eyebrow) + '</span>' +
            '<strong>' + this._escape(title) + '</strong>' +
          '</span>' +
          '<span class="accordion-summary">' + this._escape(summary) + '</span>' +
          badges +
          '<ha-icon class="accordion-chevron" icon="mdi:chevron-down"></ha-icon>' +
        '</button>' +
        (expanded ? '<div class="accordion-body">' + body + '</div>' : "") +
      '</section>'
    );
  }

  _costPanel(ce, current) {
    const t = this._t.bind(this);
    const forecast = current && this._valid(ce.forecast_month_sek)
      ? '<span class="hero-forecast"><ha-icon icon="mdi:chart-line"></ha-icon>' +
        t("Månadsprognos", "Monthly forecast") + ' <strong>~' + this._unit(ce.forecast_month_sek) + '</strong></span>'
      : "";
    return this._moreInfoButton("cost-panel ce-total",
      '<span class="cost-head"><span>' + t("Elkostnad", "Electricity cost") +
      '</span><small>' + this._label(ce.status) + ' · ' + t("inkl. moms", "incl. VAT") + '</small></span>' +
      '<strong class="hero-number">' + this._formatNumber(ce.total_sek) + '<small>kr</small></strong>' +
      '<span class="hero-meta">' + t("Snitt", "Average") + ' ' + this._unit(ce.average_sek_kwh, "kr/kWh", 3) +
      '</span>' + forecast);
  }

  _split(gross) {
    if (!this._valid(gross?.retail) || !this._valid(gross.grid_with_tax)) return "";
    return '<div class="split"><span>' + this._label("retail") + '<strong>' + this._unit(gross.retail) +
      '</strong></span><span>' + this._t("Elnät inkl. skatt", "Grid incl. tax") +
      '<strong>' + this._unit(gross.grid_with_tax) + '</strong></span></div>';
  }

  _row(label, value, style = "") {
    return '<div class="detail ' + style + '"><span>' + this._escape(label) + '</span><strong>' +
      this._escape(value) + '</strong></div>';
  }

  _costAccordion(ce, usable) {
    if (!ce) return "";
    const t = this._t.bind(this);
    const status = this._label(usable ? ce.status : "incomplete");
    const amount = ce.breakdown?.[this._basis];
    if (!amount || !this._expanded.costs) {
      return this._accordion("costs", "Cost Engine", t("Kostnadsspecifikation", "Cost breakdown"),
        status, t("Specifikation saknas.", "Breakdown unavailable."));
    }
    const items = amount.items || {};
    const line = (label, value, style) => this._row(label,
      this._valid(value) ? this._formatNumber(value, 2, 2) + " kr" : "–", style);
    const fixed = t("Fast avgift", "Fixed fee");
    const subtotal = t("Delsumma", "Subtotal");
    const toggle = (id, label) => '<button type="button" data-action="vat" data-basis="' +
      id + '" aria-pressed="' + (this._basis === id) + '">' + label + '</button>';
    const body =
      '<div class="vat-switch">' + toggle("gross", t("Inkl. moms", "Incl. VAT")) +
      toggle("net", t("Exkl. moms", "Excl. VAT")) + '</div>' +
      '<div class="groups"><div class="group"><b>' + this._label("retail") + '</b>' +
        line(t("Energikostnad", "Energy"), items.supply) +
        line(this._label("retail.markup_sek_kwh"), items.markup) +
        (ce.variable_cost_sources?.length ? line(this._label("variable_cost"), items.variable_cost) : "") +
        line(fixed, items.retail_fixed) +
        line(subtotal, amount.retail, "subtotal") +
      '</div><div class="group"><b>' + this._label("grid") + '</b>' +
        line(this._label("grid.transfer_sek_kwh"), items.transfer) +
        line(fixed, items.grid_fixed) +
        line(this._label("tax"), items.tax) +
        (this._valid(items.demand) ? line(this._label("demand"), items.demand) : "") +
        line(subtotal, amount.grid_with_tax, "subtotal") +
      '</div></div>' +
      line(t("Total kostnad", "Total cost"), usable ? amount.total : null, "total") +
      line(this._basis === "gross" ? t("Varav moms", "VAT included") : t("Moms tillkommer", "VAT excluded"),
        usable ? ce.vat_sek : null) +
      line(t("Fasta kostnader", "Fixed costs"), amount.fixed) +
      line(t("Rörliga kostnader", "Variable costs"), amount.variable) +
      this._row(t("Genomsnittlig kostnad", "Average cost"), this._unit(amount.average, "kr/kWh", 3)) +
      this._row(t("Rörlig kostnad", "Variable cost"), this._unit(amount.marginal, "kr/kWh", 3));
    return this._accordion("costs", "Cost Engine", t("Kostnadsspecifikation", "Cost breakdown"), status, body);
  }

  _qualityList(label, entries) {
    if (!entries.length) return "";
    return '<div class="quality-list"><b>' + this._escape(label) + '</b><ul>' +
      entries.map(([group, value, title]) => '<li><span' +
        (title ? ' title="' + this._escape(title) + '"' : '') + '>' + this._escape(group) + '</span><span>' +
        this._escape(value) + '</span></li>').join("") + '</ul></div>';
  }

  _missing(codes) {
    if (!Array.isArray(codes)) return "";
    const groups = new Map([
      ["retail", this._label("retail")], ["grid", this._label("grid")],
      ["billing", this._t("Debiteringsavtal", "Billing agreement")], ["tax", this._label("tax")],
      ["other", this._t("Övrigt", "Other")],
    ]);
    const result = [];
    for (const [group, label] of groups) {
      const values = codes.filter(code => {
        const prefix = String(code).split(/[._]/)[0];
        const key = code === "monthly.site_demand_gross_sek" || prefix === "demand"
          ? "grid" : prefix === "monthly" ? "retail" : prefix;
        return group === (groups.has(key) ? key : "other");
      }).map(code => this._label(code));
      if (values.length) result.push([label, [...new Set(values)].join(" · ")]);
    }
    return this._qualityList(this._t("Saknade avtalsuppgifter", "Missing terms"), result);
  }

  _tariff(version) {
    const [key, value, year, rate] = String(version).split(":");
    if (key === "vat_basis" || key === "price_vat_basis") {
      return [this._label("retail." + key), this._label(value)];
    }
    if (key === "tax_rate") {
      return [this._label("tax") + " " + year, this._label(value) +
        " · " + this._unit(rate, "kr/kWh", 4) + this._t(" exkl. moms", " excl. VAT")];
    }
    return [this._label(key), value || "–"];
  }

  _incompleteReason(ce) {
    const reasons = Array.isArray(ce.issues) ? ce.issues.map(code => this._label(code)) : [];
    if (ce.missing?.length) reasons.push(this._t("Saknade avtalsuppgifter", "Missing contract terms"));
    if (ce.history_error) reasons.push(this._label("cost_history_unavailable"));
    if (reasons.length) return "Cost Engine · " + [...new Set(reasons)].join(" · ");
    if (Array.isArray(ce.missing)) return "Cost Engine · " + this._label("incomplete");
    // Older versions did not report separate reasons.
    return this._t("Cost Engine saknar avtalsuppgifter eller beräkningsunderlag.",
      "Cost Engine needs contract details or measurement data.");
  }

  _recovery(info) {
    if (!info) return "";
    const t = this._t.bind(this);
    const entries = [];
    const format = new Intl.DateTimeFormat(this._locale, {
      timeZone: this._hass.config?.time_zone, day: "numeric", month: "short",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    });
    const periods = (label, gaps, id) => {
      if (!Array.isArray(gaps?.periods)) return;
      const times = [];
      for (const pair of gaps.periods.slice(0, 3)) {
        const a = this._date(pair?.[0]), b = this._date(pair?.[1]);
        if (a && b && a < b) times.push(format.formatRange(a, b));
      }
      if (times.length) {
        if (gaps.count > times.length) times.push("+" + (gaps.count - times.length));
        entries.push([label, times.join(" · "), id]);
      }
    };
    const price = t("Pristäckning", "Price coverage");
    const gap = t("Prisluckor", "Price gaps");
    for (const [id, source] of Object.entries(info.sources || {})) {
      const area = this._areaLabel(source);
      if (this._valid(source.price_coverage_percent)) {
        entries.push([price + " · " + area, this._unit(source.price_coverage_percent, "%"), id]);
      }
      for (const [name, percent] of Object.entries(source.coverage_percent || {})) {
        entries.push([this._label(name), this._unit(percent, "%"), id]);
      }
      periods(gap + " · " + area, source.missing, id);
    }
    if (this._valid(info.spot_coverage_percent)) {
      entries.push([price + " · " + this._label("spot"), this._unit(info.spot_coverage_percent, "%")]);
      periods(gap, info.spot_gaps);
    }
    periods(t("Energiluckor", "Energy gaps"), info.energy_gaps);
    const restored = info.energy_recovery;
    if (restored?.count) {
      entries.push([t("Återställd energi", "Recovered energy"), this._unit(restored.recovered_kwh, "kWh", 6)]);
      const methods = new Set(restored.periods.map(p => this._label(p.method)));
      entries.push([[...methods].join(" · "), t("Uppskattad tidsfördelning", "Estimated timing")]);
      periods(t("Återställda intervall", "Recovered intervals"), {
        count: restored.count, periods: restored.periods.map(p => [p.start, p.end]),
      });
    }
    return this._qualityList(t("Mät- och prisdata", "Meter and price data"), entries);
  }

  _areaLabel(source) {
    return source?.areas?.join(" / ") || source?.requested_area || this._t("Områdespris", "Area price");
  }

  _quality(attrs, ce, usable, energy) {
    const t = this._t.bind(this);
    const status = this._label(!ce ? "off" : usable ? ce.status : "incomplete");
    const title = t("Avtal & datakvalitet", "Contracts & data quality");
    const summary = "Cost Engine · " + status;
    const eyebrow = t("Underlag", "Sources");
    if (!this._expanded.quality) return this._accordion("quality", eyebrow, title, summary, "");
    const a = attrs.agreement || {};
    const optional = (label, value) => value != null && value !== "" && value !== "–"
      ? this._row(label, value) : "";
    const list = (label, codes) =>
      Array.isArray(codes) ? optional(label, [...new Set(codes.map(code => this._label(code)))].join(" · ")) : "";
    const stamp = value => {
      const date = this._date(value);
      return date?.toLocaleString(this._locale, { timeZone: this._hass.config?.time_zone,
        dateStyle: "short", timeStyle: "short" });
    };
    const body =
      this._archiveDetails(attrs) +
      optional(t("Avtal per", "Terms on"), a.as_of) +
      optional(t("Elhandelsleverantör", "Electricity supplier"), a.retail_provider) +
      optional(this._label("retail.price_model"), a.price_model && this._label(a.price_model)) +
      ("vat_basis" in a ? this._row(this._label("retail.vat_basis"), this._label(a.vat_basis)) : "") +
      ("price_vat_basis" in a ? this._row(this._label("retail.price_vat_basis"),
        this._label(a.price_vat_basis) + (a.price_vat_inherited ? t(" (från avtalet)", " (from contract)") : "")) : "") +
      optional(t("Elnätsägare", "Grid operator"), a.grid_provider) +
      optional(t("Huvudsäkring", "Main fuse"), this._unit(a.fuse_ampere, "A", 0)) +
      optional(this._label("billing.mode"), a.billing_mode && this._label(a.billing_mode)) +
      this._row("Recorder", this._label(attrs.recorder_status || "waiting")) +
      this._row(t("Förbrukningsruta", "Consumption tile"), this._unit(energy, "kWh", 3)) +
      optional(t("Periodslut", "Period end"), stamp(attrs.period_end)) +
      optional(t("Förbrukning uppdaterad", "Consumption updated"), stamp(attrs.energy_as_of)) +
      this._row("Cost Engine", status, "subtotal") +
      (ce ?
        optional(t("Bryttidpunkt", "Cutoff"), stamp(ce.as_of)) +
        this._row(t("Uppmätt energi", "Measured energy"), this._unit(ce.measured_kwh, "kWh", 3)) +
        this._row(t("Debiterad energi", "Billed energy"), this._unit(ce.billed_kwh, "kWh", 3)) +
        this._row(t("Energitäckning", "Energy coverage"), this._unit(ce.energy_coverage_percent, "%")) +
        this._row(t("Kostnadstäckning", "Cost coverage"), this._unit(ce.coverage_percent, "%")) +
        this._recovery(attrs.price_recovery) +
        list(this._label("monthly"), ce.monthly_rate_status) +
        list(t("Områdets prisdata", "Area price data"), ce.area_price_sources) +
        list(this._label("variable_cost"), ce.variable_cost_sources) +
        this._qualityList(t("Områdespris exkl. moms", "Area price excl. VAT"),
          Object.entries(ce.monthly_average_net_sek_kwh || {}).map(([key, rate]) => {
            const [month, id] = key.split(":");
            const area = this._areaLabel(attrs.price_recovery?.sources?.[id]);
            return [month + " · " + area, this._unit(rate, "kr/kWh", 4), id];
          })) +
        this._qualityList(t("Debiteringseffekt", "Billing demand"),
          Object.entries(ce.demand_kw || {}).map(([key, kw]) => [key, this._unit(kw, "kW", 3)])) +
        this._missing(ce.missing) +
        list(t("Datagap", "Data gaps"), ce.issues) +
        (ce.history_error ? this._row(t("Historik", "History"), this._label("cost_history_unavailable")) : "") +
        list(t("Uppskattningsorsaker", "Reasons for estimate"), ce.estimates) +
        this._qualityList(t("Tariffversioner", "Tariff versions"),
          Array.isArray(ce.tariff_versions) ? ce.tariff_versions.map(v => this._tariff(v)) : []) : "");
    return this._accordion("quality", eyebrow, title, summary, body);
  }

  _meterAccordion(attrs) {
    const meter = attrs.meter;
    if (!meter?.source) return "";
    const t = this._t.bind(this);
    const fixed = (value, unit) => this._valid(value) ? this._formatNumber(value, 2, 2) + " " + unit : "–";
    const kwh = value => fixed(value, "kWh");
    const adjustments = attrs.manual_energy;
    const history = meter.calibrations || [];
    const latest = history.at(-1);
    const title = t("Elmätare & kalibrering", "Meter & calibration");
    const summary = kwh(meter.calibrated_kwh ?? meter.raw_kwh);
    let body = "";
    if (this._expanded.meter) {
      const changes = meter.corrections || [];
      const diagnostic = meter.diagnostics || {};
      const shadow = meter.continuous || {};
      const tracking = shadow.status === "tracking";
      const shadowLabel = tracking ? t("Skuggdrift", "Shadow mode") :
        shadow.status === "jump" ? t("Oklart hopp", "Unclear jump") : t("Pausad", "Paused");
      const battery = diagnostic.low_battery == null ? t("Okänd", "Unknown") :
        diagnostic.low_battery ? t("Låg", "Low") : t("Ingen varning", "No warning");
      const tone = diagnostic.state === "ok" ? "healthy" :
        ["meter", "battery", "both"].includes(diagnostic.state) ? "alarm" : "neutral";
      const warnings = {
        ok: "OK",
        battery: t("Lågt batteri", "Low battery"),
        meter: t("Kontrollera mätaren", "Check meter"),
        both: t("Kontrollera mätaren · Lågt batteri", "Check meter · Low battery"),
        stale: t("Inaktuell", "Stale"),
      };
      const origins = {
        energy_kwh: t("Manuell", "Manual"),
        average_w: t("Medeleffekt", "Average power"),
        offset_pair: t("Bekräftad differens", "Confirmed difference"),
      };
      body = this._row(t("Rå mätarställning", "Raw reading"), kwh(meter.raw_kwh)) +
        this._row(t("Kalibrerad", "Calibrated"), kwh(meter.calibrated_kwh)) +
        this._row(t("Aktiv offset", "Active offset"), kwh(meter.offset_kwh)) +
        this._row(t("Senaste kalibrering", "Last calibration"), this._formatDateTime(latest?.timestamp)) +
        this._row(t("Fysisk synkronisering", "Physical sync"), t("Spärrad", "Blocked")) +
        this._row(t("Spärrorsak", "Reason"), t("Externa källor påverkas", "Affects external sources")) +
        this._row(t("Mätarstatus", "Meter status"), warnings[diagnostic.state] || t("Okänd", "Unknown"), "health " + tone) +
        this._row(t("Batteri", "Battery"), battery) +
        this._row(t("Senast verifierad", "Last verified"), this._formatDateTime(diagnostic.observed_at)) +
        '<div class="quality-list shadow-meter">' +
        this._row(t("Kontinuerlig energi", "Continuous energy"), kwh(shadow.kwh)) +
        this._row(shadowLabel, t("Avvikelse", "Deviation") + " " + kwh(shadow.deviation)) +
        this._row(t("Rå / kontinuerlig Δ", "Raw / continuous Δ"), kwh(shadow.raw_delta) + " / " + kwh(shadow.continuous_delta)) +
        this._row(t("Inkrement / hopp", "Steps / jumps"), (shadow.increments ?? "–") + " / " + (shadow.jumps ?? "–")) +
        this._row(t("Bryttid", "Cutoff"), this._formatDateTime(shadow.cutoff)) + '</div>' +
        this._row(t("Uppmätt i perioden", "Measured in period"), kwh(attrs.energy_kwh), "subtotal") +
        this._row(t("Tillägg", "Added energy"), kwh(adjustments?.added_kwh ?? 0)) +
        this._row(t("Korrigerat", "Corrected"), kwh(adjustments?.corrected_kwh ?? attrs.energy_kwh)) +
        this._row(t("Uppskattat tillägg · CE", "Estimated adjustment · CE"),
          fixed(attrs.calculated_cost?.correction_gross_sek, "kr")) +
        this._qualityList(t("Mätkälla", "Meter source"), [["ID", meter.source]]) +
        '<div class="offsets">' + this._qualityList(t("Kalibreringshistorik", "Calibration history"), history.slice().reverse().map(c =>
          ["#" + c.index + " · " + this._formatDateTime(c.timestamp),
           (c.reference_kwh == null ? t("Återställd", "Reset") : kwh(c.raw_kwh) + " → " + kwh(c.reference_kwh)) +
           " · offset " + kwh(c.offset_kwh)])) + "</div>" +
        this._qualityList(t("Energi · jämn fördelning, uppskattad", "Energy · uniform split, estimated"),
          changes.slice().reverse().map((e, i) => [
            "#" + (changes.length - i) + " · v" + e.revision,
            (changes.some(next => next.id === e.id && next.revision > e.revision) ? t("Ersatt", "Superseded")
              : e.active ? t("Aktiv", "Active") : t("Återkallad", "Revoked")) +
            " · " + kwh(e.kwh) + " · " + origins[Object.keys(e.input)[0]] +
            " · " + this._formatDateTime(e.start_local) + " – " + this._formatDateTime(e.end_local) +
            " · " + e.reason, e.id])) +
        this._qualityList(t("Dygn · uppmätt → korrigerat", "Day · measured → corrected"),
          Object.entries(adjustments?.days || {}).map(([day, item]) =>
            [day, kwh(item.measured_kwh) + " → " + kwh(item.corrected_kwh)]));
    }
    return this._accordion("meter", t("Mätdata", "Readings"), title, summary, body);
  }

  _statsAccordion(attrs) {
    const body =
      '<div class="stats-grid">' +
        this._stat("mdi:calendar-today", this._t("Snitt / dag", "Daily average"), this._formatNumber(attrs.average_kwh_per_day, 2) + " kWh", "", "accent") +
        this._stat("mdi:trending-up", this._t("Högsta dygn", "Highest day"), this._unit(attrs.highest_day_kwh, "kWh"), this._formatDate(attrs.highest_day_date, true), "high") +
        this._stat("mdi:trending-down", this._t("Lägsta dygn", "Lowest day"), this._unit(attrs.lowest_day_kwh, "kWh"), this._formatDate(attrs.lowest_day_date, true), "low") +
        this._stat("mdi:flash", this._archiveRow(attrs)?.field_quality?.peak_power_kw === "observed" ? this._t("Toppeffekt · tracker", "Peak · tracker") : this._t("Toppeffekt", "Peak power"), this._unit(attrs.peak_power_kw, "kW"), this._formatDateTime(attrs.peak_power_time), "peak") +
      '</div>';

    return this._accordion(
      "stats",
      this._t("Förbrukningsprofil", "Consumption profile"),
      this._t("Nyckeltal", "Key figures"),
      this._statsSummary(attrs),
      body
    );
  }

  _priceAccordion(attrs) {
    if (this._config?.show_price_records === false) return "";

    const start = attrs.price_history_start;
    const days = attrs.price_record_days;
    const historyText = start ? this._t("Prisdata från ", "Prices from ") + this._formatDate(start, true) +
      (this._valid(days) ? " · " + this._formatNumber(days, 0) +
        (days === 1 ? this._t(" dag", " day") : this._t(" dagar", " days")) : "") : "";
    const isQuarter = attrs.price_records_source === "nordpool_quarter_hour";
    const archive = this._archiveRow(attrs);
    const sourceText = archive
      ? (archive.archive_price_source === "price_cache" ? "15 min" : archive.archive_price_source ? "Recorder" : "–")
      : isQuarter ? "15 min" : "Recorder";
    const badges =
      '<span class="accordion-badges">' +
        '<span class="mini-badge">' + this._escape(sourceText) + '</span>' +
        '<span class="mini-badge">' + this._escape(this._priceBasis(attrs)) + '</span>' +
      '</span>';

    const body =
      '<div class="price-periods">' +
        '<div class="price-period">' +
          '<div class="price-period-head">' +
            '<strong>' + this._t("Denna månad", "This month") + '</strong>' +
          '</div>' +
          '<div class="record-grid">' +
            this._record("low", attrs.price_low_month_sek_kwh, attrs.price_low_month_time) +
            this._record("high", attrs.price_high_month_sek_kwh, attrs.price_high_month_time) +
          '</div>' +
        '</div>' +
        '<div class="price-period">' +
          '<div class="price-period-head">' +
            '<strong>' + this._t("Detta år", "This year") + '</strong>' +
            (start ? '<span>' + this._escape(historyText) + '</span>' : "") +
          '</div>' +
          '<div class="record-grid">' +
            this._record("low", attrs.price_low_year_sek_kwh, attrs.price_low_year_time) +
            this._record("high", attrs.price_high_year_sek_kwh, attrs.price_high_year_time) +
          '</div>' +
        '</div>' +
      '</div>';

    return this._accordion(
      "prices",
      "Nord Pool",
      this._t("Prisrekord", "Price records"),
      this._priceSummary(attrs),
      body,
      badges
    );
  }

  _historyAccordion(attrs) {
    const rows = this._months(attrs);
    const first = rows[0]?.month;
    const last = rows[rows.length - 1]?.month;
    const summary = rows.length
      ? rows.length + this._t(" mån · ", " mo · ") + this._periodLabel(first).replace(/^./, (char) => char.toLowerCase()) +
        (last && last !== first ? "–" + this._periodLabel(last).replace(/^./, (char) => char.toLowerCase()) : "")
      : this._t("Ingen historik", "No history");

    const body = rows.length
      ? rows.filter(row => row.legacy?.archive_status === "partial").map(row =>
          this._row(this._periodLabel(row.month), this._t("Partiellt arkiv", "Partial archive"))).join("") +
        '<energy-insights-history-card class="history-inline"></energy-insights-history-card>'
      : '<div class="history-empty"><ha-icon icon="mdi:chart-line-variant"></ha-icon><span>' + this._t("Ingen månadshistorik ännu", "No monthly history yet") + '</span></div>';

    return this._accordion(
      "history",
      this._t("Historik", "History"),
      this._t("Månadshistorik", "Monthly history"),
      summary,
      body
    );
  }

  _handleClick(event) {
    const target = event.target?.closest?.("[data-action]");
    const action = target?.dataset?.action;

    if (action === "toggle-section") {
      const section = target?.dataset?.section;
      if (Object.hasOwn(this._expanded, section)) {
        this._expanded[section] = !this._expanded[section];
        this._render();
      }
      return;
    }

    if (action === "vat") {
      this._basis = target.dataset.basis === "net" ? "net" : "gross";
      this._render();
      return;
    }

    if (action !== "more-info") return;
    const entityId = this._entity(this._config?.statistics_entity)?.entity_id;
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", {
      bubbles: true,
      composed: true,
      detail: { entityId },
    }));
  }

  _handleChange(event) {
    const select = event.target?.closest?.("select[data-action='period']");
    const entityId = this._entity(this._config?.period_entity)?.entity_id;
    if (!select || !entityId) return;
    this._hass.callService("select", "select_option", {
      entity_id: entityId,
      option: select.value,
    });
  }

  _render() {
    if (!this.shadowRoot || !this._config) return;

    if (!this._hass) {
      this.shadowRoot.innerHTML =
        this._styles() +
        '<ha-card class="energy-card"><div class="loading">Energy Insights</div></ha-card>';
      return;
    }

    const periodEntity = this._entity(this._config.period_entity);
    const statsEntity = this._entity(this._config.statistics_entity);

    if (!periodEntity || !statsEntity) {
      this.shadowRoot.innerHTML =
        this._styles() +
        '<ha-card class="energy-card"><div class="error">' +
          '<ha-icon icon="mdi:alert-circle-outline"></ha-icon>' +
          '<div><strong>' + this._t("Data saknas", "Missing data") + '</strong><span>' +
            this._escape(this._config.statistics_entity) + " · " +
            this._escape(this._config.period_entity) +
          "</span></div>" +
        "</div></ha-card>";
      return;
    }

    const data = statsEntity.attributes || {};
    const pending = data.period && periodEntity.state && data.period !== periodEntity.state;
    const attrs = pending ? { energy_kwh: null, recorder_status: "waiting", backend_version: data.backend_version } : data;
    const period = periodEntity.state || attrs.period || "";
    const options = Array.isArray(periodEntity.attributes?.options)
      ? periodEntity.attributes.options
      : [];
    const selectedOptions = options.map((option) =>
      '<option value="' + this._escape(option) + '"' +
        (option === period ? " selected" : "") + ">" +
        this._escape(this._periodLabel(option)) +
      "</option>"
    ).join("");

    const recorderOk = attrs.recorder_status === "ok";
    const range = this._periodRange(attrs);
    const updated = this._formatUpdated(statsEntity.last_updated);

    const energy = Object.hasOwn(attrs, "energy_kwh") ? attrs.energy_kwh : statsEntity.state;
    const adjusted = attrs.manual_energy?.added_kwh > 0;
    const energyValue = this._formatNumber(adjusted ? attrs.manual_energy.corrected_kwh : energy, 2);
    const current = period === this._currentMonth(attrs);
    const ce = attrs.calculated_cost;
    const usable = this._usable(ce, ce?.total_sek);
    const forecastValue = this._number(attrs.forecast_month_kwh);
    const grossCost = this._formatNumber(attrs.cost_gross_sek, 2);
    const netCost = this._formatNumber(attrs.cost_net_sek, 2);
    const grossAvg = this._formatNumber(attrs.average_price_gross_sek_kwh, 3);
    const netAvg = this._formatNumber(attrs.average_price_net_sek_kwh, 3);

    const scroll = this.shadowRoot.querySelector?.("energy-insights-history-card")?.scrollPositions;
    this.shadowRoot.innerHTML =
      this._styles() +
      '<ha-card class="energy-card">' +
        '<header class="header">' +
          '<div class="brand">' +
            '<div class="brand-icon"><ha-icon icon="mdi:lightning-bolt"></ha-icon></div>' +
            '<div class="brand-copy">' +
              '<span class="eyebrow">' + this._t("Elöversikt", "Electricity overview") + '</span>' +
              '<h2>' + this._escape(this._config.title) + "</h2>" +
            "</div>" +
          "</div>" +
          '<div class="status ' + (recorderOk ? "ok" : "error-state") + '">' +
            '<span class="dot"></span>' +
            '<span>' + (recorderOk ? "Recorder OK" : this._label(attrs.recorder_status || "waiting")) + "</span>" +
          "</div>" +
        "</header>" +

        '<div class="toolbar">' +
          '<div class="toolbar-copy">' +
            '<ha-icon icon="mdi:calendar-range"></ha-icon>' +
            '<div><span>Period</span><strong>' + this._escape(range || this._periodLabel(period)) + "</strong></div>" +
          "</div>" +
          '<div class="select-wrap">' +
            '<select data-action="period" aria-label="Period">' + selectedOptions + "</select>" +
            '<ha-icon icon="mdi:chevron-down"></ha-icon>' +
          "</div>" +
        "</div>" +

        '<section class="overview">' +
          this._moreInfoButton(
            "energy-hero",
            '<span class="hero-top"><span class="hero-icon"><ha-icon icon="mdi:lightning-bolt"></ha-icon></span><span>' + (adjusted ? this._t("Korrigerad", "Corrected") : this._t("Förbrukning", "Consumption")) + '</span></span>' +
            '<span class="hero-number">' + this._escape(energyValue) + '<small>kWh</small></span>' +
            '<span class="hero-bottom">' +
              '<span class="hero-meta">' +
                this._escape(this._formatNumber(attrs.average_kwh_per_day, 2) + this._t(" kWh/dag", " kWh/day")) +
              "</span>" +
              (current && Number.isFinite(forecastValue)
                ? '<span class="hero-forecast"><ha-icon icon="mdi:chart-line"></ha-icon><span>' + this._t("Prognos ", "Forecast ") + '<strong>~' +
                  this._escape(this._formatNumber(forecastValue, 0)) + ' kWh</strong></span></span>'
                : "") +
            "</span>"
          ) +
          (usable ? this._costPanel(ce, current) : '<div class="cost-panel">' +
            '<div class="cost-head"><span>' + this._t("Elkostnad", "Electricity cost") + '</span><small>' +
              (ce ? this._t("Befintlig kostnadskälla", "Legacy cost source") : this._t("vald period", "selected period")) +
            '</small></div>' +
            '<div class="cost-grid">' +
              this._moreInfoButton(
                "cost-item gross",
                '<span class="cost-icon"><ha-icon icon="mdi:cash"></ha-icon></span>' +
                '<span class="cost-copy"><span>' + this._t("Brutto", "Gross") + '</span><strong>' +
                  this._escape(grossCost) + ' <small>kr</small></strong>' +
                  '<em>' + this._escape(grossAvg) + " kr/kWh</em></span>"
              ) +
              this._moreInfoButton(
                "cost-item net",
                '<span class="cost-icon"><ha-icon icon="mdi:cash-minus"></ha-icon></span>' +
                '<span class="cost-copy"><span>' + this._t("Netto", "Net") + '</span><strong>' +
                  this._escape(netCost) + ' <small>kr</small></strong>' +
                  '<em>' + this._escape(netAvg) + " kr/kWh</em></span>"
              ) +
            "</div>" +
          "</div>") +
        "</section>" +
        (usable ? this._split(ce.breakdown?.gross) : ce ?
          '<div class="notice"><ha-icon icon="mdi:information-outline"></ha-icon>' +
            this._escape(this._incompleteReason(ce)) + '</div>' : "") +
        (adjusted && !usable ? '<div class="notice"><ha-icon icon="mdi:information-outline"></ha-icon>' +
          this._t("Legacybelopp och snittpris gäller uppmätt energi.", "Legacy totals and average price use measured energy.") + "</div>" : "") +
        (this._archiveRow(attrs)?.archive_status === "partial"
          ? '<div class="notice"><ha-icon icon="mdi:archive-outline"></ha-icon>' +
            this._t("Partiellt arkiv · Verifierade legacybelopp", "Partial archive · Verified legacy totals") + "</div>" : "") +
        this._costAccordion(ce, usable) +
        this._statsAccordion(attrs) +
        this._meterAccordion(attrs) +
        this._priceAccordion(attrs) +
        this._historyAccordion(attrs) +
        this._quality(attrs, ce, usable, energy) +

        '<footer class="footer">' +
          '<span class="footer-source">' +
            (attrs.price_records_source === "nordpool_quarter_hour"
              ? '<ha-icon icon="mdi:clock-outline"></ha-icon> ' + this._t("Kvartsdata", "15 min")
              : '<ha-icon icon="mdi:database-clock-outline"></ha-icon> Recorder') +
          "</span>" +
          (updated ? '<span>' + this._t("Uppdaterad ", "Updated ") + this._escape(updated) + "</span>" : "") +
          '<span class="version">' + this._t("Kort ", "Card ") + ENERGY_INSIGHTS_CARD_VERSION +
            " · Backend " + this._escape(attrs.backend_version || "–") + "</span>" +
        "</footer>" +
      "</ha-card>";

    if (this._expanded?.history) {
      const historyCard = this.shadowRoot.querySelector?.("energy-insights-history-card.history-inline");
      if (historyCard) {
        historyCard.setConfig({
          statistics_entity: this._config.statistics_entity,
          embedded: true,
        });
        historyCard.hass = this._hass;
        if (scroll) historyCard.scrollPositions = scroll;
      }
    }
  }

  _styles() {
    return '<style>' +
      ':host{display:block;container-type:inline-size;color:var(--primary-text-color);--ei-accent:var(--primary-color,#03a9f4);--ei-success:var(--success-color,#43a047);--ei-danger:var(--error-color,#e53935);--ei-info:var(--info-color,#039be5)}' +
      '*{box-sizing:border-box}button,select{font:inherit}button{font-family:inherit}' +
      '.energy-card{overflow:hidden;padding:22px;border-radius:var(--ha-card-border-radius,24px);background:radial-gradient(circle at 100% 0%,color-mix(in srgb,var(--ei-accent) 12%,transparent),transparent 34%),linear-gradient(180deg,color-mix(in srgb,var(--card-background-color) 96%,var(--ei-accent) 4%),var(--card-background-color));box-shadow:var(--ha-card-box-shadow,none)}' +

      '.header{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:18px}.brand{display:flex;align-items:center;gap:12px;min-width:0}.brand-icon{width:46px;height:46px;display:grid;place-items:center;flex:0 0 46px;border-radius:15px;background:linear-gradient(145deg,color-mix(in srgb,var(--ei-accent) 18%,transparent),color-mix(in srgb,var(--ei-accent) 8%,transparent));color:var(--ei-accent)}.brand-icon ha-icon{--mdc-icon-size:27px}.brand-copy{min-width:0}' +
      '.eyebrow{display:block;margin-bottom:3px;color:var(--ei-accent);font-size:10px;font-weight:800;letter-spacing:.11em;text-transform:uppercase}.header h2,.section-head h3{margin:0;letter-spacing:-.025em}.header h2{font-size:23px;line-height:1.05;font-weight:780}.section-head h3{font-size:19px;line-height:1.1;font-weight:760}' +
      '.status{display:inline-flex;align-items:center;gap:7px;padding:7px 10px;border-radius:999px;background:color-mix(in srgb,var(--secondary-text-color) 8%,transparent);color:var(--secondary-text-color);font-size:11px;font-weight:700;white-space:nowrap}.status .dot{width:8px;height:8px;border-radius:50%;background:var(--disabled-text-color)}.status.ok .dot{background:var(--ei-success);box-shadow:0 0 0 4px color-mix(in srgb,var(--ei-success) 10%,transparent)}.status.error-state .dot{background:var(--ei-danger)}' +

      '.toolbar{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:14px;padding:11px 12px;border:1px solid color-mix(in srgb,var(--divider-color) 80%,transparent);border-radius:16px;background:color-mix(in srgb,var(--primary-text-color) 2.4%,transparent)}.toolbar-copy{display:flex;align-items:center;gap:10px;min-width:0}.toolbar-copy>ha-icon{color:var(--ei-accent);--mdc-icon-size:20px}.toolbar-copy div{display:grid;gap:1px}.toolbar-copy span{font-size:10px;color:var(--secondary-text-color);text-transform:uppercase;letter-spacing:.07em;font-weight:700}.toolbar-copy strong{font-size:13px;font-weight:700;white-space:nowrap}' +
      '.select-wrap{position:relative;min-width:148px;max-width:210px;flex:0 1 210px}.select-wrap select{width:100%;appearance:none;-webkit-appearance:none;padding:9px 34px 9px 12px;border:0;border-radius:11px;outline:none;background:var(--card-background-color);color:var(--primary-text-color);font-weight:720;cursor:pointer;box-shadow:0 1px 0 color-mix(in srgb,var(--primary-text-color) 5%,transparent)}.select-wrap ha-icon{position:absolute;right:9px;top:50%;transform:translateY(-50%);pointer-events:none;--mdc-icon-size:18px;color:var(--secondary-text-color)}' +

      '.overview{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,3fr);gap:12px;margin-bottom:16px}.energy-hero,.cost-panel{border-radius:20px;border:1px solid color-mix(in srgb,var(--divider-color) 82%,transparent)}.energy-hero{display:flex;flex-direction:column;align-items:flex-start;justify-content:space-between;min-height:156px;padding:17px;text-align:left;border-color:color-mix(in srgb,var(--ei-accent) 22%,var(--divider-color));background:linear-gradient(150deg,color-mix(in srgb,var(--ei-accent) 14%,var(--card-background-color)),color-mix(in srgb,var(--ei-accent) 3%,var(--card-background-color)));color:var(--primary-text-color);cursor:pointer;transition:transform .16s ease,border-color .16s ease}.energy-hero:hover{border-color:color-mix(in srgb,var(--ei-accent) 52%,var(--divider-color))}.energy-hero:active{transform:scale(.993)}.hero-top{display:flex;align-items:center;gap:8px;color:var(--secondary-text-color);font-size:12px;font-weight:700}.hero-icon{width:30px;height:30px;display:grid;place-items:center;border-radius:10px;background:color-mix(in srgb,var(--ei-accent) 15%,transparent);color:var(--ei-accent)}.hero-icon ha-icon{--mdc-icon-size:19px}.hero-number{display:flex;align-items:baseline;gap:6px;margin:8px 0 2px;font-size:31px;line-height:1;font-weight:800;letter-spacing:-.035em}.hero-number small{font-size:14px;font-weight:700;color:var(--secondary-text-color);letter-spacing:0}.hero-bottom{display:grid;gap:7px;width:100%}.hero-meta{font-size:11px;color:var(--secondary-text-color)}.hero-forecast{display:inline-flex;align-items:center;gap:5px;width:max-content;padding:5px 7px;border-radius:999px;background:color-mix(in srgb,var(--ei-accent) 9%,transparent);color:var(--secondary-text-color);font-size:9px;font-weight:650}.hero-forecast ha-icon{--mdc-icon-size:13px;color:var(--ei-accent)}.hero-forecast strong{color:var(--primary-text-color);font-weight:800}' +

      '.cost-panel{padding:14px;background:color-mix(in srgb,var(--primary-text-color) 2.2%,transparent)}.cost-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin:0 2px 5px}.cost-head>span{font-size:12px;font-weight:760}.cost-head small{color:var(--secondary-text-color);font-size:10px}.cost-grid{display:grid;grid-template-columns:1fr;gap:0}.cost-item{display:flex;align-items:center;gap:10px;min-width:0;padding:11px 4px;border:0;border-radius:0;background:transparent;color:var(--primary-text-color);text-align:left;cursor:pointer;transition:transform .16s ease,background .16s ease}.cost-item+ .cost-item{border-top:1px solid color-mix(in srgb,var(--divider-color) 72%,transparent)}.cost-item:hover{background:color-mix(in srgb,var(--primary-text-color) 2.8%,transparent)}.cost-item:active{transform:scale(.995)}.cost-icon{width:32px;height:32px;display:grid;place-items:center;flex:0 0 32px;border-radius:10px;background:color-mix(in srgb,var(--ei-accent) 11%,transparent);color:var(--ei-accent)}.cost-item.net .cost-icon{background:color-mix(in srgb,var(--ei-success) 11%,transparent);color:var(--ei-success)}.cost-icon ha-icon{--mdc-icon-size:18px}.cost-copy{display:grid;grid-template-columns:minmax(0,1fr) auto;grid-template-areas:"label avg" "value avg";align-items:center;column-gap:12px;row-gap:2px;min-width:0;width:100%}.cost-copy>span{grid-area:label;font-size:10px;color:color-mix(in srgb,var(--primary-text-color) 82%,transparent);font-weight:700}.cost-copy strong{grid-area:value;font-size:18px;line-height:1.05;white-space:nowrap;letter-spacing:-.02em}.cost-copy strong small{font-size:11px;font-weight:700}.cost-copy em{grid-area:avg;align-self:center;font-style:normal;font-size:10px;font-weight:650;color:var(--secondary-text-color);white-space:nowrap;text-align:right}' +

      '.accordion{border-top:1px solid color-mix(in srgb,var(--divider-color) 85%,transparent)}.accordion-head{display:grid;grid-template-columns:minmax(0,1fr) auto auto auto;grid-template-areas:"title summary badges chevron";align-items:center;gap:10px;width:100%;padding:15px 2px;border:0;background:transparent;color:var(--primary-text-color);text-align:left;cursor:pointer}.accordion-head:hover .accordion-summary{color:var(--primary-text-color)}.accordion-title{grid-area:title;display:grid;gap:1px;min-width:0}.accordion-title .eyebrow{margin:0}.accordion-title strong{font-size:17px;line-height:1.08;letter-spacing:-.02em}.accordion-summary{grid-area:summary;color:var(--secondary-text-color);font-size:10px;font-weight:650;white-space:nowrap}.accordion-badges{grid-area:badges;display:flex;gap:5px;justify-content:flex-end}.accordion-chevron{grid-area:chevron;--mdc-icon-size:20px;color:var(--secondary-text-color);transition:transform .18s ease}.accordion.open .accordion-chevron{transform:rotate(180deg)}.accordion-body{padding:0 0 16px}.stats-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.stat{display:flex;align-items:center;gap:10px;min-height:76px;padding:12px;border:1px solid color-mix(in srgb,var(--divider-color) 82%,transparent);border-radius:16px;background:color-mix(in srgb,var(--primary-text-color) 1.9%,transparent);color:var(--primary-text-color);text-align:left;cursor:pointer;transition:border-color .16s ease,background .16s ease,transform .16s ease}.stat:hover{border-color:color-mix(in srgb,var(--ei-accent) 35%,var(--divider-color));background:color-mix(in srgb,var(--primary-text-color) 3.3%,transparent)}.stat:active{transform:scale(.993)}.stat-icon{width:34px;height:34px;display:grid;place-items:center;flex:0 0 34px;border-radius:11px;background:color-mix(in srgb,var(--ei-accent) 10%,transparent);color:var(--ei-accent)}.stat-icon ha-icon{--mdc-icon-size:19px}.tone-high .stat-icon,.tone-peak .stat-icon{background:color-mix(in srgb,var(--ei-danger) 10%,transparent);color:var(--ei-danger)}.tone-low .stat-icon{background:color-mix(in srgb,var(--ei-info) 10%,transparent);color:var(--ei-info)}.stat-copy{display:grid;gap:2px;min-width:0}.stat-label{font-size:10px;color:var(--secondary-text-color)}.stat-value{font-size:17px;line-height:1.05;letter-spacing:-.02em}.stat-meta{font-size:10px;color:var(--secondary-text-color)}' +

      '.history-inline{display:block}.history-empty{display:flex;align-items:center;justify-content:center;gap:8px;min-height:88px;color:var(--secondary-text-color);font-size:11px}.history-empty ha-icon{color:var(--ei-accent);--mdc-icon-size:22px}' +
      '.accordion+.accordion{margin-top:0}.mini-badge{padding:5px 7px;border-radius:999px;background:color-mix(in srgb,var(--primary-text-color) 5%,transparent);color:var(--secondary-text-color);font-size:9px;font-weight:700;white-space:nowrap}.price-periods{display:grid;gap:14px}.price-period-head{display:flex;align-items:baseline;justify-content:space-between;gap:10px;margin:0 2px 7px}.price-period-head strong{font-size:13px}.price-period-head span{font-size:9px;color:var(--secondary-text-color)}.record-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}.record{display:flex;align-items:center;gap:10px;min-height:72px;padding:11px 12px;border:1px solid color-mix(in srgb,var(--divider-color) 82%,transparent);border-radius:15px;background:color-mix(in srgb,var(--primary-text-color) 1.7%,transparent);color:var(--primary-text-color);text-align:left;cursor:pointer;transition:transform .16s ease,border-color .16s ease}.record:hover{border-color:color-mix(in srgb,var(--ei-accent) 34%,var(--divider-color))}.record:active{transform:scale(.993)}.record-icon{width:32px;height:32px;display:grid;place-items:center;flex:0 0 32px;border-radius:10px}.record.low .record-icon{background:color-mix(in srgb,var(--ei-success) 11%,transparent);color:var(--ei-success)}.record.high .record-icon{background:color-mix(in srgb,var(--ei-danger) 11%,transparent);color:var(--ei-danger)}.record-icon ha-icon{--mdc-icon-size:19px}.record-copy{display:grid;gap:1px;min-width:0}.record-label{font-size:9px;color:var(--secondary-text-color);text-transform:uppercase;letter-spacing:.06em;font-weight:750}.record-copy strong{font-size:15px;line-height:1.1;letter-spacing:-.015em;white-space:nowrap}.record-time{font-size:9px;color:var(--secondary-text-color)}' +

      '.footer{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:16px;padding-top:12px;border-top:1px solid color-mix(in srgb,var(--divider-color) 80%,transparent);color:var(--primary-text-color);font-size:9px;font-weight:650;opacity:1}.footer-source{display:inline-flex;align-items:center;gap:4px;color:var(--primary-text-color)}.footer-source ha-icon{--mdc-icon-size:12px;color:var(--ei-accent)}.footer>span:not(.version){color:color-mix(in srgb,var(--primary-text-color) 78%,transparent)}.footer .version{margin-left:auto;padding:4px 7px;border-radius:999px;background:color-mix(in srgb,var(--ei-danger) 10%,transparent);color:var(--ei-danger);font-weight:800;letter-spacing:.01em}.loading,.error{min-height:90px;display:flex;align-items:center;gap:12px;padding:18px}.error ha-icon{color:var(--ei-danger)}.error div{display:grid;gap:3px}.error span{color:var(--secondary-text-color);font-size:12px}' +

      `
ha-card{display:block}
.ce-total{color:inherit;text-align:left;display:flex;flex-direction:column;justify-content:center;gap:8px;cursor:pointer}
.ce-total .cost-head{width:100%;margin:0;flex-wrap:wrap}
.ce-total .hero-number{margin:0}
.ce-total .cost-head small{font-size:11px;font-weight:650}
.hero-number,.hero-forecast{flex-wrap:wrap;max-width:100%;overflow-wrap:anywhere}
.hero-meta,.hero-forecast{font-size:11px}
.notice{display:flex;align-items:center;gap:8px;color:var(--secondary-text-color);font-size:12px;margin:-4px 0 14px}
.notice ha-icon{--mdc-icon-size:17px;color:var(--ei-info)}
.split,.groups{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.split{margin:-6px 0 14px}
.split>span,.group{font-size:12px;padding:12px;border:1px solid var(--divider-color);border-radius:14px}
.split>span{display:flex;align-items:center;justify-content:space-between;gap:4px;flex-wrap:wrap;padding:9px 12px;color:var(--secondary-text-color)}
.split strong{color:var(--primary-text-color);font-size:14px}
.vat-switch{display:flex;width:fit-content;background:color-mix(in srgb,var(--primary-text-color) 7%,transparent);border-radius:12px;padding:3px;margin:0 0 12px auto}
.vat-switch button{cursor:pointer;border:none;background:none;color:var(--secondary-text-color);font-size:12px;font-weight:650;padding:9px 12px;border-radius:10px}
.vat-switch [aria-pressed=true]{color:var(--primary-text-color);background:var(--card-background-color);box-shadow:0 1px 3px #0002}
.group{display:flex;flex-direction:column}
.group b{font-size:14px;margin-bottom:5px}
.detail{display:flex;justify-content:space-between;gap:12px;font-size:12px;padding:5px 0;overflow-wrap:anywhere}
.detail span{color:var(--secondary-text-color);flex-shrink:0;max-width:53%}
.detail strong{text-align:right;font-weight:600;white-space:pre-line}
.detail.subtotal{border-top:1px solid var(--divider-color);margin-top:auto;padding-top:9px}
.detail.subtotal span,.detail.total span{color:inherit;font-weight:700}
.detail.total{font-size:16px;margin-top:8px}
.accordion-summary{font-size:11px}
.price-period-head span,.record-time{font-size:10px}
.footer .version{color:color-mix(in srgb,var(--ei-danger) 62%,var(--primary-text-color))}
.detail strong,.cost-copy,.hero-number{font-variant-numeric:tabular-nums}
.detail strong{min-width:0}
.group .detail{gap:6px;align-items:baseline}
.group .detail span{flex-shrink:1;max-width:none}
.group .detail strong{flex-shrink:0;max-width:60%}
.group .subtotal{padding-bottom:0}
.quality-list{margin-top:8px;padding:10px 12px;border-radius:12px;background:color-mix(in srgb,var(--primary-text-color) 4%,transparent);font-size:12px}
.quality-list ul{margin:4px 0 0;padding:0;list-style:none}
.quality-list li{display:grid;grid-template-columns:30% 1fr;gap:8px;padding:4px 0;overflow-wrap:anywhere;line-height:1.4}
.offsets li span:last-child{text-align:right;font-variant-numeric:tabular-nums}
.health strong{border-radius:12px;padding:2px 8px;background:color-mix(in srgb,currentColor 10%,transparent)}
.health.healthy strong{color:var(--success-color,#268360)}
.health.alarm strong{color:var(--error-color,#c04742)}
.shadow-meter{margin:6px 0}
.quality-list li+li{border-top:1px solid var(--divider-color)}
.quality-list li span:first-child{color:var(--secondary-text-color)}
.accordion-summary{text-align:right;white-space:normal;line-height:1.3}
.accordion-title{overflow-wrap:normal}
.accordion-head{grid-template-columns:max-content minmax(0,1fr) max-content auto;gap:7px}
.accordion-head:not(:has(.accordion-badges)){grid-template-columns:max-content minmax(0,1fr) auto;grid-template-areas:"title summary chevron"}
.accordion-badges{flex-wrap:wrap}
.cost-head{align-items:center}
@container(max-width:680px){
  .energy-card{padding:clamp(12px,3cqi,17px)}
  .header{margin-bottom:12px;gap:8px}
  .header h2{font-size:20px}
  .brand{gap:9px}
  .brand-icon{width:38px;height:38px;flex-basis:38px;border-radius:13px}
  .toolbar{padding:8px 10px;margin-bottom:10px;gap:8px}
  .select-wrap{flex-basis:46%;min-width:0}
  .select-wrap select{font-size:13px}
  .overview{gap:9px;margin-bottom:12px}
  .energy-hero,.cost-panel{min-width:0;min-height:130px;padding:clamp(9px,2.4cqi,14px);border-radius:16px}
  .hero-number{font-size:clamp(22px,5.3cqi,29px);gap:4px}
  .hero-number small{font-size:12px}
  .hero-bottom,.ce-total{gap:5px}
  .hero-top{gap:5px}
  .hero-forecast{font-size:10px;gap:3px;padding:4px 6px}
  .cost-item{padding:8px 0;gap:6px}
  .cost-icon,.hero-icon{width:26px;height:26px;flex-basis:26px}
  .cost-copy{column-gap:4px}
  .cost-copy strong{font-size:clamp(15px,3.4cqi,18px)}
  .cost-copy em{font-size:10px}
  .cost-head{margin:0 0 4px;gap:4px}
  .cost-head small{font-size:10px;text-align:right}
  .notice{font-size:11px;margin:0 0 10px}
  .split,.groups{gap:8px}
  .split{margin:-4px 0 10px}
  .split>span,.group{padding:9px}
  .split>span,.group .detail{font-size:11px}
  .split strong{font-size:13px}
  .vat-switch{margin-bottom:8px}
  .accordion-head{padding:11px 0}
  .accordion-body{padding-bottom:12px}
  .accordion-title strong{font-size:clamp(14px,3.3cqi,17px)}
  .accordion-title .eyebrow{font-size:9px}
  .stat,.record{padding:9px;min-height:62px;gap:6px}
  .stat-value{font-size:15px}
  .record-copy strong{font-size:14px;white-space:normal}
  .stat-icon,.record-icon{width:28px;height:28px;flex-basis:28px}
  .footer{margin-top:8px;gap:6px}
}
@container(max-width:459px){
  .cost-icon{display:none}
  .cost-copy strong{white-space:normal}
  .accordion-summary{font-size:10px}
  .mini-badge{padding:4px}
  .accordion-head{gap:5px}
  .hero-forecast ha-icon{display:none}
  .status{font-size:10px;padding:6px}
  .hero-number{margin:5px 0}
  .split>span{padding:7px}
  .price-period-head{flex-wrap:wrap;gap:4px}
  .footer .version{margin-left:0}
}
@container(max-width:389px){
  .overview,.groups{grid-template-columns:minmax(0,1fr)}
  .energy-hero,.cost-panel{min-height:110px;padding:12px}
  .hero-number{font-size:25px}
  .cost-icon{display:grid}
  .cost-copy strong{font-size:17px}
  .accordion-head:has(.accordion-badges){grid-template-areas:"title summary chevron" "title badges chevron";grid-template-columns:max-content 1fr auto}
  .toolbar-copy>ha-icon{display:none}
  .select-wrap{flex-basis:53%}
  .toolbar-copy strong{white-space:normal}
  .stat,.record{align-items:flex-start;flex-direction:column}
  .quality-list li{grid-template-columns:1fr;gap:1px}
  .header h2{font-size:17px}
  .brand-icon{width:32px;height:32px;flex-basis:32px}
}
@container(max-width:339px){
  .toolbar{align-items:stretch;flex-direction:column}
  .select-wrap{flex:auto;max-width:none}
  .accordion-head:not(:has(.accordion-badges)){grid-template-areas:"title chevron" "summary chevron";grid-template-columns:1fr auto}
  .accordion-summary{text-align:left}
  .accordion-head:has(.accordion-badges) .accordion-summary{text-align:right}
  .accordion-badges{gap:2px}
  .group .detail{font-size:12px}
}
` + "</style>";
  }
}


class EnergyInsightsHistoryCard extends EnergyInsightsElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._signature = "";
    this.shadowRoot.addEventListener("click", event => this._showDetail(event));
    this.shadowRoot.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") this._showDetail(event);
    });
  }

  connectedCallback() {
    this._observer ??= new ResizeObserver(() => {
      if (this.clientWidth !== this._width) this._render();
    });
    this._observer.observe(this);
  }

  disconnectedCallback() {
    this._observer?.disconnect();
  }

  get scrollPositions() {
    return Array.from(this.shadowRoot.querySelectorAll?.(".scroll") || [], node => node.scrollLeft);
  }

  set scrollPositions(offsets) {
    this.shadowRoot.querySelectorAll?.(".scroll").forEach((node, i) => {
      // RTL scrolling anchors the newest month at zero in each chart.
      node.scrollLeft = offsets[i] ?? 0;
    });
  }

  _showDetail(event) {
    const column = event.target.closest?.("[data-month]");
    if (!column) return;
    event.preventDefault();
    const detail = column.closest(".history-panel").querySelector("output");
    const text = column.getAttribute("aria-label");
    detail.textContent = detail.textContent === text ? "" : text;
  }

  setConfig(config) {
    this._config = {
      statistics_entity: "sensor.energy_insights_statistik",
      title: null,
      embedded: false,
      ...config,
    };
    this._signature = "";
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const entity = energyInsightsEntity(hass, this._config?.statistics_entity);
    const attrs = entity?.attributes || {};
    const next = [entity?.last_updated, this._locale, attrs.current_month,
      JSON.stringify(attrs.monthly_history), JSON.stringify(attrs.cost_history)].join("|");
    if (next !== this._signature) {
      this._signature = next;
      this._render();
    }
  }

  getCardSize() {
    return 9;
  }

  _month(value) {
    const match = /^(\d{4})-(\d{2})$/.exec(String(value || ""));
    if (!match) return String(value || "");
    const date = new Date(Number(match[1]), Number(match[2]) - 1, 1, 12);
    this._monthFormats ??= {};
    this._monthFormats[this._locale] ??= new Intl.DateTimeFormat(this._locale, { month: "short", year: "2-digit" });
    return this._monthFormats[this._locale].format(date);
  }

  _fullMonth(value) {
    const match = /^(\d{4})-(\d{2})$/.exec(String(value || ""));
    if (!match) return String(value || "");
    const date = new Date(Number(match[1]), Number(match[2]) - 1, 1, 12);
    return date.toLocaleDateString(this._locale, { month: "short", year: "numeric" });
  }

  _monthLabel(value) {
    const base = this._month(value);
    return value === this._monthKey ? base + this._t(" · pågår", " · MTD") : base;
  }

  _series({ legacy, ce }, kind) {
    if (kind === "energy") return { primary: legacy?.corrected_kwh ?? legacy?.energy_kwh };
    if (this._usable(ce, ce?.total)) {
      if (kind === "price") return { average: ce.average };
      if (["retail", "grid", "tax"].every(key => this._valid(ce[key]))) {
        return { retail: ce.retail, grid: ce.grid, tax: ce.tax };
      }
      return { average: ce.total }; // Older summaries without itemization
    }
    return kind === "price"
      ? { gross: legacy?.avg_price_gross_sek_kwh, net: legacy?.avg_price_net_sek_kwh }
      : { gross: legacy?.cost_gross_sek, net: legacy?.cost_net_sek };
  }

  _chart(rows, kind, title, unit) {
    const t = this._t.bind(this);
    const labels = {
      primary: "kWh", gross: t("Brutto", "Gross"), net: t("Netto", "Net"),
      retail: this._label("retail"), grid: t("Elnät exkl. skatt", "Grid excl. tax"),
      tax: this._label("tax"), average: "CE",
    };
    // Only the SVG geometry is accumulated. All displayed totals come from HA.
    const columns = rows.map(row => {
      const series = this._series(row, kind);
      const points = [];
      let positive = 0, negative = 0;
      for (const [key, raw] of Object.entries(series)) {
        const value = this._number(raw);
        if (!Number.isFinite(value)) continue;
        const from = "retail" in series ? (value < 0 ? negative : positive) : 0;
        const to = from + value;
        positive = Math.max(positive, to);
        negative = Math.min(negative, to);
        points.push({ key, from, to, value });
      }
      return { ...row, series, points, positive, negative };
    });
    const decimals = kind === "price" ? 3 : 2;
    const source = col => {
      if (kind === "energy") return col.legacy?.manual_kwh ? t("Korrigerad", "Corrected") : "";
      if (!("gross" in col.series)) return "CE · " + this._label(col.ce.status);
      const legacy = col.points.length ? t("Befintlig", "Legacy") : t("Saknas", "Unavailable");
      return legacy + (col.ce ? t(" · CE ofullständig", " · CE incomplete") : "");
    };
    const coverage = col => kind === "cost" && this._valid(col.ce?.coverage_percent)
      ? t("Täckning ", "Coverage ") + this._unit(col.ce.coverage_percent, "%") : "";
    const sources = new Set(columns.map(source));
    const coverages = new Set(columns.map(coverage));
    const mixed = sources.size > 1;
    const differentCoverage = coverages.size > 1;
    const notes = [];
    if (!mixed && source(columns[0])) notes.push(source(columns[0]));
    if (!differentCoverage && coverage(columns[0])) notes.push(coverage(columns[0]));
    if (differentCoverage) notes.push(t("Procent avser CE-täckning", "Percentages show CE coverage"));
    if (mixed && columns.some(c => c.ce && "gross" in c.series)) {
      notes.push(t("* CE ofullständig", "* CE incomplete"));
    }

    const values = columns.map(({ series, ce }) => "gross" in series
      ? [series.gross, series.net].map(n => this._formatNumber(n, decimals)).join(" / ")
      : this._formatNumber(kind === "cost" ? ce.total : Object.values(series)[0], decimals));
    // Reserve room for each label before allowing horizontal scrolling.
    const lines = values.map(value => value.length > 14 ? value.split(" / ") : [value]);
    const double = lines.some(line => line.length > 1);
    const minStep = Math.max(mixed ? 96 : 84, ...lines.flat().map(v => v.length * 6.1 + 8));
    const minWidth = Math.ceil(minStep * columns.length);
    // Account for panel padding and borders, plus the standalone card frame.
    const width = Math.max(minWidth, this._width - (this._config.embedded ? 26 : 68));
    const step = width / columns.length;
    const bar = Math.min(48, step * 0.44);
    const height = 114 + (mixed ? 14 : 0) + (differentCoverage ? 14 : 0);
    const high = Math.max(...columns.map(c => c.positive));
    const low = Math.min(...columns.map(c => c.negative));
    const y = v => 88 - (double ? 51 : 64) * (v - low) / (high - low || 1);
    const text = (value, x, at, style = "x-label") =>
      '<text class="' + style + '" x="' + x + '" y="' + at + '">' + this._escape(value) + '</text>';
    const marks = columns.map(({ month, series, points, ce }, i) => {
      const x = step * (i + 0.5);
      const legacy = "gross" in series;
      const mark = points.map(({ key, from, to }) => {
        if (kind === "price") {
          const prev = columns[i - 1];
          const prior = prev?.points.find(p => p.key === key);
          const adjacent = prev && new Date(month + "-01").getTime() - new Date(prev.month + "-01").getTime() <= 31 * 86400000;
          const line = prior && adjacent ? '<line class="line ' + key + '" x1="' + (x-step) + '" y1="' +
            y(prior.to) + '" x2="' + x + '" y2="' + y(to) + '"/>' : "";
          return line + '<circle class="point ' + key + '" cx="' + x + '" cy="' + y(to) + '" r="4"/>';
        }
        const left = legacy ? (key === "gross" ? x - bar / 2 - 1 : x + 1) : x - bar / 2;
        return '<rect class="bar ' + key + '" x="' + left + '" width="' + (legacy ? bar / 2 : bar) +
          '" rx="' + (legacy || kind === "energy" ? 4 : 1) + '" y="' + Math.min(y(from), y(to)) +
          '" height="' + Math.abs(y(from) - y(to)) + '"/>';
      }).join("");
      const col = columns[i];
      const details = [this._fullMonth(month), mixed ? source(col) : "", differentCoverage ? coverage(col) : "",
        kind === "cost" && ce?.expected_days ? ce.stored_days + "/" + ce.expected_days +
          t(" sparade CE-dygn", " stored CE days") : "",
        ...points.map(p => kind === "energy" ? this._unit(p.value, unit, decimals)
          : labels[p.key] + " " + this._unit(p.value, unit, decimals))].filter(Boolean).join(" · ");
      let caption = lines[i].map((v, j) => text(v, x, 14 + j * 13, "value-label")).join("") +
        text(this._monthLabel(month), x, 105, month === this._monthKey ? "x-label current" : "x-label");
      if (mixed) {
        const label = legacy ? source(col).split(" · ")[0] + (ce ? "*" : "") : source(col);
        caption += text(label, x, 119, "source");
      }
      if (differentCoverage && coverage(col)) {
        caption += text(this._unit(ce.coverage_percent, "%"), x, mixed ? 133 : 119);
      }
      return '<g data-month="' + month + '" role="button" tabindex="0" aria-label="' + this._escape(details) +
        '"><title>' + this._escape(details) + '</title><rect x="' + (x - step / 2) +
        '" width="' + step + '" height="' + height + '" fill="transparent"/>' + mark + caption + '</g>';
    }).join("");
    const keys = new Set(columns.flatMap(col => Object.keys(col.series)));
    const legend = kind === "energy" ? "" : '<span class="legend">' + [...keys].map(key =>
      '<span><i class="' + key + '"></i> ' + labels[key] + '</span>').join("") + '</span>';
    const chart = '<div class="scroll" tabindex="0" aria-label="' + title + '"><svg style="min-width:' + minWidth + 'px" viewBox="0 0 ' +
      width + ' ' + height + '" role="group" aria-label="' + title + '"><line class="baseline" x1="0" y1="' +
      y(0) + '" x2="' + width + '" y2="' + y(0) + '"/>' + marks + '</svg></div>';
    const hasCE = kind !== "energy" && columns.some(c => !("gross" in c.series));
    const basis = hasCE ? t(" · CE inkl. moms", " · CE incl. VAT") : "";
    const note = notes.length ? '<div class="chart-note">' + this._escape(notes.join(" · ")) + '</div>' : "";
    return this._panel(title, unit + basis, legend, chart + note + '<output></output>');
  }

  _panel(title, subtitle, legend, chart) {
    return '<section class="history-panel"><div class="panel-head"><div><strong>' + title +
      '</strong><span>' + subtitle + '</span></div>' + legend + '</div>' + chart + '</section>';
  }

  _render() {
    if (!this.shadowRoot || !this._config) return;
    const offsets = this.scrollPositions;
    this._width = this.clientWidth || 0;
    const entity = energyInsightsEntity(this._hass, this._config.statistics_entity);
    const attrs = entity?.attributes || {};
    const rows = this._months(attrs);
    this._monthKey = this._currentMonth(attrs);
    const t = this._t.bind(this);
    const body = rows.length
      ? this._chart(rows, "energy", t("Förbrukning per månad", "Monthly consumption"), "kWh") +
        this._chart(rows, "cost", t("Elkostnad per månad", "Monthly cost"), "kr") +
        this._chart(rows, "price", t("Genomsnittspris per månad", "Monthly average price"), "kr/kWh")
      : '<div class="empty"><ha-icon icon="mdi:chart-line-variant"></ha-icon><strong>' +
        t("Ingen månadshistorik ännu", "No monthly history yet") + '</strong></div>';
    const scope = rows.length
      ? rows.length + t(" mån · från ", " mo · from ") + this._fullMonth(rows[0].month)
      : t("Ingen historik ännu", "No history yet");

    const embedded = Boolean(this._config.embedded);
    const outerOpen = embedded ? '<div class="history-embedded">' : '<ha-card class="history-card">';
    const outerClose = embedded ? '</div>' : '</ha-card>';
    const header = embedded
      ? ''
      : '<header class="history-head"><div><span class="eyebrow">Energy Insights</span><h2>' +
        this._escape(this._config.title || t("Månadshistorik", "Monthly history")) + '</h2></div><span class="row-count">' + rows.length + t(" mån", " mo") + '</span></header>';

    this.shadowRoot.innerHTML = '<style>' +
      ':host{display:block;container-type:inline-size;color:var(--primary-text-color);--ei-accent:var(--primary-color,#03a9f4);--ei-success:var(--success-color,#43a047)}' +
      '*{box-sizing:border-box}.history-card{padding:20px;border-radius:var(--ha-card-border-radius,24px);overflow:hidden;background:radial-gradient(circle at 100% 0%,color-mix(in srgb,var(--ei-accent) 10%,transparent),transparent 32%),var(--card-background-color)}.history-embedded{display:block}' +
      '.history-head{display:flex;align-items:end;justify-content:space-between;gap:12px;margin-bottom:14px}.history-head div{display:grid;gap:2px}.eyebrow{font-size:10px;font-weight:800;letter-spacing:.11em;text-transform:uppercase;color:var(--ei-accent)}h2{margin:0;font-size:21px;line-height:1.05}.row-count{font-size:10px;color:var(--secondary-text-color)}' +
      '.history-grid{display:grid;gap:12px}.history-panel{padding:14px 14px 8px;border:1px solid color-mix(in srgb,var(--divider-color) 82%,transparent);border-radius:18px;background:color-mix(in srgb,var(--primary-text-color) 1.8%,transparent)}' +
      '.panel-head{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}.panel-head>div{display:grid;gap:1px}.panel-head strong{font-size:15px}.panel-head span{font-size:10px;color:var(--secondary-text-color)}.legend{display:flex;align-items:center;gap:5px!important;white-space:nowrap}.legend i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-left:4px}.legend i.gross{background:var(--ei-accent)}.legend i.net{background:var(--ei-success)}' +
      'svg{display:block;width:100%;height:auto;margin-top:6px;overflow:visible}.baseline{stroke:var(--divider-color);stroke-width:1}.bar.primary,.bar.gross{fill:var(--ei-accent)}.bar.net{fill:var(--ei-success)}.bar{opacity:.78}.x-label{fill:var(--secondary-text-color);font-size:7.5px;text-anchor:middle}.value-label{fill:var(--primary-text-color);font-size:7.5px;font-weight:700;text-anchor:middle}.value-label.gross{fill:var(--ei-accent)}.value-label.net{fill:var(--ei-success)}.line{fill:none;stroke-width:2.3;stroke-linejoin:round;stroke-linecap:round}.line.gross{stroke:var(--ei-accent)}.line.net{stroke:var(--ei-success)}.point.gross{fill:var(--ei-accent)}.point.net{fill:var(--ei-success)}' +
      '.history-footer{display:flex;align-items:center;gap:6px;margin-top:12px;padding-top:10px;border-top:1px solid color-mix(in srgb,var(--divider-color) 80%,transparent);color:var(--secondary-text-color);font-size:9px;font-weight:650}.history-footer ha-icon{--mdc-icon-size:12px;color:var(--ei-accent)}' +
      '.empty{min-height:130px;display:grid;place-items:center;align-content:center;gap:6px;text-align:center;color:var(--secondary-text-color)}.empty ha-icon{color:var(--ei-accent);--mdc-icon-size:28px}.empty strong{color:var(--primary-text-color)}.empty span{font-size:11px}' +
      '@container(max-width:430px){.history-card{padding:15px}.history-panel{padding:12px 10px 6px}.panel-head{flex-direction:column}.legend{margin-top:2px}.value-label{font-size:7px}.x-label{font-size:7px}}' +
      `
        ha-card{display:block}
        .history-panel{min-width:0;padding:10px 12px 8px}
        .history-grid{gap:8px}
        .panel-head{flex-direction:row;gap:4px}
        .panel-head strong{font-size:14px}
        .chart-note,output{font-size:11px;line-height:1.4;color:var(--secondary-text-color);text-align:center}
        output:not(:empty){display:block;padding:6px;border-radius:8px;background:color-mix(in srgb,var(--ei-accent) 9%,transparent);color:var(--primary-text-color)}
        [data-month]{cursor:pointer}
        [data-month]:hover>rect:first-of-type{fill:color-mix(in srgb,var(--ei-accent) 6%,transparent)}
        .x-label.current{font-weight:750;fill:var(--primary-text-color)}
        .source{font-size:10px}
        .panel-head,.legend{flex-wrap:wrap}
        .legend i.retail,.legend i.average{background:var(--ei-accent)}
        .legend i.grid{background:var(--ei-success)}
        .legend i.tax{background:var(--warning-color,#ed9a32)}
        .scroll{overflow-x:auto;direction:rtl}
        svg{direction:ltr;overflow:hidden;max-height:200px}
        .bar.retail,.bar.average,.point.average{fill:var(--ei-accent)}
        .bar.grid{fill:var(--ei-success)}
        .bar.tax{fill:var(--warning-color,#ed9a32)}
        .line.average{stroke:var(--ei-accent)}
        .x-label,.value-label{font-size:11px}
        .source{fill:var(--primary-text-color);text-anchor:middle;font-weight:600}
      ` +
      '</style>' + outerOpen + header + '<div class="history-grid">' +
      body + '</div><footer class="history-footer"><ha-icon icon="mdi:calendar-range"></ha-icon><span>' +
      scope + '</span></footer>' + outerClose;
    this.scrollPositions = offsets;
    const panels = this.shadowRoot.querySelectorAll?.(".scroll");
    if (panels && Array.from(panels).some(el => el.scrollWidth > el.clientWidth)) {
      this.shadowRoot.querySelector(".history-footer span").textContent += t(" · Bläddra i sidled", " · Scroll sideways");
    }
  }
}

if (!customElements.get("energy-insights-card")) {
  customElements.define("energy-insights-card", EnergyInsightsCard);
}

if (!customElements.get("energy-insights-history-card")) {
  customElements.define("energy-insights-history-card", EnergyInsightsHistoryCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "energy-insights-card")) {
  window.customCards.push({
    type: "energy-insights-card",
    name: "Energy Insights",
    description: "Electricity usage, cost, peak power and Nord Pool history.",
    preview: true,
  });
}

if (!window.customCards.some((card) => card.type === "energy-insights-history-card")) {
  window.customCards.push({
    type: "energy-insights-history-card",
    name: "Energy Insights History",
    description: "Monthly electricity usage, gross/net cost and average price history.",
    preview: true,
  });
}

console.info("Energy Insights Card " + ENERGY_INSIGHTS_CARD_VERSION);
