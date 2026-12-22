#!/usr/bin/env python3
import base64
import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
import apple  # noqa: E402
import apps  # noqa: E402
import export  # noqa: E402

TEAM = "ABCDE12345"
BUNDLE = "com.example.notes"
CERT = b"distribution certificate"
CLOUD_SOURCE = {
    "aps-environment": "development",
    "com.apple.developer.icloud-container-identifiers": ["iCloud." + BUNDLE],
    "com.apple.developer.icloud-services": ["CloudKit"],
    "com.apple.developer.ubiquity-kvstore-identifier": "$(TeamIdentifierPrefix)" + BUNDLE,
}
PLAIN_GRANT = {
    "application-identifier": f"{TEAM}.{BUNDLE}",
    "beta-reports-active": True,
    "com.apple.developer.team-identifier": TEAM,
    "get-task-allow": False,
    "keychain-access-groups": [TEAM + ".*", "com.apple.token"],
}
CLOUD_GRANT = {
    **PLAIN_GRANT,
    "aps-environment": "production",
    "com.apple.developer.icloud-container-environment": ["Production", "Development"],
    "com.apple.developer.icloud-container-identifiers": ["iCloud." + BUNDLE],
    "com.apple.developer.icloud-services": "*",
    "com.apple.developer.ubiquity-kvstore-identifier": TEAM + ".*",
}


def profile(grant, certificates=(CERT,), expires=2099, name="Notes App Store"):
    return {"Name": name, "UUID": "0" * 36, "TeamIdentifier": [TEAM], "Entitlements": grant,
            "DeveloperCertificates": list(certificates), "ExpirationDate": datetime.datetime(expires, 1, 1)}


def encoded(data):
    return base64.b64encode(plistlib.dumps(data)).decode()


class Entitlements(unittest.TestCase):
    def test_cloudkit_and_push_app_matches_an_app_store_build(self):
        self.assertEqual(export.signing_entitlements(CLOUD_SOURCE, TEAM, BUNDLE), {
            "application-identifier": f"{TEAM}.{BUNDLE}",
            "com.apple.developer.team-identifier": TEAM,
            "keychain-access-groups": [f"{TEAM}.{BUNDLE}"],
            "get-task-allow": False,
            "beta-reports-active": True,
            "aps-environment": "production",
            "com.apple.developer.icloud-container-environment": "Production",
            "com.apple.developer.icloud-container-identifiers": ["iCloud." + BUNDLE],
            "com.apple.developer.icloud-services": ["CloudKit"],
            "com.apple.developer.ubiquity-kvstore-identifier": f"{TEAM}.{BUNDLE}",
        })

    def test_app_without_an_entitlements_file_gets_the_basic_set(self):
        self.assertEqual(sorted(export.signing_entitlements({}, TEAM, BUNDLE)), sorted(PLAIN_GRANT))

    def test_unknown_build_setting_stops_signing(self):
        with self.assertRaises(SystemExit):
            export.signing_entitlements({"com.apple.security.application-groups": ["group.$(CUSTOM)"]}, TEAM, BUNDLE)

    def test_archive_cannot_claim_another_apps_identifiers_or_a_wildcard(self):
        for source in ({"keychain-access-groups": ["$(AppIdentifierPrefix)com.example.other"]},
                       {"com.apple.developer.ubiquity-kvstore-identifier": TEAM + ".com.example.other"},
                       {"keychain-access-groups": [TEAM + ".*"]},
                       {"com.apple.developer.icloud-services": "*"}):
            with self.assertRaisesRegex(SystemExit, "names another app or a wildcard"):
                export.signing_entitlements(source, TEAM, BUNDLE)
        domains = {"com.apple.developer.associated-domains": ["applinks:*.example.com"]}
        self.assertEqual(export.signing_entitlements(domains, TEAM, BUNDLE)["com.apple.developer.associated-domains"],
                         ["applinks:*.example.com"])

    def test_profile_that_grants_everything_has_nothing_missing(self):
        wanted = export.signing_entitlements(CLOUD_SOURCE, TEAM, BUNDLE)
        self.assertEqual(export.missing(wanted, profile(CLOUD_GRANT)), [])

    def test_basic_profile_lacks_push_and_icloud(self):
        wanted = export.signing_entitlements(CLOUD_SOURCE, TEAM, BUNDLE)
        self.assertEqual(export.missing(wanted, profile(PLAIN_GRANT)), [
            "aps-environment",
            "com.apple.developer.icloud-container-environment",
            "com.apple.developer.icloud-container-identifiers",
            "com.apple.developer.icloud-services",
            "com.apple.developer.ubiquity-kvstore-identifier",
        ])

    def test_container_the_profile_does_not_list_is_missing(self):
        grant = {**CLOUD_GRANT, "com.apple.developer.icloud-container-identifiers": ["iCloud.com.example.other"]}
        wanted = export.signing_entitlements(CLOUD_SOURCE, TEAM, BUNDLE)
        self.assertEqual(export.missing(wanted, profile(grant)), ["com.apple.developer.icloud-container-identifiers"])

    def test_development_or_expired_profile_is_refused(self):
        for data in (dict(profile(PLAIN_GRANT), ProvisionedDevices=["x"]), profile(PLAIN_GRANT, expires=2001),
                     profile({**PLAIN_GRANT, "application-identifier": TEAM + ".com.example.other"})):
            with self.assertRaises(SystemExit):
                export.check_profile(data, BUNDLE)
        self.assertEqual(export.check_profile(profile(PLAIN_GRANT), BUNDLE), TEAM)


