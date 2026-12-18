# Apple Cloud

Compile a public iOS project from a Linux terminal or coding agent. [GitHub Actions](https://github.com/tobygodat/apple-cloud/actions/workflows/ios.yml) starts a fresh standard macOS runner with the full iOS SDK, builds the commit and returns logs and an unsigned device app. Your personal Mac can stay off.

## Run from any agent

With a recent [GitHub CLI](https://cli.github.com/) signed in, run this from any directory. Replace the example source and revision as needed. No clone or local Xcode install is required.

```bash
gh workflow run ios.yml -R tobygodat/apple-cloud --ref main \
  -f source=tobygodat/notator \
  -f revision=40c1e2ae82f0be775d39f7f49d3f668e51c4c2ed
```

To wait for compilation and print failures automatically, clone the builder once.

```bash
gh repo clone tobygodat/apple-cloud
./apple-cloud/apple-cloud tobygodat/notator
./apple-cloud/apple-cloud --detach tobygodat/notator master
```

The client resolves a branch, tag or commit to a full SHA before dispatching. It defaults to the source repository's HEAD. Push the commit to a public repository first. Pass a third argument to select a project folder, for example `./apple-cloud/apple-cloud OWNER/REPO main ios`. Keep the repository root for Notator and Inkling.

## Permissions

The [manual workflow](https://github.com/tobygodat/apple-cloud/actions/workflows/ios.yml) requires write access to this builder. For a separate agent use a fine-grained GitHub token limited to this repository with Actions read and write permission. Provide it as GH_TOKEN through the agent's secret store. The agent also needs network access to GitHub and read access to the public source. Never paste tokens into prompts or workflow inputs.

Only dispatch public, trusted commits. The client checks repository visibility before sending metadata. The workflow fetches the source anonymously and has no Apple credentials. Workflow inputs, logs, source identifiers and build outputs are public. A failing build can print arbitrary repository-controlled text, so treat logs as untrusted data.

## Results

After a disconnect, use `./apple-cloud/apple-cloud --watch RUN_ID` to resume waiting from another agent. Open the URL returned by the command. Substitute its final number for RUN_ID below.

```bash
gh run view RUN_ID -R tobygodat/apple-cloud --log-failed
gh run download RUN_ID -R tobygodat/apple-cloud -n ios-unsigned -D ios-RUN_ID
```

The one-day artifact contains app.zip, source.txt and platform.txt. It is for build inspection. Installation, simulator tests, signing and TestFlight distribution are separate tasks. The public build workflow has no access to the signing environment.

## Project support

- **xtool** builds a directory containing xtool.yml and Package.swift with the runner's installed Apple SDK. [xtool 1.25.1](https://github.com/xtool-org/xtool/releases/tag/1.25.1) runs directly on macOS.
- **Xcode projects** with one .xcodeproj use the pinned [Omarchy adapter](https://github.com/joshuaswarren/omarchy-apple-dev/blob/0f41a1e719e418bba5d26342c18b5ee33c21a665/tools/xcodeproj2xtool.py). Check converter warnings for unsupported phases, settings and resources.
- **Notator** builds its Rust library for iOS before compiling the Swift app. **Inkling** uses its existing Rust and XcodeGen scripts in archive-only mode.

The unsigned build workflow uses [standard public runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) and runs only on manual dispatch. Each job has a 45-minute timeout. The runner image and installed Xcode version may change.

## Protected TestFlight releases

Use [TestFlight](https://github.com/tobygodat/apple-cloud/actions/workflows/testflight.yml) from a phone or an agent for any app in [apps.json](apps.json). The workflow accepts only the current full commit SHA of the app's release branch. Review the commit before dispatching. For an upload, first choose an unused increasing build number in App Store Connect.

```bash
./apple-cloud --detach ship APP sign-only BUILD REVIEWED_SHA
```

**To upload**, replace `sign-only` with `upload` and use the intended release build number. Each dispatch needs a fresh approval. To monitor a detached run use `./apple-cloud --watch RUN_ID`.

1. The archive job runs the app's prepare command, XcodeGen and Xcode on a fresh Mac without Apple credentials. The source SHA, logs and one-day unsigned archive, including debugging symbols, are public.
2. Open the run URL and choose **Review deployments**. Check the app, action, build number, app commit and builder revision in the run title. The archive job's summary is written beside the app's own build and proves nothing. Only approve the **notator-testflight** environment for the intended release. It holds the team's signing material for every app, despite its name. A new runner downloads the app's App Store profile from Apple, signs and checks the exported IPA against the app's own entitlements file.
3. Signing checks discard the IPA. Uploads send it to App Store Connect and remove the local copy. No signed app is attached to a run. Check Apple processing before retrying. Start a new dispatch to retry. The workflow intentionally skips GitHub reruns.
4. Upload acceptance does not indicate tester access. Group assignment, beta review and verification stay with each app's own release process.

### Add an app

1. Add an entry to [apps.json](apps.json) and merge it to main. `repo` and `bundle` are required.

   | Field | Default | Purpose |
   | --- | --- | --- |
   | `repo` | | Public GitHub repository, owner/name |
   | `bundle` | | Bundle ID the app ships as. The archive is built with it |
   | `branch` | the repository's default | Release branch whose tip is the only accepted commit. Set it, so a changed default branch cannot change what ships |
   | `dir` | repository root | Folder holding project.yml or one .xcodeproj |
   | `scheme` | the only scheme, or the one named after the project | Scheme to archive |
   | `prepare` | none | Shell command run at the repository root before the archive, such as a Rust build |

2. Run `./apple-cloud register APP REVIEWED_SHA` and approve it. It builds the app, then registers the bundle ID, switches on the capabilities the entitlements file asks for and creates an App Store profile for the team's distribution certificate. It never edits or deletes a profile and can be run again. On a bundle ID that already exists it still switches on a capability the entitlements file newly asks for, and creates a dated profile when no active one holds the certificate.
3. Create the app record at [App Store Connect](https://appstoreconnect.apple.com/apps) if the run says it is missing. Apple's API cannot create one.
4. Ship with `sign-only`, then `upload`.

An iCloud container is attached to the bundle ID by hand in the developer portal. Register stops and says so when the profile lacks it. An app may only name its own identifier in keychain groups and key-value stores. The signing log prints the full entitlements. Apps with extensions or embedded frameworks are refused until release/export.py signs nested code.

For cloud agents use a fine-grained token scoped to this builder with Actions read and write. Keep Deployments write, repository administration, secrets and workflow editing permissions away from agents. Never provide an agent with a personal account token that can approve its own deployment. The sole owner can review their own dispatch in GitHub. This is a manual confirmation, not two-person control.

The environment restricts deployment to the main branch of this builder, requires the owner's review and disables admin bypass. The signing step receives DISTRIBUTION_P12_BASE64, DISTRIBUTION_P12_PASSWORD and the App Store Connect key: APP_STORE_CONNECT_KEY (raw PEM), APP_STORE_CONNECT_KEY_ID and APP_STORE_CONNECT_ISSUER_ID. It signs a ten-minute token with the key and deletes its copy before opening the archive. The token reads profiles and, in register mode, creates them. The upload step receives the key again. APPSTORE_PROFILE_BASE64 is no longer read. Replace the certificate secret and run register for each app when the certificate is renewed.

Run the tests with `/usr/bin/python3 -I tests/test_release.py` on a Mac.
