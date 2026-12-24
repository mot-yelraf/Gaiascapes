# Third-Party and Data Notices

Gaiascapes source code is distributed under the GNU General Public License,
version 3 only (`GPL-3.0-only`), in [LICENSE](LICENSE).
Third-party software, platform components, services, and data remain
subject to their own licenses and terms. The Gaiascapes license does not replace
those terms.

## Python dependencies

Gaiascapes declares its direct runtime dependencies in `pyproject.toml` and
mirrors them in `requirements.txt`:

| Package | Purpose | License |
| --- | --- | --- |
| EUMDAC | EUMETSAT Data Store access | MIT |
| FastAPI | HTTP application and API routing | MIT |
| Uvicorn | ASGI server | BSD-3-Clause |
| Jinja2 | HTML template rendering | BSD-3-Clause |
| netCDF4 | NOAA GLM NetCDF parsing | MIT |
| pywebview | Native desktop web-view window | BSD-3-Clause |

The optional development dependencies are HTTPX (BSD-3-Clause) and pytest
(MIT). These packages may install transitive Python packages and native
libraries, each governed by its own license. Preserve the license metadata and
notices supplied with installed packages when redistributing an assembled Gaia
Scape runtime.

Package versions and dependency relationships can change within the ranges in
`pyproject.toml`; the metadata installed with each distribution is the
authoritative notice for that version.

## SuperCollider

Gaiascapes can send OSC cues to SuperCollider for audio synthesis. SuperCollider
is optional, is not bundled in this repository, and is licensed separately under
GPL-3.0-or-later. See:

<https://github.com/supercollider/supercollider>

The Gaiascapes service, event history, and web UI continue to operate without
SuperCollider. A system package, application bundle, or other redistributed
SuperCollider binary must retain the notices and corresponding source offer
required by its distributor and license.

The native macOS and Windows installer builds include private SuperCollider
3.14.1 binaries from its official release, with the matching upstream source
archive and the notices supplied in that release. Linux installer packages
declare distribution-managed SuperCollider dependencies instead. Build downloads
and their pinned checksums are recorded in `packaging/audio.py`.

## Desktop platform components

pywebview uses web-view components supplied by the host platform. On Linux and
Raspberry Pi OS these commonly include GTK 3, WebKitGTK, and PyGObject; macOS
uses the operating system's web-view framework. Gaiascapes does not relicense
these components. System packages and operating-system frameworks remain under
their respective distribution terms.

## USGS earthquake data

Gaiascapes retrieves the U.S. Geological Survey Earthquake Hazards Program's
GeoJSON summary feed and adapts selected event fields into normalized Gaia
events. USGS earthquake data and products are public-domain U.S. government
material unless a particular item says otherwise.

- Feed information: <https://earthquake.usgs.gov/earthquakes/feed/>
- ANSS data and products policy:
  <https://www.usgs.gov/media/files/anss-data-and-products-policy>

Credit: U.S. Geological Survey, Earthquake Hazards Program. Use of USGS names
or data does not imply USGS endorsement of Gaiascapes.

## NOAA GOES GLM lightning data

Gaiascapes retrieves NOAA GOES-East and GOES-West Geostationary Lightning
Mapper Level 2 LCFA products from NOAA's public object-storage buckets. It
normalizes quality-accepted flashes and may store or sonify a sampled subset.

NOAA-produced data are public-domain U.S. government material unless marked
otherwise. NOAA requests acknowledgement as the source and prohibits use that
implies endorsement or presents modified material as an official NOAA product.

- GOES data access: <https://www.noaa.gov/information-technology/open-data-dissemination>
- NOAA copyright guidance: <https://sos.noaa.gov/copyright/>

Credit: NOAA/NESDIS GOES-R Series Geostationary Lightning Mapper. Gaiascapes's
normalization, filtering, sampling, visualization, and sonification are not
official NOAA products.

## EUMETSAT MTG Lightning Imager data

Gaiascapes can retrieve the EUMETSAT Meteosat Third Generation Lightning
Imager Level 2 Lightning Flashes collection through the user-authenticated Data
Store. The source normalizes and samples the observations for local display,
storage, and sonification.

The collection is offered as free and unrestricted data under Creative Commons
Attribution 4.0 (CC BY 4.0):

- Collection: <https://user.eumetsat.int/catalogue/EO%3AEUM%3ADAT%3A0691>
- EUMETSAT data access: <https://user.eumetsat.int/data-access/data-store>
- CC BY 4.0: <https://creativecommons.org/licenses/by/4.0/>

Credit: Contains modified EUMETSAT Meteosat Third Generation Lightning Imager
data. Gaiascapes is not an official EUMETSAT product and is not endorsed by
EUMETSAT.

## Open-Meteo forecast and marine data

Gaiascapes retrieves modeled weather and marine data from the Open-Meteo
Forecast and Marine APIs. Open-Meteo API data are offered under the Creative
Commons Attribution 4.0 International license (CC BY 4.0):

