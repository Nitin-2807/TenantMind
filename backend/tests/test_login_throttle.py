"""Login throttling: unit tests for the counters and API tests for ``/auth/login``."""

from __future__ import annotations

from typing import Any

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.login_throttle import (
    LoginThrottle,
    LoginThrottled,
    account_key,
    address_key,
    resolve_client_address,
)
from app.core.redis import get_redis_client
from tests.conftest import make_settings
from tests.redis import FakeRedis
from tests.test_auth_api import API_PREFIX, STRONG_PASSWORD, login, register

WRONG = "definitely-not-the-password"


def _throttle(client: Any, *, account: int = 3, address: int = 10) -> LoginThrottle:
    return LoginThrottle(
        client=client,
        max_failures_per_account=account,
        max_failures_per_address=address,
        window_seconds=900,
    )


class TestCounters:
    def test_the_account_is_blocked_at_its_limit(self) -> None:
        throttle = _throttle(FakeRedis())
        for _ in range(3):
            throttle.check(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")
            throttle.record_failure(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")

        with pytest.raises(LoginThrottled) as caught:
            throttle.check(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")
        assert caught.value.retry_after == 900

    def test_another_account_on_another_address_is_unaffected(self) -> None:
        throttle = _throttle(FakeRedis())
        for _ in range(3):
            throttle.record_failure(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")

        throttle.check(tenant_slug="acme", email="b@acme.test", address="2.2.2.2")

    def test_case_does_not_give_an_attacker_fresh_attempts(self) -> None:
        throttle = _throttle(FakeRedis())
        for email in ("a@acme.test", "A@ACME.TEST", "A@acme.test"):
            throttle.record_failure(tenant_slug="ACME", email=email, address="1.1.1.1")

        with pytest.raises(LoginThrottled):
            throttle.check(tenant_slug="acme", email="a@acme.test", address="9.9.9.9")

    def test_the_address_is_blocked_across_accounts(self) -> None:
        throttle = _throttle(FakeRedis(), account=100, address=4)
        for index in range(4):
            throttle.record_failure(
                tenant_slug="acme", email=f"user{index}@acme.test", address="1.1.1.1"
            )

        with pytest.raises(LoginThrottled):
            throttle.check(tenant_slug="acme", email="new@acme.test", address="1.1.1.1")

    def test_success_clears_the_account_counter(self) -> None:
        throttle = _throttle(FakeRedis())
        for _ in range(2):
            throttle.record_failure(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")
        throttle.record_success(tenant_slug="acme", email="a@acme.test")
        for _ in range(2):
            throttle.record_failure(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")

        throttle.check(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")

    def test_an_unknown_address_skips_only_the_address_counter(self) -> None:
        throttle = _throttle(FakeRedis(), account=3, address=1)
        for index in range(5):
            throttle.record_failure(
                tenant_slug="acme", email=f"u{index}@acme.test", address=None
            )
        throttle.check(tenant_slug="acme", email="new@acme.test", address=None)

        for _ in range(3):
            throttle.record_failure(tenant_slug="acme", email="a@acme.test", address=None)
        with pytest.raises(LoginThrottled):
            throttle.check(tenant_slug="acme", email="a@acme.test", address=None)

    def test_zero_disables_a_counter(self) -> None:
        throttle = _throttle(FakeRedis(), account=0, address=0)
        for _ in range(50):
            throttle.record_failure(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")

        throttle.check(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")

    def test_keys_hold_no_email_or_address(self) -> None:
        assert "a@acme.test" not in account_key("acme", "a@acme.test")
        assert "1.1.1.1" not in address_key("1.1.1.1")

    def test_a_redis_outage_lets_sign_ins_through(self) -> None:
        class Down(FakeRedis):
            def get(self, key: str) -> str | None:
                raise redis.ConnectionError("down")

            def incr(self, key: str) -> int:
                raise redis.ConnectionError("down")

            def delete(self, *keys: str) -> int:
                raise redis.ConnectionError("down")

        throttle = _throttle(Down())
        throttle.record_failure(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")
        throttle.check(tenant_slug="acme", email="a@acme.test", address="1.1.1.1")
        throttle.record_success(tenant_slug="acme", email="a@acme.test")


class TestClientAddress:
    def test_the_peer_is_used_when_it_is_not_a_trusted_proxy(self) -> None:
        assert resolve_client_address("203.0.113.9", "10.0.0.1", ["127.0.0.1"]) == "203.0.113.9"

    def test_a_trusted_proxy_names_the_client(self) -> None:
        assert resolve_client_address("127.0.0.1", "198.51.100.7", ["127.0.0.1"]) == "198.51.100.7"

    def test_a_spoofed_left_entry_is_ignored(self) -> None:
        # The client sent "1.2.3.4"; the proxy appended the address it really saw.
        assert (
            resolve_client_address("127.0.0.1", "1.2.3.4, 198.51.100.7", ["127.0.0.1"])
            == "198.51.100.7"
        )

    def test_garbage_in_the_header_means_no_known_client(self) -> None:
        assert resolve_client_address("127.0.0.1", "not-an-ip", ["127.0.0.1"]) is None

    def test_a_trusted_proxy_that_names_no_client_is_not_a_bucket(self) -> None:
        """Counting the proxy's own address would lock every visitor out together."""
        assert resolve_client_address("127.0.0.1", None, ["127.0.0.1"]) is None
        assert resolve_client_address("127.0.0.1", "127.0.0.1", ["127.0.0.1"]) is None

    def test_every_listed_hop_is_skipped(self) -> None:
        assert (
            resolve_client_address(
                "127.0.0.1", "198.51.100.7, 10.0.0.2", ["127.0.0.1", "10.0.0.2"]
            )
            == "198.51.100.7"
        )

    def test_no_peer_is_one_shared_bucket(self) -> None:
        assert resolve_client_address(None, None, []) == "unknown"

    def test_a_network_entry_trusts_a_container_address(self) -> None:
        """Docker gives the Next.js container a new address each time it is recreated."""
        trusted = ["127.0.0.1", "172.16.0.0/12"]
        assert resolve_client_address("172.18.0.5", "198.51.100.7", trusted) == "198.51.100.7"
        assert resolve_client_address("172.18.0.5", None, trusted) is None

    def test_a_network_entry_skips_hops_inside_it(self) -> None:
        assert (
            resolve_client_address(
                "10.1.2.3", "198.51.100.7, 10.1.9.9", ["10.0.0.0/8"]
            )
            == "198.51.100.7"
        )

    def test_an_address_outside_the_network_is_not_trusted(self) -> None:
        assert (
            resolve_client_address("192.168.1.4", "198.51.100.7", ["172.16.0.0/12"])
            == "192.168.1.4"
        )

    def test_an_ipv6_network_entry(self) -> None:
        assert resolve_client_address("fd00::5", "2001:db8::1", ["fd00::/8"]) == "2001:db8::1"

    def test_a_non_address_entry_is_still_matched_exactly(self) -> None:
        assert resolve_client_address("testclient", "198.51.100.7", ["testclient"]) == (
            "198.51.100.7"
        )


class TestLoginEndpoint:
    @pytest.fixture
    def throttled_app(self, api_app: FastAPI) -> FakeRedis:
        """A fresh fake Redis the test can inspect."""
        fake = FakeRedis()
        api_app.dependency_overrides[get_redis_client] = lambda: fake
        return fake

    def test_the_sixth_failure_is_a_429_even_with_the_right_password(
        self, api_client: TestClient, throttled_app: FakeRedis
    ) -> None:
        register(api_client)
        for _ in range(5):
            assert login(api_client, password=WRONG).status_code == 401

        response = login(api_client, password=STRONG_PASSWORD)

        assert response.status_code == 429
        assert response.json() == {"detail": "Too many sign-in attempts. Try again in 15 minutes."}
        assert response.headers["Retry-After"] == "900"

    def test_an_unknown_account_is_throttled_the_same_way(
        self, api_client: TestClient, throttled_app: FakeRedis
    ) -> None:
        """Same 429 for an account that does not exist, so it reveals nothing."""
        for _ in range(5):
            assert login(api_client, tenant_slug="ghost", password=WRONG).status_code == 401

        assert login(api_client, tenant_slug="ghost", password=WRONG).status_code == 429

    def test_a_success_resets_the_count(
        self, api_client: TestClient, throttled_app: FakeRedis
    ) -> None:
        register(api_client)
        for _ in range(4):
            login(api_client, password=WRONG)
        assert login(api_client).status_code == 200
        for _ in range(4):
            login(api_client, password=WRONG)

        assert login(api_client).status_code == 200

    def test_a_forwarded_address_is_ignored_from_an_untrusted_peer(
        self, api_client: TestClient, throttled_app: FakeRedis, api_app: FastAPI
    ) -> None:
        """The test client is not a trusted proxy, so rotating the header buys nothing."""
        from app.core.config import get_settings

        tightened = api_app.dependency_overrides[get_settings]().model_copy(
            update={
                "login_max_failures_per_account": 100,
                "login_max_failures_per_address": 3,
                "login_trusted_proxies": [],
            }
        )
        api_app.dependency_overrides[get_settings] = lambda: tightened
        for index in range(3):
            api_client.post(
                f"{API_PREFIX}/auth/login",
                json={"tenant_slug": "acme", "email": f"u{index}@acme.test", "password": WRONG},
                headers={"X-Forwarded-For": f"198.51.100.{index}"},
            )

        response = api_client.post(
            f"{API_PREFIX}/auth/login",
            json={"tenant_slug": "acme", "email": "new@acme.test", "password": WRONG},
            headers={"X-Forwarded-For": "198.51.100.200"},
        )
        assert response.status_code == 429


class TestAddressLimitOnTheEndpoint:
    def test_the_address_limit_applies_by_default_to_a_direct_caller(
        self, api_app: FastAPI, api_client: TestClient
    ) -> None:
        """Thirty failures across different accounts from one address are enough."""
        fake = FakeRedis()
        api_app.dependency_overrides[get_redis_client] = lambda: fake
        for index in range(30):
            assert login(
                api_client, email=f"u{index}@acme.test", password=WRONG
            ).status_code == 401

        assert login(api_client, email="fresh@acme.test", password=WRONG).status_code == 429


class TestSettings:
    def test_negative_limits_are_refused(self) -> None:
        with pytest.raises(ValueError):
            make_settings(login_max_failures_per_account=-1)

    def test_trusted_proxies_accept_a_comma_separated_string(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("LOGIN_TRUSTED_PROXIES", "10.0.0.5, 10.0.0.6")
        assert make_settings().login_trusted_proxies == ["10.0.0.5", "10.0.0.6"]

    def test_both_counters_are_on_by_default(self) -> None:
        """The local Next.js server is the one trusted proxy; it strips client headers."""
        settings = make_settings()
        assert settings.login_max_failures_per_account == 5
        assert settings.login_max_failures_per_address == 30
        assert settings.login_trusted_proxies == ["127.0.0.1", "::1"]
