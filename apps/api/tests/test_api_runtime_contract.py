import unittest
import os
from datetime import datetime, timezone
from uuid import uuid4

from pydantic import ValidationError

from app.cursor import CursorKeyUnavailable, InvalidCursor, decode_account_cursor, encode_account_cursor
from app.main import Profile, ProfilePatch, api


class ApiRuntimeContractTests(unittest.TestCase):
    def test_openapi_contains_only_registered_foundation_routes(self):
        schema = api.openapi()
        self.assertEqual(
            set(schema["paths"]),
            {"/health", "/api/v1/me/profile", "/api/v1/me/accounts"},
        )
        self.assertNotIn("/docs", schema["paths"])
        self.assertNotIn("/openapi.json", schema["paths"])

    def test_private_operations_document_session_and_safe_errors(self):
        schema = api.openapi()
        profile = schema["paths"]["/api/v1/me/profile"]
        self.assertEqual(profile["get"]["security"], [{"appSession": []}])
        self.assertIn("401", profile["get"]["responses"])
        self.assertIn("503", profile["get"]["responses"])
        health = schema["paths"]["/health"]["get"]
        self.assertNotIn("security", health)

    def test_profile_patch_requires_a_nonempty_allowed_change(self):
        self.assertEqual(ProfilePatch.model_validate({"ui_language": "it-IT"}).ui_language, "it-IT")
        self.assertIsNone(ProfilePatch.model_validate({"timezone_iana": None}).timezone_iana)
        self.assertIsNone(ProfilePatch.model_validate({"format_locale": None}).format_locale)
        self.assertIsNone(ProfilePatch.model_validate({"profile_display_currency": None}).profile_display_currency)
        for payload in ({}, {"ui_language": None}, {"ui_language": "en-US"}, {"unknown": "value"}):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                ProfilePatch.model_validate(payload)

    def test_currency_fields_reject_noncanonical_values(self):
        for payload in (
            {"profile_display_currency": "usd"},
            {"profile_display_currency": "US1"},
            {"profile_display_currency": "USDX"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                ProfilePatch.model_validate(payload)

    def test_unset_locale_and_timezone_are_explicitly_nullable(self):
        profile = Profile.model_validate(
            {
                "id": "4eb73d77-1cfe-4b7a-9407-998f99699c52",
                "created_at": "2026-11-17T00:00:00Z",
                "ui_language": "it-IT",
                "format_locale": None,
                "timezone_iana": None,
                "profile_display_currency": None,
            }
        )
        self.assertIsNone(profile.timezone_iana)

    def test_profile_patch_rejects_unknown_iana_timezone(self):
        with self.assertRaises(ValidationError):
            ProfilePatch.model_validate({"timezone_iana": "Mars/Olympus"})

    def test_profile_patch_openapi_keeps_nullable_clear_operations(self):
        properties = api.openapi()["components"]["schemas"]["ProfilePatch"]["properties"]
        for field in ("format_locale", "timezone_iana", "profile_display_currency"):
            with self.subTest(field=field):
                schema = properties[field]
                nullable_options = [option for option in schema.get("anyOf", []) if option.get("type") == "null"]
                self.assertEqual(len(nullable_options), 1)
        language = properties["ui_language"]
        self.assertFalse(any(option.get("type") == "null" for option in language.get("anyOf", [])))

    def test_signed_account_cursor_binds_signature_owner_and_page_size(self):
        old_key = os.environ.get("TX_CURSOR_HMAC_KEY")
        os.environ["TX_CURSOR_HMAC_KEY"] = "ab" * 32
        owner_id, account_id = uuid4(), uuid4()
        created_at = datetime(2026, 11, 17, tzinfo=timezone.utc)
        try:
            token = encode_account_cursor(owner_id, created_at, account_id, 25)
            self.assertEqual(decode_account_cursor(token, owner_id, 25), (created_at, account_id))
            with self.assertRaises(InvalidCursor):
                decode_account_cursor(token, owner_id, 50)
            with self.assertRaises(InvalidCursor):
                decode_account_cursor(token, uuid4(), 25)
            payload, signature = token.split(".", 1)
            tampered = ("A" if payload[0] != "A" else "B") + payload[1:] + "." + signature
            with self.assertRaises(InvalidCursor):
                decode_account_cursor(tampered, owner_id, 25)
        finally:
            if old_key is None:
                os.environ.pop("TX_CURSOR_HMAC_KEY", None)
            else:
                os.environ["TX_CURSOR_HMAC_KEY"] = old_key

    def test_signed_account_cursor_fails_closed_without_key(self):
        old_key = os.environ.pop("TX_CURSOR_HMAC_KEY", None)
        try:
            with self.assertRaises(CursorKeyUnavailable):
                encode_account_cursor(uuid4(), datetime.now(timezone.utc), uuid4(), 10)
        finally:
            if old_key is not None:
                os.environ["TX_CURSOR_HMAC_KEY"] = old_key


if __name__ == "__main__":
    unittest.main()
