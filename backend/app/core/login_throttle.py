"""Brute-force protection for ``POST /auth/login``.

Two counters of **failed** sign-ins, both kept in Redis:

* **per account** — the tenant slug and email together, so one person's password
  cannot be guessed at speed (default 5 failures per 15 minutes);
* **per client address** — so one machine cannot work through many accounts.
  Off by default; see ``Settings.login_max_failures_per_address`` for why it
  needs a proxy that sets ``X-Forwarded-For``.

Only failures count, and a successful sign-in clears the account counter, so a
person who mistypes once is never locked out. A blocked request is refused
*before* the password is checked: otherwise an attacker could keep guessing and
simply ignore the 429s.

The keys hold a SHA-256 digest, never the email or the address itself, so a Redis
dump does not become a list of who tried to sign in from where.

Every Redis call is **fail-open**, like :mod:`app.rag.rate_limit`: an outage of the
cache must not stop everyone from signing in. Argon2 verification still makes
each guess expensive in that case.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, cast

import redis

logger = logging.getLogger(__name__)

#: Key prefix for every counter this module writes.
KEY_PREFIX: Final[str] = "login_fail"

#: Placeholder address when the server cannot see the peer (e.g. a test client).
UNKNOWN_CLIENT: Final[str] = "unknown"


class LoginThrottled(RuntimeError):
    """Too many failed sign-ins; the API layer maps this to ``429``."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"login throttled, retry after {retry_after}s")
        self.retry_after = retry_after


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()


def account_key(tenant_slug: str, email: str) -> str:
    """Counter key for one account, case-folded the way login matches it."""
    return f"{KEY_PREFIX}:account:{_digest(tenant_slug.lower(), email.lower())}"


def address_key(client_address: str) -> str:
    """Counter key for one client address."""
    return f"{KEY_PREFIX}:address:{_digest(client_address)}"


def resolve_client_address(
    peer: str | None, forwarded_for: str | None, trusted_proxies: Iterable[str]
) -> str:
    """The address to throttle: the peer, or the client a trusted proxy names.

    ``X-Forwarded-For`` is only believed when the direct peer is a proxy the
    operator listed — otherwise any caller could send a fresh made-up address on
    every request and never be throttled. The header is read from the right,
    skipping trusted proxies, so the first untrusted hop is the one a trusted
    proxy actually saw; entries further left were supplied by the client.
    """
    trusted = {proxy.strip() for proxy in trusted_proxies if proxy.strip()}
    address = peer or UNKNOWN_CLIENT
    if address not in trusted or not forwarded_for:
        return address
    for hop in reversed([part.strip() for part in forwarded_for.split(",")]):
        if not hop or hop in trusted:
            continue
        try:
            return str(ipaddress.ip_address(hop))
        except ValueError:
            return address
    return address


@dataclass(frozen=True)
class LoginThrottle:
    """Fixed-window counters of failed sign-ins.

    A limit of ``0`` disables that counter.
    """

    client: redis.Redis
    max_failures_per_account: int
    max_failures_per_address: int
    window_seconds: int

    def _limits(self, tenant_slug: str, email: str, address: str) -> list[tuple[str, int]]:
        return [
            (account_key(tenant_slug, email), self.max_failures_per_account),
            (address_key(address), self.max_failures_per_address),
        ]

    def check(self, *, tenant_slug: str, email: str, address: str) -> None:
        """Refuse the attempt if either counter has reached its limit.

        Raises:
            LoginThrottled: with the seconds until the blocking counter expires.
        """
        try:
            for key, limit in self._limits(tenant_slug, email, address):
                if limit <= 0:
                    continue
                raw = cast(str | bytes | None, self.client.get(key))
                if raw is not None and int(raw) >= limit:
                    ttl = cast(int, self.client.ttl(key))
                    raise LoginThrottled(ttl if ttl > 0 else self.window_seconds)
        except redis.RedisError as exc:
            logger.warning("login throttle check failed, allowing the attempt: %s", exc)

    def record_failure(self, *, tenant_slug: str, email: str, address: str) -> None:
        """Count one failed sign-in against both the account and the address."""
        try:
            for key, limit in self._limits(tenant_slug, email, address):
                if limit <= 0:
                    continue
                if cast(int, self.client.incr(key)) == 1:
                    self.client.expire(key, self.window_seconds)
        except redis.RedisError as exc:
            logger.warning("login throttle could not record a failure: %s", exc)

    def record_success(self, *, tenant_slug: str, email: str) -> None:
        """Clear the account's failures. The address counter is left alone."""
        try:
            self.client.delete(account_key(tenant_slug, email))
        except redis.RedisError as exc:
            logger.warning("login throttle could not clear a counter: %s", exc)
