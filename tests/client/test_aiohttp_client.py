import asyncio
import threading
from unittest.mock import patch

import aiohttp
import pytest
from werkzeug import Request, Response

from stellar_sdk.client.aiohttp_client import USER_AGENT, AiohttpClient
from stellar_sdk.exceptions import (
    ConnectionError,
    ContentSizeLimitExceededError,
    StreamClientError,
)
from tests import _horizon_fixtures as hf


class TestAiohttpClient:
    async def test_get(self, httpbin_url):
        user_agent = "Hello/Stellar/overcat"
        client = AiohttpClient(pool_size=10, user_agent=user_agent)
        url = httpbin_url + "get"
        params = {"hello": "world", "stellar": "sdk"}
        resp = await client.get(url, params=params)
        assert resp.status_code == 200
        json = resp.json()
        assert json["args"] == params
        assert json["headers"]["User-Agent"] == user_agent
        await client.close()

    async def test_post(self, httpbin_url):
        client = AiohttpClient()
        url = httpbin_url + "post"
        data = {
            "tx": "AAAAABa3N0+hJk17vP/AnYK5xV4o/PhOnEfgi36HlYo4g+3nAAAAZQFDfjoAAaTSAAAAAA"
            "AAAAEAAAAJX3VwZGF0ZWRfAAAAAAAAAQAAAAEAAAAAFrc3T6EmTXu8/8CdgrnFXij8+E6cR+"
            "CLfoeVijiD7ecAAAADAAAAAAAAAAFFVFgAAAAAAIhWSba8wLvB8YFRdzLJPkoyQSFmvRMQeaD"
            "Kym9JD6yTAAAAAAfjgC8NOvYPAA7nFwAAAAAGU5P1AAAAAAAAAAE4g+3nAAAAQOlPDNg4a76N/4"
            "VQh5oKc+RaUZVlK3Pr1HJphQn/yMthQh9gVGUbg/MHKl1RnKPuvmpzyqpBgb1zBVgyAYfIaQI="
        }
        resp = await client.post(url, data=data)
        assert resp.status_code == 200
        json = resp.json()
        assert json["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
        assert json["form"] == data
        await client.close()

    @pytest.mark.parametrize(
        ("params", "cursor"), [(None, None), ({"cursor": "now"}, "now")]
    )
    async def test_stream_error_before_the_first_event(self, params, cursor):
        error = aiohttp.ClientConnectionError("refused")
        async with AiohttpClient() as client:
            stream = client.stream("https://example.invalid", params)
            with (
                patch(
                    "stellar_sdk.client.aiohttp_client.EventSource", side_effect=error
                ),
                pytest.raises(StreamClientError) as raised,
            ):
                await anext(stream)
        assert raised.value.current_cursor == cursor

    async def test_stream(self, horizon_mock):
        horizon_mock.expect(
            "/ledgers", body=hf.stream_body(), content_type="text/event-stream"
        )
        async with AiohttpClient() as client:
            stream = client.stream(horizon_mock.url + "ledgers", {"cursor": "now"})
            try:
                assert await anext(stream) == {"id": "1"}
                assert await anext(stream) == {"id": "2"}
            finally:
                await stream.aclose()

    async def test_with(self, httpbin_url):
        async with AiohttpClient() as client:
            url = httpbin_url + "get"
            params = {"hello": "world", "stellar": "sdk"}
            resp = await client.get(url, params=params)
            assert resp.status_code == 200
            json = resp.json()
            assert json["args"] == params
            assert json["headers"]["User-Agent"] == USER_AGENT

    async def test_custom_headers(self, httpbin_url):
        user_agent = "Hello/Stellar/overcat"
        custom_headers = {"a": "b", "c": "d"}
        client = AiohttpClient(
            pool_size=10, user_agent=user_agent, custom_headers=custom_headers
        )
        url = httpbin_url + "get"
        params = {"hello": "world", "stellar": "sdk"}
        resp = await client.get(url, params=params)
        assert resp.status_code == 200
        json = resp.json()
        assert json["args"] == params
        assert json["headers"]["User-Agent"] == user_agent
        assert json["headers"]["A"] == custom_headers["a"]
        assert json["headers"]["C"] == custom_headers["c"]
        await client.close()

    async def test_get_with_max_content_size_success(self, httpserver):
        content = "Hello, World!"
        httpserver.expect_request("/data").respond_with_data(content)
        async with AiohttpClient() as client:
            resp = await client.get(httpserver.url_for("/data"), max_content_size=1024)
            assert resp.status_code == 200
            assert resp.text == content

    async def test_get_with_max_content_size_exceeded(self, httpserver):
        content = "x" * 1000
        httpserver.expect_request("/data").respond_with_data(content)
        async with AiohttpClient() as client:
            with pytest.raises(ContentSizeLimitExceededError) as exc_info:
                await client.get(httpserver.url_for("/data"), max_content_size=500)
            assert exc_info.value.limit == 500
            assert exc_info.value.content_size is not None
            assert exc_info.value.content_size > 500

    async def test_get_without_max_content_size(self, httpserver):
        content = "x" * 10000
        httpserver.expect_request("/data").respond_with_data(content)
        async with AiohttpClient() as client:
            resp = await client.get(httpserver.url_for("/data"))
            assert resp.status_code == 200
            assert resp.text == content

    async def test_stream_http_error_keeps_the_cursor(self, httpserver):
        httpserver.expect_ordered_request("/stream").respond_with_data(
            'retry: 1\nid: 101\ndata: {"id": 1}\n\n', content_type="text/event-stream"
        )
        httpserver.expect_ordered_request("/stream").respond_with_data(status=503)
        async with AiohttpClient() as client:
            stream = client.stream(httpserver.url_for("/stream"))
            assert await anext(stream) == {"id": 1}
            with pytest.raises(StreamClientError) as raised:
                await anext(stream)
        assert raised.value.current_cursor == "101"

    @pytest.mark.parametrize("method", ["get", "post"])
    async def test_timeout_raises_connection_error(self, httpserver, method):
        released = threading.Event()

        def wait(_: Request) -> Response:
            released.wait(5)
            return Response()

        httpserver.expect_request("/slow").respond_with_handler(wait)
        async with AiohttpClient(request_timeout=0.05, post_timeout=0.05) as client:
            try:
                with pytest.raises(ConnectionError) as raised:
                    await getattr(client, method)(httpserver.url_for("/slow"))
            finally:
                released.set()
        assert isinstance(raised.value.__cause__, asyncio.TimeoutError)

    async def test_get_with_max_content_size_network_error_wraps_in_connection_error(
        self,
    ):
        """aiohttp.ClientError (e.g. connection reset) is wrapped in ConnectionError."""
        async with AiohttpClient() as client:
            with (
                patch.object(
                    aiohttp.ClientSession,
                    "get",
                    side_effect=aiohttp.ClientError("connection reset"),
                ),
                pytest.raises(ConnectionError),
            ):
                # `.invalid` never resolves (RFC 2606), so should the patch ever
                # stop applying this cannot silently turn into a real request.
                await client.get("https://mock.invalid/data", max_content_size=1024)
