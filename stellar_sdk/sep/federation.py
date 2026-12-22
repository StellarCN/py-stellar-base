"""
SEP: 0002
Title: Federation protocol
Author: stellar.org
Status: Final
Created: 2017-10-30
Updated: 2019-10-10
Version 1.1.0
"""

from collections.abc import MutableMapping
from typing import Any

from ..client.aiohttp_client import AiohttpClient
from ..client.base_async_client import BaseAsyncClient
from ..client.base_sync_client import BaseSyncClient
from ..client.requests_client import RequestsClient
from ..client.response import Response
from .exceptions import (
    BadFederationResponseError,
    FederationServerNotFoundError,
    InvalidFederationAddress,
)
from .stellar_toml import (
    _is_valid_domain,
    fetch_stellar_toml,
    fetch_stellar_toml_async,
)

SEPARATOR = "*"
FEDERATION_SERVER_KEY = "FEDERATION_SERVER"

# Maximum allowed size for federation response (100 KB).
# This limit helps prevent denial-of-service attacks via memory exhaustion.
FEDERATION_RESPONSE_MAX_SIZE = 100 * 1024

__all__ = [
    "FederationRecord",
    "resolve_account_id",
    "resolve_account_id_async",
    "resolve_stellar_address",
    "resolve_stellar_address_async",
]


class FederationRecord:
    def __init__(
        self,
        account_id: str,
        stellar_address: str,
        memo_type: str | None,
        memo: str | None,
    ) -> None:
        """The :class:`FederationRecord`, which represents record in federation server.

        :param account_id: Stellar public key / account ID
        :param stellar_address: Stellar address
        :param memo_type: Type of memo to attach to transaction, one of ``text``, ``id`` or ``hash``
        :param memo: value of memo to attach to transaction, for ``hash`` this should be base64-encoded.
            This field should always be of type ``string`` (even when `memo_type` is equal ``id``) to support parsing
            value in languages that don't support big numbers.
        """
        self.account_id: str = account_id
        self.stellar_address: str = stellar_address
        self.memo_type: str | None = memo_type
        self.memo: str | None = memo

    def __hash__(self):
        return hash((self.account_id, self.stellar_address, self.memo_type, self.memo))

    def __repr__(self):
        return (
            f"<FederationRecord [account_id={self.account_id}, stellar_address={self.stellar_address}, "
            f"memo_type={self.memo_type}, memo={self.memo}]>"
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, self.__class__):
            return NotImplemented
        return (
            self.account_id == other.account_id
            and self.stellar_address == other.stellar_address
            and self.memo_type == other.memo_type
            and self.memo == other.memo
        )


def resolve_stellar_address(
    stellar_address: str,
    client: BaseSyncClient | None = None,
    federation_url: str | None = None,
    use_http: bool = False,
) -> FederationRecord:
    """Get the federation record if the user was found for a given Stellar address.

    :param stellar_address: address Stellar address (ex. ``"bob*stellar.org"``).
    :param client: Http Client used to send the request.
    :param federation_url: The federation server URL (ex. ``"https://stellar.org/federation"``),
        if you don't set this value, we will try to get it from `stellar_address`.
    :param use_http: Specifies whether the request should go over plain HTTP vs HTTPS.
        Unless it is set, a stellar.toml that names an ``http://`` federation server is rejected.
        Note it is recommended that you **always** use HTTPS.
    :return: Federation record.
    :raises: :exc:`FederationServerNotFoundError <stellar_sdk.sep.exceptions.FederationServerNotFoundError>`:
        if the domain's stellar.toml doesn't name a federation server, or names one that isn't allowed.
    :raises: :exc:`BadStellarTomlResponseError <stellar_sdk.sep.exceptions.BadStellarTomlResponseError>`:
        if the domain answers the stellar.toml request with an HTTP error other than 404.
    """
    if not client:
        client = RequestsClient()
    parts = _split_stellar_address(stellar_address)
    domain = parts["domain"]
    if federation_url is None:
        toml = fetch_stellar_toml(domain, client=client, use_http=use_http)
        federation_url = _get_federation_url(toml, domain, use_http)
    raw_resp = client.get(
        federation_url,
        {"type": "name", "q": stellar_address},
        max_content_size=FEDERATION_RESPONSE_MAX_SIZE,
    )
    return _handle_raw_response(raw_resp, stellar_address=stellar_address)


