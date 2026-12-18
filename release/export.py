#!/usr/bin/env python3
import base64
import datetime
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apple  # noqa: E402
import apps  # noqa: E402

ARCHIVE = Path("App.xcarchive")
PROFILES = Path.home() / "Library/Developer/Xcode/UserData/Provisioning Profiles"


def require(ok, reason):
    if not ok:
        sys.exit(reason)


def run(*args):
    proc = subprocess.run(args, capture_output=True)
    require(proc.returncode == 0, f"{args[0]} {args[1]} failed ({proc.returncode})")
    return proc.stdout


def unpack(source):
    with zipfile.ZipFile(source) as z:
        for name in z.namelist():
            require(name == "entitlements.plist" or name.startswith("App.xcarchive/"), "Unexpected archive path")
            require(".." not in Path(name).parts, "Unexpected archive path")
        z.extractall()
    require(not any(p.is_symlink() for p in ARCHIVE.rglob("*")), "Unexpected archive links")
    found = list((ARCHIVE / "Products/Applications").glob("*.app"))
    require(len(found) == 1, "Expected one app in the archive")
    return found[0]


def check_app(app, bundle, build):
    info = plistlib.loads((app / "Info.plist").read_bytes())
    executable = info.get("CFBundleExecutable", "")
    require(info["CFBundleIdentifier"] == bundle and info["CFBundleVersion"] == build, "Wrong app or build")
    require(re.fullmatch(r"[A-Za-z0-9 ._-]+", executable) and (app / executable).is_file(), "Missing executable")
    require((app / "Assets.car").is_file(), "Missing asset catalog")
    require(not any(app.rglob("*.appex")) and not any(app.rglob("*.framework")), "Review new nested code before signing")
    (app / executable).chmod(0o755)
    require(re.search(rb"platform\s+IOS\s", run("xcrun", "vtool", "-show-build", app / executable)), "Expected iOS")
    return info["CFBundleShortVersionString"]


def check_profile(data, bundle):
    ent = data["Entitlements"]
    require(len(data["TeamIdentifier"]) == 1, "Unexpected profile")
    team = data["TeamIdentifier"][0]
    require(ent["application-identifier"] == f"{team}.{bundle}" and ent["beta-reports-active"] is True
            and ent["get-task-allow"] is False and "ProvisionedDevices" not in data
            and not data.get("ProvisionsAllDevices"), "Expected an App Store profile")
    require(data["ExpirationDate"] > datetime.datetime.utcnow(), "Profile expired")
    return team


def resolve(value, team, bundle):
    if isinstance(value, list):
        return [resolve(item, team, bundle) for item in value]
    if isinstance(value, dict):
        return {key: resolve(item, team, bundle) for key, item in value.items()}
    if not isinstance(value, str):
        return value
    names = {"TeamIdentifierPrefix": team + ".", "AppIdentifierPrefix": team + ".",
             "CFBundleIdentifier": bundle, "PRODUCT_BUNDLE_IDENTIFIER": bundle}
    value = re.sub(r"\$[({](\w+)[)}]", lambda m: names.get(m.group(1), m.group(0)), value)
    require("$(" not in value and "${" not in value, f"Unknown build setting in entitlements: {value}")
    return value


def own(value, team, identifier):
    """Profiles grant TEAM.* for keychain groups and key-value stores, so an archive may only name its own app there."""
    if isinstance(value, list):
        return all(own(item, team, identifier) for item in value)
    if isinstance(value, dict):
        return all(own(item, team, identifier) for item in value.values())
    if not isinstance(value, str):
        return True
    return value != "*" and not value.endswith(".*") and (not value.startswith(team + ".") or value == identifier)


def signing_entitlements(source, team, bundle):
    """What an App Store build of the app's own entitlements file is signed with."""
    result = resolve(source, team, bundle)
    identifier = f"{team}.{bundle}"
    for key, value in result.items():
        require(own(value, team, identifier), f"{key} names another app or a wildcard")
    if "aps-environment" in result:
        result["aps-environment"] = "production"
    if "com.apple.developer.icloud-container-identifiers" in result:
        result["com.apple.developer.icloud-container-environment"] = "Production"
    result.setdefault("keychain-access-groups", [identifier])
    result.update({"application-identifier": identifier, "com.apple.developer.team-identifier": team,
                   "get-task-allow": False, "beta-reports-active": True})
    return result


def granted(value, allowed):
    if isinstance(value, list):
        return all(granted(item, allowed) for item in value)
    if isinstance(allowed, list):
        return any(granted(value, item) for item in allowed)
    if isinstance(allowed, str) and allowed.endswith("*") and isinstance(value, str):
        return value.startswith(allowed[:-1])
    return type(value) is type(allowed) and value == allowed


def missing(entitlements, data):
    allowed = data["Entitlements"]
    return sorted(key for key, value in entitlements.items()
                  if key not in allowed or not granted(value, allowed[key]))


