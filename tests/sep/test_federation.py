import re
from collections.abc import AsyncIterator, Callable
from typing import Any, NamedTuple
from unittest import mock

import pytest
from pytest_httpserver import HTTPServer

from stellar_sdk.client.aiohttp_client import AiohttpClient
from stellar_sdk.client.requests_client import RequestsClient
from stellar_sdk.client.response import Response
from stellar_sdk.exceptions import ContentSizeLimitExceededError
from stellar_sdk.sep.exceptions import (
    BadFederationResponseError,
    FederationServerNotFoundError,
    InvalidFederationAddress,
)
from stellar_sdk.sep.federation import (
    FEDERATION_RESPONSE_MAX_SIZE,
    FederationRecord,
    _split_stellar_address,
    resolve_account_id,
    resolve_account_id_async,
    resolve_stellar_address,
    resolve_stellar_address_async,
)
from tests.helpers import resolve

ACCOUNT_ID = "GAWCQ74PIJO2NH6F3KZ4AMX27UAKBXWC7KG3FLYJOFIMRQF3RSZHCOVN"


class FederationApi(NamedTuple):
    resolve_stellar_address: Any
    resolve_account_id: Any
    make_spy_client: Callable[[], Any]


@pytest.fixture(params=["sync", "async"])
async def federation_api(
    request: pytest.FixtureRequest,
    close_internal_aiohttp_clients: None,
) -> AsyncIterator[FederationApi]:
    """The federation API of one flavor, plus a factory for spy clients.

    ``make_spy_client`` returns a ``Mock`` wrapping a real client of the same
    flavor, so tests can assert how many requests the *injected* client served.
    Passing a plain client would prove nothing: it is exactly what the SDK
    builds when ``client=None``, so an implementation that ignored the argument
    would behave identically.
    """
    clients: list[RequestsClient | AiohttpClient] = []

    def make_spy_client() -> Any:
        client: RequestsClient | AiohttpClient = (
            RequestsClient() if request.param == "sync" else AiohttpClient()
        )
        clients.append(client)
        return mock.Mock(wraps=client)

    if request.param == "sync":
        yield FederationApi(
            resolve_stellar_address, resolve_account_id, make_spy_client
        )
    else:
        yield FederationApi(
            resolve_stellar_address_async, resolve_account_id_async, make_spy_client
        )
    for client in clients:
        await resolve(client.close())


def _local_domain(httpserver: HTTPServer) -> str:
    return f"{httpserver.host}:{httpserver.port}"


def _expect_toml(httpserver: HTTPServer, body: str | None = None) -> None:
    """Serve a stellar.toml whose FEDERATION_SERVER points back at httpserver."""
    if body is None:
        body = f'FEDERATION_SERVER="{httpserver.url_for("/federation")}"\n'
    httpserver.expect_request("/.well-known/stellar.toml").respond_with_data(body)


