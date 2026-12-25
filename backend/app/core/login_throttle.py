"""Brute-force protection for ``POST /auth/login``.

Two counters of **failed** sign-ins, both kept in Redis:

* **per account** — the tenant slug and email together, so one person's password
  cannot be guessed at speed (default 5 failures per 15 minutes);
* **per client address** — so one machine cannot work through many accounts
  (default 30 failures per 15 minutes). See :func:`resolve_client_address` for
  how the address is worked out behind the Next.js proxy.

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
) -> str | None:
    """The address to throttle, or ``None`` when no client address is known.

    * The direct peer is used as-is unless it is a proxy the operator listed.
    * From a listed proxy, ``X-Forwarded-For`` is read from the right, skipping
      listed proxies, so the first unlisted hop is the one a trusted proxy saw;
      entries further left were written by the client and are ignored.
    * If the request came from a listed proxy that named no client (the Next.js
      frontend strips the header unless told a proxy in front sets it), the
      answer is ``None``. Counting that request against the proxy's own address
      would put every visitor in one bucket, so a handful of bad sign-ins could
      lock everyone out; the per-account limit still applies.

    An entry may be a single address or a network in CIDR form
    (``172.16.0.0/12``), because a container's address changes when it is
    recreated. A peer that is not listed is counted under its own address — so a
    Next.js container missing from the list puts every visitor in one bucket.
    """
    trusted = _TrustedProxies(trusted_proxies)
    address = peer or UNKNOWN_CLIENT
    if address not in trusted:
        return address
    for hop in reversed([part.strip() for part in (forwarded_for or "").split(",")]):
        if not hop or hop in trusted:
            continue
        try:
            return str(ipaddress.ip_address(hop))
        except ValueError:
            return None
    return None


class _TrustedProxies:
    """Membership test for listed proxies: exact strings, addresses and networks."""

    def __init__(self, entries: Iterable[str]) -> None:
        self._exact: set[str] = set()
        self._networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for entry in entries:
            entry = entry.strip()
            if not entry:
                continue
            self._exact.add(entry)
            try:
                self._networks.append(ipaddress.ip_network(entry, strict=False))
            except ValueError:
                continue  # not an address; still matched as an exact string

    def __contains__(self, value: object) -> bool:
        if not isinstance(value, str):
            return False
        if value in self._exact:
            return True
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return False
        return any(address in network for network in self._networks)


@dataclass(frozen=True)
class LoginThrottle:
    """Fixed-window counters of failed sign-ins.

    A limit of ``0`` disables that counter.
    """

    client: redis.Redis
    max_failures_per_account: int
    max_failures_per_address: int
    window_seconds: int

    def _limits(
        self, tenant_slug: str, email: str, address: str | None
    ) -> list[tuple[str, int]]:
        limits = [(account_key(tenant_slug, email), self.max_failures_per_account)]
        if address is not None:
            limits.append((address_key(address), self.max_failures_per_address))
        return limits

    def check(self, *, tenant_slug: str, email: str, address: str | None) -> None:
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

    def record_failure(
        self, *, tenant_slug: str, email: str, address: str | None
    ) -> None:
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
