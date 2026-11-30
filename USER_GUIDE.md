<h1 align="center">Gaiascapes User Guide</h1>

![Pacific-centered map with the current playback controls and status tiles after pausing a humpback whale recording](docs/images/user-guide/03-map.png)

This guide explains the controls in Gaiascapes. Installation and system setup are covered separately in the [README](README.md).

Peace Hill Studios hope you find the app fun and educational with soothing background sounds.

The opening map and Whale Song settings screenshots were captured on 30 November 2026 using temporary installations. The Sound Sources, Display, Map View options, and map magnifier screenshots were captured on 22 November 2026. The remaining screenshots date from 29 October 2026 and may show earlier controls. Source and sound selections illustrate example setups. The mobile images show Safari’s 390 × 844 responsive viewport.

## Map View

The map is always visible in the main window, with the themed animation behind it.

The legend distinguishes background locations, event locations, and **My location**. Moving the pointer over the map displays coordinates. The system-location marker, when available, shows the host’s approximate location derived from its public IP address. Background locations come from **Sound Locations**; the host location can seed location 1 for Xeno-canto Birdsong and Storm Outlook at startup (see [Location privacy](#location-privacy)).

The main view is the map, with the animated themed background behind it. Use the **Previous**, **Play/Pause**, and **Next** controls beside the title. Playback status and errors appear beside the controls. Open Settings with the **gear (⚙)** in its themed pill, centered beneath the playback strip. Settings contains **Sound Sources**, **Sound Choices**, **Sound Locations**, **Display**, and finally **Event History**. The version appears above the Settings heading.

### Map magnifier

Click or tap a point on the world map to open the circular **Map magnifier** at that location. The magnifier shows the center coordinates, shaded terrain, nearby city and town names, and any event or background markers in the area. Hover over a marker to read its details. The magnifier uses bundled map data and works offline.

With the world map focused, press **Enter** or **Space** to open the magnifier at the latest marker or at the map center. Press **Escape** or select **×** to close it.

![Map magnifier centered on San Francisco Bay, with terrain, nearby city names, and an example earthquake marker](docs/images/user-guide/23-map-magnifier.png)

### Start a soundscape

1. Open Gaiascapes and select the **gear (⚙)** to open Settings.
2. In **Sound Sources**, enable the source you want. **Birdsong → Wikimedia Commons** works without an API key. Sources that need credentials show their fields when enabled.
3. In **Sound Choices**, use the arrows under **Background** to choose a sound, and set its volume. Choose event sounds independently, or select **None** for quiet event slots.
4. Select **Save settings** and wait for **Settings saved.** Close Settings with **×**.
5. Press **Play**. On another device, also enable **Settings → Sound Choices → Listen on this device**. Press **Pause** to stop the shared soundscape; **Mute this device** affects only that listening browser.

For synthesized backgrounds or event voices, the host’s SuperCollider renderer must be running. Recorded animal sounds, the map, settings, and event history can operate without it.

### Playback controls

Playback uses continuous sound: new event voices play over a rotating background.
The center **Play/Pause** button starts or pauses the soundscape while enabled feeds
continue collecting observations. **Previous** plays the prior animal recording
when one is available in the current session. **Next** plays the following recording
automatically. Capture/replay remains available through the API;
the UI has no mode selector or replay controls.

Ocean Swells and Storm Outlook normally advance to another background location approximately every **23 seconds**. Wildlife recordings use their audio length instead. Network searches and downloads can take longer. Wildlife recordings are archived audio, even while the app is in Continuous mode.

For **Birdsong, Frog Calls, Whale Song, and Dolphin Calls**, each location visit plays one complete recording once. Short recordings do not loop, and long recordings are not cut off after 23 seconds. The player requests the next location during the final **three seconds**, or final **10%** of a short clip, and fades between recordings while the outgoing clip finishes. A first-time download can leave a gap between clips. Keep a browser opened locally on the host, or the host’s desktop player, open for the recording rotation to advance. A remote listening browser does not advance that rotation. **Preview** remains an eight-second sample; **Pause** or changing the background can interrupt a recording.

Saving a new recorded Background choice starts caching its next archive recording, even while playback is paused. During playback, Gaiascapes prepares one recording ahead for the selected background. A slow search or download can still leave a gap.

Wikimedia Commons Birdsong, Xeno-canto Birdsong, Frog Calls, Whale Song, and Dolphin Calls each have **19 default locations**. Mammal collections use their smaller, fixed site lists. The first pass plays the first available recording at each location. The next pass plays the second recording at each location, and later passes continue through each location's list before wrapping. A location with one verified recording repeats it on each pass. Marine playback follows the included subset when you exclude sites.

### Status tiles

The map shows a tile for each sound selected in **Sound Choices**, in the order **Background**, **Event 1**, **Event 2**, and **Event 3**. Each heading shows the selected sound, such as **Dolphin Calls** or **Thunder**. Choices set to **None** have no tile. On desktop, the row uses nearly the full window width. Up to four tiles fit across, and each tile keeps its size as choices change. The group stays centered, and on mobile the tiles stack.

The background tile shows the current location, recording credits or forecast measurements, and any lookup progress or errors. Event tiles show the latest matching observation. Earthquake tiles can show a captured observation before a sound plays. **Not yet** means there is no matching event to show.

## Saving settings

Click **Save settings** after editing Sound Sources, Sound Choices, Sound Locations, or any section in Display. The button saves changes across these sections, not just the visible one. The button shows **Saving…** while the request is in progress. Look for the **Settings saved.** toast before closing the dialog. Success and failure notifications for saving, previewing, restoring defaults, and changing theme dismiss automatically after **five seconds**, or immediately when clicked. Source recovery toasts follow the same behavior. A newer result replaces the previous notification and starts a fresh five-second interval. Errors begin with **Error:**; resolve the reported problem and save again. Earlier parts of a save may already have been applied.

Use the **×** in the dialog header to close Settings; there is no Close button beside Save. Escape or clicking outside the dialog also closes it. Closing is not a save action. Unsaved edits may remain visible when you reopen Settings in the same page, so they should not be treated as a saved configuration. Reloading the page restores the saved settings.

Theme and Background Animation are saved with the installation when you click **Save settings**. Listen/Mute applies only to the current page session. Event History is read-only and requires no save.

## Sound Sources

Open **Settings → Sound Sources**. The background section lists animal vocalizations alphabetically, with the two Open-Meteo tiles on a separate row below them. Event sound sources appear below the background section. Click a checkbox or its artwork to enable or disable that source. Hover over a title, or focus its checkbox, for its explanation.

![Sound Sources with Xeno-canto selected for Birdsong and empty shared API-key fields for Birdsong and Frog Calls](docs/images/user-guide/05-sound-sources.png)

**Sound Sources** determines which providers are available. **Sound Choices** determines which of their sounds play. Enabling several background sources does not mix them together: there is one Background sound selection. Save source changes before using Preview.

**Bears, Canine Calls, Elephants, Feline Calls, and Primates** each have an animal tile
with an enable checkbox in Background sound sources and an entry in the Sound
Choices Background selector. The built-in pack includes bear growls, huffs,
cub calls and panda calls, canine howls and barks, elephant calls and rumbles,
feline roars and mating calls, and several kinds of monkey vocalizations.
The count beside each tile shows how many recordings it has. Enable the desired
source and select it as Background to play it. No key or recording download is needed.

**Import catalog** on an animal tile accepts a version 1 JSON catalog for that
tile and downloads its public audio and pictures. Use the [catalog creation
prompt](create_catalog.md) to research and assemble the file. **Add local
sound/picture** accepts one MP3 or WAV and one JPEG, PNG, or WebP with an animal
name, recording locality, and latitude and longitude. Both actions add to the
tile immediately and keep user media under the installation’s `data/` directory.
Frog Calls and Xeno-canto Birdsong can play added files without an API key.

These groups use only fixed recording sites, with no user-selectable locations.
Sequential/Random, Preview, Next, images, and announcements use those sites.
Zoo and other recording context appears in the status information. Broader
animal labels are used where species identification is unresolved. See the
[recording credits and curation notes](src/gaiascapes_host/recordings/MAMMAL_CREDITS.md).

### Background sources

| Source tile | What it supplies | Credentials and additional settings |
| --- | --- | --- |
| **Bears** | Bundled brown and grizzly bear, American black bear, and giant panda calls from North America, Europe, and Asia. | No key or download; no editable location catalog. |
| **Birdsong** | Archived bird recordings. The **Birdsong source** selector chooses Wikimedia Commons or Xeno-canto. | **Wikimedia Commons:** no key; uses 19 curated locations. **Xeno-canto:** [shared API key](#xeno-canto-for-birdsong-and-frog-calls); uses 19 editable regions with searches within 100 km of each center. |
| **Dolphin Calls** | Dolphin recordings from NOAA and other verified archives at 19 locations. | No key. Select included sites in Sound Locations. |
| **Frog Calls** | Xeno-canto frog and toad recordings near the chosen region centers. | The same [Xeno-canto API key](#xeno-canto-for-birdsong-and-frog-calls) as Birdsong. Its 19 region centers are edited independently of Birdsong. |
| **Open-Meteo Storm Outlook** | Forecast conditions used to generate a storm background. | No key. Uses the 19 Storm Outlook locations. This is forecast convection, not observed lightning. |
| **Open-Meteo surf & tides** | Modeled ocean swells and tide turns. | No key. Uses the 19 Ocean Swells locations. Supplies both the Ocean Swells background and events for Tidal Tone. |
| **Whale Song** | NOAA whale songs and calls from several species at 19 locations. | No key. Select included sites in Sound Locations. |
| **Feline Calls** | Bundled lion, tiger, cougar, and leopard calls at fixed sites. | No key or download; no editable location catalog. |
| **Canine Calls** | Bundled dingo, fox, coyote, and wolf calls at fixed sites. | No key or download; no editable location catalog. |
| **Elephants** | Bundled elephant calls and rumbles at fixed sites. | No key or download; disabled by default. |
| **Primates** | Bundled bonnet macaque, capuchin, and howler monkey calls at fixed sites. | No key or download; no editable location catalog. |

NOAA marine recordings come from the [NCEI passive acoustic archive](https://www.ncei.noaa.gov/products/passive-acoustic-data). Gaiascapes caches selected recordings locally and retains their source attribution. A first use can require a download; subsequent uses can reuse the cache.

### Announce Background

Use the **Announce Background** checkbox below the background source tiles to
enable speech for the background selected in **Sound Choices**. The checkbox
also follows the [voice selector](#background-announcements). Choose a
**Synthesizer** in the same tile, then click **Save settings**.

![Mammal source tiles followed by the announcement checkbox and synthesizer selector](docs/images/user-guide/18-mammal-announcement-sources.png)

| Synthesizer | How it works |
| --- | --- |
| **Automatic** | Prefers the built-in macOS `say` on Macs. Uses eSpeak NG on other hosts. |
| **macOS say** | The default on Macs. Uses a matching installed Apple voice and works independently of SuperCollider. |
| **Say quark (macOS)** | Uses Apple speech through the Say quark. Requires the quark and SuperCollider on the host Mac. |
| **eSpeak NG** | Uses eSpeak NG for speech. Install it on the Gaiascapes host. |

The Apple speech options can fall back to eSpeak NG when the requested voice or
engine is unavailable. Settings reports a missing synthesizer when you try to
enable announcements. For engine setup, see the [installation instructions](README.md).
Set the dialect, voice variant, and speech volume in
[Sound Choices](#background-announcements).

### Event sound sources

| Source tile | What it supplies | Credentials |
| --- | --- | --- |
| **EUMETSAT MTG Lightning Imager** | Observed lightning flashes covering Europe and Africa, used by Thunder. | [EUMETSAT Consumer Key and Consumer Secret](#eumetsat-mtg-lightning-imager). |
| **KMA lightning · South Korea** | Observed lightning from the Korea Meteorological Administration, used by Thunder. | [KMA API key and access to the lightning observations API](#kma-lightning-for-south-korea). |
| **NOAA GOES GLM lightning** | Observed total-lightning flashes from GOES-East and GOES-West, used by Thunder. | No API key. |
| **USGS earthquakes** | Earthquake observations, used by Earthquake and Seismic Tone. | No API key. |

### Obtaining credentials

Enter provider credentials in **Settings → Sound Sources**. After saving,
**Saved — enter only to replace** means Gaiascapes has stored the credential.
Leave the field blank on later saves to keep the stored value.

#### Xeno-canto for Birdsong and Frog Calls

1. Sign in to Xeno-canto or [register an account](https://xeno-canto.org/account/register). Complete any email verification the site requests.
2. Open [Your account](https://xeno-canto.org/account) and copy your API key.
3. In **Settings → Sound Sources**, enable **Birdsong** and choose **Xeno-canto** in **Birdsong source**, or enable **Frog Calls**. Paste the key into **Xeno-canto API key (shared)** in the tile you enabled.
4. Click **Save settings**. One saved key serves both tiles. Replacing it in either tile updates the shared key.
5. In **Sound Choices**, select **Birdsong** or **Frog Calls** as the **Background**, then save.

Wikimedia Commons Birdsong and added bird or frog recordings are available without a Xeno-canto key. See the [Xeno-canto API documentation](https://xeno-canto.org/explore/api).

#### EUMETSAT MTG Lightning Imager

1. Open the [EUMETSAT User Portal sign-in page](https://user.eumetsat.int/cas/login). Choose **Register – Create new account** if needed, then complete registration and sign in.
2. Open the [EUMETSAT Data Store](https://data.eumetsat.int/).
3. Open the menu under your username and select **API Key**. You can also open [API key management](https://api.eumetsat.int/api-key/) directly after signing in.
4. Under **User Credentials**, reveal and copy the **Consumer Key** and **Consumer Secret**. Gaiascapes exchanges these values for an access token.
5. In Gaiascapes, enable **Settings → Sound Sources → EUMETSAT MTG Lightning Imager**, paste the two values into the matching fields, and click **Save settings**.

EUMETSAT illustrates key retrieval in its [Data Access Client training guide](https://classroom.eumetsat.int/pluginfile.php/58968/mod_resource/content/1/Data%20Access%20Services%20-%20EUMDAC%20Course%20Session2.pdf). If the Data Store denies access after authentication, check **My Data Licenses** for access to MTG LI Level 2 Lightning Flashes (`EO:EUM:DAT:0691`). See the [EUMETSAT Data Store FAQ](https://user.eumetsat.int/resources/user-guides/frequently-asked-questions-for-data-store).

#### KMA lightning for South Korea

The KMA API Hub pages are in Korean. To read them in English on a computer,
right-click the page in Chrome and choose **Translate to English**, or use the
**Translate** icon in the address bar and select **English**. See [Chrome’s page translation guide](https://support.google.com/chrome/answer/173424).

1. Open the [KMA API Hub](https://apihub.kma.go.kr/). Choose **로그인** (Log in), then **회원가입** (Register) if you need an account. After signing in, open **마이페이지** (My Page) and copy your **인증키** (authentication key, called `authKey` in the API). See the [KMA API Hub registration and key guide](https://apihub.kma.go.kr/apiInfo.do).
2. Open [KMA’s raw lightning observations API](https://apihub.kma.go.kr/apiList.do?apiMov=%EB%82%99%EB%A2%B0+%EC%9B%90%EC%8B%9C%EC%9E%90%EB%A3%8C+%EC%A1%B0%ED%9A%8C&seqApi=5&seqApiSub=264). Find **1.4** (lightning observations from April 2015 onward), which lists `lgt_kma_nx1.php`. Click **API 활용신청** (Apply for API access) beside that entry and complete the application. Check that access to this specific API is active if requests are denied.
3. In **Settings → Sound Sources**, enable **KMA lightning · South Korea**, paste your authentication key into **KMA API key**, and click **Save settings**.

To hear EUMETSAT or KMA lightning, choose **Thunder** in one of the three event slots under **Settings → Sound Choices**, save, and start Continuous playback. Thunder plays when the enabled sources report observations.

## Sound Choices

Open **Settings → Sound Choices**. The listening button is on the right of the heading. The first row contains **Units**, **Announce Background**, and **Background**. Below it are three independent event tiles: **Event 1**, **Event 2**, and **Event 3**. The location-privacy checkbox is beneath the sound tiles. These controls stack on narrow screens.

![Sound Choices showing listening controls, Units, announcement voice arrows, Birdsong, and three event voices](docs/images/user-guide/06-sound-choices.png)

### Listening from another device

Open `http://<Gaiascapes-host-IP>:8769` from a device on the same LAN, then tap
**Listen on this device** in **Settings → Sound Choices**, at the right of the Sound Choices heading. **Mute this device** stops playback
in that browser without stopping the performance, the host speakers, or other
listeners. New remote pages start silent; tap Listen again after reloading.
**Play** and **Pause** control the shared soundscape on the host.

The host must be running and reachable from the listening device. Use the host’s LAN address, not `localhost` or `127.0.0.1`, on another device. The supplied launchers accept LAN connections on port **8769**; if the page will not open, check the host address, firewall, and whether the Wi-Fi network isolates clients. See [Ports and LAN access](README.md#ports) for host binding details. Listening uses the same web connection; no separate audio port needs to be opened on the LAN.

The browser combines live SuperCollider audio with the animal recordings served
by Gaiascapes. Only Gaiascapes audio is included. Update and restart both the
Gaiascapes server and its SuperCollider receiver before using this feature.
SuperCollider must run on the same host as the server. No loopback audio driver
or microphone permission is required. With SuperCollider disabled, Listen plays
animal recordings only and explains that limitation beside the button.

Keep the page open while listening. If the browser suspends audio or the
connection drops, the message beside Listen explains how to reconnect. Remote
playback has a short buffer and may lag the host speakers. Each browser controls
its own playback; listening locally as well as through host speakers can produce
an echo. Remote listeners do not advance the host's recording rotation.

Listening and muting take effect immediately and do not require **Save settings**. Closing Settings leaves device playback active. The relay supports up to **16 simultaneous listeners**; if it is full, mute an unused listener and retry.

### Selecting a sound

Use the left and right arrows beneath a tile’s artwork to move through choices. Each sound list starts with **None**, followed by the remaining choices in A–Z order. The position indicator shows the selected item’s position and the number of choices. You can also use Left/Right while a sound card has keyboard focus; Home goes to the first choice and End to the last.

Each role has its own **volume slider**, from **0–100%**, with a default of **100%**. Zero mutes that role. Select **None** to leave the role unassigned. Adjusting one role’s volume does not change the others. Every slider uses the same squared response curve: 10% gives −40 dB, 50% gives −12 dB, and 90% gives about −1.8 dB relative to that sound at 100%. Save updates sounds already playing as well as subsequent cues; Preview uses the displayed level. Synthesized voices receive gain independently of their musical velocity, including an exact zero target for mute. Different instruments and recordings still have different natural loudness.

Recorded birds, frogs, whales, and dolphins are automatically volume-normalized before playback, including previews. Louder recordings are reduced toward a quiet background level (−30 dBFS gated RMS); quiet recordings are never boosted. Peak protection also controls transitions without adding gain. The Background volume slider controls the listening level directly through Web Audio with a squared gain curve: 10% is −40 dB relative to full volume, 50% is −12 dB, and 100% is the full normalized level. Saving applies its new level immediately to the recording already playing, including during transitions. At zero volume, recordings continue advancing silently; saving a higher volume restores sound without waiting for the recording to finish. The browser analyzes each recording on first use, which can briefly delay playback, and remembers its level for the current page session. Original recordings are unchanged. This uses gated RMS loudness estimation, so recordings with very different frequency content may still sound somewhat different in loudness. A browser that cannot analyze a recording shows a playback error instead of playing it at an uncontrolled level.

**Preview** tries the displayed sound at the displayed volume. On another device, enable **Listen on this device** first to hear previews there. Synthesized previews also play through the host renderer. Recorded wildlife previews last approximately eight seconds. Preview is disabled for None. Save source, credential, or region edits before previewing them; moving to another sound and previewing it does not itself save that sound as your normal selection.

### Units

Choose **Imperial** or **Metric** to control displayed measurements, such as distance, swell height, wind speed, and temperature where shown. The Units tile is a display preference, not an audio layer. Latitude and longitude remain geographic coordinates in either setting.

### Background announcements

Open **Sound Choices → Announce Background** and set the following options
before clicking **Save settings**.

| Control | What it does |
| --- | --- |
| **Dialect** | **Use system setting** follows the language resolved for the interface and uses bundled localized names when available. Choose a specific dialect to set the pronunciation yourself. A dialect override speaks animal names and places as written in the recording catalog. |
| **Voice selector** | Use the left and right arrows to cycle through **None**, **System**, **Male**, and **Female**. **None** turns off announcements. **System** lets Gaiascapes choose from the available voices for the selected dialect. Dialects with a matching installed Apple voice are marked **macOS say** and highlighted in light green. |
| **Announcement volume** | Adjusts speech independently of the background sound. Set it to **0%** to silence speech. |

On new installations, the voice selector shows **None**, Dialect is **Use system
setting**, and announcement volume is **100%**.

During playback, the outgoing background stops, the announcement plays, and the
next background sound starts when speech finishes. For Ocean Swells and Storm
Outlook, the tile shows the new forecast location and measurements as soon as
the announcement starts, including on muted devices. The speech starts with
the location when available and skips the tile title.

| Background | What you hear |
| --- | --- |
| **Animal recordings** | The species and named recording location. Coordinate-only locations are skipped. |
| **Ocean Swells** | The location, swell height, period, compass direction, and sea surface temperature when available. If only overall wave height is available, the announcement calls it wave height. |
| **Storm Outlook** | The forecast location, atmospheric instability (CAPE), and forecast wind gusts. |

Swell height and wind speed follow **Units**. Forecast announcements omit missing
measurements. On a remote device, choose **Listen on this device** to hear
speech. Muting or stopping playback cancels speech on that device. If no
listening device joins a forecast announcement, the host starts the background
after a short wait. If speech fails, the tile reports the error and background
playback continues.

### Background choices

| Choice | Sound and dependency |
| --- | --- |
| **None** | No continuous background. Event voices can still play. |
| **Bears** | Plays bundled bear recordings; enable Bears in Sound Sources. |
| **Birdsong** | Plays recordings from the provider chosen in the Birdsong source tile. |
| **Canine Calls** | Plays bundled canine recordings; enable Canine Calls in Sound Sources. |
| **Dolphin Calls** | Plays curated dolphin recordings from the included sites. |
| **Elephants** | Plays bundled elephant calls and rumbles; enable Elephants. |
| **Feline Calls** | Plays bundled feline recordings; enable Feline Calls. |
| **Frog Calls** | Plays Xeno-canto frog recordings from the configured regions. |
| **Ocean Swells** | Generates a background from modeled swell conditions; requires Open-Meteo surf & tides. |
| **Primates** | Plays bundled primate recordings; enable Primates. |
| **Storm Outlook** | Generates a background from forecast storm conditions; requires Open-Meteo Storm Outlook. |
| **Whale Song** | Plays curated whale songs and calls from the included sites. |

Animal recordings play through the browser or desktop web view. Ocean Swells, Storm Outlook, and the event voices use the configured SuperCollider renderer. A working recording preview therefore does not by itself confirm that synthesized sounds are available.

### Event 1, Event 2, and Event 3

Each slot offers the same choices. Slot numbers do not restrict which source it follows.

| Choice | Trigger |
| --- | --- |
| **None** | Leaves this event slot silent. |
| **Earthquake** | USGS earthquake observations, rendered as a low-frequency earthquake sound. |
| **Seismic Tone** | USGS earthquake observations, rendered as a tonal voice. |
| **Thunder** | Observed lightning from enabled NOAA GOES GLM, EUMETSAT MTG, or KMA sources. |
| **Tidal Tone** | A 2.4-second centered chime at modeled tide turns from Open-Meteo surf & tides. It uses the same sound as Preview. The Event slot volume controls its level. |

Selecting the same sound in multiple event slots creates multiple voices for matching events, each with its own volume. It does not select different geographic regions for those slots.

An older saved configuration may show **Retired sound**. It remains available as the current selection until you choose a replacement; it is not a new sound to configure.

### Lightning sample rate

A **lightning sample rate** slider appears under event slots assigned to Thunder. Its range is **1–11**. A value of 1 uses every available flash selected for sonification; larger values thin the sound stream to approximately every Nth flash. For example, 5 is roughly one in five. This reduces sound density, rather than changing audio quality or the provider’s polling interval.

The setting is shared: changing it under one Thunder slot updates the other visible sample-rate sliders. Each event slot’s volume remains independent.

## Sound Locations

Open **Settings → Sound Locations**. The catalog tabs are alphabetized: Birdsong, Dolphin Calls, Frog Calls, Ocean Swells, Storm Outlook, and Whale Song. Selecting a tab edits that sound’s locations; it does not change the Background choice.

### Editable location catalogs

![Pacific-centered Ocean Swells location editor with numbered markers, names, coordinates, and Sound location order below the map](docs/images/user-guide/07-ocean-locations.png)

Ocean Swells, Storm Outlook, Frog Calls, and Birdsong using Xeno-canto each have **19 locations**. These catalogs are independent.

1. Choose the sound’s tab.
2. Select a numbered map marker or the numbered button beside a location in the list. The list is alphabetized by location name; the number links the row to its map marker.
3. Click another position on the map to move the selected location, or edit its **Lat** and **Lon** fields directly.
4. Edit **Name** to give it a meaningful label. Moving a point on the map initially labels it with its new coordinates. Names can be up to 80 characters.
5. Click **Save settings** to apply the edited catalog.

Latitude ranges from **−90 to 90**; longitude ranges from **−180 to 180**. Negative values mean south and west. Keep 19 distinct locations. Ocean Swells points should be at appropriate marine locations; a point on land may not produce usable marine forecasts.

![Frog Calls region editor](docs/images/user-guide/08-frog-locations.png)

For **Frog Calls** and **Xeno-canto Birdsong**, each point is a search center with a **100 km radius**. A named region is not a guarantee that suitable recordings exist there. The displayed playback location comes from the actual recording metadata, so it can differ from the center you entered. Frog searches accept short and ungraded recordings with supported CC BY or CC BY-SA licenses; availability still depends on geographic coverage and usable metadata.

### Birdsong using Wikimedia Commons

![Birdsong’s curated Commons locations with read-only coordinates](docs/images/user-guide/11-commons-locations.png)

Commons uses **68 recordings across 19 curated locations**, with multiple recordings at 17 locations and a single verified recording at two. Each return to a location advances to its next recording. Names and coordinates are read-only, and Restore defaults is disabled for this view. To use editable Birdsong regions, choose **Xeno-canto** in the Birdsong source tile and provide the shared key. Gaiascapes retains the separate Xeno-canto location catalog when you switch providers.

### Whale Song and Dolphin Calls

![Whale Song’s current recording-site selection](docs/images/user-guide/09-whale-locations.png)

These tabs list verified archive sites, not movable search centers. Use **Include in playback** to include or exclude a site from the rotation. Keep at least one site selected. The count shows how many sites are included. The numbered button or map marker identifies the site; the checkbox controls whether it plays. Names and coordinates are read-only.

| Catalog | Available sites and regions |
| --- | --- |
| **Whale Song** | **19 sites**, with 29 natural-speed recordings of at least 11 seconds across California, the Hawaiian Islands, the Olympic Coast, Gray’s Reef, Papahānaumokuākea, and Stellwagen Bank. |
| **Dolphin Calls** | **19 sites**, with 32 recordings of at least five seconds from 11 NOAA sites and archives in Australia, Italy, Spain, Portugal, Brazil, Mexico, China, and the MBARI MARS observatory. |

![Dolphin Calls’ selectable hydrophone sites](docs/images/user-guide/10-dolphin-locations.png)

Map points identify documented recording locations or approximate study regions, not exact animal positions. Site codes such as HI01 distinguish NOAA recording stations. Each site lists its recording count; single-recording sites repeat on each pass. Playback visits included sites and rotates through available clips at a site. These recordings are archived examples; they are not live hydrophone streams or worldwide searches.

### Restore defaults

**Restore defaults** resets the active catalog in the editor. For editable catalogs, it restores the default 19 points. For Whale Song and Dolphin Calls, it includes every available site again. Click **Save settings** to persist the reset. It does not reset every sound’s catalog at once.

## Display

### Language

Open **Settings → Display → Language**. **System** is the default and uses
the viewing browser or desktop webview’s language preference. **English**
forces US English on this installation. Click **Save settings** to reload the
interface in the selected mode.

System supports English, Modern Standard Arabic, German, Latin American Spanish,
Canadian French, Hindi, Indonesian, Italian, Japanese, Javanese, Dutch, Polish,
Brazilian Portuguese, Sundanese, Ukrainian, and Simplified Chinese. A supported
language can use your regional date and number conventions. Unsupported languages and Traditional Chinese
use English interface text. Map controls and dialogs follow the selected
language. The offline map magnifier shows localized place names where available.
The animal companion opens the corresponding Wikipedia article when one exists,
and labels an English fallback.

Indonesian has a matching voice on macOS and in eSpeak NG. With **Use system
setting**, Javanese and Sundanese use localized names where available and the
Indonesian voice. The announcement settings report that voice fallback.

### Theme

Open **Settings → Display** and choose **Earth** (light brown), **Wind** (light yellow), **Fire** (light red), or **Water** (light blue). The palette applies to the main view and dialogs immediately, and a **Theme applied.** notification confirms the change.

![Display settings with the Water theme and Paint background animation selected](docs/images/user-guide/13-display.png)

Theme previews immediately. Click **Save settings** to store it in this installation’s `data/config.json`; it is restored when the desktop app restarts or a browser reconnects.

### Background Animation

Below Theme, choose **Burst** for colors that expand and fade with each background sound, **Paint** to retain full-size colors around the map's perimeter, or **Murmuration** for a translucent cloud of tiny flying particles flowing around the map's outline. The cloud stretches and folds continuously, pauses while the tab is hidden, and becomes still when reduced motion is preferred. Its own **Color Palette** blends gradually through Natural, Aurora, Wildflower, or Pastel colors; Random cycles through hues. Paint layers colors over 19 background location visits, then clears them as the next round begins. Event bursts and map animations keep their usual timing.

**Color Palette** offers **Natural** (the existing sound colors), **Aurora**, **Wildflower**, and **Pastel**. The additional palettes provide a different shade for each of the 19 location visits. Both selectors sit beneath **Paint** and apply only to Paint animation. **Paint Shape** offers **Bloom** (soft circles), **Watercolor** (irregular washes), **Ribbon** (curved strokes), and **Spiral** (coiled strokes). **Random** is available in both selectors. Each new paint layer independently chooses a palette or shape for each selector set to **Random**. Existing layers keep their resolved random choices. Changing palette or shape updates existing paint immediately without restarting the round.

The animation section has four columns for **Animations**, **Bursts**, **Paint**, and **Murmuration**. **Animations** selects **Background** (the default), **Events**, or **Background & Events** for the visible color effects in Paint and Murmuration. Burst shows both event and background effects. Audio and map markers continue unchanged. Hidden paint still advances through the 19-location round.

During background recording playback, louder passages strengthen the background bursts, brighten every visible paint stroke together, and brighten the murmuration. The effects follow the recording volume and crossfades, ease back during quiet passages, and stay at their usual intensity when reduced motion is enabled.

The animation, palette, shape, and Animations choices preview immediately. Click **Save settings** to store them with the installation and restore them after restart. Switching modes clears the accumulated paint; reloading starts a fresh canvas.

### Map

Below Background Animation, **Projection Model** changes both the main map and the location editor:

| Projection | Appearance |
| --- | --- |
| **Robinson** | A familiar rounded world map balancing the shapes of continents and oceans. |
| **Eckert IV** | An equal-area world map, useful when comparing the relative areas of regions. |

Changing projection does not move stored geographic coordinates or change which region supplies sound. Save settings to retain the preference.

In **Settings → Display → Map**, choose a **Projection Model** and a **Map View**:

| Map View | Center longitude |
| --- | --- |
| **0° longitude centered** | Greenwich meridian; the default. |
| **90° east longitude centered** | 90° E. |
| **90° west longitude centered** | 90° W. |
| **180° longitude centered** | The antimeridian, centering the Pacific. |

![Map View expanded to show all four center-longitude choices](docs/images/user-guide/20-map-view-options.png)

Changing either selector updates both maps immediately. Terrain, grid lines, markers, and coordinate picking follow the selected view; the location catalogs keep their geographic coordinates. Click **Save settings** to remember the map preferences for this installation. Closing without saving leaves the preview visible in the current page; reloading restores the saved settings.

![Main map with 180° longitude at its center](docs/images/user-guide/21-pacific-map.png)

## Event History

Open **Settings → Event History**, the last menu option, to inspect recent activity. Rows show the event type, place, measurements or recording title, associated sound, and time. The list is a presentation of recent activity, not a complete inventory of downloaded recordings. Individual lightning flashes are omitted from the visible history list; they can still trigger sound and map activity. **No events in this history window** means there is no activity to list for the current window.

![Event History in a new session with no captured events](docs/images/user-guide/02-event-history.png)

## Mobile and iPhone Home Screen

On narrow screens, the playback controls and gear remain stacked and centered below the title. The status tiles stack beneath the main content. Scroll down to see any tiles that extend below the screen.

![Narrow-screen map with the playback controls and Pacific-centered map](docs/images/user-guide/16-mobile-map.png)

![The same narrow-screen page scrolled down to its stacked sound tiles](docs/images/user-guide/22-mobile-status.png)

In Settings, the section buttons move above the content. The listening button is in the Sound Choices heading. Units, Announce Background, Background, and the event tiles stack below it. Scroll inside the settings content to reach the lower controls. The **×** remains in the dialog header and **Save settings** in its footer.

![Mobile Sound Choices with the listening button in its heading and Units below](docs/images/user-guide/17-mobile-listening.png)

To add Gaiascapes to an iPhone Home Screen:

1. Open the running host’s LAN URL in **Safari**.
2. Open Safari’s **Share** menu and choose **Add to Home Screen**. If it is missing, use **Edit Actions** to add it.
3. Keep **Open as Web App** enabled if Safari offers that option, then tap **Add**. See [Apple’s Home Screen web-app instructions](https://support.apple.com/en-gb/guide/iphone/iphea86e5236/ios).
4. Open the new Gaiascapes icon and use **Settings → Sound Choices → Listen on this device** to enable audio.

Gaiascapes supplies its app artwork for the Home Screen icon. If an existing shortcut still shows a letter, remove that shortcut and add it again from the refreshed site after updating the host. The Home Screen app still connects to the running host; it is not an offline installation. Keeping the phone on the LAN is required, and backgrounding or locking the phone may interrupt audio.

## Gaiascapes Game

Turn an animal background into an identification quiz: show the picture first,
offer the recording as a second clue, then reveal the answer. One person hosts
the game and controls when clues and answers appear.

### Set up the quiz

Complete setup before showing the screen to the players.

1. In **Settings → Sound Sources**, enable the animal recording source you want
   to use.
2. In **Sound Choices**, select that animal source as **Background**. Set
   **Announce Background** to **None** so spoken names stay hidden. Set
   **Event 1**, **Event 2**, and **Event 3** to **None** to avoid unrelated sounds
   during the quiz. Set a comfortable Background volume and save settings.
   If needed, select **Listen on this device** for the browser presenting the quiz.
3. In **Sound Locations**, set **Sound location order** to **Random**, then save.
   Random changes the order of sites within the selected background collection;
   it does not mix different background sound choices. Mammal sources keep their
   fixed recording sites.
4. Press **Pause**. The map shows the recording location as a visual clue.
5. Set the background status tile’s **Reveal / Hide** selector to **Hide**.
6. Press **Next** to play the first animal recording. Once
   the picture card appears, set its selector to **Hide** too. The picture and
   location pointer stay visible, but its caption and credits are concealed.

The screen is now ready for the players. Keep the picture card’s Wikipedia
article closed until you are ready to reveal the answer.

### Play a round

1. **Guess from the picture and sound.** Next shows the animal and plays its
   recording. With announcements disabled, players hear the animal call.
2. **Reveal the answer.** When someone identifies the animal correctly or no
   one can identify it—select **Reveal** on the picture card and background
   status tile. Read the displayed animal name and recording location together.
   Some recordings identify only a broad animal group; use the displayed name
   as the answer rather than requiring an unsupported exact species.
3. **Start the next round.** Return both selectors to **Hide**, then press
   **Next**. The next animal plays with its identifying information hidden.

Reveal/Hide choices remain in effect as animals change, but reloading the page
resets them to Reveal. If you reload, hide both sets of information again before
continuing. To change the animal category, choose another enabled Background
in Sound Choices, save, and prepare the next round with Next.

### Game controls

Use the Previous, Play/Pause, and Next icons beside the title to control the continuous
soundscape. Device listening remains a separate setting.

Each status tile has a **Reveal / Hide** selector beside its title. Reveal is the
default. Hide conceals its information, links, and detail tooltip while keeping
the title and equal-sized tile visible. Choices apply to the current page; reloading returns to Reveal. New status
updates remain hidden until the player selects Reveal.

### Sound location order

In **Settings → Sound Locations**, choose **Sequential** (the default) or **Random** in **Sound location order**, below the map and location list, then save settings. Projection Model is in **Display → Map**. Random visits each background location once
per shuffled round, then reshuffles; recordings continue to the next clip at each
site on subsequent rounds. It applies to birds, frogs, whales, dolphins, the mammal collections, ocean
swell, and storm outlook. Actual recording coordinates remain unchanged.
Realtime earthquake, thunder/lightning, and tidal events are not randomized.
Changes take effect on the next background visit without interrupting a recording.

The animal image tile has its own top-center **Reveal / Hide** selector, initially
Reveal. Hide conceals the caption and credits while keeping the image and its
map pointer visible; it stays selected
as animals change. **Next** plays the next recording in the configured Sequential
or Random order and follows the saved announcement setting.
Next requires an enabled animal recording background.

![Quiz view with the Redpoll image and location pointer visible while its caption, credits, and background status details are hidden](docs/images/user-guide/19-map-hidden-information.png)

## Status and troubleshooting

| What you see or hear | What it means and what to check |
| --- | --- |
| **Remote page will not open** | Verify the host is running, use its LAN IP with port 8769, and check firewall and Wi-Fi client isolation. |
| **Listening stops after locking the phone or switching apps** | Return to Gaiascapes and follow the message beside Listen to reconnect. Browser audio can be suspended in the background. |
| **No background selected** | Background is set to None. |
| **Awaiting background** | No matching background cue is available yet. This alone does not identify a provider failure. Check that playback is running and the source is enabled. |
| **Looking for … recordings…** | A recording lookup or download is underway. First-use requests can take longer than cached playback. |
| **No suitable recordings … within 100 km …** | The lookup completed without a recording that meets the region and compatibility requirements. Continuous playback advances to the next region on a later cycle. Adjust a search center if needed; the app does not substitute another animal group or a recording outside the region. |
| **Rejected key, denied access, or rate limit** | Check the credential instructions above. Respect a displayed retry delay. Replacing the shared Xeno-canto key affects both Birdsong and Frog Calls. |
| **Preview reports a provider error** | Source selection, credentials, geography, or download availability prevented a preview. The error should explain the reason. |
| **Recording is ready, but silent** | Check the Background volume, media volume, and browser/site audio permissions. On a remote device, tap Listen on this device to permit playback. Gaiascapes requests a media playback session on supported browsers so iPhone Silent Mode does not mute explicit listening. With an older browser or app version, try turning Silent Mode off, then reconnect. |
| **Recordings work but synthesized sounds are silent** | For LAN listening, restart the updated SuperCollider receiver on the Gaiascapes host and tap Listen again. Check the configured renderer and audio output for host playback. |
| **Event voices are quiet while the background plays** | Events are intermittent. Check the event slots, their volumes, and their corresponding source switches. Thunder requires observed lightning; Tidal Tone requires a modeled tide turn. |
| **A saved sound has no effect** | Confirm the save succeeded and inspect the running version. The app can only show features present in that running release. |

Automatic source-recovery notices can appear when an environmental feed fails or recovers. A source problem does not necessarily stop other enabled sources. A cached recording can remain playable even while new network lookups are unavailable.

## Location privacy

Gaiascapes estimates the host’s location from its public IP address using
`ipapi.co`, with `ipwho.is` as a fallback. In **Settings → Sound Choices**,
clear **Show this host’s approximate location on the map** and save to stop
these lookups and hide the host marker. Environmental events, audio, and LAN
access continue to work. The marker shows the location of the computer running
Gaiascapes. When enabled, the IP lookup sets location 1 for Xeno-canto Birdsong
and Storm Outlook at startup. Frog Calls uses its verified defaults or your
edited regions. The setting applies to the installation. Other open browsers
may need a refresh to remove a previously displayed marker. See [Privacy](Privacy.md)
for details.

## Screenshot image credit

The Redpoll photograph in the mobile and quiz screenshots is
[Carduelis flammea CT6](https://commons.wikimedia.org/wiki/File:Carduelis_flammea_CT6.jpg)
by [Cephas](https://commons.wikimedia.org/wiki/User:Cephas), used under
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
It is scaled and cropped by the application’s image card. The photograph retains
its license. The photograph’s location is separate from the recording location
shown on the map; the screenshot uses the Commons recording selected by Next.

The README screenshot shows a humpback whale photograph by Robert Schwemmer
of NOAA. The photograph is in the public domain.
[Image credit](https://commons.wikimedia.org/wiki/File:Humpback_whale_breaching.PNG).
