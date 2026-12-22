# pyright: reportPossiblyUnboundVariable=false
import asyncio
import builtins
import json
import logging
from collections.abc import AsyncGenerator
from typing import Any

from ..__version__ import __version__
from ..exceptions import (
    ConnectionError,
    ContentSizeLimitExceededError,
    StreamClientError,
)
from . import defines
from .base_async_client import BaseAsyncClient
from .response import Response

logger = logging.getLogger(__name__)

DEFAULT_NUM_RETRIES = 3
DEFAULT_BACKOFF_FACTOR = 0.5
USER_AGENT = f"py-stellar-base/{__version__}/AiohttpClient"
IDENTIFICATION_HEADERS = {
    "X-Client-Name": "py-stellar-base",
    "X-Client-Version": __version__,
}

__all__ = ["AiohttpClient"]


# Temporary solution to solve the problem that
# `aiohttp_sse_client` cannot read long stream messages.
# Let's rewrite a stream lib later.
async def __readline(self) -> bytes:
    if self._exception is not None:
        raise self._exception

    line = []
    line_size = 0
    not_enough = True

    while not_enough:
        while self._buffer and not_enough:
            offset = self._buffer_offset
            ichar = self._buffer[0].find(b"\n", offset) + 1
            # Read from current offset to found b'\n' or to the end.
            data = self._read_nowait_chunk(ichar - offset if ichar else -1)
            line.append(data)
            line_size += len(data)
            if ichar:
                not_enough = False
            #
            # if line_size > self._high_water:
            #     raise ValueError('Line is too long')
        if self._eof:
            break

        if not_enough:
            await self._wait("readline")

    return b"".join(line)


try:
    import aiohttp
    from aiohttp_sse_client.client import EventSource  # type: ignore[import-untyped]

    aiohttp.streams.StreamReader.readline = __readline  # type: ignore[method-assign,assignment]
    _AIOHTTP_DEPS_INSTALLED = True
except ImportError:
    _AIOHTTP_DEPS_INSTALLED = False


