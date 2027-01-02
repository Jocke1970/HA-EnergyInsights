# Mätbortfall, synkronisering och diagnostik

## Tillåten återställning i b4

Fysisk synkronisering är spärrad. B4 innehåller ingen Zigbee-skrivning, ingen automatisk nollställning och inget beroende av ZHA Toolkit. Direkt synkronisering ingår inte i åtgärderna nedan. Installera endast en separat godkänd HACS-beta. Behåll den aktiva mjukvarukalibreringen.

1. Kontrollera pulsgivarens placering, att råmätaren ökar igen och att ökningen följer den fysiska mätaren. Kontrollera att enheten inte senare har rapporterat ikapp bortfallet. En lucka i Recorder kan redan vara täckt av en kumulativ differens. Kontrollera befintliga poster, automatisk återställning och mätarbyten.
2. Öppna **Elmätare & kalibrering**. Kontrollera källan och kalibreringarnas nummer, tid, råvärde och referens. Differensen mellan två offsetar kan innehålla avläsningsfel. Bekräfta bara den missade energin som inte redan ingår i andra underlag.
3. I **Utvecklarverktyg → Åtgärder**, kör följande med egna värden. Exemplet är syntetiskt.

```yaml
action: energy_insights.preview_energy_correction
data:
  start: "2026-12-05 13:15"
  end: "2026-12-05 15:15"
  energy_kwh: "1.50"
  reason: "Pulsgivare lossnade"
  comment: "Givaren återmonterad och kontrollerad"
```

Använd exakt ett inmatningssätt. Ersätt vid behov `energy_kwh` med `average_w: "750"` eller med **både** `offset_pair: "2"` och `confirm_offset: true`. I sista fallet dras offset för kalibrering 1 från offset för kalibrering 2. Ange numret på den senare posten för andra par. Båda måste vara referensavläsningar i följd på samma källa. Nollställning, negativ eller utebliven ökning och återanvändning av ett aktivt par spärras. Ange decimalpunkt.

4. Läs svaret. Kontrollera `proposal`, `previous`, total energi och `daily_kwh`. Fördelningen är uppskattad per förfluten sekund. Tid anges i HA:s lokala tidszon, från och med start till men exklusive slut, inom konfigurerad historik och fram till nu. Vid dubbel timme krävs lokal ISO-tid med rätt offset, exempelvis `2027-10-31T02:10:00+02:00`. En obefintlig timme avvisas. Kostnad beräknas vid CE:s uppdatering efter godkännande.
5. Bekräfta endast rätt förslag i samma administratörskontext. En ny förhandsgranskning ersätter den gamla. Koden är giltig en gång i tio minuter och försvinner vid omstart. Avbryt genom att låta den förfalla.

```yaml
action: energy_insights.confirm_energy_correction
data:
  token: "ersätt med koden från svaret"
```

6. Granska den valda månaden och året. Kontrollera tillägget en gång, CE:s tidsgräns, råvärden, kostnader och historik efter omstart. Vid osäkerhet efter avbrott, läs den senaste revisionen innan du försöker igen. Behåll legacy-skrivarna avstängda.

För att rätta en post, skicka samma förhandsgranskning med `correction_id` från kortet och samtliga nya uppgifter. För återkallelse, skicka endast `correction_id` och `revoke: true`. Granska och bekräfta även dessa ändringar. Senaste aktiva revision per ID och källa gäller. Angränsande intervall tillåts. Överlapp spärras. Kommentar sparas i HA Store och visas i förhandsgranskningen. Orsak, tidsintervall och kalibreringsvärden syns för användare med läsrättighet till statistikentiteten. Undvik personuppgifter.

## Varför fysisk synkronisering är spärrad

