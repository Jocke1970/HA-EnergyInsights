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
