import assert from "node:assert/strict";
import test from "node:test";

const elements = new Map();
globalThis.customElements = {
  get: (name) => elements.get(name),
  define: (name, value) => elements.set(name, value),
};
globalThis.window = {};
globalThis.HTMLElement = class {
  attachShadow() { this.shadowRoot = { addEventListener() {} }; }
  dispatchEvent(event) { this.event = event; }
};
await import("../custom_components/energy_insights/frontend/energy-insights-card.js");

const Card = elements.get("energy-insights-card");
const History = elements.get("energy-insights-history-card");
const legacy = { statistics_entity: "sensor.statistik", period_entity: "select.period" };
const canonical = Card.getStubConfig();

function states(config) {
  return Object.fromEntries([config.statistics_entity, config.period_entity].map(entity_id => [
    entity_id, { entity_id, attributes: { monthly_history: [{ month: "2026-12" }] } },
  ]));
}

for (const [name, configured, available] of [
  ["legacy IDs after migration", legacy, canonical],
  ["default IDs before migration", canonical, legacy],
]) {
  test(name, () => {
    const card = new Card();
    card.setConfig(configured);
    let call;
    card._hass = { states: states(available), callService: (...args) => { call = args; } };
    card._handleChange({ target: { closest: () => ({ value: "2026-12" }) } });
    assert.deepEqual(call, ["select", "select_option", {
      entity_id: available.period_entity, option: "2026-12",
    }]);
    card._handleClick({ target: { closest: () => ({ dataset: { action: "more-info" } }) } });
    assert.equal(card.event.detail.entityId, available.statistics_entity);

    const history = new History();
    history.setConfig(configured);
    history.hass = card._hass;
    assert.match(history._signature, /2026-12/);
    assert.match(history.shadowRoot.innerHTML, /Förbrukning per månad/);
  });
}

test("prefer configured IDs and leave unrelated IDs alone", () => {
  const card = new Card();
  card._hass = { states: { ...states(legacy), ...states(canonical) } };
  for (const id of Object.keys(card._hass.states)) assert.equal(card._entity(id).entity_id, id);
  assert.equal(card._entity("sensor.custom"), undefined);
});

const gross = {
  total: 25.25, retail: -2, grid: 25, grid_with_tax: 27.25, fixed: 20, variable: 5.25,
  average: 2.525, marginal: 0.525,
  items: { supply: -10, markup: -2, retail_fixed: 10, transfer: 15, grid_fixed: 10, tax: 2.25, demand: 0 },
};
const net = {
  total: 20.2, retail: -1.6, grid: 20, grid_with_tax: 21.8, fixed: 16, variable: 4.2,
  average: 2.02, marginal: 0.42,
  items: { supply: -8, markup: -1.6, retail_fixed: 8, transfer: 12, grid_fixed: 8, tax: 1.8, demand: 0 },
};
const ce = {
  status: "calculated", total_sek: gross.total, vat_sek: 5.05, average_sek_kwh: gross.average,
  breakdown: { gross, net }, forecast_month_sek: 401.4,
};
function dashboard(attrs = {}, period = "2026-12", language = "sv", card = new Card()) {
  if (!card._config) card.setConfig({});
  const data = states(canonical);
  data[canonical.period_entity].state = period;
  data[canonical.statistics_entity].attributes = {
    period, current_month: "2026-12", cost_gross_sek: 901, cost_net_sek: 720.8,
    recorder_status: "ok", energy_kwh: 12, ...attrs,
  };
  card.hass = { language, states: data, config: { time_zone: "Europe/Stockholm" } };
  return card;
}
function click(card, section, basis) {
  const dataset = basis ? { action: "vat", basis } : { action: "toggle-section", section };
  card._handleClick({ target: { closest: () => ({ dataset }) } });
}
const html = card => card.shadowRoot.innerHTML.split("</style>").pop();