def keychain_certificates(keychain):
    pem = run("security", "find-certificate", "-a", "-p", keychain).decode()
    found = re.findall(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", pem, re.S)
    require(found, "No certificate in the keychain")
    return [base64.b64decode(body) for body in found]


def register(client, name, bundle, source, certificates):
    title = name.replace("-", " ").title()
    bundle_id = client.bundle_id(bundle)
    if bundle_id is None:
        bundle_id = client.create_bundle_id(bundle, title)
        print(f"Registered {bundle}.")
    added = client.enable(bundle_id, apple.capabilities(source))
    if added:
        print("Switched on " + ", ".join(added) + ".")
    content = client.store_profile(bundle_id, certificates)
    if content is None:
        certificate = client.certificate_id(certificates)
        require(certificate, "The distribution certificate is not in this Apple team")
        content = client.create_profile(
            bundle_id, certificate, f"{title} App Store {datetime.datetime.utcnow():%Y-%m-%d %H%M}")
        print("Created an App Store profile.")
    data = apple.decode_profile(content)
    lacking = missing(signing_entitlements(source, check_profile(data, bundle), bundle), data)
    require(not lacking, "The profile does not grant " + ", ".join(lacking) + ". Finish that capability in the "
            "developer portal (an iCloud container is attached there by hand), delete the profile, then register again.")
    print(f"{bundle} is ready to sign. Profile: {data['Name']}, expires {data['ExpirationDate']:%Y-%m-%d}.")
    if client.has_app_record(bundle):
        print("App Store Connect has an app record for it.")
    else:
        print(f"Create the app record for {bundle} at https://appstoreconnect.apple.com/apps before the first upload.")


def export(app, bundle, build, version, content, source, certificates):
    data = apple.decode_profile(content)
    team = check_profile(data, bundle)
    entitlements = signing_entitlements(source, team, bundle)
    lacking = missing(entitlements, data)
    require(not lacking, "The profile does not grant " + ", ".join(lacking) + ". Run register again.")
    cert = next(bytes(c) for c in data["DeveloperCertificates"] if bytes(c) in certificates)
    fingerprint = hashlib.sha1(cert).hexdigest().upper()
    installed = PROFILES / f"{data['UUID']}.mobileprovision"
    require(re.fullmatch(r"[A-Fa-f0-9-]{36}", data["UUID"]) and not installed.exists(), "Unexpected profile")
    PROFILES.mkdir(parents=True, exist_ok=True)
    installed.write_bytes(content)
    try:
        (app / "embedded.mobileprovision").write_bytes(content)
        Path("sign.plist").write_bytes(plistlib.dumps(entitlements))
        run("codesign", "--force", "--sign", fingerprint, "--entitlements", "sign.plist",
            "--generate-entitlement-der", "--timestamp=none", app)
        options = dict(method="app-store-connect", destination="export", teamID=team,
                       signingStyle="manual", signingCertificate=fingerprint,
                       provisioningProfiles={bundle: data["UUID"]}, manageAppVersionAndBuildNumber=False,
                       testFlightInternalTestingOnly=False)
        if "com.apple.developer.icloud-container-environment" in entitlements:
            options["iCloudContainerEnvironment"] = "Production"
        Path("options.plist").write_bytes(plistlib.dumps(options))
        run("xcodebuild", "-exportArchive", "-archivePath", ARCHIVE, "-exportOptionsPlist",
            "options.plist", "-exportPath", "export")
    finally:
        installed.unlink()
    ipa, = Path("export").glob("*.ipa")
    ipa.rename("App.ipa")
    with zipfile.ZipFile("App.ipa") as z:
        z.extractall("inspect")
    signed, = Path("inspect/Payload").glob("*.app")
    require(check_app(signed, bundle, build) == version, "Version changed during export")
    run("codesign", "--verify", "--deep", "--strict", signed)
    actual = plistlib.loads(run("codesign", "-d", "--entitlements", "-", "--xml", signed))
    changed = sorted(key for key in {*actual, *entitlements} if actual.get(key) != entitlements.get(key))
    require(not changed, "Unexpected entitlements: " + ", ".join(changed))
    require(apple.decode_profile((signed / "embedded.mobileprovision").read_bytes())["UUID"] == data["UUID"],
            "Profile changed")
    run("codesign", "-d", "--extract-certificates=leaf", signed)
    require(Path("leaf0").read_bytes() == cert, "Wrong signing certificate")
    print(f"Verified {signed.name} {version} ({build}), Apple Distribution, signed with:")
    print(json.dumps(entitlements, indent=1, sort_keys=True))


def main(keychain):
    name, build, mode = os.environ["APP"], os.environ["BUILD"], os.environ["MODE"]
    bundle = apps.load(name)["bundle"]
    require(re.fullmatch(apps.BUILD, build) and mode in ("register", "sign-only", "upload"), "Invalid build or mode")
    key = Path("AuthKey.p8")
    try:
        client = apple.Client(key, os.environ["KEY_ID"], os.environ["ISSUER"])
    finally:
        key.unlink()
    app = unpack(Path(os.environ["RUNNER_TEMP"]) / "artifact/unsigned.zip")
    version = check_app(app, bundle, build)
    file = Path("entitlements.plist")
    source = plistlib.loads(file.read_bytes()) if file.exists() else {}
    certificates = keychain_certificates(keychain)
    if mode == "register":
        return register(client, name, bundle, source, certificates)
    bundle_id = client.bundle_id(bundle)
    content = client.store_profile(bundle_id, certificates) if bundle_id else None
    require(content, f"Apple has no App Store profile for {bundle} with this certificate. Run register first.")
    export(app, bundle, build, version, content, source, certificates)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except apple.AppleError as error:
        sys.exit(str(error))
