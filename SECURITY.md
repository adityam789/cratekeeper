# Security policy

## Reporting

Please report vulnerabilities privately through GitHub's "Report a vulnerability" button on the repository's Security tab, not in a public issue. Include steps to reproduce and the commit you tested.

## Scope

In scope: the CLI, the local web app, handling of tokens and exports, and anything that could write to a Spotify account outside the playlists Cratekeeper created.

Out of scope: Spotify, Ollama and the open-data services themselves.

## Design

The threat model and its mitigations are in [HLD section 9](docs/architecture/HLD.md#9-security-and-privacy). In short: no client secret (PKCE), tokens stored with mode 0600, the web app bound to 127.0.0.1 with a Host check and a per-run token, writes limited to playlists the app created, and no Spotify data sent to any AI model.
