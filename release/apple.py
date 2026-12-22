#!/usr/bin/env python3
import base64
import json
import plistlib
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.appstoreconnect.apple.com"
CAPABILITIES = {
    "aps-environment": "PUSH_NOTIFICATIONS",
    "com.apple.developer.icloud-container-identifiers": "ICLOUD",
    "com.apple.developer.icloud-services": "ICLOUD",
    "com.apple.developer.ubiquity-container-identifiers": "ICLOUD",
    "com.apple.developer.ubiquity-kvstore-identifier": "ICLOUD",
    "com.apple.security.application-groups": "APP_GROUPS",
    "com.apple.developer.associated-domains": "ASSOCIATED_DOMAINS",
    "com.apple.developer.applesignin": "APPLE_ID_AUTH",
    "com.apple.developer.healthkit": "HEALTHKIT",
}
SETTINGS = {"ICLOUD": [{"key": "ICLOUD_VERSION", "options": [{"key": "XCODE_6"}]}]}


class AppleError(Exception):
    pass


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def raw_signature(der):
    """A JWT carries r and s as 32 bytes each; openssl writes them as a DER sequence."""
    if der[0] != 0x30:
        raise AppleError("Unexpected signature")
    at = 3 if der[1] & 0x80 else 2
    parts = []
    for _ in range(2):
        if der[at] != 0x02:
            raise AppleError("Unexpected signature")
        size = der[at + 1]
        parts.append(int.from_bytes(der[at + 2:at + 2 + size], "big").to_bytes(32, "big"))
        at += 2 + size
    return b"".join(parts)


def token(key_path, key_id, issuer):
    now = int(time.time())
    header = b64url(json.dumps({"alg": "ES256", "kid": key_id, "typ": "JWT"}).encode())
    claims = b64url(json.dumps({"iss": issuer, "iat": now, "exp": now + 600, "aud": "appstoreconnect-v1"}).encode())
    signed = header + b"." + claims
    proc = subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-sign", str(key_path)],
                          input=signed, capture_output=True)
    if proc.returncode != 0:
        raise AppleError("Could not sign the App Store Connect token")
    return (signed + b"." + b64url(raw_signature(proc.stdout))).decode()


def decode_profile(content):
    with tempfile.NamedTemporaryFile(suffix=".mobileprovision") as file:
        file.write(content)
        file.flush()
        proc = subprocess.run(["security", "cms", "-D", "-i", file.name], capture_output=True)
    if proc.returncode != 0:
        raise AppleError("Could not read the provisioning profile")
    return plistlib.loads(proc.stdout)


def capabilities(entitlements):
    return sorted({CAPABILITIES[key] for key in entitlements if key in CAPABILITIES})


class Client:
    def __init__(self, key_path, key_id, issuer, api=API):
        self.api = api
        self.token = token(key_path, key_id, issuer)

    def call(self, method, url, body=None):
        request = urllib.request.Request(
            url if url.startswith(self.api + "/") else self.api + url, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            try:
                details = [f"{e.get('code')}: {e.get('detail')}" for e in json.loads(error.read())["errors"]]
            except (ValueError, KeyError, TypeError):
                details = []
            path = urllib.parse.urlsplit(url).path
            raise AppleError(f"Apple refused {method} {path} ({error.code}). {' '.join(details)}".strip())
        except urllib.error.URLError as error:
            raise AppleError(f"Apple could not be reached: {error.reason}")

    def list(self, path, query=None):
        # Apple documents a limit on an item's own lists, but refuses it for capabilities. Paging works without it.
        nested = path.count("/") > 2
        query = {**({} if nested else {"limit": 200}), **(query or {})}
        url = path + ("?" + urllib.parse.urlencode(query) if query else "")
        items = []
        while url:
            page = self.call("GET", url)
            items += page["data"]
            url = page.get("links", {}).get("next")
        return items

    def bundle_id(self, identifier):
        for item in self.list("/v1/bundleIds", {"filter[identifier]": identifier}):
            if item["attributes"]["identifier"] == identifier:
                return item["id"]
        return None

    def create_bundle_id(self, identifier, name):
        body = {"data": {"type": "bundleIds",
                         "attributes": {"identifier": identifier, "name": name, "platform": "IOS"}}}
        return self.call("POST", "/v1/bundleIds", body)["data"]["id"]

    def enable(self, bundle_id, wanted):
        have = {item["attributes"]["capabilityType"]
                for item in self.list(f"/v1/bundleIds/{bundle_id}/bundleIdCapabilities")}
        added = [kind for kind in wanted if kind not in have]
        for kind in added:
            attributes = {"capabilityType": kind}
            if kind in SETTINGS:
                attributes["settings"] = SETTINGS[kind]
            self.call("POST", "/v1/bundleIdCapabilities", {"data": {
                "type": "bundleIdCapabilities", "attributes": attributes,
                "relationships": {"bundleId": {"data": {"type": "bundleIds", "id": bundle_id}}}}})
        return added

    def store_profile(self, bundle_id, certificates):
        """The newest active App Store profile that holds one of the certificates, as file content."""
        found = []
        for item in self.list(f"/v1/bundleIds/{bundle_id}/profiles"):
            attributes = item["attributes"]
            if attributes["profileType"] != "IOS_APP_STORE" or attributes["profileState"] != "ACTIVE":
                continue
            content = base64.b64decode(attributes["profileContent"])
            data = decode_profile(content)
            if any(bytes(cert) in certificates for cert in data["DeveloperCertificates"]):
                found.append((data["ExpirationDate"], content))
        return max(found, key=lambda entry: entry[0])[1] if found else None

    def certificate_id(self, certificates):
        for item in self.list("/v1/certificates"):
            if base64.b64decode(item["attributes"]["certificateContent"]) in certificates:
                return item["id"]
        return None

    def create_profile(self, bundle_id, certificate_id, name):
        body = {"data": {"type": "profiles", "attributes": {"name": name, "profileType": "IOS_APP_STORE"},
                         "relationships": {
                             "bundleId": {"data": {"type": "bundleIds", "id": bundle_id}},
                             "certificates": {"data": [{"type": "certificates", "id": certificate_id}]}}}}
        return base64.b64decode(self.call("POST", "/v1/profiles", body)["data"]["attributes"]["profileContent"])

    def has_app_record(self, identifier):
        return any(item["attributes"]["bundleId"] == identifier
                   for item in self.list("/v1/apps", {"filter[bundleId]": identifier}))