async def resolve_stellar_address_async(
    stellar_address: str,
    client: BaseAsyncClient | None = None,
    federation_url: str | None = None,
    use_http: bool = False,
) -> FederationRecord:
    """Get the federation record if the user was found for a given Stellar address.

    :param stellar_address: address Stellar address (ex. ``"bob*stellar.org"``).
    :param client: Http Client used to send the request.
    :param federation_url: The federation server URL (ex. ``"https://stellar.org/federation"``),
        if you don't set this value, we will try to get it from `stellar_address`.
    :param use_http: Specifies whether the request should go over plain HTTP vs HTTPS.
        Unless it is set, a stellar.toml that names an ``http://`` federation server is rejected.
        Note it is recommended that you **always** use HTTPS.
    :return: Federation record.
    :raises: :exc:`FederationServerNotFoundError <stellar_sdk.sep.exceptions.FederationServerNotFoundError>`:
        if the domain's stellar.toml doesn't name a federation server, or names one that isn't allowed.
    :raises: :exc:`BadStellarTomlResponseError <stellar_sdk.sep.exceptions.BadStellarTomlResponseError>`:
        if the domain answers the stellar.toml request with an HTTP error other than 404.
    """
    if not client:
        client = AiohttpClient()
    parts = _split_stellar_address(stellar_address)
    domain = parts["domain"]
    if federation_url is None:
        toml = await fetch_stellar_toml_async(domain, client=client, use_http=use_http)
        federation_url = _get_federation_url(toml, domain, use_http)
    raw_resp = await client.get(
        federation_url,
        {"type": "name", "q": stellar_address},
        max_content_size=FEDERATION_RESPONSE_MAX_SIZE,
    )
    return _handle_raw_response(raw_resp, stellar_address=stellar_address)


def resolve_account_id(
    account_id: str,
    domain: str | None = None,
    federation_url: str | None = None,
    client: BaseSyncClient | None = None,
    use_http: bool = False,
) -> FederationRecord:
    """Given an account ID, get their federation record if the user was found

    :param account_id: Account ID (ex. ``"GBYNR2QJXLBCBTRN44MRORCMI4YO7FZPFBCNOKTOBCAAFC7KC3LNPRYS"``)
    :param domain: Get `federation_url` from the domain, you don't need to set this value if `federation_url` is set.
    :param federation_url: The federation server URL (ex. ``"https://stellar.org/federation"``).
    :param client: Http Client used to send the request.
    :param use_http: Specifies whether the request should go over plain HTTP vs HTTPS.
        Unless it is set, a stellar.toml that names an ``http://`` federation server is rejected.
        Note it is recommended that you **always** use HTTPS.
    :return: Federation record.
    :raises: :exc:`FederationServerNotFoundError <stellar_sdk.sep.exceptions.FederationServerNotFoundError>`:
        if the domain's stellar.toml doesn't name a federation server, or names one that isn't allowed.
    :raises: :exc:`BadStellarTomlResponseError <stellar_sdk.sep.exceptions.BadStellarTomlResponseError>`:
        if the domain answers the stellar.toml request with an HTTP error other than 404.
    """
    if domain is None and federation_url is None:
        raise ValueError("You should provide either `domain` or `federation_url`.")

    if not client:
        client = RequestsClient()
    if domain is not None:
        toml = fetch_stellar_toml(domain, client, use_http)
        federation_url = _get_federation_url(toml, domain, use_http)
    assert federation_url is not None
    raw_resp = client.get(
        federation_url,
        {"type": "id", "q": account_id},
        max_content_size=FEDERATION_RESPONSE_MAX_SIZE,
    )
    return _handle_raw_response(raw_resp, account_id=account_id)


