# Google Maps Clone — update process

This repository builds the shared-location receiver on top of the original Google Maps Clone APK.

## One-time setup: persistent signing key

The workflow requires a stable signing key. Do this once on a trusted Windows PC. Do not upload the keystore to the repository and do not send it in chat.

1. Open PowerShell in a private folder.
2. Create a keystore. The command prompts for its password; keep the alias and both passwords safe.

```powershell
keytool -genkeypair -v -keystore gmaps-share.keystore -alias gmaps-share -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Gmod Google Maps Clone, OU=Android, O=Gmod, C=VN"
```

3. Convert the keystore to a single-line Base64 value:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path .\gmaps-share.keystore))) | Set-Content -NoNewline .\gmaps-share.keystore.b64
```

4. In GitHub, open **Gmod → Settings → Secrets and variables → Actions → New repository secret**. Add these four secrets:

| Secret name | Value |
|---|---|
| `GMAPS_SIGNING_KEYSTORE_B64` | Entire contents of `gmaps-share.keystore.b64` |
| `GMAPS_SIGNING_STORE_PASSWORD` | Keystore password |
| `GMAPS_SIGNING_KEY_ALIAS` | `gmaps-share` |
| `GMAPS_SIGNING_KEY_PASSWORD` | Password for the key (use the keystore password if you accepted keytool's default) |

Keep a secure offline backup of `gmaps-share.keystore` and its passwords. If the keystore is lost, Android will not accept future builds as updates to builds signed by it.

## Each time the original app is updated

1. Upload the new **original, unmodified Google Maps Clone APK** as an asset to a published GitHub Release in this repository. Prefer an asset name beginning with `Google_Maps-clone-` and ending in `.apk`.
2. Open **Actions → Build Google Maps clone with shared-location support → Run workflow**.
3. Normally leave both inputs blank. The workflow searches published Releases from newest to oldest and selects the newest matching APK asset.
4. Use `release_tag` and `asset_name` only when you want to pin a particular release or select an asset whose name does not match the default pattern.
5. When the run succeeds, download the `Google-Maps-Clone-ShareLocation` artifact and install `Google_Maps_Clone-ShareLocation.apk`.

No workflow source-code edit is needed for each new app version. The build also checks the expected package name, automatically adds the receiver as the next available DEX file, and archives any invalid `mcc9999` resource folders it had to exclude.

## One-time migration from the earlier test APK

The earlier successful test APK was signed with a temporary key generated inside its GitHub Actions run. That private key was not retained. It therefore cannot be updated in place by the new persistent-key build. Uninstall that earlier test APK once, then install the first build made with the persistent key. This may remove local app data, so back up anything important first.

After this migration, future builds can install as updates when the package name stays the same and the new APK's Android `versionCode` is not lower than the installed one.

The workflow deliberately stops with a clear error when any signing secret is missing. It does not silently generate a new temporary key.
