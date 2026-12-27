# Open music dataset: datasheet

Audio fingerprints, genres and mood values for the most listened recordings on ListenBrainz. It is built only from open sources and holds no audio. The format follows Gebru et al., "Datasheets for Datasets" (2021).

## Motivation

The dataset is for learning to predict mood values and genres from audio, as an educational and research resource. It was made because public sets with mood values usually take those values from Spotify's API, which may not be used to train models.

## Composition

One row per recording. A recording appears once, even if it is on several albums.

| Column | Type | Source |
|---|---|---|
| `mbid` | string | MusicBrainz recording ID |
| `isrc` | string | MusicBrainz (the lowest ISRC when a recording has several) |
| `title`, `artist`, `artist_mbid` | string | MusicBrainz |
| `year` | int, nullable | First release year in MusicBrainz |
| `length_ms` | int, nullable | MusicBrainz |
| `listen_rank` | int | Rank in ListenBrainz's all-time site-wide recording stats |
| `genres` | list of string | MusicBrainz and ListenBrainz tags mapped to the app's genre vocabulary, best first |
| `families` | list of string | Broad families of those genres (Pop, Rock, Electronic, Desi, and others) |
| `deezer_bpm` | float, nullable | Deezer's tempo for the track |
| `rb_energy`, `rb_valence`, `rb_danceability`, `rb_acousticness`, `rb_instrumentalness`, `rb_speechiness`, `rb_liveness` | float, 0 to 1 | ReccoBeats' analysis of the Deezer preview |
| `rb_tempo` | float, BPM | Same |
| `rb_loudness` | float, dB | Same |
| `clap` | list of 512 float32 | CLAP (`laion/larger_clap_music`) embedding of the Deezer preview |

Splits are `train` (about 80%), `validation` (10%) and `test` (10%). The split is chosen by a hash of the artist's MusicBrainz ID, so no artist is in two splits. `stats.json` gives the counts for each release.

Missing values: a recording without an ISRC or a Deezer preview is left out. A recording whose tags do not map to any known genre has an empty `genres` list.

## Collection

`cratekeeper dataset --size N` reads ListenBrainz's top `N` recordings, then looks up each one in MusicBrainz (20 per request, 1 request a second) and ListenBrainz (50 per request). It downloads the 30-second Deezer preview once per ISRC, embeds it, and sends the same file to ReccoBeats' `POST /v1/analysis/audio-features`. Audio is held in memory and never written to disk. Every answer is cached in `cache.db`, so a stopped build continues where it left off. A build of 10,000 recordings takes several hours.

## Label quality

The mood values are a model's output, not human ratings. On 20 songs from the maintainer's library, the values ReccoBeats computed from the Deezer preview were compared with the values it returns from its catalogue for the same songs:

| Value | Correlation | Mean difference |
|---|---|---|
| energy | 0.87 | 0.117 |
| valence | 0.87 | 0.106 |
| danceability | 0.95 | 0.047 |
| acousticness | 0.61 | 0.164 |
| instrumentalness | 0.86 | 0.053 |
| speechiness | 0.79 | 0.031 |
| tempo | 0.69 | 7.3 BPM |

Genres are community tags. The tag-to-genre mapping was hand-checked on the app's own library ([evaluation](../../docs/ai/evaluation.md)): 45 of 48 song-level genres were judged right.

## Known biases

- ListenBrainz users are not a random sample of listeners. They lean towards English-language rock, metal, indie and electronic music, so pop from outside Europe and North America is under-represented.
- A 30-second preview is usually from the middle of the song and can miss a quiet intro or a loud ending.
- Deezer has no preview for some songs, and those songs are dropped.

## Uses

Fit for: audio-to-mood regression, genre classification, embedding similarity, teaching. Not for: judging people by their taste, or any commercial use (the licence forbids it).

## Licence and attribution

CC BY-NC-SA 4.0. Attribution:

- MusicBrainz core data is CC0. MusicBrainz tags are CC BY-NC-SA 3.0. See [musicbrainz.org/doc/About/Data_License](https://musicbrainz.org/doc/About/Data_License).
- ListenBrainz statistics and tags come from [listenbrainz.org](https://listenbrainz.org).
- Mood values come from [ReccoBeats](https://reccobeats.com) audio analysis. Rows will be removed if ReccoBeats asks.
- Fingerprints come from CLAP, by LAION ([`laion/larger_clap_music`](https://huggingface.co/laion/larger_clap_music)).
- Audio previews are from Deezer. They are not redistributed.

## Maintenance

Rebuild with `cratekeeper dataset`, then `cratekeeper dataset --export-only` to rewrite the files from the cache. Report problems or removal requests as issues on the repository.