test("opt-out and older backend preserve the gross/net panel and aliases", () => {
  const card = dashboard();
  assert.match(html(card), /Brutto.*901.*Netto.*720,8/);
  assert.doesNotMatch(html(card), /Befintlig kostnadskälla|Kostnadsspecifikation|Månadsprognos/);
  assert.match(html(card), /Cost Engine · Avstängd/);
  assert.equal(card._unit(0), "0 kr");
  for (const value of [null, undefined, " ", "unknown", false]) assert.equal(card._unit(value), "–");
});

test("incomplete or absent CE total falls back without inventing costs", () => {
  for (const cost of [{ status: "incomplete", total_sek: 148 }, { status: "calculated", total_sek: null }, {}]) {
    const card = dashboard({ calculated_cost: cost, cost_net_sek: null });
    assert.match(html(card), /Befintlig kostnadskälla.*901.*Netto.*– <small>kr.*saknar avtalsuppgifter/);
    click(card, "costs");
    assert.doesNotMatch(html(card), /0 <small>kr|NaN|undefined|148|Månadsprognos/);
  }
});

test("CE calculated, estimated and explicit zero use only the selected backend total", () => {
  for (const [status, label] of [["estimated", "Uppskattad"], ["calculated", "Beräknad"]]) {
    const card = dashboard({ calculated_cost: { ...ce, status } });
    assert.match(html(card), new RegExp(label + " · inkl. moms.*25,25.*2,525 kr/kWh.*Månadsprognos.*401,4 kr"));
    assert.match(html(card), /Elhandel.*−2 kr.*Elnät inkl. skatt.*27,25 kr/);
    assert.doesNotMatch(html(card), /901|720,8|Befintlig/);
  }
  const zero = dashboard({ calculated_cost: { status: "calculated", total_sek: 0 } });
  assert.match(html(zero), /Beräknad.*>0<small>kr/);
  assert.doesNotMatch(html(zero), /901|Månadsprognos/);
});

test("monthly projection is hidden outside the current HA month and while switching periods", () => {
  for (const period of ["2026-11", "2026", "2025"]) {
    const card = dashboard({ calculated_cost: ce, forecast_month_kwh: 999 }, period);
    assert.doesNotMatch(html(card), /prognos|401,4|999/i);
    assert.match(html(card), /25,25/);
  }
  const switching = dashboard({ period: "2026-12", calculated_cost: ce }, "2026-11");
  assert.doesNotMatch(html(switching), /25,25|401,4|901/);
});

test("all accordions and the VAT choice survive HA updates, including discounts", () => {
  const card = dashboard({ calculated_cost: ce });
  const sections = ["costs", "stats", "prices", "history", "quality"];
  assert.deepEqual([...html(card).matchAll(/data-section="(.*?)" aria-expanded="false"/g)].map(m => m[1]), sections);
  for (const section of sections) click(card, section);
  assert.match(html(card), /−10,00 kr.*−2,00 kr.*Delsumma.*Effektavgift.*0,00 kr.*27,25 kr.*25,25 kr.*Varav moms.*5,05 kr/);
  click(card, null, "net");
  dashboard({ calculated_cost: ce, energy_kwh: 18.1 }, "2026-12", "sv", card);
  assert.equal(html(card).match(/aria-expanded="true"/g).length, 5);
  assert.match(html(card), /18,1.*data-basis="net" aria-pressed="true".*−8,00 kr.*−1,60 kr.*21,80 kr.*20,20 kr.*5,05 kr.*16,00 kr.*4,20 kr.*2,02 kr\/kWh.*0,42 kr\/kWh/);
  click(card, null, "gross");
  assert.match(html(card), /Varav moms/);
});

