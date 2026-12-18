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

The one-day artifact contains app.zip, source.txt and platform.txt. It is for build inspection. Installation, simulator tests, signing and TestFlight distribution are separate tasks. Use a protected app-specific workflow for releases. No Apple credentials belong in this repository.

## Project support

- **xtool** builds a directory containing xtool.yml and Package.swift with the runner's installed Apple SDK. [xtool 1.25.1](https://github.com/xtool-org/xtool/releases/tag/1.25.1) runs directly on macOS.
- **Xcode projects** with one .xcodeproj use the pinned [Omarchy adapter](https://github.com/joshuaswarren/omarchy-apple-dev/blob/0f41a1e719e418bba5d26342c18b5ee33c21a665/tools/xcodeproj2xtool.py). Check converter warnings for unsupported phases, settings and resources.
- **Notator** builds its Rust library for iOS before compiling the Swift app. **Inkling** uses its existing Rust and XcodeGen scripts in archive-only mode.

The workflow uses [standard public runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) and runs only on manual dispatch. Each job has a 45-minute timeout. The runner image and installed Xcode version may change.