class Allowlist(unittest.TestCase):
    def test_shipped_allowlist_is_valid(self):
        for name in json.loads((ROOT / "apps.json").read_text()):
            self.assertIn("bundle", apps.load(name))

    def test_build_numbers_fit_apples_eighteen_characters(self):
        import re
        for build in ("1", "42", "20261218.2005", "12345678.1234.1234"):
            self.assertTrue(re.fullmatch(apps.BUILD, build) and len(build) <= 18, build)
        for build in ("0", "123456789", "1.12345", "1.2.3.4", "1a"):
            self.assertIsNone(re.fullmatch(apps.BUILD, build), build)

    def test_bad_entries_are_refused(self):
        for entry in ({"repo": "a/b"}, {"repo": "a/b", "bundle": "com.a.b", "dir": "../x"},
                      {"repo": "a/b", "bundle": "com.a.b", "command": "x"}, {"repo": "a", "bundle": "com.a.b"}):
            with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
                json.dump({"app": entry}, file)
                file.flush()
                with self.assertRaises(SystemExit):
                    apps.load("app", file.name)
        with self.assertRaises(SystemExit):
            apps.load("missing")


class Token(unittest.TestCase):
    def test_token_verifies_against_the_key(self):
        with tempfile.TemporaryDirectory() as folder:
            key, public, signature = (Path(folder) / n for n in ("key.p8", "public.pem", "signature.der"))
            pem = subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"],
                                 capture_output=True, check=True).stdout
            subprocess.run(["openssl", "pkcs8", "-topk8", "-nocrypt", "-out", key], input=pem, check=True)
            subprocess.run(["openssl", "pkey", "-in", key, "-pubout", "-out", public], check=True)
            head, claims, raw = apple.token(key, "KEYID", "issuer").split(".")
            raw = base64.urlsafe_b64decode(raw + "==")
            self.assertEqual(len(raw), 64)
            numbers = b"".join(b"\x02" + bytes([len(n)]) + n for n in (
                (b"\x00" if part[0] & 0x80 else b"") + part for part in (raw[:32].lstrip(b"\x00") or b"\x00",
                                                                         raw[32:].lstrip(b"\x00") or b"\x00")))
            signature.write_bytes(b"\x30" + bytes([len(numbers)]) + numbers)
            subprocess.run(["openssl", "dgst", "-sha256", "-verify", public, "-signature", signature],
                           input=f"{head}.{claims}".encode(), check=True, capture_output=True)
            self.assertEqual(json.loads(base64.urlsafe_b64decode(head + "=="))["kid"], "KEYID")
            self.assertEqual(json.loads(base64.urlsafe_b64decode(claims + "=="))["aud"], "appstoreconnect-v1")


