# Backup of the signing key

F-Droid clients trust a repository because of its signing key. Without the key, or without its password, no update can be
published for the devices that already have the repository: it has to be removed and added again on each one.

## What to copy

| What | Why |
|---|---|
| `data/fdroid/keystore.p12` | The signing key. **Essential** |
| `KEYSTORE_PASS`, from `.env` | The password of the key. **Essential** |
| `KEY_ALIAS`, from `.env` | Only when it was changed |
| `.env` and `config/apps.yaml` | The configuration. `.env` may contain a GitHub token |
| `data/fdroid/metadata/` | The accepted signer of each app, and the icons and texts added by hand |

The key and the password together allow publishing as this repository. A password manager is a good place for both.

APKs are not part of the backup. The ones from GitHub are downloaded again, but **the ones added by hand are not**: they
are moved out of `data/apks/` when they are published, so the original files are better kept somewhere else.

The key is created on the first start and never changes, so one copy of it is enough.

## Restore

1. Create the folders and put the files back in their place:

   ```sh
   mkdir -p config data/apks data/fdroid/repo
   cp /path/to/backup/keystore.p12 data/fdroid/
   ```

2. Fill in `.env` with the same `KEYSTORE_PASS`, and `KEY_ALIAS` if it was changed.
3. Put the APKs added by hand in `data/apks/`.
4. Start it with `docker compose up -d`.

The fingerprint must be the same as before:

```sh
docker compose exec fdroid sh -c \
  'keytool -list -keystore /data/fdroid/keystore.p12 -storepass:env KEYSTORE_PASS'
```

`tests/e2e.sh restore` checks these steps with only the key and its password.

When the key is missing but a signed index exists, the container stops instead of creating a new key.

Without a copy of `data/fdroid/metadata/`, the first APK of each app is trusted again, as in a new repository.

## Accept a new signer

The signer of the first APK of each app is written in `data/fdroid/metadata/<package>.yml`, and APKs signed with any
other key are moved to `data/fdroid/rejected/`. A project may change its key for a good reason, which is better confirmed
on its website before going on:

1. See the signer of the rejected APK:

   ```sh
   docker compose exec fdroid sh -c 'apksigner verify --print-certs /data/fdroid/rejected/<file>.apk'
   ```

2. Add its SHA-256 digest to `AllowedAPKSigningKeys` in `data/fdroid/metadata/<package>.yml`:

   ```yaml
   AllowedAPKSigningKeys:
     - <current digest>
     - <new digest>
   ```

3. Move the APK from `data/fdroid/rejected/` to `data/apks/` and publish it:

   ```sh
   docker compose exec fdroid fdroid-shelf update
   ```

Android does not install an update signed with another key over an installed app: it has to be uninstalled first, which
deletes its data.