class TestFederation:
    async def test_resolve_by_stellar_address(self, federation_api, httpserver):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        _expect_toml(httpserver)
        httpserver.expect_request(
            "/federation", query_string={"type": "name", "q": stellar_address}
        ).respond_with_json(
            {
                "account_id": ACCOUNT_ID,
                "memo_type": "text",
                "memo": "Nice to meet you :-)",
            }
        )
        record = await resolve(
            federation_api.resolve_stellar_address(stellar_address, use_http=True)
        )
        assert record == FederationRecord(
            stellar_address=stellar_address,
            account_id=ACCOUNT_ID,
            memo_type="text",
            memo="Nice to meet you :-)",
        )

    @pytest.mark.parametrize("toml", ["", "FEDERATION_SERVER = 123"])
    async def test_resolve_by_stellar_address_federation_not_found(
        self, federation_api, httpserver, toml
    ):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        _expect_toml(httpserver, body=toml)
        with pytest.raises(
            FederationServerNotFoundError,
            match=rf"Unable to find federation server at {re.escape(_local_domain(httpserver))}\.",
        ):
            await resolve(
                federation_api.resolve_stellar_address(stellar_address, use_http=True)
            )

    @pytest.mark.parametrize("domain", ["", "example.com@127.0.0.1/path?x="])
    async def test_resolve_by_stellar_address_invalid_domain_raises(
        self, federation_api, domain
    ):
        with pytest.raises(InvalidFederationAddress):
            await resolve(federation_api.resolve_stellar_address(f"bob*{domain}"))

    async def test_http_federation_server_raises_without_use_http(self, federation_api):
        client = federation_api.make_spy_client()
        response = Response(
            200,
            'FEDERATION_SERVER="http://federation.example.com"',
            {},
            "https://example.com/.well-known/stellar.toml",
        )
        client.get = (
            mock.AsyncMock(return_value=response)
            if federation_api.resolve_account_id is resolve_account_id_async
            else mock.Mock(return_value=response)
        )
        for call in (
            lambda: federation_api.resolve_stellar_address(
                "bob*example.com", client=client
            ),
            lambda: federation_api.resolve_account_id(
                ACCOUNT_ID, domain="example.com", client=client
            ),
        ):
            client.get.reset_mock()
            with pytest.raises(
                FederationServerNotFoundError, match="must use https://: http://"
            ):
                await resolve(call())
            client.get.assert_called_once()

    async def test_resolve_by_stellar_address_with_federation_url(
        self, federation_api, httpserver
    ):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        httpserver.expect_request(
            "/federation", query_string={"type": "name", "q": stellar_address}
        ).respond_with_json(
            {
                "account_id": ACCOUNT_ID,
                "memo_type": "text",
                "memo": "Nice to meet you :-)",
            }
        )
        record = await resolve(
            federation_api.resolve_stellar_address(
                stellar_address, federation_url=httpserver.url_for("/federation")
            )
        )
        assert record.account_id == ACCOUNT_ID

    async def test_resolve_by_stellar_address_uses_supplied_client(
        self, federation_api, httpserver
    ):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        _expect_toml(httpserver)
        httpserver.expect_request(
            "/federation", query_string={"type": "name", "q": stellar_address}
        ).respond_with_json(
            {
                "account_id": ACCOUNT_ID,
                "memo_type": "text",
                "memo": "Nice to meet you :-)",
            }
        )
        client = federation_api.make_spy_client()
        record = await resolve(
            federation_api.resolve_stellar_address(
                stellar_address, client=client, use_http=True
            )
        )
        assert record.account_id == ACCOUNT_ID
        # Both the stellar.toml lookup and the federation request go through the
        # injected client.
        assert client.get.call_count == 2

    async def test_resolve_by_account_id_with_domain(self, federation_api, httpserver):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        _expect_toml(httpserver)
        httpserver.expect_request(
            "/federation", query_string={"type": "id", "q": ACCOUNT_ID}
        ).respond_with_json(
            {
                "stellar_address": stellar_address,
                "memo_type": "text",
                "memo": "Nice to meet you :-)",
            }
        )
        record = await resolve(
            federation_api.resolve_account_id(
                ACCOUNT_ID, domain=_local_domain(httpserver), use_http=True
            )
        )
        assert record == FederationRecord(
            stellar_address=stellar_address,
            account_id=ACCOUNT_ID,
            memo_type="text",
            memo="Nice to meet you :-)",
        )

    async def test_resolve_by_account_id_uses_supplied_client(
        self, federation_api, httpserver
    ):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        _expect_toml(httpserver)
        httpserver.expect_request(
            "/federation", query_string={"type": "id", "q": ACCOUNT_ID}
        ).respond_with_json(
            {
                "stellar_address": stellar_address,
                "memo_type": "text",
                "memo": "Nice to meet you :-)",
            }
        )
        client = federation_api.make_spy_client()
        record = await resolve(
            federation_api.resolve_account_id(
                ACCOUNT_ID,
                domain=_local_domain(httpserver),
                client=client,
                use_http=True,
            )
        )
        assert record.stellar_address == stellar_address
        # Both the stellar.toml lookup and the federation request go through the
        # injected client.
        assert client.get.call_count == 2

    async def test_resolve_by_account_id_without_domain_and_federation_url(
        self, federation_api
    ):
        with pytest.raises(
            ValueError, match=r"You should provide either `domain` or `federation_url`."
        ):
            await resolve(federation_api.resolve_account_id(ACCOUNT_ID))

    async def test_resolve_by_account_id_federation_not_found(
        self, federation_api, httpserver
    ):
        _expect_toml(httpserver, body="")
        with pytest.raises(
            FederationServerNotFoundError,
            match=rf"Unable to find federation server at {re.escape(_local_domain(httpserver))}\.",
        ):
            await resolve(
                federation_api.resolve_account_id(
                    ACCOUNT_ID, domain=_local_domain(httpserver), use_http=True
                )
            )

    async def test_not_found_record_at_federation(self, federation_api, httpserver):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        _expect_toml(httpserver)
        httpserver.expect_request(
            "/federation", query_string={"type": "name", "q": stellar_address}
        ).respond_with_data("", status=404)
        with pytest.raises(BadFederationResponseError) as err:
            await resolve(
                federation_api.resolve_stellar_address(stellar_address, use_http=True)
            )
        assert err.value.status == 404

    @pytest.mark.parametrize("body", ["[]", "null", '"not found"', "<html></html>", ""])
    async def test_answer_that_is_not_a_json_object(
        self, federation_api, httpserver, body
    ):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        _expect_toml(httpserver)
        httpserver.expect_request(
            "/federation", query_string={"type": "name", "q": stellar_address}
        ).respond_with_data(body)
        with pytest.raises(BadFederationResponseError) as err:
            await resolve(
                federation_api.resolve_stellar_address(stellar_address, use_http=True)
            )
        assert err.value.status == 200

    async def test_federation_response_size_limit_exceeded(
        self, federation_api, httpserver
    ):
        stellar_address = f"hello*{_local_domain(httpserver)}"
        large_content = "x" * (FEDERATION_RESPONSE_MAX_SIZE + 1)
        _expect_toml(httpserver)
        httpserver.expect_request(
            "/federation", query_string={"type": "name", "q": stellar_address}
        ).respond_with_data(large_content)
        with pytest.raises(ContentSizeLimitExceededError):
            await resolve(
                federation_api.resolve_stellar_address(stellar_address, use_http=True)
            )

    @pytest.mark.parametrize(
        "field", ["account_id", "stellar_address", "memo_type", "memo"]
    )
    def test_federation_record_differing_in_one_field_is_not_equal(self, field):
        # The tests above assert `record == FederationRecord(...)`, which is only
        # meaningful if every field takes part in the comparison.
        fields = {
            "account_id": ACCOUNT_ID,
            "stellar_address": "hello*example.com",
            "memo_type": "text",
            "memo": "Nice to meet you :-)",
        }
        assert FederationRecord(**fields) != FederationRecord(
            **{**fields, field: "different"}
        )

    def test_split_address(self):
        assert _split_stellar_address("hello*example.com") == {
            "name": "hello",
            "domain": "example.com",
        }

    @pytest.mark.parametrize("stellar_address", ["", "hey", "hey*hello*overcat.me"])
    def test_split_invalid_address(self, stellar_address):
        with pytest.raises(InvalidFederationAddress):
            _split_stellar_address(stellar_address)