async def resolve_account_id_async(
    account_id: str,
    domain: str | None = None,
    federation_url: str | None = None,
    client: BaseAsyncClient | None = None,
    use_http: bool = False,
) -> FederationRecord:
    """Given an account ID, get their federation record if the user was found

    :param account_id: Account ID (ex. ``"GBYNR2QJXLBCBTRN44MRORCMI4YO7FZPFBCNOKTOBCAAFC7KC3LNPRYS"``)
    :param domain: Get `federation_url` from the domain, you don't need to set this value if `federation_url` is set.
    :param federation_url: The federation server URL (ex. ``"https://stellar.org/federation"``).
    :param client: Http Client used to send the request.
    :param use_http: Specifies whether the request should go over plain HTTP vs HTTPS.
        Unless it is set, a stellar.toml that names an ``http://`` federation server is rejected.
        Note it is recommended that you **always** use HTTPS.
    :return: Federation record.
    :raises: :exc:`FederationServerNotFoundError <stellar_sdk.sep.exceptions.FederationServerNotFoundError>`:
        if the domain's stellar.toml doesn't name a federation server, or names one that isn't allowed.
    :raises: :exc:`BadStellarTomlResponseError <stellar_sdk.sep.exceptions.BadStellarTomlResponseError>`:
        if the domain answers the stellar.toml request with an HTTP error other than 404.
    """
    if domain is None and federation_url is None:
        raise ValueError("You should provide either `domain` or `federation_url`.")

    if not client:
        client = AiohttpClient()
    if domain is not None:
        toml = await fetch_stellar_toml_async(domain, client, use_http)
        federation_url = _get_federation_url(toml, domain, use_http)
    assert federation_url is not None
    raw_resp = await client.get(
        federation_url,
        {"type": "id", "q": account_id},
        max_content_size=FEDERATION_RESPONSE_MAX_SIZE,
    )
    return _handle_raw_response(raw_resp, account_id=account_id)


def _get_federation_url(
    toml: MutableMapping[str, Any], domain: str, use_http: bool
) -> str:
    federation_url = toml.get(FEDERATION_SERVER_KEY)
    if not isinstance(federation_url, str):
        raise FederationServerNotFoundError(
            f"Unable to find federation server at {domain}."
        )
    schemes = ("https://", "http://") if use_http else ("https://",)
    if not federation_url.lower().startswith(schemes):
        raise FederationServerNotFoundError(
            f"The federation server of {domain} must use {' or '.join(schemes)}: {federation_url}"
        )
    return federation_url


def _handle_raw_response(
    raw_resp: Response, stellar_address=None, account_id=None
) -> FederationRecord:
    if not 200 <= raw_resp.status_code < 300:
        raise BadFederationResponseError(raw_resp)
    try:
        data = raw_resp.json()
    except ValueError as e:
        raise BadFederationResponseError(raw_resp) from e
    if not isinstance(data, dict):
        raise BadFederationResponseError(raw_resp)
    account_id = account_id or data.get("account_id")
    stellar_address = stellar_address or data.get("stellar_address")
    memo_type = data.get("memo_type")
    memo = data.get("memo")
    if not account_id or not stellar_address:
        # This should never happen, but if the server-side implementation is not standardized, this error may be triggered.
        raise BadFederationResponseError(raw_resp)
    return FederationRecord(
        account_id=account_id,
        stellar_address=stellar_address,
        memo_type=memo_type,
        memo=memo,
    )


def _split_stellar_address(address: str) -> dict[str, str]:
    parts = address.split(SEPARATOR)
    if len(parts) != 2 or not _is_valid_domain(parts[1]):
        raise InvalidFederationAddress(
            "Address should be a valid address, such as `bob*stellar.org`"
        )
    name, domain = parts
    return {"name": name, "domain": domain}