class AiohttpClient(BaseAsyncClient):
    """The :class:`AiohttpClient` object is a asynchronous http client,
    which represents the interface for making requests to a server instance.

    :param pool_size: persistent connection to Horizon and connection pool
    :param request_timeout: the timeout for all GET requests
    :param post_timeout: the timeout for all POST requests
    :param backoff_factor: a backoff factor to apply between attempts after the second try
    :param user_agent: the server can use it to identify you
    :param custom_headers: any additional HTTP headers to add in requests
    """

    def __init__(
        self,
        pool_size: int | None = None,
        request_timeout: float = defines.DEFAULT_GET_TIMEOUT_SECONDS,
        post_timeout: float = defines.DEFAULT_POST_TIMEOUT_SECONDS,
        backoff_factor: float | None = DEFAULT_BACKOFF_FACTOR,
        user_agent: str | None = None,
        custom_headers: dict[str, str] | None = None,
        **kwargs,
    ) -> None:
        if not _AIOHTTP_DEPS_INSTALLED:
            raise ImportError(
                "The required dependencies have not been installed. "
                "Please install `stellar-sdk[aiohttp]` to use this feature."
            )
        self.pool_size = pool_size
        self.backoff_factor: float | None = backoff_factor
        self.request_timeout: float = request_timeout
        self.post_timeout: float = post_timeout
        self.__kwargs = kwargs

        self.user_agent: str | None = USER_AGENT
        if user_agent:
            self.user_agent = user_agent

        self.headers: dict = IDENTIFICATION_HEADERS | {
            "User-Agent": self.user_agent,
        }

        if custom_headers:
            self.headers = self.headers | custom_headers

        self._session: aiohttp.ClientSession | None = None
        self._sse_session: aiohttp.ClientSession | None = None

    async def get(
        self,
        url: str,
        params: dict[str, str] | None = None,
        max_content_size: int | None = None,
    ) -> Response:
        """Perform HTTP GET request.

        :param url: the request url
        :param params: the request params
        :param max_content_size: the maximum allowed response content size in bytes.
            If the response exceeds this limit, a :exc:`ContentSizeLimitExceededError` is raised.
            If None, no limit is applied.
        :return: the response from server
        :raise: :exc:`ConnectionError <stellar_sdk.exceptions.ConnectionError>`
        :raise: :exc:`ContentSizeLimitExceededError <stellar_sdk.exceptions.ContentSizeLimitExceededError>`
        """
        await self.__init_session()
        assert self._session is not None
        try:
            response = await self._session.get(url, params=params)
            if max_content_size is not None:
                text = await self._read_with_limit(response, max_content_size)
            else:
                text = await response.text()
            return Response(
                status_code=response.status,
                text=text,
                headers=dict(response.headers),
                url=str(response.url),
            )
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
        ) as e:  # TODO: need more research
            raise ConnectionError(e) from e

    async def _read_with_limit(
        self, response: "aiohttp.ClientResponse", max_content_size: int
    ) -> str:
        """Read response content with size limit using streaming."""
        chunks = []
        total_size = 0
        try:
            async for chunk in response.content.iter_chunked(8192):
                total_size += len(chunk)
                if total_size > max_content_size:
                    raise ContentSizeLimitExceededError(
                        limit=max_content_size, content_size=total_size
                    )
                chunks.append(chunk)
        finally:
            response.release()
        content = b"".join(chunks)
        encoding = response.charset or "utf-8"
        return content.decode(encoding)

    async def post(
        self,
        url: str,
        data: dict[str, str] | None = None,
        json_data: dict[str, Any] | None = None,
    ) -> Response:
        """Perform HTTP POST request.

        :param url: the request url
        :param data: the data send to server
        :param json_data: the json data send to server
        :return: the response from server
        :raise: :exc:`ConnectionError <stellar_sdk.exceptions.ConnectionError>`
        """
        await self.__init_session()
        assert self._session is not None
        try:
            response = await self._session.post(
                url,
                data=data,
                json=json_data,
                timeout=aiohttp.ClientTimeout(total=self.post_timeout),
            )
            return Response(
                status_code=response.status,
                text=await response.text(),
                headers=dict(response.headers),
                url=str(response.url),
            )
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise ConnectionError(e) from e

    async def stream(
        self, url: str, params: dict[str, str] | None = None
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Perform Stream request.

        :param url: the request url
        :param params: the request params
        :return: the stream response from server
        :raise: :exc:`StreamClientError <stellar_sdk.exceptions.StreamClientError>` - Failed to fetch stream resource.
        """

        # Init the sse session
        if self._sse_session is None:
            # No special connector
            # Other headers such as "Accept: text/event-stream" are added by thr SSEClient
            timeout = aiohttp.ClientTimeout(total=60 * 5)
            self._sse_session = aiohttp.ClientSession(timeout=timeout)

        query_params = params.copy() if params else {}

        query_params |= IDENTIFICATION_HEADERS
        retry = 0.1

        while True:
            try:
                """
                Create a new SSEClient:
                Using the last id as the cursor
                Headers are needed because of a bug that makes "params" override the default headers
                """
                async with EventSource(
                    url,
                    session=self._sse_session,
                    params=query_params,
                    headers=self.headers.copy(),
                ) as client:
                    """
                    We want to throw a TimeoutError if we didnt get any event in the last x seconds.
                    read_timeout in aiohttp is not implemented correctly https://github.com/aio-libs/aiohttp/issues/1954
                    So we will create our own way to do that.

                    Note that the timeout starts from the first event forward. There is no until we get the first event.
                    """
                    async for event in client:
                        if event.last_event_id:
                            query_params["cursor"] = event.last_event_id
                            # Events that dont have an id are not useful for us (hello/byebye events)
                        retry = client._reconnection_time.total_seconds()
                        try:
                            data = event.data
                            if (
                                data is not None
                                and data != '"hello"'
                                and data != '"byebye"'
                            ):
                                yield json.loads(data)
                        except json.JSONDecodeError:
                            # Content was not json-decodable
                            pass
            # EventSource raises the builtin ConnectionError for an HTTP error.
            except (aiohttp.ClientError, builtins.ConnectionError) as e:
                raise StreamClientError(
                    query_params.get("cursor"), "Failed to get stream message."
                ) from e
            except asyncio.TimeoutError:
                logger.warning(
                    f"We have encountered an timeout error and we will try to reconnect, cursor = {query_params.get('cursor')}"
                )
                await asyncio.sleep(retry)

    async def __init_session(self):
        # init session
        if self._session is None:
            if self.pool_size is None:
                connector = aiohttp.TCPConnector()
            else:
                connector = aiohttp.TCPConnector(limit=self.pool_size)

            self._session = aiohttp.ClientSession(
                headers=self.headers.copy(),
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=self.request_timeout),
                **self.__kwargs,
            )

    async def __aenter__(self) -> "AiohttpClient":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    async def close(self) -> None:
        """Close underlying connector.

        Release all acquired resources.
        """
        if self._session is not None:
            await self._session.__aexit__(None, None, None)
        if self._sse_session is not None:
            await self._sse_session.__aexit__(None, None, None)

    def __repr__(self):
        return (
            f"<AiohttpClient [pool_size={self.pool_size}, "
            f"request_timeout={self.request_timeout}, "
            f"post_timeout={self.post_timeout}, "
            f"backoff_factor={self.backoff_factor}, "
            f"user_agent={self.user_agent}]>"
        )
