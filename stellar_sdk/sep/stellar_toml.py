"""
SEP: 0001
Title: stellar.toml
Author: stellar.org
Status: Active
Created: 2017-10-30
Updated: 2019-06-12
Version: 2.1.0
"""

import re
import sys
from collections.abc import MutableMapping
from typing import Any

if sys.version_info >= (3, 11):
    from tomllib import loads as toml_loads
else:
    from toml import loads as toml_loads

from ..client.aiohttp_client import AiohttpClient
from ..client.base_async_client import BaseAsyncClient
from ..client.base_sync_client import BaseSyncClient
from ..client.requests_client import RequestsClient
from ..client.response import Response
from .exceptions import BadStellarTomlResponseError, StellarTomlNotFoundError

__all__ = ["fetch_stellar_toml", "fetch_stellar_toml_async"]

# Maximum allowed size for stellar.toml file (512 KB).
# This limit helps prevent denial-of-service attacks via memory exhaustion.
STELLAR_TOML_MAX_SIZE = 512 * 1024


def fetch_stellar_toml(
    domain: str,
    client: BaseSyncClient | None = None,
    use_http: bool = False,
) -> MutableMapping[str, Any]:
    """Retrieve the stellar.toml file from a given domain.

    Retrieve the stellar.toml file for information about interacting with
    Stellar's federation protocol for a given Stellar Anchor (specified by a
    domain).

    :param domain: The domain the .toml file is hosted at, with an optional port.
        A slash at its end is ignored.
    :param use_http: Specifies whether the request should go over plain HTTP vs HTTPS.
        Note it is recommended that you **always** use HTTPS.
    :param client: Http Client used to send the request.
    :return: The stellar.toml file as an object via :func:`toml.loads`.
    :raises: :exc:`ValueError`: if ``domain`` contains anything but a host and a port, such as a path.
    :raises: :exc:`StellarTomlNotFoundError <stellar_sdk.sep.exceptions.StellarTomlNotFoundError>`:
        if the Stellar toml file could not be found.
    :raises: :exc:`BadStellarTomlResponseError <stellar_sdk.sep.exceptions.BadStellarTomlResponseError>`:
        if the server answers with any other HTTP error.
    :raises: :exc:`ContentSizeLimitExceededError <stellar_sdk.exceptions.ContentSizeLimitExceededError>`:
        if the response size exceeds the maximum allowed size.
    """
    if not client:
        client = RequestsClient()
    url = _build_request_url(domain, use_http)
    raw_resp = client.get(url, max_content_size=STELLAR_TOML_MAX_SIZE)
    return _handle_raw_response(raw_resp)


async def fetch_stellar_toml_async(
    domain: str,
    client: BaseAsyncClient | None = None,
    use_http: bool = False,
) -> MutableMapping[str, Any]:
    """Retrieve the stellar.toml file from a given domain.

    Retrieve the stellar.toml file for information about interacting with
    Stellar's federation protocol for a given Stellar Anchor (specified by a
    domain).

    :param domain: The domain the .toml file is hosted at, with an optional port.
        A slash at its end is ignored.
    :param use_http: Specifies whether the request should go over plain HTTP vs HTTPS.
        Note it is recommended that you **always** use HTTPS.
    :param client: Http client used to send the request.
    :return: The stellar.toml file as a dict object.
    :raises: :exc:`ValueError`: if ``domain`` contains anything but a host and a port, such as a path.
    :raises: :exc:`StellarTomlNotFoundError <stellar_sdk.sep.exceptions.StellarTomlNotFoundError>`:
        if the Stellar toml file could not be found.
    :raises: :exc:`BadStellarTomlResponseError <stellar_sdk.sep.exceptions.BadStellarTomlResponseError>`:
        if the server answers with any other HTTP error.
    :raises: :exc:`ContentSizeLimitExceededError <stellar_sdk.exceptions.ContentSizeLimitExceededError>`:
        if the response size exceeds the maximum allowed size.
    """

    if not client:
        client = AiohttpClient()
    url = _build_request_url(domain, use_http)
    raw_resp = await client.get(url, max_content_size=STELLAR_TOML_MAX_SIZE)
    return _handle_raw_response(raw_resp)


def _handle_raw_response(raw_resp: Response) -> MutableMapping[str, Any]:
    if raw_resp.status_code == 404:
        raise StellarTomlNotFoundError
    if not 200 <= raw_resp.status_code < 300:
        raise BadStellarTomlResponseError(raw_resp)
    resp = raw_resp.text
    return toml_loads(resp)


def _is_valid_domain(domain: str) -> bool:
    # These characters would end the host in the URL, or make what is before them
    # its user info, and so send the request to another host or path. A slash at the
    # end does neither, and such a domain has always reached the right host.
    return re.fullmatch(r"[^\s/?#@\\]+/*", domain) is not None


def _build_request_url(domain: str, use_http: bool = False) -> str:
    if not _is_valid_domain(domain):
        raise ValueError(f"Invalid domain: {domain!r}")
    toml_link = "/.well-known/stellar.toml"
    protocol = "https://"
    if use_http:
        protocol = "http://"
    url = protocol + domain.rstrip("/") + toml_link
    return url
