# Månadsarkiv på Raspberry Pi med Home Assistant OS

**Har Python redan tagit över ska legacy förbli avstängd. Hoppa över migreringsstegen.** Installera aldrig dev i HA. Arkivet är ett separat tillval. B5 startar ingen migrering automatiskt. Ingen ny YAML eller shell-fil behövs i HA_Garaget för att använda åtgärderna. Python-koden och kortet ligger kvar i `/config/custom_components/energy_insights/`. Arkivdata, säkerhetskopior och HA Store ligger utanför HACS.

## 1. Inventera beroenden

Granskningen gäller [HA_Garaget/dev vid 6ea0fc8](https://github.com/Jocke1970/HA_Garaget/tree/6ea0fc88cb87eb9464112976acdbd69ebdbe2005). `homeassistant/` i repot motsvarar normalt `/config/`. Bekräfta alltid sökvägar, lokala ändringar och entitets-ID:n i live-HA. Ge inte Git-synk eller återläsning av en gammal konfiguration möjlighet att ersätta någon CSV-fil.

### Behåll i drift

| Sökväg | Beroenden och beslut |
|---|---|
| `/config/configuration.yaml`, `/config/homeassistant.yaml` | Laddar templates, utility meters och paket via katalog. Recorder använder `/config/gui_recorder.yaml`. `/config/recorder.yaml` är bortkommenterad i den granskade versionen. Kontrollera live innan felsökning av statistik. |
| `/config/templates/energy.yaml` | Båda kumulativa kostnaderna behövs för arkivet och den befintliga kostnadsvisningen. Även mallar för månadsmedelpris används i den sparade Lovelace-konfigurationen. Behåll hela filen. |
| `/config/utility_meter.yaml` | Develco ger `hushallsel_idag`, `hushallsel_manad` och `hushallsel_ar`. Kostnadskällorna ger `elkostnad_manad_brutto`, `elkostnad_manad_netto`, `elkostnad_dag_netto` och `elkostnad_ar_netto`. Kostnadsmätarna har `net_consumption: true`. Visa även negativa ändringar. Behåll alla sju. |
| `/config/packages/energy_untracked.yaml` | Separat analys. `sensor.sparad_effekt` summerar kända enheters effekt. `sensor.osparad_effekt` är max av noll och Develcos momentana effekt minus spårad effekt. Integrationssensorn `untracked_energy_kwh` summerar med vänsterrektanglar i kWh. Delad effektkälla, ingen inmatning i kortet, CE eller CSV. Ingen pooljustering. |
| `/config/automations.yaml`, `/config/templates/powersaver.yaml` | Andra konsumenter av Nord Pool. Arkivbytet ger ingen grund för avveckling. |
| `/config/.storage/lovelace.lovelace`, `/config/.storage/lovelace.garage_2_0` om dessa finns live | Exporterna under `homeassistant/lovelace_storage/` visar andra konsumenter av priser, energi, kostnader och medelpris. Kontrollera via HA:s dashboardredigerare. Ändra aldrig Store-filer för hand. |

Behåll `sensor.develco_zhemi101_summering_av_leverans`, `sensor.develco_zhemi101_momentan_efterfragan`, båda Nord Pool-källorna och alla externa kostnadssensorer. Kontrollera att Recorder har timstatistik med rätt enheter och att den finns kvar efter omstart.

### Ersatt i kortet, möjlig avveckling först efter kontroll

| Sökväg | Villkor |
|---|---|
| `/config/packages/energy_period_selector.yaml` | Python ersätter periodlistan och Recorder-beräkningarna. Kontrollera alla referenser till `input_select.el_statistik_period`, automationen med id `elstatistik_uppdatera_periodlista` och `sensor.el_statistik_vald_period`. Kortet använder `select.energy_insights_period` och `sensor.energy_insights_statistik` med kompatibilitet för `select.period` och `sensor.statistik`. |
| `/config/packages/energy_monthly_archive.yaml` | Efter godkänt månadsbyte. Kontrollera först användning av `input_text.el_manadsarkiv_senast_sparad`, händelsen `el_manadsarkiv_snapshot`, `sensor.el_senaste_avslutade_manad` och `sensor.el_toppeffekt_manadsarkiv`. Python skriver CSV och diagnostik. Den gamla händelsen och texthjälparen uppdateras inte av Python. Om någon läser dem behövs en separat övergång före bytet. Utan toppsensorn får man normalt timprecision. |
| `/config/scripts/el_manadsarkiv_append.sh` | Den äldre varianten skriver till `/config/el_manadsarkiv.csv`. Kontrollera alla anrop via `shell_command`, manuella skript och externa jobb innan eventuell avveckling. |
| `/config/energy_insights/el_manadsarkiv_append.sh` | Varianten i dev-paketet skriver till den nya platsen. Båda shell-varianterna kan ersätta en redan verifierad månadsrad. Aktivera aldrig dessa parallellt med Python. |
| `/config/energy_insights/migrate_el_manadsarkiv.sh` | Den förberedda engångsflytten skapar backup i roten och tar bort källan när filerna är identiska. Använd enbart Python-åtgärden i den här guiden. Kopiera inga förberedda hjälpskript eller CSV-filer från GitHub. |

**Okända beroenden.** Kontrollera lokala dashboards, externa jobb, övriga konsumenter av månads- och årsrekord samt `estimerad_el_idag`, som läser `sensor.el_forbrukning_idag`. Behåll dem tills varje konsument är identifierad. Dokumenten `docs/energy-insights-migration.md` och `homeassistant/energy_insights/README.md` i HA_Garaget beskriver en tidigare plan. YAML-paketet läser fortfarande månadsvisa prisrekord från mallar trots uppgiften om direkt Nord Pool-medelpris i migreringsdokumentet.

### Vad kostnaderna innehåller

Båda mallarna i `energy.yaml` triggas av energi- och prisändringar. Vid giltig mätarställning, föregående mätvärde och pris samt `0 < ΔkWh < 100` blir resultatet `round(föregående kostnad + ΔkWh × aktuellt pris, 6)`. Annars ligger kostnaden kvar. `last_energy` uppdateras när aktuell energi och pris är numeriska. Ett stort mätarhopp kan därför falla bort. En lucka i priset kan göra att energi prissätts först med nästa giltiga pris.

| Kumulativ sensor | Priskälla | Månadsvisning |
|---|---|---|
| `sensor.elkostnad_total_netto` | `sensor.nordpool_kwh_se3_sek_2_10_025` | `sensor.elkostnad_denna_manad_netto` |
| `sensor.elkostnad_total_brutto` | `sensor.nordpool_kwh_se3_sek_3_10_025` | `sensor.elkostnad_denna_manad` |

Kommentarerna beskriver netto exklusive skatt och moms och brutto inklusive båda. Ingen av mallarna lägger själv på moms, skatt, påslag, rabatt, nätöverföring, fasta avgifter eller andelar. Verifiera Nord Pool-inställningarna för enhet, moms och tilläggskostnader lokalt och jämför mot faktura innan innehållet betraktas som ekonomiskt fastställt. Månadsmedelpriset är respektive kostnad delad med positiv förbrukning från `sensor.hushallsel_denna_manad`. B5 blandar aldrig in CE-belopp. CE behåller sin befintliga historik i HA Store. En framtida CE-export kräver ett eget versionshanterat format.

Kortets historik hämtas från backend. Fungerande grafer verifierar därför inte CSV-skrivningen.

## 2. Förkontroll och säkerhetskopiering

1. Använd ett underhållsfönster långt från månadsskiftet. Kontrollera tidszon, historikstart, ledigt utrymme och Core-logg. Kontrollera alla konsumenter av rotfilen. Efter övergång kommer den att vara en fryst återställningskopia.
2. Skapa en fullständig säkerhetskopia under **Inställningar → System → Säkerhetskopior** inklusive Home Assistant, konfiguration och Store. Ladda ned kopian och förvara återställningsnyckeln säkert utanför Pi:n. Säkerställ att originalfilen ingår. Spara också en separat kopia av livefilen utanför Pi:n. Dela inga fakturor, användardata eller hemligheter i Git.
3. I Terminal & SSH ska `/config` motsvara HA:s aktiva konfigurationskatalog. Följande kontroller är skrivskyddade. Granska resultatet lokalt.

```sh
cd /config || exit 1
ha core check
df -h /config
ls -ld el_manadsarkiv.csv energy_insights energy_insights/el_manadsarkiv.csv energy_insights/backups
grep -rnE 'el_manadsarkiv|energy_monthly_archive|energy_period_selector|elkostnad_|hushallsel_denna_manad' --include='*.yaml' --include='*.sh' . 2>/dev/null
```

En saknad målkatalog är normal före första migreringen. Kontrollera även gränssnittets automationer, skript, spårningar och dashboards. Om terminalens grep saknar stöd för filfilter, använd sök i Studio Code Server. Dokumentera exakt CSV-rubrik, kolumnordning, enheter, teckenkodning, radslut, decimaler, första och sista månad samt eventuella luckor och dubletter. Stoppa om en aktiv läsare är bunden till rotfilen och ännu inte har en övergångsplan.

## 3. Stoppa den gamla skrivaren

1. När en godkänd HACS-beta med arkiveringen finns, installera den via HACS och starta om Core. Kontrollera att `archive.enabled` är falskt. Installera aldrig dev i HA.
2. Stäng av **El månadsarkiv - automatiskt bokslut** (YAML-id `el_manadsarkiv_automatisk`, normalt 00.15 och efter HA-start med en minuts fördröjning) i **Inställningar → Automationer och scener**. Stoppa pågående körningar. Spärra andra startvägar och invänta att även redan startade shell-processer är klara. Kontrollera att avstängningen består vid omstart, särskilt vid `initial_state`. Bekräfta i **Utvecklarverktyg → Tillstånd** att tillståndet är `off` och `current` är 0. Kontrollera även att `script.el_manadsarkiv_spara_foregaende_manad` är avstängt och att `shell_command.el_manadsarkiv_append` inte körs. Starta ingen av dem manuellt.
3. Kontrollera båda filerna igen. Upprepa efter väntetid. Spara hash och antal rader lokalt. En fil kan sakna avslutande radbrytning, så använd antal poster och månadsnycklar vid jämförelse.

```sh
cd /config || exit 1
for f in el_manadsarkiv.csv energy_insights/el_manadsarkiv.csv
do
  if [ -f "$f" ]
  then
    sha256sum "$f"
    awk -F';' 'NR>1 {print $1, NF; if (NF!=19 || seen[$1]++) bad=1} END {print NR-1, "månader"; exit bad}' "$f" || exit 1
    head -n 1 "$f"
  fi
done
```

Fortsätt bara om skrivarna är stoppade och filerna stabila. Python låser katalogen för andra samverkande processer. Det låset stoppar inte ett fristående shell-skript som ignorerar låset.

## 4. Migrera och verifiera före aktivering

Välj administratörsåtgärden `energy_insights.migrate_archive` under **Utvecklarverktyg → Åtgärder**. Välj den verkliga avstängda automationen i `legacy_automation` och bekräfta `confirm_stopped`. Ange `retired` endast om den äldre skrivaren är permanent avvecklad och fältet för automationen är tomt. Kör åtgärden. Migreringen lämnar Python-skrivaren avstängd.

Ange ingen egen kolumnmappning. Båda arkivskripten och båda filkopiorna i repot har följande rubrik. Livefilen styr alltid historiken.

```text
month;energy_kwh;cost_gross_sek;cost_net_sek;avg_price_gross_sek_kwh;avg_price_net_sek_kwh;avg_kwh_day;max_day_kwh;max_day_date;min_day_kwh;min_day_date;peak_power_kw;peak_power_time;min_net_price_sek_kwh;min_net_price_hour;max_net_price_sek_kwh;max_net_price_hour;meter_start_kwh;meter_end_kwh
```

UTF-8 med eller utan BOM, punkt som decimaltecken, semikolon och konsekventa LF eller CRLF stöds. Gränsen är 16 MiB. Okänd rubrik, dubbletter, ogiltiga värden eller fel antal kolumner stoppar migreringen. Prisrekord får vara tomma. Historiska nollpriser med tom tid lämnas orörda. I båda Git-kopiorna har september en dygnsnotering på första oktober. `historical_boundary_months` markerar sådana äldre gränsdatum. Jämför med live-HA utan att ändra filen. Python avvisar gränsfelet för nya rader.

- Endast källan finns. Åtgärden verifierar innehållet, skapar `/config/energy_insights/backups/el_manadsarkiv-<sha256>.csv`, kontrollerar källan igen och publicerar en byteidentisk kopia i `/config/energy_insights/el_manadsarkiv.csv`. Originalet finns kvar.
- Båda finns. Före första övertagandet måste de vara identiska. Vid skillnad, behåll båda, identifiera senaste verifierade livehistorik för varje månad och utred manuellt.
- Endast målet finns. Bekräfta först att det verkligen är det tidigare migrerade livearkivet. Även det valideras och säkerhetskopieras. Saknas båda avbryts migreringen.
- Efter avbrott, kontrollera båda filerna igen och upprepa samma åtgärd med skrivarna avstängda. Inga befintliga rader ersätts. En avvikande säkerhetskopia eller extern filändring stoppar processen.

Verifiera före aktivering med följande kommandon. Kontrollera att varje kommando lyckas och jämför med hashvärdet från steg 3.

```sh
cd /config || exit 1
target=energy_insights/el_manadsarkiv.csv
sha256sum "$target"
digest=$(sha256sum "$target" | awk '{print $1}')
cmp "$target" "energy_insights/backups/el_manadsarkiv-$digest.csv"
if [ -f el_manadsarkiv.csv ]
then
  cmp el_manadsarkiv.csv "$target"
fi
```

Kontrollera `archive.migration` = `verified`, `enabled` = falskt, `month_count` och `last_month` på `sensor.energy_insights_statistik`. Jämför antalet unika månader och kontrollera att första, sista och tidigare verifierade kostnadsrader finns kvar.

## 5. Aktivera, starta om och följ upp

1. Kontrollera att alla saknade avslutade månader från konfigurerad historikstart ska fyllas i. Granska Recorder-enheter, tidszon och statistik mot de gamla beräkningarna innan Python får skriva. Kör `energy_insights.enable_archive` med samma stoppbekräftelse och automation. Nya rader kan tillkomma vid nästa uppdatering.
2. Kör `ha core check` och fortsätt endast vid godkänt resultat. Starta om med `ha core restart`. Kontrollera åter att den gamla automationen är avstängd, att arkivering är aktiverad och att inga fel syns i Core-loggen. Vänta in en ordinarie uppdatering, normalt inom 15 minuter. Om automationen var otillgänglig vid uppstart kontrolleras den på nytt.
3. Kontrollera attributet `archive` i Utvecklarverktyg. `status` visar disabled, pending, active, incomplete eller error. `last_month` är senaste månad i filen. `last_success` är tidpunkten för senaste lyckade Python-tillägg och kan vara tom efter kopiering. `pending_months`, `incomplete` (högst fem exempel) och `error` visar återstående arbete. `last_write` visar senaste tillagda månad och källorna för summor, effekt och pris. `review_months` visar konflikter med utility meters även efter omstart. Vid `legacy_not_stopped` kontrolleras automationen. Vid `source_changed`, `destination_changed`, `configuration_changed` eller `store_failed` stoppas båda motorerna för utredning.
4. Motorn behandlar högst en saknad månad per uppdatering, med början tidigast 01.00 lokal tid den första. Kumulativa serier behöver säkra ändpunkter vid båda månadsskiftena. Kontrollera saknade statistikpunkter, nollförbrukning med odefinierat medelpris och enheter vid ofullständigt underlag. Försök upprepas nästa dag eller efter omstart. Inga uppskattade kostnader fyller luckor.
5. Vid första riktiga månadsskiftet, jämför den nya raden mot oberoende mätarvärden, kostnadsunderlag och tidigare metod utan att starta om den gamla skrivaren. Kontrollera att inga andra rader ändrats, att uppdatering och omstart inte skapar dubletter och att nästa Store-läsning ger samma antal månader. Följ CPU, RAM, lagringsutrymme, Recorder-belastning, uppdateringstid och loggar på Pi:n. Ta ny säkerhetskopia. Ingen automatisk gallring sker.

### Kontrollera den nya raden

- Jämför start- och slutställning med energimätarens Recorder-värden på vardera sidan om månaden. Kontrollera att skillnaden motsvarar kWh. Granska eventuella luckor enligt avsnitt 7. Nya rader läggs sist, så gå efter månadsnyckeln även när äldre luckor fylls senare.
- Jämför energi, brutto och netto med respektive `last_period` som den gamla automationen använde. Python jämför varje giltig mätare med Recorder om `last_reset` ligger inom första minuten av denna månad. Från b2 jämförs värden före CSV-avrundning. Vid en differens större än 0,00000001 i aktuell enhet spärras månaden med `utility_mismatch`. Kontrollera alla tre mätare och korrigera källfelet medan föregående period fortfarande finns kvar. Vid kvarstående konflikt krävs manuell avstämning. Saknade eller äldre periodvärden ersätts av fullständiga Recorder-summor. `undefined_average` betyder att positiv energi saknas. Inga påhittade nollvärden sparas.
- Kontrollera genomsnitt per kalenderdag, högsta och lägsta dygn och datum. Sommartid ger 23 eller 25 timmar utan att ändra antalet dagar. Kontrollera toppeffekten i kW. Den gamla toppsensorns minut används endast vid matchande månad, timme och effekt. Annars används Recorder-timmens start.
- Prisrekord använder i första hand befintliga Nord Pool-rekord för samtliga dagar. Timstatistik ger grövre precision och kan missa en pristopp inom timmen. Vid ofullständigt prisunderlag lämnas de fyra prisfälten tomma och `last_write.price` blir `missing`. Automatiken kompletterar aldrig en redan skriven rad i efterhand.
- Kontrollera historiken efter tillägg genom att jämföra exakt lika många inledande byte i målfilen som originalets storlek. Om originalet ligger kvar i roten kan detta kontrolleras i terminalen.

```sh
cd /config || exit 1
bytes=$(wc -c < el_manadsarkiv.csv) || exit 1
head -c "$bytes" energy_insights/el_manadsarkiv.csv | cmp - el_manadsarkiv.csv
```

## 6. Återställning och senare avveckling

1. Kör `energy_insights.disable_archive`. Kontrollera att `enabled` är falskt även efter omstart. Om åtgärden eller lagringen misslyckas, håll äldre skrivare avstängda och stoppa integrationen före felsökning. Spara båda livefilerna, säkerhetskopiorna och Store tillsammans.
2. Om rotfilen fortfarande är korrekt och byteidentisk med målet, verifiera att legacy verkligen skriver till den vägen innan den aktiveras igen. Vid behov återgå via HACS till godkänd b4. Om någon fil har nya rader, om rotfilen saknas eller om kontrollerna misslyckas, håll båda skrivarna avstängda. Stäm av per månad, spara separata kopior och återställ endast en verifierad komplett version till den faktiska legacy-sökvägen under manuell kontroll. En gammal backup får aldrig ersätta nytillkommen historik.
3. Efter återställning, kör Core Check, starta om och kontrollera att endast en skrivare är aktiv. En gammal arkivkontrollsumma kommer att hindra återaktivering efter extern ändring. Utred skillnader och planera ett nytt kontrollerat övertagande. Redigera inte Store för hand.
4. Först efter godkänt månadsskifte, omstart, återställningskontroll och beroendegranskning kan arkivpaketet och skriptet i tabellen övervägas för avveckling. Kontrollera alla hänvisningar, inklusive shell_command och explicita includes. Periodpaketet har en separat beroendekontroll. Ändringar i HA_Garaget kräver separat godkännande och kompletta granskade ersättningsfiler. Före en separat godkänd avveckling, stäng av Python och behåll äldre skrivare avstängda. Efter ändring, kör Core Check, starta om och återaktivera Python med bekräftad permanent avveckling när även skriptet och shell-kommandot är borta. Behåll originaldata, utility meters, kostnads-, energi-, effekt- och prissensorer.

## 7. Automatisk återställning från 2027.1.0b1

Läs `archive.recovery` på statistikentiteten för senaste försöket. `month` anger månad. Under `series` visas entitet, enhet, tillgängliga och väntade timmar, täckning som andel, antal luckor och de första tolv intervallen med lokal UTC-offset och exkluderad sluttid. `fine_points` räknar femminutersrader i luckorna. `blocked` visar spärren per serie och övergripande. Vid lyckad återställning sparas underlaget i `last_write.recovery` för senaste tillägget.

- Kontrollera tidszonen och källorna. För december saknades timmen 9 december 23.00 till 10 december 00.00 i alla fyra serier. Energi och respektive kostnad hade 744 av 745 rader inklusive ingångsvärdet. Effekt hade 743 av 744. Ändpunkterna ensamma räcker inte för bokslut.
- Vid en lucka läser Python tillgänglig femminutersstatistik och kontrollerar anslutande mätpunkter. Varje kumulativ punkt används en gång vid sin sluttid. `verified_difference` kräver riktiga månadsgränser, konsekventa serier och oförändrade resetmarkeringar. En kostnad får minska. Saknade månadsskiften får aldrig interpoleras.
- `hourly_distribution: unknown` kan kombineras med en verifierad total. Ingen uppskattad timfördelning skrivs. Vid midnatt prövas lägsta och högsta möjliga förbrukning på berörda dygn. Båda rekordens värden och datum måste vara säkra, annars visas `uncertain_daily_extrema`.
- En saknad effekttimme kräver tolv unika femminutersmaxima. Bokslutet använder det största värdet med timprecision. En ofullständig serie ger `incomplete_statistics`. Energin och en äldre toppnotering kan inte utesluta en högre okänd topp.
- Låt automatiska försök fortsätta vid nästa dygn eller omstart efter godkänd uppgradering. Gallrad korttidsstatistik kan innebära permanent spärr. Kontrollera efter lyckad skrivning exakt en ny rad och oförändrade första 756 byte enligt avsnitt 5. Behåll original och säkerhetskopior.

CSV har fortfarande 19 kolumner. Bara prisrekorden får saknas. B2 inför det separata arkivet enligt avsnitt 8.

## 8. Partiellt bokslut i 2027.1.0b2

**Verifierat i b1.** Recorder och alla tre Utility Meters gav samma energi, brutto och netto för december. Återställningen skedde 2026-12-31T23:00:00Z, svensk midnatt. Femminutersstatistiken för luckan finns inte kvar. Högsta dygn var 13 december med 15,38 kWh. Lägsta dygn kunde inte säkras. B1 spärrade därför CSV med `uncertain_daily_extrema` och ofullständig effektserie.

**Trackern.** I [HA_Garaget 6ea0fc8](https://github.com/Jocke1970/HA_Garaget/blob/6ea0fc88cb87eb9464112976acdbd69ebdbe2005/homeassistant/packages/energy_monthly_archive.yaml#L26-L105) triggas `sensor.el_toppeffekt_manadsarkiv` av HA-start och tillståndsändringar i `sensor.develco_zhemi101_momentan_efterfragan`. Den sparar ett löpande maximum i W och behåller den första tiden vid lika värden. Vid periodbyte flyttas tidigare period, värde och tid till last_period-attributen. Behåll sensorn med legacy-skrivarna avstängda.

Observerat i december var 3 150 W den 31 december kl. 18.00. B2 kontrollerar effektkälla, månad, W, positivt ändligt värde och entydig lokal tid. Ingen tillgänglig topp får vara högre och överlappande intervall måste stämma. Vid konflikt förblir fältet okänt om fullständig statistik saknas. En trackerobservation ensam kan aldrig göra CSV komplett.

**Villkor för första partiella bokslutet.** Recorder måste styrka mätarställningar och alla tre differenser. Kontrollera de konfigurerade källorna `sensor.hushallsel_denna_manad`, `sensor.elkostnad_denna_manad` och `sensor.elkostnad_denna_manad_netto`. Alla tre måste ha giltiga enheter och matchande last_period med rätt månadsreset. Kontrollera detta innan nästa månadsskifte. Om värdena redan har ersatts spärras ett nytt partiellt bokslut. Komplett CSV kan som tidigare använda fullständiga Recorder-serier utan last_period. En konstaterad konflikt kräver ny avstämning.

**Lagring och återupptagning.** `supplement` version 1 har en post per månad i arkivets atomiska HA Store utanför HACS. Alla 19 fält har värde, kvalitet och källa. Okända värden är null. Decimaler sparas som strängar. Underlaget omfattar mätaridentiteter, tidszon, reset, differenser och statistikluckor. Nya månader behandlas före förnyade försök för partiella månader. Vid komplettering jämförs ekonomiska värden och mätarställningar med den sparade posten. Först när CSV-kraven uppfylls kan journalen lägga till en rad och byta status till komplett. Vid avbrott avgör filens kontrollsumma om tillägget redan genomförts. Den sparade posten ersätter samma månads legacyvärden i kortet. CE räknas separat.

**Efter godkänd HACS-installation**

1. Läs `archive.complete_months`, `partial_months`, `partial_quality` och `blocked_months` på statistikentiteten. De två första visar CSV respektive sparade partiella månader. Den sista visar spärrade försök, även om en äldre verifierad post fortfarande finns kvar. `month_count` räknar CSV-rader. `pending_months` räknar månader utan bokslut.
2. Välj december och granska Förbrukningsprofil samt Avtal & datakvalitet. Kontrollera att legacybeloppen är verifierade, lägsta dygn visas som streck och eventuell trackerobservation är märkt. Kontrollera även CE och historiken.
3. Kontrollera att ett partiellt bokslut lämnar båda CSV-filerna och säkerhetskopiorna orörda. Jämför de 756 ursprungliga byten enligt avsnitt 5. Upprepa efter omstart. Verifiera nästa kompletta månad separat. Redigera aldrig CSV, Store eller Recorder manuellt.

## 9. Manuella energikorrigeringar i b4

[Manuella poster](METER_SYNC.md) påverkar visad energi och kostnadsberäkning separat. Arkivet får samma rådata, mätarställningar, legacy-kostnader och Utility Meters som tidigare. En korrigerad månad kan därför visa högre energi i kortet än i den verifierade CSV-raden. Ingen manuell post ingår i CSV:s kontroll av ändpunkter eller dygns- och effektrekord. Decemberpostens kvalitet ändras inte. Korrigeringar skrivs i ett annat Store än arkivjournalen.

Vid ett faktiskt tekniskt räknarhopp måste bokslutet stoppas för separat avstämning. Samma hopp kan finnas både i Recorder och Utility Meters. En manuell energipost får aldrig användas för att dölja en sådan konflikt. Se synkroniseringsproceduren före vidare åtgärd.

## 10. Bokslut och tekniska mätarhopp i b5

Driftkontrollen efter omstart av b4 visade bevarat partiellt decemberbokslut, inga väntande månader eller arkivfel samt fortsatt avstängd legacy-automation. Nästa ordinarie kontroll är 1 februari 2027 tidigast 01.00 lokal tid. Kontrollera januari mot utility-värden och legacy samt att december, säkerhetskopior och tidigare CSV-rader är oförändrade. Lägg inte till den manuella återställningen i råa differenser.

En journalpost i arkivets Store stoppar bokslut från transaktionsmånaden med `meter_sync_unreconciled`, även efter omstart och även om själva räknaren verifierats. Externa konsumenter måste först avstämmas. B5 skapar inga sådana poster i drift och har ingen upplåsning. Testerna använder isolerade Store-filer. Oanmälda externa hopp kan inte automatiskt upptäckas. Följ [spärrproceduren](METER_SYNC.md). CSV har fortsatt 19 kolumner.

## 11. Skuggdrift i b6

Driftkontrollen av b5 visade fortsatt partiellt decemberbokslut, inga väntande månader eller arkivfel och avstängd legacy-automation. Skuggserien har egen Store och ingår inte i bokslutet. Dess hoppindikator är diagnostik. Den skapar ingen fysisk transaktion. Vid misstänkt verkligt räknarhopp ska arkivet pausas enligt [spärrproceduren](METER_SYNC.md) före bokslut. Kontrollera januari tidigast 1 februari 2027 kl. 01.00 lokal tid. Bevara kompletteringsarkivet och samtliga 19 CSV-kolumner.