class Apple(unittest.TestCase):
    def setUp(self):
        test = self
        self.requests = []
        self.routes = {}

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                url = urlsplit(self.path)
                test.requests.append((self.command, url.path, parse_qs(url.query), body, self.headers["Authorization"]))
                status, reply = test.routes.get((self.command, url.path), (404, {"errors": [{"code": "NOT_FOUND", "detail": "nothing here"}]}))
                if callable(reply):
                    reply = reply(parse_qs(url.query))
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.api = f"http://127.0.0.1:{self.server.server_port}"
        patches = [mock.patch.object(apple, "token", return_value="signed"),
                   mock.patch.object(apple, "decode_profile", side_effect=plistlib.loads)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.client = apple.Client("key", "id", "issuer", api=self.api)

    def test_bundle_id_needs_an_exact_match_and_follows_pages(self):
        def pages(query):
            if "cursor" in query:
                return {"data": [{"id": "B2", "attributes": {"identifier": BUNDLE}}]}
            return {"data": [{"id": "B1", "attributes": {"identifier": BUNDLE + ".widget"}}],
                    "links": {"next": self.api + "/v1/bundleIds?cursor=2"}}
        self.routes[("GET", "/v1/bundleIds")] = (200, pages)
        self.assertEqual(self.client.bundle_id(BUNDLE), "B2")
        self.assertEqual(self.requests[0][2]["filter[identifier]"], [BUNDLE])
        self.assertEqual(self.requests[0][4], "Bearer signed")
        self.assertIsNone(self.client.bundle_id("com.example.unknown"))

    def test_profile_choice_skips_other_certificates_types_and_states(self):
        def item(kind, state, data):
            return {"attributes": {"profileType": kind, "profileState": state, "profileContent": encoded(data)}}
        self.routes[("GET", "/v1/bundleIds/B1/profiles")] = (200, {"data": [
            item("IOS_APP_STORE", "ACTIVE", profile(PLAIN_GRANT, [b"cloud managed"], 2090, "managed")),
            item("IOS_APP_DEVELOPMENT", "ACTIVE", profile(PLAIN_GRANT, name="development")),
            item("IOS_APP_STORE", "INVALID", profile(PLAIN_GRANT, expires=2095, name="invalid")),
            item("IOS_APP_STORE", "ACTIVE", profile(PLAIN_GRANT, expires=2030, name="older")),
            item("IOS_APP_STORE", "ACTIVE", profile(PLAIN_GRANT, expires=2031, name="newer")),
        ]})
        self.assertEqual(plistlib.loads(self.client.store_profile("B1", [CERT]))["Name"], "newer")
        self.assertIsNone(self.client.store_profile("B1", [b"unknown"]))

    def test_refusal_names_the_call_and_apples_reason(self):
        self.routes[("GET", "/v1/bundleIds")] = (403, {"errors": [{"code": "FORBIDDEN_ERROR", "detail": "This key cannot do that."}]})
        with self.assertRaisesRegex(apple.AppleError, r"GET /v1/bundleIds \(403\)\. FORBIDDEN_ERROR: This key cannot do that\."):
            self.client.bundle_id(BUNDLE)

    def test_an_items_own_lists_are_read_without_a_limit(self):
        def capabilities(query):
            if "cursor" in query:
                return {"data": [{"attributes": {"capabilityType": "ICLOUD"}}]}
            return {"data": [{"attributes": {"capabilityType": "PUSH_NOTIFICATIONS"}}],
                    "links": {"next": self.api + "/v1/bundleIds/B1/bundleIdCapabilities?cursor=2"}}
        self.routes[("GET", "/v1/bundleIds/B1/bundleIdCapabilities")] = (200, capabilities)
        self.routes[("GET", "/v1/bundleIds")] = (200, {"data": []})
        self.assertEqual(self.client.enable("B1", ["ICLOUD", "PUSH_NOTIFICATIONS"]), [])
        self.client.bundle_id(BUNDLE)
        self.assertEqual([query.get("limit") for _, _, query, _, _ in self.requests], [None, None, ["200"]])

    def register(self, source, name="notes"):
        with mock.patch("builtins.print") as printed:
            export.register(self.client, name, BUNDLE, source, [CERT])
        return " ".join(str(call.args[0]) for call in printed.call_args_list)

    def test_register_creates_what_a_new_cloudkit_app_lacks(self):
        self.routes.update({
            ("GET", "/v1/bundleIds"): (200, {"data": []}),
            ("POST", "/v1/bundleIds"): (201, {"data": {"id": "B1"}}),
            ("GET", "/v1/bundleIds/B1/bundleIdCapabilities"): (200, {"data": [{"attributes": {"capabilityType": "PUSH_NOTIFICATIONS"}}]}),
            ("POST", "/v1/bundleIdCapabilities"): (201, {"data": {"id": "C1"}}),
            ("GET", "/v1/bundleIds/B1/profiles"): (200, {"data": []}),
            ("GET", "/v1/certificates"): (200, {"data": [
                {"id": "X0", "attributes": {"certificateContent": base64.b64encode(b"other").decode()}},
                {"id": "X1", "attributes": {"certificateContent": base64.b64encode(CERT).decode()}}]}),
            ("POST", "/v1/profiles"): (201, {"data": {"attributes": {"profileContent": encoded(profile(CLOUD_GRANT))}}}),
            ("GET", "/v1/apps"): (200, {"data": []}),
        })
        said = self.register(CLOUD_SOURCE, "field-notes")
        posts = {path: body["data"] for method, path, _, body, _ in self.requests if method == "POST"}
        self.assertEqual(posts["/v1/bundleIds"]["attributes"], {"identifier": BUNDLE, "name": "Field Notes", "platform": "IOS"})
        self.assertEqual(posts["/v1/bundleIdCapabilities"]["attributes"]["capabilityType"], "ICLOUD")
        self.assertEqual(posts["/v1/bundleIdCapabilities"]["relationships"]["bundleId"]["data"]["id"], "B1")
        self.assertRegex(posts["/v1/profiles"]["attributes"]["name"], r"^Field Notes App Store \d{4}-\d\d-\d\d \d{4}$")
        self.assertEqual(posts["/v1/profiles"]["attributes"]["profileType"], "IOS_APP_STORE")
        self.assertEqual(posts["/v1/profiles"]["relationships"]["certificates"]["data"], [{"type": "certificates", "id": "X1"}])
        self.assertIn("Create the app record", said)

    def test_register_changes_nothing_for_an_app_that_is_ready(self):
        self.routes.update({
            ("GET", "/v1/bundleIds"): (200, {"data": [{"id": "B1", "attributes": {"identifier": BUNDLE}}]}),
            ("GET", "/v1/bundleIds/B1/bundleIdCapabilities"): (200, {"data": []}),
            ("GET", "/v1/bundleIds/B1/profiles"): (200, {"data": [{"attributes": {
                "profileType": "IOS_APP_STORE", "profileState": "ACTIVE", "profileContent": encoded(profile(PLAIN_GRANT))}}]}),
            ("GET", "/v1/apps"): (200, {"data": [{"attributes": {"bundleId": BUNDLE}}]}),
        })
        said = self.register({})
        self.assertEqual([r[0] for r in self.requests if r[0] != "GET"], [])
        self.assertIn("has an app record", said)

    def test_register_stops_when_the_profile_lacks_a_capability(self):
        self.routes.update({
            ("GET", "/v1/bundleIds"): (200, {"data": [{"id": "B1", "attributes": {"identifier": BUNDLE}}]}),
            ("GET", "/v1/bundleIds/B1/bundleIdCapabilities"): (200, {"data": [
                {"attributes": {"capabilityType": "PUSH_NOTIFICATIONS"}}, {"attributes": {"capabilityType": "ICLOUD"}}]}),
            ("GET", "/v1/bundleIds/B1/profiles"): (200, {"data": [{"attributes": {
                "profileType": "IOS_APP_STORE", "profileState": "ACTIVE", "profileContent": encoded(profile(PLAIN_GRANT))}}]}),
        })
        with self.assertRaisesRegex(SystemExit, "does not grant aps-environment"):
            self.register(CLOUD_SOURCE)


if __name__ == "__main__":
    unittest.main()
