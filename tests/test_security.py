import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from db import sqlite_db
from db.models import AgentSettingsRow, utcnow
from db.repositories import settings_repo
from security import crypto, settings_manager
from security.settings_manager import AgentSettings, SettingsError


class _Prompt:
    """Feeds scripted answers and records the prompts shown."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise AssertionError(f"unexpected prompt: {prompt}")
        return self.answers.pop(0)


def _input_answers(host: str = "127.0.0.1", port: str = "3306", url: str = "http://localhost:8000"):
    plain = [host, "opendental", "root", port, "admin@example.com", url]
    secrets = ["db-pass", "client-key", "acct-pass"]
    return plain, secrets


class _TtyStream(io.StringIO):
    def isatty(self) -> bool:
        return True


class MaskedInputTest(unittest.TestCase):
    def _run_windows_console(self, keys: list[str]):
        out = _TtyStream()
        stdin = _TtyStream()
        with (
            patch.object(settings_manager.sys, "stdin", stdin),
            patch.object(settings_manager.sys, "stdout", out),
            patch("msvcrt.getwch", side_effect=keys),
        ):
            value = settings_manager.masked_input("Secret: ")
        return value, out.getvalue()

    @unittest.skipUnless(sys.platform == "win32", "Windows console input")
    def test_echoes_one_asterisk_per_typed_character_and_supports_backspace(self) -> None:
        value, shown = self._run_windows_console(["s", "e", "\x08", "c", "\r"])
        self.assertEqual(value, "sc")
        self.assertEqual(shown, "Secret: **\b \b*\n")

    @unittest.skipUnless(sys.platform == "win32", "Windows console input")
    def test_skips_special_keys_and_aborts_on_ctrl_c(self) -> None:
        value, shown = self._run_windows_console(["a", "\xe0", "K", "b", "\r"])
        self.assertEqual(value, "ab")
        self.assertNotIn("K", shown)
        with self.assertRaises(KeyboardInterrupt):
            self._run_windows_console(["a", "\x03"])

    def test_falls_back_to_getpass_without_console(self) -> None:
        stdin = io.StringIO()
        stdout = io.StringIO()
        with (
            patch.object(settings_manager.sys, "stdin", stdin),
            patch.object(settings_manager.sys, "stdout", stdout),
            patch.object(settings_manager.getpass, "getpass", return_value="secret") as getpass_fn,
        ):
            value = settings_manager.masked_input("Secret: ")
        self.assertEqual(value, "secret")
        getpass_fn.assert_called_once_with("Secret: ")

    def test_default_secret_prompt_uses_masked_input(self) -> None:
        import inspect

        for fn in (settings_manager.collect_settings, settings_manager.ensure_settings):
            default = inspect.signature(fn).parameters["ask_secret"].default
            self.assertIs(default, settings_manager.masked_input)


class CryptoTest(unittest.TestCase):
    def test_encrypt_decrypt_round_trip(self) -> None:
        encrypted = crypto.encrypt("s3cret", "key-one")
        self.assertNotEqual(encrypted, "s3cret")
        self.assertNotIn("s3cret", encrypted)
        self.assertEqual(crypto.decrypt(encrypted, "key-one"), "s3cret")

    def test_decrypt_failure_raises(self) -> None:
        encrypted = crypto.encrypt("s3cret", "key-one")
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(encrypted, "wrong-key")
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt("not-valid-ciphertext", "key-one")
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt("", "key-one")

    def test_encrypt_requires_plaintext(self) -> None:
        with self.assertRaises(crypto.EncryptionError):
            crypto.encrypt("", "key-one")


class SettingsManagerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = sqlite_db.init_sqlite(Path(self.tmp.name) / "client.db")

    def tearDown(self) -> None:
        self.engine.dispose()
        self.tmp.cleanup()

    def _collect(self) -> AgentSettings:
        plain, secrets = _input_answers()
        with redirect_stdout(io.StringIO()):
            return settings_manager.ensure_settings(
                ask=_Prompt(plain), ask_secret=_Prompt(secrets)
            )

    def test_first_run_collects_all_parameters_and_encrypts_secrets(self) -> None:
        settings = self._collect()
        self.assertEqual(settings.db_host, "127.0.0.1")
        self.assertEqual(settings.db_name, "opendental")
        self.assertEqual(settings.db_user, "root")
        self.assertEqual(settings.db_password, "db-pass")
        self.assertEqual(settings.db_port, 3306)
        self.assertEqual(settings.client_key, "client-key")
        self.assertEqual(settings.user_email, "admin@example.com")
        self.assertEqual(settings.user_password, "acct-pass")
        self.assertEqual(settings.base_url, "http://localhost:8000")

        # Sensitive values must be stored encrypted
        row = settings_repo.fetch()
        self.assertIsNotNone(row)
        assert row is not None
        for ciphertext in (row.db_password, row.client_key, row.user_password):
            self.assertNotIn("pass", ciphertext)
            self.assertNotIn("key", ciphertext)
            self.assertNotIn("acct", ciphertext)

    def test_settings_repr_hides_secrets(self) -> None:
        text = repr(self._collect())
        for secret in ("db-pass", "client-key", "acct-pass"):
            self.assertNotIn(secret, text)

    def test_existing_settings_can_be_reused_or_replaced(self) -> None:
        original = self._collect()

        ask = _Prompt(["Y"])
        with redirect_stdout(io.StringIO()):
            reused = settings_manager.ensure_settings(ask=ask, ask_secret=_Prompt([]))
        self.assertEqual(reused, original)
        self.assertTrue(any("same config as previous session" in p for p in ask.prompts))

        plain, _ = _input_answers(host="10.0.0.5", port="3307", url="https://api.example.com")
        ask = _Prompt(["n"] + plain)
        ask_secret = _Prompt(["new-db-pass", "new-client-key", "new-acct-pass"])
        with redirect_stdout(io.StringIO()):
            replaced = settings_manager.ensure_settings(ask=ask, ask_secret=ask_secret)
        self.assertEqual(replaced.db_host, "10.0.0.5")
        self.assertEqual(replaced.db_port, 3307)
        self.assertEqual(replaced.base_url, "https://api.example.com")
        self.assertEqual(replaced.db_password, "new-db-pass")
        self.assertEqual(settings_manager.load_settings(), replaced)

    def test_invalid_reuse_answer_prompts_again(self) -> None:
        self._collect()
        ask = _Prompt(["maybe", "y"])
        with redirect_stdout(io.StringIO()) as out:
            settings_manager.ensure_settings(ask=ask, ask_secret=_Prompt([]))
        self.assertIn("Please answer Y or N.", out.getvalue())
        self.assertEqual(len(ask.prompts), 2)

    def test_input_validation_reprompts_for_required_fields_and_port(self) -> None:
        # db_host accepts empty (uses default); trigger REQUIRED_ERROR on db_name instead
        plain = [
            "",          # db_host: empty → default "127.0.0.1"
            "",          # db_name: empty → REQUIRED_ERROR, reprompt
            "opendental",
            "root",
            "abc", "70000", "3306",   # port: two failures then valid
            "admin@example.com",
            "ftp://bad", "http://localhost:8000",  # url: failure then valid
        ]
        ask = _Prompt(plain)
        with redirect_stdout(io.StringIO()) as out:
            settings = settings_manager.ensure_settings(
                ask=ask, ask_secret=_Prompt(["db-pass", "client-key", "acct-pass"])
            )
        output = out.getvalue()
        self.assertIn(settings_manager.REQUIRED_ERROR.strip(), output)
        self.assertIn(settings_manager.PORT_ERROR.strip(), output)
        self.assertIn(settings_manager.BASE_URL_ERROR.strip(), output)
        self.assertEqual(settings.db_host, "127.0.0.1")
        self.assertEqual(settings.db_port, 3306)
        self.assertEqual(settings.base_url, "http://localhost:8000")

    def test_unusable_stored_settings_are_replaced_by_recollecting(self) -> None:
        # Store a row with invalid ciphertext for user_password
        row = AgentSettingsRow(
            db_host="127.0.0.1",
            db_name="od",
            db_user="root",
            db_password=crypto.encrypt("real-pass"),
            db_port=3306,
            client_key=crypto.encrypt("real-key"),
            user_email="e@e.com",
            user_password="NOT_VALID_CIPHERTEXT",
            base_url="http://localhost:8000",
            updated_at=utcnow(),
        )
        settings_repo.upsert(row)

        plain, secrets = _input_answers()
        ask = _Prompt(plain)
        with redirect_stdout(io.StringIO()) as out:
            settings = settings_manager.ensure_settings(ask=ask, ask_secret=_Prompt(secrets))
        self.assertNotIn(settings_manager.REUSE_PROMPT, "".join(ask.prompts))
        self.assertIn("unusable", out.getvalue())
        self.assertEqual(settings_manager.load_settings(), settings)

    def test_bad_decrypt_raises_settings_error(self) -> None:
        row = AgentSettingsRow(
            db_host="127.0.0.1",
            db_name="od",
            db_user="root",
            db_password=crypto.encrypt("real-pass"),
            db_port=3306,
            client_key=crypto.encrypt("real-key"),
            user_email="e@e.com",
            user_password="NOT_VALID_CIPHERTEXT",
            base_url="http://localhost:8000",
            updated_at=utcnow(),
        )
        settings_repo.upsert(row)
        with self.assertRaises(SettingsError):
            settings_manager.load_settings()


if __name__ == "__main__":
    unittest.main()
