# Apple Cloud

Build an unsigned iOS app from a public GitHub commit on a fresh GitHub-hosted Mac. Run the command below in a terminal with GitHub CLI access to dispatch workflows in this repository.

```bash
gh workflow run ios.yml -R tobygodat/apple-cloud \
  -f source=tobygodat/notator \
  -f revision=40c1e2ae82f0be775d39f7f49d3f668e51c4c2ed
```

Open [Actions](https://github.com/tobygodat/apple-cloud/actions/workflows/ios.yml) for build logs and the one-day ios-unsigned artifact. Source names, commit IDs, logs and artifacts are public. Only dispatch trusted public code. No signing keys, Apple SDKs or private source should be uploaded here.
