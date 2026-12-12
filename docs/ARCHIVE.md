# Månadsarkiv på Raspberry Pi med Home Assistant OS

**Arbetsunderlag för b5. Låt b4 och befintlig arkivering fortsätta i drift.** Åtgärderna finns i utvecklingskoden. Innan övergång måste vi kontrollera HA_Garaget/dev, det faktiska CSV-formatet och kostnadsformlerna samt testa en godkänd HACS-beta. Inga ändringar i HA_Garaget eller livekonfigurationen har gjorts. Den preliminära migreringen har inte gått att läsa. Kör den aldrig parallellt med dessa steg.

## 1. Inventera beroenden

Klassificeringen nedan bygger på Energy Insights-koden i b4 och referenskonfigurationen. Sökvägarna i HA_Garaget är de angivna kontrollpunkterna. Kontrollera aktuellt filnamn, flyttade filer och inkluderingskedja i `dev` samt i live-HA. Spara commit-id från HA_Garaget och notera lokala avvikelser. Förutsätt inte att en fil i repot körs i HA.

| Fil eller funktion | Klass | Vad som behöver kontrolleras |
|---|---|---|
| `/config/configuration.yaml`, övriga inkluderade paket och `/config/automations.yaml` | Okänt beroende som kräver ytterligare kontroll | Sök även efter manuella åtgärder, tidsstyrning, återaktivering vid start, skript, externa jobb och andra läsare av CSV. |
| `/config/templates/energy.yaml` | Fortfarande nödvändigt tills beroendena har verifierats | Följ brutto, netto och kumulativa kostnader hela vägen till pris- och energikällorna. Behåll även hjälpsensorerna. |
| `/config/utility_meter.yaml` | Fortfarande nödvändigt | Kontrollera respektive källa, period, återställning, negativa värden och användning av föregående period. Behåll samtliga mätare. |
| `/config/packages/energy_period_selector.yaml` | Periodvalet i kortet är ersatt av Python-backend | Kontrollera först andra kort, automationer, mallar och historiska entitets-ID:n. Filen kan endast avvecklas om inga andra funktioner behöver den. |
| `/config/packages/energy_monthly_archive.yaml` | Möjligt att avveckla efter verifiering | Identifiera automationens verkliga entitets-ID, alla triggers, dess mallar och anrop till shell_command. Behåll eventuell annan funktionalitet i paketet. |
| `/config/scripts/el_manadsarkiv_append.sh` | Möjligt att avveckla efter verifiering | Kontrollera skrivväg, argument, kolumnordning, avrundning, månadsnyckel, felhantering, lås och alla anropare. |
| `HA_Garaget/homeassistant/energy_insights/` och `HA_Garaget/docs/energy-insights-migration.md` | Okänt beroende som kräver ytterligare kontroll | Identifiera tidigare flytt, kopior, skript och säkerhetskopior innan något körs. Hämta aldrig historiska mätdata från GitHub. |

### Vad som är verifierat i Energy Insights

- `select.energy_insights_period` och `sensor.energy_insights_statistik` styr kortet. Kortet stöder även `select.period` och `sensor.statistik`. B4 läser historiken från backend utan att läsa CSV. Att graferna fungerar bevisar därför inte att CSV har uppdaterats.
- Behåll `sensor.develco_zhemi101_summering_av_leverans`, `sensor.develco_zhemi101_momentan_efterfragan` och `sensor.nordpool_kwh_se3_sek_2_10_025`. De försörjer energi, effekt och prisrekord. Kontrollera Recorder och att statistiken finns kvar efter omstart.
- För avslutad period summerar backend Recorders `change` separat för energi, `sensor.elkostnad_total_brutto` och `sensor.elkostnad_total_netto`. För pågående månad ersätter tillgängliga livevärden från `sensor.hushallsel_denna_manad`, `sensor.elkostnad_denna_manad` och `sensor.elkostnad_denna_manad_netto` respektive periodsumma. Varje medelpris beräknas som motsvarande kostnad delad med positiv energi.
- Den **externa** formeln per kWh, momsgrund, påslag, rabatt, fast elhandel, fast elnät, överföring, energiskatt och andelar är okända för båda kostnadskedjorna. Följ varje formel via template, eventuell integralsensor och utility meter. Kontrollera först en timme med känt pris och sedan en hel fakturaperiod inklusive fasta avgifter och moms. Begreppen brutto och netto räcker inte för att avgöra vad som ingår.
- Bevara CE i dess egen revisionshistorik i HA Store. Inga CE-belopp förs in i dessa kolumner. Ingen ny export behövs för kortet. Eventuell framtida CE-export måste ha ett separat versionshanterat format.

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
2. Stäng av den identifierade arkiveringsautomationen i **Inställningar → Automationer och scener**. Stoppa pågående körningar. Spärra andra startvägar och invänta att även redan startade shell-processer är klara. Kontrollera att avstängningen består vid omstart, särskilt vid `initial_state`. Bekräfta i **Utvecklarverktyg → Tillstånd** att tillståndet är `off` och `current` är 0. Kör inte automationen manuellt.
3. Kontrollera båda filerna igen. Upprepa efter väntetid. Spara hash och antal rader lokalt. En fil kan sakna avslutande radbrytning, så använd antal poster och månadsnycklar vid jämförelse.

