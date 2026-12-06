"""Every test runs with app data in tmp_path and an in-memory keyring."""
from __future__ import annotations

import keyring
import keyring.backend
import pytest


class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


@pytest.fixture(autouse=True)
def isolated_app(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("den_home")
    monkeypatch.setenv("DEN_HOME", str(home))
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield home
