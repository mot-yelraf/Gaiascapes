# Bundled dolphin excerpts

Each bundled dolphin excerpt is a continuous section of a field recording at
its original speed and pitch. Gaiascapes removed the recorder's DC offset and
applied a constant gain before encoding the excerpts as 48 kHz mono 16-bit PCM.
The catalog records the source URLs, checksums, excerpt offsets, and gain.

## Xiamen Bay

Weijie Fu, Xuming Peng, Fuxing Wu, Fei Zhang, Chuang Zhang, Wenjie Xiang,
Zhongchang Song, and Yu Zhang (2025). *Acoustic recordings of underwater
vocalizations of Indo-Pacific humpback dolphins in Xiamen Bay, China*.

The Indo-Pacific humpback dolphin whistle excerpts come from
`Original Audio File.zip`, with calls identified using `WhistleParameters.csv`.
Dates and coordinates come from `Results.csv`. The source WAVs were resampled
from 576 kHz. [Dataset](https://doi.org/10.6084/m9.figshare.29143727),
[paper](https://doi.org/10.1038/s41597-025-06253-5), and
[CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/).

## Adriatic Sea

Rocco De Marco and colleagues recorded bottlenose dolphin whistles off Ancona,
Italy. The excerpts begin at 915 and 4974 seconds into `full_recording.wav`
and were resampled from 192 kHz. The map uses the approximate center of the
published tow track. [Source recording](https://doi.org/10.6084/m9.figshare.21613938),
[paper](https://doi.org/10.1038/s41597-023-02547-8), and
[CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/).

## NOAA/Navy SanctSound

Five dolphin excerpts come from CI04 in the Channel Islands, OC02 on the
Olympic Coast, and PM01 and PM05 in Papahānaumokuākea. The FLAC sources were
recorded at 48 kHz. Deployment
metadata identifies the hydrophone locations and scientific contributors.
[NOAA OC02 dolphin detections](https://data.noaa.gov/metaview/page?header=none&view=getDataView&xml=NOAA%2Fnmfs%2Fswfsc%2Ferd%2Ferddap%2F%2Fiso%2Fxml%2FnoaaSanctSound_OC02_02_dolphins_1h_iso19115.xml),
[Dataset](https://doi.org/10.25921/saca-sp25) and
[CC0 1.0 license](https://creativecommons.org/publicdomain/zero/1.0/).

# SanctSound whale excerpts

The twelve whale recordings are contiguous NOAA/Navy SanctSound
excerpts released under CC0 1.0.
Deployment metadata identifies the hydrophone positions and chief scientists.
The catalog records each original FLAC URL, archive checksum, excerpt start
in seconds from the start of the FLAC, and the checksum of the bundled WAV.
[Original dataset](https://doi.org/10.25921/saca-sp25)
and [CC0 1.0 license](https://creativecommons.org/publicdomain/zero/1.0/).

The first seven excerpts retain original speed. They were resampled to 24 kHz mono 16-bit PCM,
band-pass filtered to reduce background noise, adjusted to comparable playback
levels, and faded over 100 ms at both ends. The catalog records the filter and
gain for each excerpt. NOAA's hourly detections guided selection of the two PM05
excerpts, which were screened for repeated vocalizations in the original audio.
[PM05 humpback detection record](https://catalog.data.gov/dataset/humpback-whale-sound-production-recorded-at-sanctsound-site-pm05_01).

Five replacement humpback recordings from CI05, MB01, SB02, and SB03 retain the
original 48 kHz sample rate, speed, and pitch. Each is a contiguous excerpt with
recorder DC offset removed and a constant gain applied. The catalog records the
gain and original file offset for each recording.
[NOAA SB02 humpback detections](https://storage.googleapis.com/noaa-passive-bioacoustic/sanctsound/products/detections/sb02/sanctsound_sb02_12_humpbackwhale_1d/data/SanctSound_SB02_12_humpbackwhale_1d.csv).