test("quality translates provenance, escapes supplier names and separates meter readings", () => {
  const attrs = {
    agreement: { retail_provider: "<script>", price_model: "monthly_variable", billing_mode: "submeter", fuse_ampere: 16 },
    calculated_cost: {
      status: "incomplete", missing: ["retail.vat_basis", "tax.rate.2028"], issues: ["energy_gap"],
      estimates: ["preliminary_monthly_price"], measured_kwh: 11.8, billed_kwh: 0, energy_coverage_percent: 99.94,
      tariff_versions: ["tax_rate:standard:2026:0.360"], as_of: "2026-12-01T10:15:00Z",
    },
    period_end: "2026-12-01T10:23:00Z",
  };
  const card = dashboard(attrs);
  click(card, "quality");
  assert.match(html(card), /&lt;script&gt;.*Rörligt månadspris.*16 A.*Undermätning.*12 kWh.*11:23.*11:15.*11,8 kWh.*0 kWh.*99,94 %/);
  assert.match(html(card), /Momsgrund för elhandel.*Energiskatt 2028.*Luckor i mätvärden.*Preliminärt månadspris.*Ordinarie.*0,36 kr\/kWh/);
  dashboard(attrs, "2026-12", "en", card);
  assert.match(html(card), /Legacy cost source.*Contracts &amp; data quality.*Submeter.*Retail VAT basis.*Missing meter readings.*Preliminary monthly price/);
  assert.doesNotMatch(html(card), /<script>|energy_gap|preliminary_monthly_price|retail.vat_basis/);
});

