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