```sh
cd /config || exit 1
for f in el_manadsarkiv.csv energy_insights/el_manadsarkiv.csv
do
  if [ -f "$f" ]
  then
    sha256sum "$f"
    awk 'END {print NR}' "$f"
    head -n 1 "$f"
  fi
done
```

Fortsätt bara om skrivarna är stoppade och filerna stabila. Python låser katalogen för andra samverkande processer. Det låset stoppar inte ett fristående shell-skript som ignorerar låset.

## 4. Migrera och verifiera före aktivering

Kör administratörsåtgärden `energy_insights.migrate_archive` under **Utvecklarverktyg → Åtgärder**. Välj den verkliga avstängda automationen i `legacy_automation` och bekräfta `confirm_stopped`. Ange `retired` endast om den äldre skrivaren är permanent avvecklad och fältet för automationen är tomt.

**Formatkontroll återstår.** Utvecklingsversionen kräver ett explicit objekt `layout`. Använd inte en gissad mappning. Ett komplett anrop för referensinstallationen kräver granskning av den riktiga rubriken och skriptet. Följande är gränserna för den nu testade läsaren.

| Fält | Innehåll |
|---|---|
| `header` | Lista med de exakta unika kolumnnamnen i filens ordning |
| `fields` | En nyckel per kolumn i samma ordning. Exakt en `month` i formatet YYYY-MM. Övriga får vara `energy_kwh`, `cost_gross_sek`, `cost_net_sek`, `avg_price_gross_sek_kwh` eller `avg_price_net_sek_kwh`. |
| `places` | Lista med `null` för månad och antal decimaler 0–8 för respektive tal |
| `delimiter`, `decimal` | Avgränsare semikolon, tabulator eller komma. Decimaltecken punkt eller komma, skilt från avgränsaren. |

UTF-8 med eller utan BOM och konsekventa LF eller CRLF stöds. Andra format, extra kolumner, tomma belopp och dubbla månader kräver utredning. Ändra aldrig livefilen för att passa läsaren.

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
3. Kontrollera attributet `archive` i Utvecklarverktyg. `status` visar disabled, pending, active, incomplete eller error. `last_month` är senaste månad i filen. `last_success` är tidpunkten för senaste lyckade Python-tillägg och kan vara tom efter kopiering. `pending_months`, `incomplete` (högst fem exempel) och `error` visar återstående arbete. Vid `legacy_not_stopped` kontrolleras automationen. Vid `source_changed`, `destination_changed`, `configuration_changed` eller `store_failed` stoppas båda motorerna för utredning.
4. Motorn behandlar högst en saknad månad per uppdatering, med början tidigast 01.00 lokal tid den första. Timvisa kumulativa Recorder-summor måste finnas från timmen före månaden till och med den sista timmen. Kontrollera saknade statistikpunkter, nollförbrukning med odefinierat medelpris och enheter vid ofullständigt underlag. Försök upprepas nästa dag eller efter omstart. Inga uppskattade kostnader fyller luckor.
5. Vid första riktiga månadsskiftet, jämför den nya raden mot oberoende mätarvärden, kostnadsunderlag och tidigare metod utan att starta om den gamla skrivaren. Kontrollera att inga andra rader ändrats, att uppdatering och omstart inte skapar dubletter och att nästa Store-läsning ger samma antal månader. Följ CPU, RAM, lagringsutrymme, Recorder-belastning, uppdateringstid och loggar på Pi:n. Ta ny säkerhetskopia. Ingen automatisk gallring sker.

## 6. Återställning och senare avveckling

1. Kör `energy_insights.disable_archive`. Kontrollera att `enabled` är falskt även efter omstart. Om åtgärden eller lagringen misslyckas, håll äldre skrivare avstängda och stoppa integrationen före felsökning. Spara båda livefilerna, säkerhetskopiorna och Store tillsammans.
2. Om rotfilen fortfarande är korrekt och byteidentisk med målet, verifiera att legacy verkligen skriver till den vägen innan den aktiveras igen. Vid behov återgå via HACS till godkänd b4. Om någon fil har nya rader, om rotfilen saknas eller om kontrollerna misslyckas, håll båda skrivarna avstängda. Stäm av per månad, spara separata kopior och återställ endast en verifierad komplett version till den faktiska legacy-sökvägen under manuell kontroll. En gammal backup får aldrig ersätta nytillkommen historik.
3. Efter återställning, kör Core Check, starta om och kontrollera att endast en skrivare är aktiv. En gammal arkivkontrollsumma kommer att hindra återaktivering efter extern ändring. Utred skillnader och planera ett nytt kontrollerat övertagande. Redigera inte Store för hand.
4. Först efter godkänt månadsskifte, omstart, återställningskontroll och beroendegranskning kan arkivpaketet och skriptet i tabellen övervägas för avveckling. Kontrollera alla hänvisningar, inklusive shell_command och explicita includes. Periodpaketet har en separat beroendekontroll. Ändringar i HA_Garaget kräver separat godkännande och kompletta granskade ersättningsfiler. Efter en eventuell avveckling, kör Core Check, starta om och återaktivera Python med bekräftad permanent avveckling. Behåll originaldata, utility meters, kostnads-, energi-, effekt- och prissensorer.
