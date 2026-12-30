# Backup of the signing key

F-Droid clients trust a repository because of its signing key. Without the key, or without its password, no update can
be published for the devices that already have the repository: it has to be removed and added again on each one.

## Make a backup

From the project folder:

```sh
scripts/backup.sh                    # in backups/
scripts/backup.sh /path/to/folder    # somewhere else
```

It creates `fdroid-shelf-<date>.tar.gz`, readable only by its owner, with:

| What | Why |
|---|---|
| `data/fdroid/keystore.p12` | The signing key. **Essential** |
| `.env` | The password of the key, **essential**, and the rest of the configuration |
| `config/apps.yaml` | The apps from GitHub |
| `data/fdroid/metadata/` | The accepted signer of each app, and the icons and texts added by hand |

**The file is not encrypted.** With it, anyone can publish as this repository, and use the GitHub token if there is one.
It belongs in a private place on another device, such as a password manager or an encrypted disk.

The key never changes, so one backup is enough to keep the devices working. A new one is useful after changing the
configuration, adding icons or accepting a new signer.

APKs are not included. The ones from GitHub are downloaded again, but **the ones added by hand are not**: they are moved
out of `data/apks/` when they are published, so the original files are better kept somewhere else.

## Restore

1. In a new copy of the project, with no `data/` yet, create the folders and extract the backup:

   ```sh
   mkdir -p config data/apks data/fdroid/repo
   tar -xzf /path/to/fdroid-shelf-<date>.tar.gz
   ```

2. Check `REPO_URL`, `PUID` and `PGID` in `.env` if the server is another one.
3. Put the APKs added by hand in `data/apks/`.
4. Start it with `docker compose up -d --build`.

The fingerprint must be the same as before:

```sh
docker compose exec fdroid sh -c \
  'keytool -list -keystore /data/fdroid/keystore.p12 -storepass:env KEYSTORE_PASS'
```

`tests/e2e.sh restore` checks these steps.

When the key is missing but a signed index exists, the container stops instead of creating a new key.

Without a copy of `data/fdroid/metadata/`, the first APK of each app is trusted again, as in a new repository.

## Accept a new signer

The signer of the first APK of each app is written in `data/fdroid/metadata/<package>.yml`, and APKs signed with any
other key are moved to `data/fdroid/rejected/`. A project may change its key for a good reason, which is better
confirmed on its website before going on:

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
