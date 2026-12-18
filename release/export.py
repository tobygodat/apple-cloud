#!/usr/bin/env python3
import datetime
import hashlib
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import zipfile

TEAM = "Q6NAWA42Y2"
BUNDLE = "com.tobygodat.notator"
IDENTIFIER = TEAM + "." + BUNDLE
APP = "NotatorApp.app"
ENTITLEMENTS = {
    "application-identifier": IDENTIFIER,
    "com.apple.developer.team-identifier": TEAM,
    "keychain-access-groups": [IDENTIFIER],
    "get-task-allow": False,
    "beta-reports-active": True,
    "aps-environment": "production",
    "com.apple.developer.icloud-container-environment": "Production",
    "com.apple.developer.icloud-container-identifiers": ["iCloud." + BUNDLE],
    "com.apple.developer.icloud-services": ["CloudKit"],
    "com.apple.developer.ubiquity-kvstore-identifier": IDENTIFIER,
}


def require(ok, reason):
    if not ok:
        sys.exit(reason)


def run(*args):
    proc = subprocess.run(args, capture_output=True)
    require(proc.returncode == 0, f"{args[0]} {args[1]} failed ({proc.returncode})")
    return proc.stdout


def profile(path):
    data = plistlib.loads(run("security", "cms", "-D", "-i", path))
    ent = data["Entitlements"]
    require(data["Name"] == "Notator App Store" and data["TeamIdentifier"] == [TEAM], "Unexpected profile")
    require(ent["application-identifier"] == IDENTIFIER and ent["beta-reports-active"] is True
            and ent["get-task-allow"] is False and "ProvisionedDevices" not in data
            and not data.get("ProvisionsAllDevices"), "Expected an App Store profile")
    require(ent["aps-environment"] == "production"
            and "iCloud." + BUNDLE in ent["com.apple.developer.icloud-container-identifiers"]
            and "Production" in ent["com.apple.developer.icloud-container-environment"], "Missing push or iCloud grant")
    require(data["ExpirationDate"] > datetime.datetime.utcnow(), "Profile expired")
    return data


def check_app(app, build):
    require(app.is_dir() and app.name == APP, "Wrong app")
    info = plistlib.loads((app / "Info.plist").read_bytes())
    require(info["CFBundleIdentifier"] == BUNDLE and info["CFBundleVersion"] == build
            and info["CFBundleExecutable"] == "NotatorApp", "Wrong app, executable or build")
    require((app / "PrivacyInfo.xcprivacy").is_file() and (app / "Assets.car").is_file(), "Missing resources")
    require(not any(app.rglob("*.appex")) and not any(app.rglob("*.framework")), "Review new nested code before signing")
    require(re.search(rb"platform\s+IOS\s", run("xcrun", "vtool", "-show-build", app / "NotatorApp")), "Expected iOS")
    return info["CFBundleShortVersionString"]


def export():
    build = os.environ["BUILD"]
    require(re.fullmatch(r"[1-9][0-9]{0,3}(\.[0-9]{1,2}){0,2}", build), "Invalid build number")
    archive = Path("Notator.xcarchive")
    require(not any(p.is_symlink() for p in archive.rglob("*")), "Unexpected archive links")
    app = archive / "Products/Applications" / APP
    version = check_app(app, build)
    source = Path("app.mobileprovision")
    data = profile(source)
    cert, = data["DeveloperCertificates"]
    fingerprint = hashlib.sha1(cert).hexdigest().upper()
    (app / "embedded.mobileprovision").write_bytes(source.read_bytes())
    Path("sign.plist").write_bytes(plistlib.dumps(ENTITLEMENTS))
    run("codesign", "--force", "--sign", fingerprint, "--entitlements", "sign.plist",
        "--generate-entitlement-der", "--timestamp=none", app)
    options = dict(method="app-store-connect", destination="export", teamID=TEAM,
                   signingStyle="manual", signingCertificate=fingerprint,
                   provisioningProfiles={BUNDLE: data["UUID"]}, manageAppVersionAndBuildNumber=False,
                   iCloudContainerEnvironment="Production", testFlightInternalTestingOnly=False)
    Path("options.plist").write_bytes(plistlib.dumps(options))
    run("xcodebuild", "-exportArchive", "-archivePath", archive, "-exportOptionsPlist",
        "options.plist", "-exportPath", "export")
    ipa, = Path("export").glob("*.ipa")
    ipa.rename("Notator.ipa")
    with zipfile.ZipFile("Notator.ipa") as z:
        z.extractall("inspect")
    signed, = Path("inspect/Payload").glob("*.app")
    (signed / "NotatorApp").chmod(0o755)
    require(check_app(signed, build) == version, "Version changed during export")
    run("codesign", "--verify", "--deep", "--strict", signed)
    actual = plistlib.loads(run("codesign", "-d", "--entitlements", "-", "--xml", signed))
    for name, value in ENTITLEMENTS.items():
        require(actual.get(name) == value, f"Unexpected entitlement {name}")
    require(profile(signed / "embedded.mobileprovision")["UUID"] == data["UUID"], "Profile changed")
    run("codesign", "-d", "--extract-certificates=leaf", signed)
    require(Path("leaf0").read_bytes() == cert, "Wrong signing certificate")
    print(f"Verified Notator {version} ({build}), Apple Distribution, production push and CloudKit.")


if __name__ == "__main__":
    export()
