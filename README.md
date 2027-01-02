# fdroid-shelf

[![GitHub Container Registry](https://img.shields.io/badge/ghcr-images-success.svg?logo=GitHub)](https://github.com/kijart/fdroid-shelf/pkgs/container/fdroid-shelf)
[![Docker Hub](https://img.shields.io/badge/dockerhub-images-success.svg?logo=Docker)](https://hub.docker.com/r/kijart/fdroid-shelf)
[![CI](https://github.com/kijart/fdroid-shelf/actions/workflows/ci.yml/badge.svg)](https://github.com/kijart/fdroid-shelf/actions/workflows/ci.yml)
[![Publish container image](https://github.com/kijart/fdroid-shelf/actions/workflows/publish-image.yml/badge.svg)](https://github.com/kijart/fdroid-shelf/actions/workflows/publish-image.yml)
[![License: MIT](https://img.shields.io/github/license/kijart/fdroid-shelf)](LICENSE)

Self-hosted F-Droid repository for the APKs that other stores do not have: drop them in a folder, or follow the releases
of their GitHub projects, and they are installed and updated from the F-Droid client.

Not affiliated with F-Droid. The repository is built with its official tool,
[fdroidserver](https://gitlab.com/fdroid/fdroidserver).

## Features

- **Two ways in** — APKs dropped in a folder, and apps from GitHub releases, private repositories included.
- **Updates by itself** — every 6 hours by default, or on demand with a command.
- **Checks who signed each APK** — the signer of the first APK of each app is remembered, and any other is rejected.
- **Icons, texts and screenshots** — taken from the projects that publish them, or added by hand.
- **The key stays private** — the web server only sees the public folder, and both containers run without root,
  read-only and with no capabilities.

## Container image

The same image, for amd64 and arm64, is published in two registries:

| Registry | Image |
|---|---|
| [GitHub Container Registry](https://github.com/kijart/fdroid-shelf/pkgs/container/fdroid-shelf) | `ghcr.io/kijart/fdroid-shelf` |
| [Docker Hub](https://hub.docker.com/r/kijart/fdroid-shelf) | `kijart/fdroid-shelf` |

| Tag | Points to |
|---|---|
| `X.Y.Z`, such as `0.1.0` | That version. Used in `compose.yaml` |
| `X.Y`, such as `0.1` | The newest `X.Y.Z` version |
| `X` | The newest version of that major, from `1.0.0` on |
| `latest` | The last build of `main`, which may include changes not released yet |

## Requirements

- Docker with Compose, or Podman with a Compose provider. In that case, `docker` is `podman` in the commands below.
- An F-Droid client that reaches the server over the network.

## Getting started

1. Get the code and create the folders:

   ```sh
   git clone https://github.com/kijart/fdroid-shelf.git
   cd fdroid-shelf
   mkdir -p config data/apks data/fdroid/repo
   cp .env.example .env
   ```

2. Edit `.env`:
   - `KEYSTORE_PASS`: a new password, such as the output of `openssl rand -hex 16`.
   - `REPO_URL`: the address of the server as the devices see it, ending in `/fdroid/repo`.
   - `PUID` and `PGID`: the output of `id -u` and `id -g`.

3. Add something to publish: an APK in `data/apks/`, or a list of apps to follow:

   ```sh
   cp config/apps.example.yaml config/apps.yaml
   ```

4. Start it, and wait for `index ready` in the log:

   ```sh
   docker compose up -d
   docker compose logs -f fdroid
   ```

5. Open `REPO_URL` in a browser. The page has a QR code to add the repository to F-Droid, and the fingerprint of its
   key.

6. **Back up the signing key and its password**, and keep the file on another device. Without them, every device has to
   remove the repository and add it again: [docs/backup.md](docs/backup.md).

   ```sh
   scripts/backup.sh
   ```

## Usage

### APKs added by hand

Copy the APK to `data/apks/`. It is published on the next update, or right away with:

```sh
docker compose exec fdroid fdroid-shelf update
```

The file is **moved** out of the folder, and only the 3 newest versions of each app are kept, so the original is better
kept somewhere else. The next versions are added in the same way.

### Apps from GitHub

Each app is an entry in `config/apps.yaml`, which is read on every update:

```yaml
apps:
  newpipe:
    github: TeamNewPipe/NewPipe
    apk: 'NewPipe_v[\d.]+\.apk'
```

| Option | Use |
|---|---|
| `github` | Repository, as `owner/repository`. Required |
| `apk` | Regular expression for the whole name of the APK, needed when a release has several |
| `version` | Tag of a release, to stay on that version |
| `info` | Another repository to take the icon and the texts from, such as the original project of a custom build |

The latest release is used; drafts and pre-releases are not, unless `version` names the tag of a pre-release. When
several APKs match, the app is skipped and the log lists their names. To stop following an app, remove its entry: the
versions already published stay.

### Private repositories

They are set up like any other app, with a token in `FDROID_GITHUB_TOKEN`:

- **Fine-grained token** (recommended): *Only select repositories*, with the permission *Contents: Read-only*.
- **Classic token**: needs the scope `repo`, which can also write to every repository of the account.

The token is only sent to the GitHub API. The APK, however, is published like the rest: **anyone who reaches the web
server can download it**.

### Icons and texts

An APK has no description, and most only have an icon that cannot be extracted. For apps from GitHub, the icon, texts,
screenshots and changelog are taken from the `fastlane` or `metadata` folder of the project, if it has one.

For the rest, the files go in `data/fdroid/metadata/<package>/en-US/`, once per app. They always win over the ones from
GitHub:

| File | Shows |
|---|---|
| `images/icon.png` | Icon |
| `short_description.txt` | Summary, one line |
| `full_description.txt` | Description |
| `images/phoneScreenshots/*.png` | Screenshots |

## Configuration

Set in `.env`:

| Variable | Default | Use |
|---|---|---|
| `KEYSTORE_PASS` | Required | Password of the signing key, at least 6 characters |
| `REPO_URL` | Required | Address of the repository, ending in `/fdroid/repo` |
| `REPO_NAME`, `REPO_DESCRIPTION` | Generic texts | Shown in F-Droid |
| `UPDATE_INTERVAL` | `6h` | Time between updates: `30m`, `6h`, `1d` |
| `LOCALES` | `en-US` | Languages of the texts taken from GitHub, such as `en-US,es` |
| `FDROID_GITHUB_TOKEN` | None | For private repositories, or to raise the request limit of GitHub |
| `KEY_ALIAS` | `fdroid` | Name of the key, for an imported keystore |
| `BIND_ADDRESS`, `WEB_PORT` | `0.0.0.0`, `8080` | Where the web server listens |
| `PUID`, `PGID` | `1000` | Owner of the files in `data/` |

After changing it, run `docker compose up -d`.

To update fdroid-shelf, run `git pull` and `docker compose up -d`.

## Security

- **There is no authentication.** The repository is meant for a private network. Paid apps, or any other without
  permission to be redistributed, must not be reachable from the internet.
- HTTP works with F-Droid 2.0.3, and the index is signed, so a changed one is rejected. Traffic is not private without
  HTTPS, which needs a reverse proxy in front.
- The first APK of each app is trusted: the check starts with the second one. A project that changes its key is accepted
  by hand: [Accept a new signer](docs/backup.md#accept-a-new-signer).

Vulnerabilities are reported as [SECURITY.md](SECURITY.md) explains.

## Troubleshooting

| Problem | Cause |
|---|---|
| `is not writable by user` | `PUID` and `PGID` are not the owner of `data/` |
| `not found; if private…` | Wrong name, no published release, or a token without access |
| `moved to rejected/` | APK signed with another key, or that fdroidserver cannot process |
| An app cannot be updated on the device | It was installed from another source with another signature. Android asks to uninstall it first, which deletes its data |

## AI assistance

This project was developed with the help of AI coding assistants, used to generate and refactor code. All code has been
manually reviewed and tested; the design, decisions and responsibility remain with the author.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). fdroidserver, included in the image, has its own license:
[AGPL-3.0-or-later](https://gitlab.com/fdroid/fdroidserver/-/blob/master/LICENSE).