test("mixed history keeps one source per month, signed stacks and gaps in price lines", () => {
  const history = new History();
  history.setConfig({});
  const archived = {
    month: "2026-10", status: "calculated", total: -5, average: -0.5,
    retail: -12, grid: 3, tax: 4, coverage_percent: 100,
  };
  const attrs = {
    monthly_history: [
      { month: "2026-07", energy_kwh: 0, cost_gross_sek: 0, cost_net_sek: null, avg_price_gross_sek_kwh: 2 },
      { month: "2026-08", energy_kwh: null, cost_gross_sek: null },
      { month: "2026-09", energy_kwh: 10, cost_gross_sek: 129, cost_net_sek: 102, avg_price_gross_sek_kwh: 1.2 },
      { month: "2026-10", energy_kwh: 10, cost_gross_sek: 9999, avg_price_gross_sek_kwh: 999 },
    ],
    cost_history: [
      { month: "2026-09", status: "incomplete", total: null, coverage_percent: 76.45 },
      archived, { ...archived, month: "2026-11", status: "estimated" },
      { ...archived, month: "2026-12", status: "incomplete", total: null, average: null },
    ],
  };
  history.hass = dashboard(attrs)._hass;
  const output = html(history);
  assert.equal((output.match(/<svg /g) || []).length, 3);
  assert.equal(output.match(/class="bar primary"/g).length, 3);
  assert.equal(output.match(/class="bar retail"/g).length, 2);
  assert.match(output, /0 \/ –.*129 \/ 102.*Befintlig\*.*76,45 %.*−5.*CE · Beräknad.*CE · Uppskattad/);
  assert.match(output, /\* CE ofullständig/);
  assert.doesNotMatch(output, /999|height="-|NaN|undefined|class="line gross"/);
  assert.match(output, /class="line average"/);
  const baseline = Number(output.split("<svg ")[2].match(/class="baseline".*?y1="([\d.]+)"/)[1]);
  const top = Number(output.match(/class="bar retail".*? y="([\d.]+)"/)[1]);
  assert.equal(top, baseline);
  history.hass = dashboard({ cost_history: [archived] }, "2026", "en")._hass;
  assert.match(html(history), /Monthly cost.*Grid excl. tax.*Energy tax.*CE · Calculated/);
  assert.doesNotMatch(html(history), /class="bar gross"|class="bar primary"/);
});

test("price year starts at observed data and never assumes the energy period", () => {
  for (const period of ["2026", "2026-12", "2026-09"]) {
    const card = dashboard({ period_start: "2026-12-01", history_start: "2026-09-01",
      price_history_start: "2026-09-03", price_record_days: 98, price_low_year_sek_kwh: -0.07,
      price_low_year_time: "2026-10-05 22:00" }, period);
    click(card, "prices");
    assert.match(html(card), /Detta år.*Prisdata från 2026-09-03 · 98 dagar.*−0,07 kr\/kWh.*10-05 22:00/);
    assert.doesNotMatch(html(card), /från 2026-12-01/);
  }
  const old = dashboard({ period_start: "2026-12-01" });
  click(old, "prices");
  assert.doesNotMatch(html(old), /från 2026-12-01|Prisdata från/);
});

test("shared history status is compact and fallback never claims CE VAT", () => {
  const history = new History();
  history.setConfig({});
  const months = ["2026-09", "2026-10", "2026-11", "2026-12"];
  history.hass = dashboard({
    monthly_history: months.map(month => ({ month, cost_gross_sek: 12, avg_price_gross_sek_kwh: 1.2 })),
    cost_history: months.map(month => ({ month, status: "incomplete", coverage_percent: 0 })),
  })._hass;
  const output = html(history);
  assert.equal(output.match(/Befintlig · CE ofullständig/g).length, 2);
  assert.equal(output.match(/Täckning 0 %/g).length, 1);
  assert.doesNotMatch(output, /CE inkl. moms/);
  assert.match(output, /dec\. 26 · pågår/);
});

test("unknown amounts, explicit zero, rates and signed kronor have separate formats", () => {
  const card = dashboard({ calculated_cost: { status: "incomplete", breakdown: {
    gross: { items: { markup: -0.5, transfer: 0, retail_fixed: null }, marginal: 0.125 },
  } } });
  click(card, "costs");
  assert.match(html(card), /−0,50 kr.*Fast avgift<\/span><strong>–.*Överföringsavgift.*0,00 kr.*0,125 kr\/kWh/);
  assert.doesNotMatch(html(card), /Effektavgift|NaN|null/);
});

test("missing terms are grouped, deduplicated and escaped with individual tariff rows", () => {
  const card = dashboard({ calculated_cost: { status: "incomplete",
    missing: ["retail_fixed", "grid", "retail.monthly_fee_sek", "billing.mode", "tax.tax_mode", "unexpected_code"],
    tariff_versions: ["meter:sensor.very_long_<id>", "billing:2026-09-01"] } });
  click(card, "quality");
  const output = html(card);
  assert.equal(output.match(/Fast elhandelsavgift/g).length, 1);
  assert.match(output, /Saknade avtalsuppgifter.*Elhandel.*Elnät.*Debiteringsavtal.*Energiskatt.*Övrigt/);
  assert.match(output, /sensor.very_long_&lt;id&gt;<\/span><\/li><li>.*Debitering.*2026-09-01/);
  assert.doesNotMatch(output, /unexpected_code|billing\.mode|tax\.tax_mode/);
});

test("monthly area price and variable fee stay in translated existing details", () => {
  const attrs = {
    agreement: { price_model: "monthly_average_spot" },
    calculated_cost: {
      ...ce, status: "estimated", variable_cost_sources: ["carried_invoiced"],
      estimates: ["variable_carried"], monthly_rate_status: ["automatic"],
      monthly_average_net_sek_kwh: { "2026-12:sensor.area": -0.75 },
      demand_kw: { "2026-12:2026-12-01": 3.5 },
      breakdown: { gross: { ...gross, items: { ...gross.items, variable_cost: 0 } }, net },
    },
  };
  const card = dashboard(attrs);
  click(card, "costs");
  click(card, "quality");
  assert.match(html(card), /Rörlig elhandelskostnad.*0,00 kr.*Automatiskt månadsmedelspotpris.*Tidsvägt områdespris.*Tidigare fakturerat belopp.*0,75 kr\/kWh.*3,5 kW/);
  dashboard(attrs, "2026-12", "en", card);
  assert.match(html(card), /Variable retail fee.*Automatic monthly average spot price.*Time-weighted area price.*Previous invoiced rate/);
  assert.doesNotMatch(html(card), /carried_invoiced|variable_carried|monthly_average_spot/);
});

test("contract and price sensor VAT are independently labelled inside quality", () => {
  const attrs = {
    agreement: { price_model: "spot", vat_basis: "excluded", price_vat_basis: "included" },
    calculated_cost: { ...ce, tariff_versions: ["vat_basis:excluded", "price_vat_basis:included"] },
  };
  const card = dashboard(attrs);
  assert.doesNotMatch(html(card), /Momsgrund för spotpriskälla/);
  click(card, "quality");
  assert.match(html(card), /Momsgrund för elhandel.*Exkl. moms.*Momsgrund för spotpriskälla.*Inkl. moms/);
  attrs.agreement = { ...attrs.agreement, price_vat_basis: "excluded", price_vat_inherited: true };
  dashboard(attrs, "2026-12", "en", card);
  assert.match(html(card), /Retail VAT basis.*Excl. VAT.*Spot sensor VAT basis.*Excl. VAT \(from contract\)/);
  assert.doesNotMatch(html(card), /price_vat_basis|vat_basis:excluded/);
});

test("b10 explains a meter gap independently of Recorder, VAT and price coverage", () => {
  const id = "sensor.test_area";
  const attrs = {
    calculated_cost: {
      status: "incomplete", missing: [], issues: ["energy_gap"], energy_coverage_percent: 99.95,
      area_price_sources: ["nordpool_daily", "nordpool_hourly"],
      monthly_average_net_sek_kwh: { ["2026-12:" + id]: 1.81974 },
    },
    price_recovery: {
      sources: { [id]: { areas: ["SE3"], price_coverage_percent: 100,
        coverage_percent: { nordpool_daily: 93.79, nordpool_hourly: 6.21 } } },
      energy_gaps: { count: 1, periods: [["2026-12-09T22:55:00Z", "2026-12-09T23:05:00Z"]] },
    },
  };
  const card = dashboard(attrs);
  assert.match(html(card), /Recorder OK.*Cost Engine · Luckor i mätvärden/);
  click(card, "quality");
  assert.match(html(card), /Energitäckning.*99,95 %.*Pristäckning · SE3.*100 %.*Nord Pool dygn.*93,79 %.*Nord Pool intervall.*6,21 %/);
  assert.match(html(card), /Energiluckor.*23:55.*00:05.*title="sensor.test_area">2026-12 · SE3/);
  assert.doesNotMatch(html(card), /avtalsuppgifter|nordpool_|2026-12:sensor/);
  dashboard(attrs, "2026-12", "en", card);
  assert.match(html(card), /Missing meter readings.*Price coverage.*Nord Pool daily.*Nord Pool hourly.*Energy gaps/);
  assert.doesNotMatch(html(card), /contract details|Missing terms/);
});

test("recovered energy, spot gaps, empty reasons and sparse month details", () => {
  const attrs = {
    calculated_cost: { status: "incomplete", missing: [], issues: [] },
    price_recovery: {
      spot_coverage_percent: 0,
      spot_gaps: { count: 5, periods: Array(5).fill(["2026-11-01T10:00Z", "2026-11-01T10:15Z"]) },
      energy_recovery: { count: 1, recovered_kwh: "0.021", periods: [{
        start: "2026-11-01T09:00Z", end: "2026-11-01T09:10Z", method: "recorder_sum_delta",
      }] },
    },
    monthly_history: [{ month: "2026-11", cost_gross_sek: 500 }],
    cost_history: [{ month: "2026-11", status: "incomplete", stored_days: 1, expected_days: 30, coverage_percent: 3.33 }],
  };
  const card = dashboard(attrs);
  click(card, "quality");
  assert.doesNotMatch(html(card), /avtalsuppgifter/);
  assert.match(html(card), /Pristäckning · Spotpris.*0 %.*Prisluckor.*\+2.*Återställd energi.*0,021 kWh.*Differens i Recorder-summa.*Uppskattad tidsfördelning/);
  dashboard(attrs, "2026-12", "en", card);
  assert.match(html(card), /Recovered energy.*Recorder sum difference.*Estimated timing/);
  const history = new History();
  history.setConfig({});
  history.hass = card._hass;
  assert.match(html(history), /1\/30 stored CE days/);
});

test("partial legacy quality stays separate from CE in both languages", () => {
  const row = { month: "2026-12", archive_status: "partial", energy_kwh: 10,
    cost_gross_sek: 20, cost_net_sek: 16, field_quality: { min_day_kwh: "unknown", peak_power_kw: "observed" } };
  for (const lang of ["sv", "en"]) {
    const card = dashboard({ monthly_history: [row], lowest_day_kwh: null, peak_power_kw: 3.15 }, row.month, lang);
    click(card, "quality");
    click(card, "stats");
    assert.match(html(card), lang === "sv" ? /Verifierat legacy-brutto/ : /Verified legacy gross/);
    assert.match(html(card), lang === "sv" ? /Observerad av tracker/ : /Tracker observation/);
    assert.match(html(card), lang === "sv" ? /Okänt/ : /Unknown/);
    assert.doesNotMatch(html(card), /NaN|undefined|>null</);
    const history = new History();
    const [item] = history._months({ monthly_history:[row], cost_history:[{month:row.month,status:"calculated",total:99}] });
    assert.deepEqual(history._series(item,"cost"),{average:99});
    assert.deepEqual(history._series(item,"energy"),{primary:10});
  }
});

test("meter opens explicitly and separates raw, estimated and revoked entries", () => {
  for (const language of ["sv","en"]) {
    const card = dashboard({meter:{source:"sensor.meter",raw_kwh:15,calibrated_kwh:14,offset_kwh:-1,
      calibrations:[{index:1,timestamp:"2026-12-03T14:00:00Z",raw_kwh:"15",reference_kwh:"14",offset_kwh:"-1"}],
      corrections:[{id:"id",revision:1,active:false,input:{energy_kwh:"1"},reason:"<x>",kwh:"1"}]},
      manual_energy:{corrected_kwh:12,added_kwh:1}}, "2026-12", language);
    assert.match(html(card), /data-section="meter" aria-expanded="false"/);
    click(card,"meter");
    assert.match(html(card),language==="sv"?/Återkallad/:/Revoked/);
    assert.match(html(card),language==="sv"?/Spärrad/:/Blocked/);
    assert.match(html(card), /&lt;x&gt;/);
    assert.doesNotMatch(html(card), /NaN|undefined|<x>/);
    click(card,"meter");
    assert.doesNotMatch(html(card), /&lt;x&gt;/);
  }
});

test("meter warnings and fixed precision in both languages", () => {
  for (const language of ["sv","en"]) {
    for (const [state,sv,en] of [["both","Kontrollera mätaren · Lågt batteri","Check meter · Low battery"],
        ["unknown","Okänd","Unknown"],["stale","Inaktuell","Stale"]]) {
      const card = dashboard({meter:{source:"sensor.meter",raw_kwh:21,diagnostics:{state}}}, "2026-12", language);
      click(card,"meter");
      assert.ok(html(card).includes(language==="sv"?sv:en));
      assert.match(html(card), /21[.,]00 kWh/);
    }
  }
});

test("shadow comparison and battery warnings preserve correction id in tooltip", () => {
  for (const language of ["sv","en"]) {
    const id = "b".repeat(32);
    const card = dashboard({meter:{source:"sensor.meter",diagnostics:{state:"both",low_battery:true},
      continuous:{status:"tracking",kwh:11.5,deviation:0,increments:3,jumps:0},
      corrections:[{id,revision:1,active:true,input:{average_w:4},kwh:1,reason:"test"}]}}, "2026-12", language);
    click(card,"meter");
    const result = html(card);
    assert.ok(result.includes('title="' + id + '"'));
    assert.ok(!result.replace(/<[^>]+>/g,"").includes(id));
    assert.match(result,/11[.,]50 kWh/);
    assert.match(result,/health alarm/);
    assert.match(result, language==="sv"?/Batteri.*Skuggdrift/:/Battery.*Shadow mode/);
  }
});
