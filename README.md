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

The one-day artifact contains app.zip, source.txt and platform.txt. It is for build inspection. Installation, simulator tests, signing and TestFlight distribution are separate tasks. The public build workflow has no access to the Notator environment.

## Project support

- **xtool** builds a directory containing xtool.yml and Package.swift with the runner's installed Apple SDK. [xtool 1.25.1](https://github.com/xtool-org/xtool/releases/tag/1.25.1) runs directly on macOS.
- **Xcode projects** with one .xcodeproj use the pinned [Omarchy adapter](https://github.com/joshuaswarren/omarchy-apple-dev/blob/0f41a1e719e418bba5d26342c18b5ee33c21a665/tools/xcodeproj2xtool.py). Check converter warnings for unsupported phases, settings and resources.
- **Notator** builds its Rust library for iOS before compiling the Swift app. **Inkling** uses its existing Rust and XcodeGen scripts in archive-only mode.

The unsigned build workflow uses [standard public runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) and runs only on manual dispatch. Each job has a 45-minute timeout. The runner image and installed Xcode version may change.

## Protected Notator releases

Use [Notator TestFlight](https://github.com/tobygodat/apple-cloud/actions/workflows/notator-testflight.yml) from a phone or an agent. This workflow accepts only the current full commit SHA of [Notator master](https://github.com/tobygodat/notator/commits/master). Review the commit before dispatching. For an upload, first choose an unused increasing build number in App Store Connect.

```bash
./apple-cloud --detach notator sign-only BUILD REVIEWED_SHA
```

**To upload**, replace `sign-only` with `upload` and use the intended release build number. The workflow defaults to signing only in GitHub. Each dispatch needs a fresh approval. To monitor a detached run use `./apple-cloud --watch RUN_ID`.

1. The archive job runs XcodeGen, Rust and Xcode on a fresh Mac without Apple credentials. The source SHA, logs and one-day unsigned archive, including debugging symbols, are public.
2. Open the run URL and choose **Review deployments**. Check the action, build number, app commit and builder revision. Only approve the **notator-testflight** environment for the intended release. A new runner signs and checks the exported IPA, including production push and CloudKit.
3. Signing checks discard the IPA. Uploads send it to App Store Connect and remove the local copy. No signed app is attached to a run. Check Apple processing before retrying. Start a new dispatch to retry. The workflow intentionally skips GitHub reruns.
4. Upload acceptance does not indicate tester access. Follow the [Notator release process](https://github.com/tobygodat/notator#testflight) separately for group assignment, beta review and verification.

For cloud agents use a fine-grained token scoped to this builder with Actions read and write. Keep Deployments write, repository administration, secrets and workflow editing permissions away from agents. Never provide an agent with a personal account token that can approve its own deployment. The sole owner can review their own dispatch in GitHub. This is a manual confirmation, not two-person control.

The environment restricts deployment to the main branch of this builder, requires the owner's review and disables admin bypass. Its signing secrets are DISTRIBUTION_P12_BASE64, DISTRIBUTION_P12_PASSWORD and APPSTORE_PROFILE_BASE64. The upload step alone receives APP_STORE_CONNECT_KEY (raw PEM), APP_STORE_CONNECT_KEY_ID and APP_STORE_CONNECT_ISSUER_ID. Renew the profile together with its matching certificate. Update the signing checks in release/export.py when adding targets or capabilities.