Granskning av [HA_Garaget/dev vid 6ea0fc8](https://github.com/Jocke1970/HA_Garaget/tree/6ea0fc88cb87eb9464112976acdbd69ebdbe2005/homeassistant) gjordes skrivskyddat.

- `templates/energy.yaml` läser råmätaren och senaste energivärdet. Båda legacy-mallarna kan prissätta en positiv teknisk ändring under 100 kWh vid aktuell prisnivå. En prisändring kan också trigga beräkningen. Att bara stoppa arkivskrivaren skyddar inte mallarna.
- `utility_meter.yaml` ackumulerar dygn, månad och år från samma råmätare och kostnader från mallarna. Mätarna följer differenser. En senare nedjustering behöver inte återställa samma belopp eller period.
- `configuration.yaml` väljer `gui_recorder.yaml` med 14 dagars gallring av korttidsdata. Recorder, energipanelen och CE kan observera samma räknarhopp. En pausad insamling förhindrar inte en differens mellan sista gamla och första nya värdet.
- `packages/energy_monthly_archive.yaml` läser utility-värden, mätarställningar och effekt. Python använder Recorder och stämmer av mot utility-värden. Gemensamt fel kan passera jämförelsen om båda kedjorna har fått samma hopp.

### Två steg för en framtida separat godkänd lösning

**1. Förhandsgranskning och spärr.** Säkerhetskopiera HA, Store, CSV och statistik. Identifiera rätt enhet och kontrollera färska samtidiga avläsningar, enhet, upplösning, befintlig mjukvaruoffset, tidigare korrigerings-ID:n, sista räknarvärde och samtliga beroenden ovan. Särredovisa äldre avvikelse, separat bekräftad förlust och tekniskt räknarhopp. Den tekniska ändringen ger noll förbrukning. Kräv en testad kontinuerlig mätserie för alla konsumenter, möjlighet att kvittera exakt ett hopp, skydd mot samtidiga uppdateringar och en beständig journal för avbrott. Dessa förutsättningar saknas i nuvarande externa kedja. Stanna här.

**2. Kvittens först efter verifiering.** En framtida implementation behöver ett unikt operations-ID, kvittens på den faktiskt utförda åtgärden och en ny oberoende avläsning utan cache. Kontrollera räknare, skala, tid, pulser under åtgärden och nästa normala ökning. Verifiera att ingen extra energi eller kostnad har uppstått i någon konsument. Först därefter får en journalförd nollställning av mjukvaruoffseten göras en gång. Bevara samtliga kalibreringar och separata energikorrigeringar. Vid avbrott, timeout eller avvikelse behåll offset, stoppa omförsök och spärra berört bokslut för avstämning. Verkställ aldrig en andra fysisk ändring enbart för att kvittens saknas.

Om ett externt räknarhopp redan skett, stäng av Python-arkivet med `energy_insights.disable_archive` före nästa bokslut. Låt även legacy förbli avstängt. B4 kan inte identifiera ett odokumenterat hopp säkert. Ett framtida bokslut behöver jämföra observerad ändring minus verifierade tekniska hopp med normaliserad historik och oberoende legacy-belopp. Utan avstämning ska månaden förbli blockerad. Befintligt CSV-format saknar fält för tekniska hopp.

### ZHEMI101 och diagnostik

Installationsuppgifter från användaren avser endpoint 2, Metering 0x0702, standardräknare 0x0000, standardmultiplikator 0x0301 = 1 och divisor 0x0302 = 1000. Tillverkarspecifikt CurrentSummation 0x0301, UInt48, tillverkarkod 0x1015, har ett annat namnrum än standardmultiplikatorn. [Manualsidan](https://www.manualslib.com/manual/2343264/Develco-Zhemi-101.html?page=12) svarade HTTP 403 vid granskningen. En relaterad quirk i zha-quirks 2.5.1 för EMIZB-141 styrker särskiljningen men verifierar inte denna enhet. Använd inte en annan modells quirk som skrivinstruktion.

HA 2026.12.2 med zha 2.5.2 innehåller statusläsning och rapportkonfiguration i `zha/application/platforms/sensor/__init__.py`. `DeviceStatusElectric` i `sensor/const.py` tolkar bit 0 som CHECK_METER och bit 1 som LOW_BATTERY. HA:s ZHA-sensor tillåter attributet `status`. Inga dedikerade binärsensorer för dessa två Metering-bitar hittades i den granskade standardplattformen. Kontrollera faktisk enhet, inaktiverade entiteter, enhetstyp och status på båda mätsensorerna i HA. En annan quirk kan ändra vad som visas.

Förslag för separat godkännande i HA_Garaget och Device Maintenance:

- Återanvänd verifierad ZHA-rapportering i första hand. Visa två diagnostiska problemflaggor. Kontrollera varje bit separat, även vid kombinerade larm. Kräv känd färskhet för friskstatus. En ändrad energimätning bevisar inte att status nyss lästes.
- Om rapportering saknas, använd en separat, begränsad [ZHA Toolkit attr_read](https://github.com/mdeweerd/zha-toolkit/blob/1e764c55d97de92c1f61ec1bae4241111630067f/custom_components/zha_toolkit/services.yaml#L466) för standardattribut 0x0200. Förslagsvis manuell kontroll eller högst en gång per dygn när enheten är vaken, utan cache. Spara tidsstämpel endast efter lyckad färsk läsning. Undvik täta omförsök.
- Visa okänt vid timeout, ogiltig enhetstyp eller uteblivet svar och inaktuellt efter den avtalade giltighetstiden. Det rapporterade cachevärdet 0 med `use_cache: true` bekräftar inte aktuell felfri status. Ingen batteriprocent kan härledas ur bitarna.

## B5 — driftläge och beroenden

B4 är nu verifierad efter omstart. Den befintliga återställningen är redan aktiv. Registrera den inte igen. Behåll mjukvaruoffseten. En fysisk justering är fortfarande spärrad. [Tillverkarens PDF via forumet](https://forum.iobroker.net/assets/uploads/files/1650042854600-external-meter-interface-zhemi-101-develco.pdf#page=12) gav HTTP 403. Tillverkarens bitdefinitioner, skrivbehörighet, attribut, skala och aktuell firmware måste bekräftas oberoende innan ett enhetstest ens planeras. Ingen skrivkod ingår.

### Frivillig diagnostik

Administratören kan rapportera en separat verifierad direktavläsning av elektrisk Metering 0x0200. Åtgärden läser inte enheten. Använd aldrig cache, råmätarens uppdateringstid eller ett antaget nollvärde. Ersätt exempelvärdena med verklig källa, heltalsbyte och tidsstämplad observation med tidszon. Rapportera endast efter lyckad läsning.

```yaml
action: energy_insights.report_meter_status
data:
  source: sensor.example_meter
  status: 3
  observed_at: "2027-01-03T08:07:06+01:00"
  uncached: true
```

B5 kräver rätt källa, högst fem minuters ålder och nyare tid än senast sparat. Tiden gäller observationen, inte när åtgärden körs. Vid avvisad rapport behålls föregående observation med sin ursprungliga tid. Efter 24 timmar visas den som inaktuell. Tidsgränserna är valda för manuell eller gles rapportering. Inga Zigbee-anrop krävs av integrationen.

ZHA 2.5.2 DeviceStatusElectric anger 0 utan larm, 1 mätarkontroll, 2 lågt batteri och 3 båda. Andra bitar ensamma ger okänd status. Hela byten finns kvar för granskning. För Device Maintenance kan separata problemsensorer senare läsa `meter.diagnostics.check_meter` och `low_battery` från statistikentiteten. Kräv tillgänglig entitet, färsk `observed_at` och uttryckligt booleskt värde. Null betyder okänt. Ingen batteriprocent eller extern sensor skapas av b5.

### Kontinuitetsmodell och återstående arbete

1. Skrivskyddad kontroll av samma HA_Garaget-revision som ovan bekräftar även att periodväljaren läser råstatistik och kostnadsserier. Beräkningen av oidentifierad effekt använder momentan effekt. Inventera liveinställningarna i energipanelen, externa exportörer, automationer och statistik-ID separat. De kan inte fastställas från repositoryt ensamt.
2. Förbered en separat kontinuerlig energikälla i skuggdrift. Efter ett verifierat hopp är kontinuerlig ställning lika med råställning minus summan av signerade tekniska hopp fram till den tidpunkten. Tidigare energi förblir oförändrad. Korrigeringshistoriken tillämpas separat en gång. Flytta efter separat godkännande Recorder-statistikkonsumenter, energipanel, Utility Meters, båda legacy-mallarna, periodväljaren, CE och arkiv till samma avstämda serie med dokumenterad brytpunkt. Kontrollera även att råkanalens egen långtidsstatistik inte bokför hoppet. Utan säker isolering före ändringen kvarstår spärren.
3. `meter_sync.py` är en isolerad modell för syntetiska tester. Förhandsgranskning och administratörsbekräftelse använder samma identitet och en ny oförändrad avläsning inom två minuter. Modellen kräver högst 30 sekunder gamla observationer. Arkivets lås och verifierade Store-skrivning bevarar operations-ID och osäker fas före tänkbar extern åtgärd. Vid avbrott eller timeout får ingen automatisk upprepning ske. Kräv separat direktavläsning av målet och därefter ett oberoende bekräftat normalt pulsinkrement. Oklara pulser under övergången kräver manuell avstämning.
4. Före drift krävs en betrodd adapter som verifierar identitet, färskhet, samtidighet, kvittens och oberoende pulser mot hårdvara. Testa strömavbrott och omstart i isolerad miljö. Kontrollera positiva och negativa hopp över dygns- och månadsskiften i varje konsument. Ingen aktiv serie växlas i b5. Ingen tjänst kan starta modellen, återställa offset via synkronisering eller häva arkivspärren. En framtida frigivning kräver separat verifierad avstämning av samtliga konsumenter.

<a id="b6"></a>

## B6 – kontinuerlig energi i skuggdrift

Ingen konsument flyttas i b6. Ändra inte den fysiska mätaren, befintlig kalibrering eller registrerad återställning.

### Läs jämförelsen

Första giltiga, icke återställda råvärdet efter aktivering och tillgänglig arkivjournal är startpunkten. Ingen historik skapas bakåt. Kontinuerlig ställning är råvärde minus summan av verifierade signerade tekniska justeringar enligt b5-modellen. Ingen fysisk åtgärd finns i b6. Offset och manuell energi ingår aldrig.

I statistikentitetens `meter.continuous` finns starttid, senaste gemensamma bryttid för accepterad ändring, båda differenserna från start, avvikelse (kontinuerlig minus rå), antal observerade positiva steg, spärrat hopp och `resumed` för inläst Store. Tider lagras i UTC. Vid paus avser differenserna senaste accepterade bryttid. Kontrollera även att källan är densamma. Saknat, återställt eller otillgängligt råvärde ger unavailable. En osäker journal pausar jämförelsen.

En negativ kvarvarande differens eller mer än 1 kWh i ett steg spärrar serien för granskning. Detta är en konservativ observationsgräns, ingen verifierad kapacitetsgräns. Även legitim energi efter längre avbrott kan ge spärr. Mindre positiva tekniska steg kan inte säkert skiljas från förbrukning. Ingen automatisk återställning, ombasering eller korrigering görs. Vid spärr jämför tid, rådata och oberoende mätning. Spara diagnostiken och utred innan en ny brytpunkt godkänns. Redigera aldrig Store eller Recorder manuellt.

Den separata HA Store-filen sparas atomiskt. Normala steg samlas under högst 60 sekunder, start, verifierad journaländring och misstänkt hopp schemaläggs efter en sekund. Vid ordnad nedstängning sparas väntande data. Vid plötsligt strömavbrott kan osparade händelser förloras och senare steg slås ihop. Skuggserien har därför ingen `total_increasing` i b6. Använd den inte i energipanelen. Inga nya återkommande Recorder-frågor görs. En aktiv sensor kan ge en ny Recorder-rad per ändrat värde. Mät databasstorlek, svarstid, CPU och lagringsaktivitet över jämförbara dygn.

### Valfri automatisk hälsokontroll

1. Prioritera befintlig ZHA-rapportering bara när enhet, elektrisk mätartyp, byte och tid för den faktiska statusrapporten kan styrkas. Ett cachat attribut eller ändrad råenergi räcker inte. Den manuella åtgärden i b5 fungerar fortsatt.
2. Om sådan rapportering saknas och ZHA Toolkit redan finns, skapa en separat automation från [YAML-exemplet](../examples/meter_health.yaml) i HA:s editor. Ersätt både råsensorn och IEEE-platshållaren lokalt. Kontrollera kopplingen före aktivering. Kör först en manuell kontroll och granska spåret. Inget installeras automatiskt.
3. Exemplet gör ett försök per dag på endpoint 2, kluster 1794 (0x0702), attribut 512 (0x0200), utan cache. Tidpunkten tas vid mottaget svar. [Toolkit-koden](https://github.com/mdeweerd/zha-toolkit/blob/1e764c55d97de92c1f61ec1bae4241111630067f/custom_components/zha_toolkit/zcl_attr.py#L412) skriver `result_read` som ett par med värden och fel. [Servicehanteraren](https://github.com/mdeweerd/zha-toolkit/blob/1e764c55d97de92c1f61ec1bae4241111630067f/custom_components/zha_toolkit/__init__.py#L935) returnerar händelsedata. Kontrollera success, IEEE, tomma fel och exakt ett heltalsbyte via 512 eller strängnyckeln "512". Timeout eller avvikande svar lämnar föregående observation orörd. Schemat och åtgärderna testades i HA 2026.12.2 med simulerade svar. Den installerade Toolkit-versionen och radion återstår att kontrollera.
4. Aktivera önskade diagnostikentiteter under Energy Insights. Båda är avstängda från början. Vid inga data eller efter 24 timmar blir de otillgängliga. Ett dygnsskifte med sommartid eller försenad läsning kan ge tillfällig inaktualitet. Behandla aldrig unavailable som off.
5. [Device Maintenance](https://github.com/Jocke1970/device_maintenance/blob/d9f6b25e3322f04ff1df4487b06d40fd0c61c43a/custom_components/device_maintenance/config_flow.py#L166) tillåter valfri länkad entitet. Välj en aktiverad varningssensor för koppling till Energy Insights-enheten. Det ger ingen inbyggd larmtolkning. Batterifältet kräver numerisk procent från sensor, så använd inte det fältet. Hantera on och unavailable separat via HA eller visa sensorerna på panelen. Ingen ändring behövs för själva länkningen. Kontrollera installerad version i drift.

### Skrivskyddad inventering och framtida migrering

Granska [inventeringsskriptet](../examples/inspect_meter.js), byt exempel-ID lokalt och kör det i webbkonsolen på den egna inloggade HA-sidan. Det läser relationer, energipreferenser, statistik-ID och attribut i öppet HA-gränssnitt. Saknade rättigheter eller kommandon innebär ej verifierat. Resultatet kan innehålla privata ID och ska stanna lokalt. Upprepa för härledda kostnads- och utility-entiteter. Kontrollera även dashboards, dynamiska mallar, YAML, konfigurationsposter, MQTT, exporter och externa system. Frånvaro av träffar bevisar inte att en konsument saknas.

Följande är villkor för en separat framtida migrering. Ta verifierad säkerhetskopia och spara gemensam bryttid, basvärden, käll-ID och senaste statistiksumma per konsument. Prova först i isolerad kopia och återställ vid avvikelse.

| Konsument | Övergång och kontroll |
|---|---|
| Recorder och långtidsstatistik | Behåll råmätarens historiska ID och summeringar. Validera först skuggseriens monotonicitet, omstart och statistikklass under ett eget ID. Innan fysisk justering måste råkanalens fortsatta statistikinsamling isoleras permanent eller skyddas före publicering i HA. Verifiera i test att varken tillstånd, korttidsstatistik eller långtidsstatistik bokför hoppet. Återanslutning under gammalt ID efter tillfällig paus kan skapa samma falska differens. Ingen databasredigering. |
| Energipanel | Bevara gamla perioder. Testa om installationen kan visa avgränsade, icke överlappande serier med bryttid. Om historik försvinner eller skuggperioden dubbelräknas krävs separat ny statistikserie från övergångstid eller fortsatt spärr. |
| Utility Meters | Starta parallella mätare med dokumenterad bas vid naturlig periodgräns. Kontrollera dygn, månad, år, reset och last_period innan byte. Behåll gamla mätare för historik. |
| Legacy brutto och netto | Frys senaste råbas vid brytpunkten. Initiera ny jämförelsebas från kontinuerlig källa utan kostnadsdelta. Bevara ackumulerade belopp och kontrollera första puls mot aktuell tariff. Ingen avveckling. |
| Periodväljare | Läs gamla intervall från gammal källa och nya från ny källa. Dela korsande perioder vid bryttiden och summera differenser utan gemensam puls två gånger. |
| CE | Versionshantera källbytet, dela intervall vid gränsen och kontrollera energi före manuellt tillägg. Lås historiska revisioner och jämför priser, efterfrågan, avtal och återställningar. |
| Arkiv | Slutför föregående period, spara CSV och kompletteringar. Verifiera utility och legacy oberoende. Separera visad fysisk ställning från kontinuerlig differens. Inget nytt bokslut vid oklar avstämning. |
| Externa integrationer | Inventera ägare och prenumerationer. Byt exportens källa och bas en gång. Stoppa dubbla flöden och kontrollera mottagarens första differens och historik. |

Behåll spärren `external_consumers` tills varje led, inklusive råmätarens egna statistik, har verifierats. Ett byte i EnergyInsights ensamt skyddar inte Recorder.
