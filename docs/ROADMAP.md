# Roadmap

- [x] **1. Foundation:** package, storage, tests, CI
- [x] **2. Login and sync:** PKCE, resumable library sync
- [x] **3. Top playlists:** history import, recipes, preview, apply, undo
- [x] **Read a real library:** login, sync and preview work on a 1,398-song library
- [x] **Write to a real account:** four Top playlists created; a second preview showed no changes
- [x] **4. Genre and mood:** on a 1,398-song library, 90% got genres and 82% got mood data
- [x] **Hand check, round 1:** genres from song tags 94% right; labelled moods 90% right; empty values were the failures
- [x] **Fill every song:** 98.9% have a genre and 98.8% a mood, from Deezer, the same artist, or sound
- [x] **Genre, style and mood playlists live:** 34 created on a real account
- [ ] **Hand check, round 2 (optional):** 100 guessed songs
- [x] **5a. Plain-English requests:** `ask` writes a rule with a local model; saved requests join every apply
- [x] **5b. Web app:** browse, ask, preview and apply in a browser
- [x] **5c. More playlist ideas:** decades and recently saved, in the default recipe
- [x] **Play history and refresh:** account data export read (21,395 plays); `refresh` catches up with only new work; 45 playlists updated
- [x] **Extended history and recent plays:** 163,851 plays since 2019; the API's last 50 plays fill the gaps between exports
- [ ] **6. Local audio model:** optional, for songs with no open data, if the preview clips' terms allow it
- [ ] **7. Website (phase 2):** visitors sort their own library. Spotify limits small apps to a few users, so each visitor would bring their own app ID, or the project would need Spotify's Business tier
