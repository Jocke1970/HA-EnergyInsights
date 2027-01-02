// Run locally in the signed-in HA frontend console. No writes or token export.
(async () => {
  const source = "sensor.example_meter";
  const hass = document.querySelector("home-assistant").hass;
  if (!hass.states[source]) throw Error("Set source to the current raw meter");
  const read = async (type, options = {}) => {
    try { return await hass.callWS({type, ...options}); }
    catch { console.warn(type, "not verified"); return null; }
  };
  const related = await read("search/related", {item_type: "entity", item_id: source,
    include_disabled_entities: true});
  const energy = await read("energy/get_prefs");
  const stats = await read("recorder/list_statistic_ids");
  const matches = [];
  function scan(item, path) {
    if (item && typeof item === "object") {
      for (const [k,v] of Object.entries(item)) scan(v, path + "." + k);
    } else if (typeof item === "string" && item.includes(source)) matches.push(path);
  }
  scan(energy, "energy");
  for (const [id,state] of Object.entries(hass.states)) scan(state.attributes, id);
  console.log({related, matches, energyChecked: energy !== null,
    recorder: stats?.filter(row => row.statistic_id === source) ?? null});
})();