- Open-Meteo license and model-source details: <https://open-meteo.com/en/license>
- [Open-Meteo Marine API](https://open-meteo.com/en/docs/marine-weather-api) provides Météo-France sea surface temperature generated using [E.U. Copernicus Marine Service Information](https://doi.org/10.48670/moi-00016).
- CC BY 4.0: <https://creativecommons.org/licenses/by/4.0/>

Attribution: Contains adapted data from Open-Meteo and its contributing
national weather services. Gaiascapes selects locations and variables, derives
normalized swell, tide-turn, and storm-potential events, and transforms those
events into visual and musical output. These adaptations are not endorsed by
Open-Meteo or its contributing model providers.

Open-Meteo marine and forecast values are model output. They are not observed
lightning strikes and are not suitable for navigation. Individual upstream
datasets named on the Open-Meteo license page may carry additional attribution
or source terms that remain applicable.

## Wikimedia Commons birdsong

Gaiascapes can resolve and locally cache birdsong recordings from Wikimedia
Commons through its keyless public API. The installer downloads the curated
recordings and their attribution into the selected installation's local data
directory; playback uses those files without contacting Commons. The recordings
are not bundled in the Python package. Each recording remains under the license shown
on its Commons file page; Gaiascapes accepts only public-domain, CC0, CC BY, and
CC BY-SA files and displays the creator, license, and source link in the interface.

Xeno-canto Birdsong and Frog Calls accept CC BY, CC BY-SA, and CC BY-NC-SA
recordings. Each recording retains its creator credit, license link, and
Xeno-canto source link in the existing attribution display. CC BY-NC-SA audio
is for noncommercial use; shared adaptations must meet its ShareAlike terms.
These recording licenses are separate from the application's GPL-3.0-only license.
See <https://creativecommons.org/licenses/by-nc-sa/4.0/>.

Redistributors remain responsible for preserving each recording's attribution and
license information and for satisfying any share-alike terms that apply to the
recording itself.

- Commons reuse guidance: <https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia>
- MediaWiki API etiquette: <https://www.mediawiki.org/wiki/API:Etiquette>

## Approximate system location

Gaiascapes requests an approximate location for the host's public IP from
`ip-api.com` over HTTP, with `ipapi.co` and `ipwho.is` as HTTPS fallbacks.
The location estimate is cached in memory and can seed saved sound locations.
Gaiascapes does not store the host’s IP address from the lookup. The free
`ip-api.com` endpoint is for noncommercial use. Each provider’s terms and
privacy policy apply. [ip-api.com API documentation](https://ip-api.com/docs/api:json)

## Localized wildlife names

Bundled species display names are drawn from corresponding Wikipedia article
titles through [Wikimedia language links](https://www.mediawiki.org/wiki/API:Langlinks).
The animal companion links to the selected article and its attribution.

## Natural Earth map data

The world coastline geometry embedded in `assets/gaia-scape-icon.svg` and
`src/gaiascapes_host/static/gaia-scape-icon.svg` is adapted from Natural Earth
1:110m vector data and projected to Robinson coordinates. Natural Earth states
that all of its raster and vector map data are in the public domain:

<https://www.naturalearthdata.com/about/terms-of-use/>

The offline `world-terrain-robinson.png` and `world-terrain-eckert_iv.png`
images are reprojected from Natural Earth I with Shaded Relief and Water
(`NE1_50M_SR_W`, version 3.2.0). They show generalized land cover, relief, and
bathymetric colors, rather than live conditions or precise depth measurements.
Rebuild them with `python scripts/build_map_terrain.py /path/to/NE1_50M_SR_W.zip`
using Pillow and NumPy (build-time dependencies only).

- Source: <https://www.naturalearthdata.com/downloads/50m-raster-data/50m-natural-earth-1/>
- Archive: <https://naturalearth.s3.amazonaws.com/50m_raster/NE1_50M_SR_W.zip>

The offline map magnifier uses Natural Earth I with Shaded Relief and Water
(`NE1_LR_LC_SR_W`) and Populated Places (version 5.1.2).
The terrain is resized and split into JPEG tiles. The place data retains
names and coordinates, ordered by Natural Earth's scale rank and population.
Place-name overlays use Natural Earth’s language-specific name fields.
The Javanese and Sundanese overlays use Latin-script place labels from
[Wikidata](https://www.wikidata.org/wiki/Wikidata:Licensing), matched to
Natural Earth’s populated places.
To rebuild the assets, run
`python scripts/build_map_magnifier.py NE1_LR_LC_SR_W.zip ne_10m_populated_places.zip`
with Pillow and pyshp installed.

- Terrain archive: <https://naturalearth.s3.amazonaws.com/10m_raster/NE1_LR_LC_SR_W.zip>
- Place archive: <https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_populated_places.zip>

Credit: Made with Natural Earth. The geometry has been transformed and styled
for Gaiascapes; Natural Earth does not warrant its accuracy or endorse this
project.

## Gaiascapes visual and audio assets

### Bundled SanctSound whale recordings

Twelve recordings from the NOAA/Navy SanctSound Raw Passive Acoustic Data archive
are distributed under CC0 1.0. The catalog records the deployment credits,
source audio URLs, and processing for each file.
[Dataset citation and processing details](src/gaiascapes_host/recordings/README.md)
and [NOAA license statement](https://www.fisheries.noaa.gov/inport/item/80342#accessInformation).

### Supplementary dolphin recordings

The marine catalog retains per-recording source URLs, creators, license URLs,
and checksums. These source licenses apply independently of the application:

- Sarah Marley, Christine Erbe, and Chandra Salgado Kent: Fremantle dolphin
  whistles, CC BY 4.0, <https://doi.org/10.6084/m9.figshare.5011637>.
- Rocco De Marco and colleagues: Adriatic dolphin whistles, CC BY 4.0,
  <https://doi.org/10.6084/m9.figshare.21621345>. The application bundles two
  additional excerpts from <https://doi.org/10.6084/m9.figshare.21613938>.
- Lydia Chaparro Elias and colleagues (ICM-CSIC and Associació Cetàcea):
  Catalan dolphin recordings, CC BY 4.0,
  <https://doi.org/10.5281/zenodo.15658353>.
- Félix Blume: Rio Tefé and Punta Allen dolphin recordings, CC0,
  <https://freesound.org/people/felix.blume/sounds/408555/> and
  <https://freesound.org/people/felix.blume/sounds/161691/>.
- August Sandberg: dolphins recorded above water off Portugal, CC BY-NC 4.0,
  <https://freesound.org/people/AugustSandberg/sounds/202489/>.
- Monterey Bay Aquarium Research Institute: Pacific white-sided dolphin calls,
  CC BY-NC 4.0, <https://freesound.org/people/MBARI_MARS/sounds/404148/>.
- Weijie Fu and colleagues: Xiamen dolphin whistles, CC BY 4.0,
  <https://doi.org/10.6084/m9.figshare.29143727>. The application bundles
  excerpts from the original field recordings.
- NOAA/Navy SanctSound: Channel Islands, Olympic Coast, and Papahānaumokuākea dolphin
  excerpts, CC0 1.0, <https://doi.org/10.25921/saca-sp25>.

[Bundled dolphin excerpts and processing details](src/gaiascapes_host/recordings/README.md).

CC BY-NC recordings are restricted to noncommercial use. Freesound MP3 previews
retain their source licenses. Conversion to a browser-compatible format does
not change the source recording's license.

### Waterfall, stream, and river recordings

The Waterfall catalog bundles 27 Freesound high-quality MP3 derivatives.
Each file retains the original recording's CC0 1.0, CC BY 4.0, or CC BY 3.0
license. The [Waterfall recording credits](src/gaiascapes_host/recordings/WATERFALL_CREDITS.md)
identify each recording, creator, source, and license.

### Project assets

Except for the Natural Earth map data and attributed recordings identified above, Gaiascapes's icons,
styles, templates, and SuperCollider synth definitions are project assets
distributed under the repository's `LICENSE`. The PNG and ICO desktop icons are
derived from the Gaiascapes SVG artwork.

No remote data provider, dependency author, model contributor, or platform
vendor endorses Gaiascapes. Provider data can be delayed, incomplete, revised,
or unavailable and should not be relied upon for emergency response, safety,
marine navigation, or other high-stakes decisions.

## Optional eSpeak NG announcements

[eSpeak NG](https://github.com/espeak-ng/espeak-ng) is separately installed and
invoked as a command-line program to render recorded-sound labels. It is licensed
under GPL version 3 or later; see its [license information](https://github.com/espeak-ng/espeak-ng#license-information).
Gaiascapes does not bundle the executable or voice data. Preserve upstream
licenses when distributing eSpeak NG with an assembled installation.

## Optional SuperCollider Say quark

[Say](https://github.com/adcxyz/say) is separately installed and wraps the macOS
`say` utility. Gaiascapes loads the installed quark in an isolated language worker;
its source and Apple voices are not bundled with Gaiascapes. Consult upstream
terms before redistributing either dependency.

## Bundled mammal recordings

Recordings from Freesound, Wikimedia Commons, the National Park Service, PLOS,
iNaturalist, and the Montana State University Acoustic Atlas are redistributed
under their respective public-domain or Creative Commons terms. Some bear
recordings carry NonCommercial terms. See per-file creators, source links,
licenses, recording context, and edits in
[MAMMAL_CREDITS.md](src/gaiascapes_host/recordings/MAMMAL_CREDITS.md).
Checksums and provenance are retained in `src/gaiascapes_host/mammal_catalog.json`.
