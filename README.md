# LTC2MTC — LTC till MTC i realtid för REAPER

Ett JSFX-plugin som avkodar inspelad **LTC** (SMPTE-tidkod som ljud) från ett
REAPER-spår i realtid och skickar ut **MTC** (MIDI Time Code) på spårets
MIDI-utgång. Byggt för att styra **grandMA3 onPC** (som bara tar emot MTC,
inte LTC) direkt från ett inspelat LTC-spår.

```
[LTC-spårets ljud] → ltc2mtc.jsfx → [spårets MIDI-utgång] → loopMIDI → grandMA3 onPC (MTC In)
```

Eftersom pluginet avkodar själva ljudet i realtid följer MTC:n alltid vad som
faktiskt ligger på LTC-spåret — oavsett var på tidslinjen klippet ligger, om
det har ett offset, eller var du trycker play. Ingen manuell synkning av
projektet krävs.

## Innehåll

- [Så fungerar det](#så-fungerar-det)
- [Installation](#installation)
- [Koppla ihop med grandMA3](#koppla-ihop-med-grandma3-onpc)
- [Reglage](#reglage)
- [Felsökning](#felsökning)
- [Testverktyg](#testverktyg)

## Så fungerar det

LTC är en ljudsignal som kodar 80 bitar per bildruta (biphase-mark, samma
princip som gammal diskett-/bandkodning): en spänningsväxling vid varje
bitgräns, och en extra växling mitt i biten betyder "1". Pluginet jobbar
sampel för sampel i tre steg:

1. **Avkodning (`@sample`)** — känner av varje spänningsväxling i ljudet,
   mäter avståndet mellan dem och bygger upp bit för bit ett 80-bitars
   skiftregister. När registret matchar LTC:ns synkord har en hel bildruta
   (timmar/minuter/sekunder/frames) avkodats.
2. **Bildhastighet** — bildhastigheten (24/25/29.97 DF/29.97 ND/30 fps)
   räknas fram automatiskt från tiden mellan avkodade bildrutor, eller kan
   låsas manuellt med ett reglage.
3. **MTC-generering** — den avkodade tidkoden omvandlas till MTC
   quarter-frame-meddelanden (fyra per bildruta, jämnt utspridda i tiden för
   att undvika hack) plus en full-frame SysEx varje gång pluginet låser eller
   upptäcker ett hopp i tidkoden, så att mottagaren (MA3) snäpper rätt direkt
   istället för att behöva räkna sig fram.

Om ljudet tystnar en kort stund (dropout) fortsätter pluginet skicka MTC ett
antal bildrutor ("freewheel", justerbart) innan det ger upp och slutar sända.
Om LTC:n hoppar (du spolar) upptäcks det och en ny full-frame-SysEx skickas
direkt.

Algoritmen är verifierad mot en fristående Python-referensimplementation
(`test/verify_decode.py`, 12 tester: alla bildhastigheter, lås mitt i
strömmen, dropouts, hopp) innan den porterades till JSFX.

## Installation

1. Kopiera [`ltc2mtc.jsfx`](ltc2mtc.jsfx) till REAPERs effektmapp:
   - Windows: `%APPDATA%\REAPER\Effects\`
   - macOS: `~/Library/Application Support/REAPER/Effects/`
2. Starta om REAPER, eller tryck F5 i FX-webbläsaren för att läsa in nya
   plugin. Det dyker upp som **"LTC to MTC converter (LTC2MTC)"** under JS.
3. Installera [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html)
   (gratis) och skapa en virtuell port, t.ex. döpt `LTC2MTC`.
4. I REAPER: **Options → Preferences → MIDI Devices**, hitta `LTC2MTC` i
   listan och aktivera den **som output**.

## Lägg pluginet på LTC-spåret

1. Öppna FX-kedjan på spåret med den inspelade LTC:n och lägg till
   **JS: LTC to MTC converter (LTC2MTC)**.
2. Klicka på **Route**-knappen på spårets kontrollpanel (eller
   högerklicka spårnamnet → *Track routing*).
3. Under **MIDI Hardware Output**: klicka **"Add new hardware output"**,
   välj Device = `LTC2MTC`, Channel = **All channels**.

   > Det räcker **inte** att bara aktivera porten i MIDI-inställningarna —
   > spåret måste också routas dit explicit, annars når pluginets MTC aldrig
   > ut. Detta är det vanligaste stället där det fastnar.
4. Pluginet tystar LTC-ljudet nedströms som standard (reglaget "Audio
   output"), så tidkodspipet aldrig når din master. Sätt det till "Pass
   through" om du medvetet vill höra/routa ljudet vidare.
5. Tryck play. Pluginets display ska visa **LOCK**, den avkodade tidkoden och
   detekterad bildhastighet.

Kontrollera gärna i loopMIDI att data faktiskt flödar (kolumnen
"Throughput / sec." ska ligga runt 150–250 byte/s vid quarter-frame-trafik —
inte en jämn ~48 byte/s, vilket istället är tecken på att det är Reapers
**egen** MIDI Clock-funktion som skickar, inte pluginet, se felsökning nedan).

## Koppla ihop med grandMA3 onPC

MA3 har MTC-inställningen på ett annat ställe än den generella MIDI-remoten,
och båda måste vara rätt:

1. **In & Out → MIDI**: se till att `LTC2MTC`-porten är vald/aktiverad som
   MIDI-ingång i systemet.
2. **Timecode-slotten** (Setup/Timecode-fönstret): sätt slottens **källa
   till MTC** och peka den på `LTC2MTC`-porten. Det räcker inte att bara
   koppla porten under den generella MIDI-fliken — själva timecode-slotten
   måste ha MTC vald som source.
3. Koppla ditt timecode-show/track till den slotten som vanligt.
4. Tryck play i REAPER — slotten ska visa och chasa tidkoden i takt med det
   avkodade LTC-spåret, oavsett var i låten du startar.

Om Reaper globalt har **"Send MIDI Clock"** ikryssad för samma port
(Project Settings/Preferences → MIDI-sync) bör du stänga av den — annars
blandas Reapers egen transport-klocka med pluginets MTC på samma virtuella
kabel in i MA3. Ofarligt men onödigt brus, och gör felsökning svårare.

## Reglage

| Reglage | Standard | Beskrivning |
|---|---|---|
| Frame rate | Auto | Tvinga 24/25/29.97DF/29.97ND/30 om auto-detektering inte önskas |
| LTC input channel | Left | Vilken kanal på spåret som innehåller LTC |
| Detection threshold | −30 dB | Nivå för kantdetektering; sänk för svaga inspelningar |
| Freewheel | 4 frames | Fortsätt skicka MTC så här länge över korta dropouts |
| MTC offset | 0 frames | Förskjut utgående MTC relativt LTC:n |
| Audio output | Mute LTC | Tysta eller släpp igenom LTC-ljudet efter avkodning |

## Felsökning

- **NO SIGNAL** — kolla kanal-reglaget, och att klippet verkligen spelas
  (nivåstapeln ska röra sig). Sänk detektionströskeln för tysta/dova
  inspelningar.
- **LOCKING... i all evighet** — ljudet kan vara för förstört. LTC tål en
  hel del, men hård kompression/EQ/brus kan förstöra bitströmmen. Testa att
  spela in med sundare nivå, eller tvinga bildhastigheten manuellt.
- **MA3 visar ingenting, trots att loopMIDI verkar ha trafik** — kontrollera
  vad som faktiskt skickas. Reapers **inbyggda MIDI Clock**-funktion (global,
  helt fristående från pluginet) ger en jämn ström på ungefär 48 byte/s vid
  120 BPM — om det är vad du ser i loopMIDI kommer trafiken *inte* från
  pluginet. Vanligaste orsaken: spårets **MIDI Hardware Output** är inte
  routad till loopMIDI-porten (se steg 2–3 under "Lägg pluginet på
  LTC-spåret" ovan) — bara att aktivera porten i Preferences räcker inte.
- **MA3 tar emot MTC men chase:ar inte** — dubbelkolla att
  Timecode-**slotten** (inte bara den generella MIDI-ingången) har MTC
  explicit vald som källa.
- **Hackig chase vid 25 fps i MA3** — vissa grandMA3-versioner har rapporterat
  jitter i MTC-chase vid 25 fps
  ([MA-forum](https://forum.malighting.com/forum/thread/8808-midi-timecode/)).
  Testa med 30 fps-material eller uppdatera MA3 om du stöter på det.

## Testverktyg

`test/ltc2mtc-test.rpp` är ett färdigt REAPER-projekt: ett spår med en
genererad 25 fps LTC-inspelning som börjar på 00:59:50:00 (passerar
timgränsen efter 10 s) och pluginet redan i FX-kedjan. Lägg till MIDI
hardware output-routingen så ska det driva MA3. Du kan även lyssna på den
råa MTC:n med valfritt MIDI-monitorverktyg, eller en andra REAPER-instans
slavad till MTC.

Själva avkodningsalgoritmen är verifierad mot en Python-referens:

```
python test/verify_decode.py   # 12 tester: alla bildhastigheter, lås, dropout, hopp
python test/gen_ltc.py out.wav --fps 25 --start 10:00:00:00 --duration 60
```

`gen_ltc.py` genererar LTC-wav-filer i valfri bildhastighet om du behöver
mer testmaterial.
