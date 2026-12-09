![Version](https://img.shields.io/badge/version-0.0.0-blue.svg)
![Home Assistant](https://img.shields.io/badge/home%20assistant-component-orange.svg)

# Sonos Assistant (`sonos_assistant`)

**Sonos Assistant** är en modern, 100 % asynkron Home Assistant Custom Component för att styra radio, lokala musikfiler, röstutrop (TTS) och kontextmedvetna AI-utrop via **Google Gemini** på Sonos-högtalare, Soundbars (Kontroll + Google Cast-par) och andra `media_player`-enheter.

Integrationen ersätter äldre Pyscript-baserade lösningar med fullständig bakåtkompatibilitet för samtliga tjänster och parametrar, samtidigt som den tillför en sammanhållen enhet med dashboard-kontroller, asynkron FIFO-meddelandekö, händelsestyrd uppspelningsinväntning utan fasta `sleep`-loopar, Smart Sonos Snapshot & Restore, tidsstyrt nattläge och UI-baserad hantering av både radiokanaler och AI-personligheter.

---

## Nyckelfunktioner

- **5 bakåtkompatibla tjänster:** `play_random_radio`, `play_music_file`, `speak_message`, `ai_announcement` och `speak_message_soundbar`.
- **Smart Sonos Snapshot & Restore:** Sparar automatiskt aktiv uppspelning, volym och Sonos-gruppering före ett TTS-utrop (`restore_state: true` som standard) och återställer allt efteråt – med automatisk volymfallback för icke-Sonos-högtalare.
- **Multi-room & valfri högtalare:** Alla tjänster stödjer både enskild högtalare och listor av högtalare (via `sonos_entity_id` eller Home Assistants standard-`target`).
- **Asynkron FIFO-meddelandekö (kollisionsskydd):** Samtidiga röstutrop läggs i kö och spelas upp sekventiellt så att två utrop aldrig avbryter varandra eller skriver över en aktiv snapshot.
- **Händelsestyrd uppspelningsinväntning:** Lyssnar direkt på tillståndsändringar (`async_track_state_change_event`) med säkra timeouts istället för blockerande eller fasta `sleep`-loopar.
- **Google Gemini AI-omskrivning utan externa beroenden:** Anropar Gemini REST API (`gemini-4-hydrogen` med `thinkingLevel: "LOW"` för minimal svarstid och lägsta tokenförbrukning) via Home Assistants inbyggda `aiohttp`-session med API-nyckeln i HTTP-headern `x-goog-api-key` och automatisk fallback till originaltext vid nätverksfel eller saknad nyckel.
- **Icke-upprepande slumpval (Anti-Repeat):** Levereras med 5 svenska radiokanaler och 16 AI-personligheter förinlagda – och upprepar aldrig samma slumpade radiokanal eller AI-personlighet två gånger i rad.
- **Försignal (Chime) & Tidsstyrt nattläge:** Valfri ljudsignal före TTS-meddelanden samt automatisk volymbegränsning under kväll och natt (stödjer tidsintervall över midnatt, t.ex. `22:00`–`07:00`).
- **Allt konfigurerbart i UI:** Ingen hårdkodning i filer – lägg till, redigera, ta bort eller återställ radiokanaler och AI-personligheter direkt via integrationens alternativmeny (`OptionsFlow`).

---

## Installation

### Via HACS (Rekommenderas)
1. Öppna **HACS** i Home Assistant.
2. Klicka på menyn uppe till höger och välj **Anpassade arkiv (Custom repositories)**.
3. Ange URL `https://github.com/AlleHj/sonos_assistant` och välj kategori **Integration**.
4. Ladda ner **Sonos Assistant** och starta om Home Assistant.

### Manuell installation
1. Kopiera mappen `custom_components/sonos_assistant` till `<config>/custom_components/sonos_assistant` i din Home Assistant-installation.
2. Starta om Home Assistant.

*(Lägsta stödda Home Assistant-version: `2026.10.0`.)*

---

## Konfiguration i Home Assistant UI

Gå till **Inställningar -> Enheter och tjänster -> Lägg till integration** och sök efter **Sonos Assistant**.

Alla entitetsfält är valfria vid installationen. Grundrutan hålls ren och enkel (och du kan kryssa i om du direkt vill öppna de fördjupade sidorna redan under installationen). När som helst efteråt når du alla 5 tydligt uppdelade undersidor via **Konfigurera** (`OptionsFlow`):

1. **Högtalare, mediesökväg, TTS och Stör ej-brytare:**
   - Standardhögtalare (`media_player`)
   - Soundbar kontrollentitet (t.ex. SmartThings för avläsning av grundvolym) och Soundbar Cast-entitet (Google Cast för MP3 Cloud TTS)
   - Bassökväg till musikbibliotek (CIFS/SMB som `x-file-cifs://192.168.1.187/Music/` eller `media-source://media_source/local/`)
   - TTS för vanliga meddelanden (t.ex. `tts.google_translate_sv_se`) och TTS för AI-karaktärer (Google Cloud, t.ex. `tts.google_cloud` med stöd för Wavenet-röster, `pitch` och `speed`)
   - Extern Stör ej-brytare (valfri `switch`, `input_boolean` eller `binary_sensor` som tystar all uppspelning när den är PÅ)
2. **Gemini AI, Regissörsprompt och Kontext-entiteter:**
   - Valfri Google Gemini API-nyckel (maskerat lösenordsfält) och modell (`gemini-4-hydrogen` med `thinkingLevel: "LOW"`)
   - **Regissörsprompt:** Fullt redigerbar flerradig grundinstruktion som styr hur AI:n agerar (med enkel kryssruta för att återställa standardprompten)
   - **Kontext-entiteter för AI:** En flexibel visuell lista där du kan lägga till hur många valfria Home Assistant-entiteter du vill tillsammans med en egen beskrivning (t.ex. *"Utetemperatur"*, *"Väder"*, *"Elpris just nu"*, *"Ytterdörr"*) som AI:n får använda i sina utrop
3. **Radiokanaler (visuell lista):**
   - Alla 5 förinlagda radiokanaler ligger förvalda från start – ta bort kanaler direkt ur listan, klicka för att ändra, lägg till nya eller återställ standardkanalerna.
4. **AI-karaktärer (visuell lista):**
   - Alla 16 förinlagda AI-karaktärer ligger förvalda från start – skapa helt egna karaktärer, redigera röst, `pitch`, `speed` och instruktion, ta bort ur listan eller återställ alla 16 standardkaraktärer.
5. **Försignal, Nattläge och Smarta tidsgränser:**
   - Valfri försignal (chime) före TTS samt tidsstyrt nattläge / kvällsvolym (%)
   - **Smarta tidsgränser:** Uppspelningstimeouten skalas dynamiskt utifrån meddelandets textlängd och karaktärens talhastighet (`speed`) upp till ett valbart maxtak, tillsammans med justerbar Gemini-timeout, start-timeout och smart AI-TTS-cachning (`cache_ai_tts: false` som standard så unika AI-repliker inte fyller disken).

---

## Dashboard-entiteter och Diagnostik

Integrationen skapar en sammanhållen enhet (**Sonos Assistant**) där alla inställningar överlever omstart av Home Assistant:

| Plattform | Entitet | Funktion |
| :--- | :--- | :--- |
| `switch` | **Tyst läge** | Stoppar all uppspelning och alla utrop (utöver eventuell extern Stör ej-brytare), såvida inte `ignore_mute_switch: true` anges. |
| `switch` | **AI-omskrivning aktiv** | Styr om `ai_announcement` använder Google Gemini för att skriva om texten när `override_ai` inte anges explicit i anropet. |
| `select` | **AI-personlighet** | Välj aktiv personlighet eller `Slumpmässig` (standard). |
| `select` | **Radiokanal** | Visar senast spelade radiokanal och startar vald kanal på standardhögtalaren vid manuellt val. |
| `button` | **Spela slumpmässig radio** | Spelar direkt upp en slumpmässig radiokanal (utan upprepning) på standardhögtalaren. |
| `number` | **Standardvolym** | Reglage (`0`–`100 %`, standard `30 %`) som används när `volume_level` utelämnas i tjänsteanrop. |
| `sensor` | **Senaste meddelande** | Visar senaste upplästa text (trunkerad till max 255 tecken i tillståndet) samt attributen `spoken_text` (full text), `original_message`, `persona`, `speaker` och `tidpunkt`. |

Integrationen har även inbyggt stöd för **Diagnostik** (`diagnostics.py`) där `gemini_api_key` alltid maskeras med `**REDACTED**`.

---

## Tjänster och YAML-exempel

### 1. `sonos_assistant.play_random_radio`
Spelar upp en slumpmässig radiokanal (eller en specifik kanal via `channel_name`) utan att upprepa föregående kanal två gånger i rad.

```yaml
action: sonos_assistant.play_random_radio
data:
  sonos_entity_id: media_player.kok
  volume_level: 0.25
  ignore_mute_switch: false
```

### 2. `sonos_assistant.play_music_file`
Spelar upp en ljudfil från konfigurerad CIFS/SMB- eller `media-source://`-sökväg (eller en fullständig media-URI).

```yaml
action: sonos_assistant.play_music_file
data:
  sonos_entity_id: media_player.vardagsrum
  volume_level: 0.35
  filename: morgonmusik.mp3
  ignore_mute_switch: false
```

### 3. `sonos_assistant.speak_message`
Köar och läser upp ett TTS-meddelande på en eller flera högtalare med Smart Sonos Snapshot & Restore (`restore_state: true` som standard).

```yaml
action: sonos_assistant.speak_message
data:
  sonos_entity_id:
    - media_player.kok
    - media_player.hall
  volume_level: 0.35
  text_message: "Diskmaskinen är klar!"
  restore_state: true
  chime: true
```

### 4. `sonos_assistant.ai_announcement`
Ropar ut en händelse med en av AI-personligheterna och aktuell tid-, temperatur- och väderkontext. Om `override_ai: true` anges (eller brytaren **AI-omskrivning aktiv** är avstängd) läses originaltexten upp direkt med den valda/slumpade karaktärens röst utan API-anrop till Gemini.

```yaml
# AI-genererat utrop på Soundbar (eller standardhögtalare) med slumpad personlighet
action: sonos_assistant.ai_announcement
data:
  event_message: "Tvättmaskinen i källaren är klar"
  volume_level: 0.30
  override_ai: false
```

```yaml
# AI-utrop med specifik personlighet till valfria Sonos-högtalare (multi-room) och Snapshot/Restore
action: sonos_assistant.ai_announcement
data:
  sonos_entity_id:
    - media_player.kok
    - media_player.vardagsrum
  event_message: "Ytterdörren har stått öppen i 5 minuter"
  persona: militarbefal
  override_ai: false
  restore_state: true
```

### 5. `sonos_assistant.speak_message_soundbar`
Läser upp ett meddelande med MP3-kodad Cloud/Wavenet-TTS via det konfigurerade Soundbar Kontroll + Google Cast-paret (eller valfri målhögtalare om `sonos_entity_id` / `target` anges).

```yaml
action: sonos_assistant.speak_message_soundbar
data:
  text_message: "Välkommen hem!"
  volume_level: 0.30
  persona: mario
  restore_state: true
```

---

## Förinlagda Radiokanaler och AI-personligheter

### Radiokanaler (5 st)
- **P4 Kronoberg**
- **RIX FM**
- **Lugna Favoriter**
- **Dansbandskanalen**
- **NRJ Sverige**

### AI-personligheter (16 st)
`trend_nisse`, `konspiration`, `mellanchef`, `fyllegubbe`, `otrevlig`, `nervos`, `gangster`, `influencer`, `filosof`, `sportkommentator`, `teknisk_support`, `militarbefal`, `förvirrad_pensionär`, `säljare`, `mario` samt `poet`.

---

## Licens

Detta projekt licensieras under [MIT License](LICENSE).
