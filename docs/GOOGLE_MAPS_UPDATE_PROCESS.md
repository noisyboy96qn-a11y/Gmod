# Google Maps Clone — update process

This repository builds the shared-location receiver on top of the original Google Maps Clone APK.

## One-time setup: persistent signing key

The current workflow uses one GitHub Actions secret containing a private signing bundle.

1. Download the private bundle text file prepared for this setup and open it in Notepad.
2. Copy the entire one-line Base64 content.
3. In GitHub, open **Gmod → Settings → Secrets and variables → Actions → New repository secret**.
4. Create exactly this one secret:

| Secret name | Value |
|---|---|
| `GMAPS_SIGNING_BUNDLE_B64` | Entire contents of the prepared `GMAPS_SIGNING_BUNDLE_B64.txt` file |

5. Save the secret. Do not paste the Base64 value into issues, commits, chat, or any public file.

Keep the separate keystore backup file and its password note in a secure offline location. They are the recovery copy of the signing identity. Do not commit the keystore or credentials to this public repository. If the key is lost, Android will not accept future builds as updates to builds signed by it.

## One-time migration from the earlier test APK

The earlier successful test APK was signed with a temporary key generated inside its GitHub Actions run. That private key was not retained. It therefore cannot be updated in place by the new persistent-key build. Uninstall that earlier test APK once, then install the first build made with the persistent key. This may remove local app data, so back up anything important first.

After this migration, future builds can install as updates when the package name stays the same and the new APK's Android `versionCode` is not lower than the installed one.

## Each time the original app is updated

1. Upload the new **original, unmodified Google Maps Clone APK** as an asset to a published GitHub Release in this repository. Prefer an asset name beginning with `Google_Maps-clone-` and ending in `.apk`.
2. Open **Actions → Build Google Maps clone with shared-location support → Run workflow**.
3. Normally leave both inputs blank. The workflow searches published Releases from newest to oldest and selects the newest matching APK asset.
4. Use `release_tag` and `asset_name` only when you want to pin a particular release or select an asset whose name does not match the default pattern.
5. When the run succeeds, download the `Google-Maps-Clone-ShareLocation` artifact and install `Google_Maps_Clone-ShareLocation.apk`.

No workflow source-code edit is needed for each new app version. The build checks the expected package name, automatically adds the receiver as the next available DEX file, and archives any invalid `mcc9999` resource folders it had to exclude.
