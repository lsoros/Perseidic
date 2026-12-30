"""Keep the Mapillary client token out of fetch logs and graph-API query strings."""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlparse

from perseidic.locale_fetch.errors import FetchError

# SDK client logger prints prepared request URLs at INFO.
_SDK_LOGGER_NAMES = (
    "mapillary.utils.client",
    "mapillary.models.config",
    "mapillary.config.api.entities",
    "pipeline-logger",
)

_TILE_HOST = "tiles.mapillary.com"
_SAFE_EXCEPTION_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def silence_mapillary_request_logging() -> None:
    """Disable Mapillary SDK request logging to stdout and its package log files.

    Purpose:
        Stop the SDK from printing request URLs, headers, or bodies that can contain the client token.

    Usage:
        Call after importing the Mapillary SDK and before any SDK request, including `set_access_token`.

    Args:
        none

    Returns:
        none

    Side effects:
        Reconfigures Mapillary-related loggers: removes handlers, adds a null handler, disables propagation, and sets the level above INFO.
    """
    for name in _SDK_LOGGER_NAMES:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.addHandler(logging.NullHandler())
        logger.propagate = False
        logger.setLevel(logging.CRITICAL)
    urllib_logger = logging.getLogger("urllib3")
    urllib_logger.setLevel(logging.WARNING)


def _request_host(url: str) -> str:
    """Return the lowercase hostname of a Mapillary request URL.

    Purpose:
        Decide graph versus tile authentication without logging the URL.

    Usage:
        Call from the patched SDK GET before choosing header or query auth.

    Args:
        url: Absolute request URL from the SDK.

    Returns:
        Hostname, or an empty string when the URL has no host.

    Side effects:
        none
    """
    return (urlparse(url).hostname or "").lower()


def configure_mapillary_client_auth() -> None:
    """Patch the SDK Client so graph calls use header auth and tile calls use a query token.

    Purpose:
        Match Mapillary's documented tile authentication while keeping request logs silent. Graph API calls stay on the Authorization header. The query-string token is restored only for `tiles.mapillary.com`.

    Usage:
        Call after importing the Mapillary SDK and before `set_access_token`. Safe to call more than once.

    Args:
        none

    Returns:
        none

    Raises:
        FetchError: If the installed SDK Client cannot be patched.

    Side effects:
        Replaces `mapillary.models.client.Client.get` and silences request pretty-printing for this process. Raises FetchError if that class is missing.
    """
    try:
        from mapillary.models.client import Client
    except ImportError:
        raise FetchError("Mapillary SDK Client is not available to apply request authentication.") from None

    if getattr(Client.get, "_perseidic_split_auth", False):
        return

    def split_auth_get(self: Any, url: str = None, params: dict | None = None) -> Any:
        """Send a Mapillary GET with host-specific token placement and no request logging.

        Purpose:
            Keep graph calls on the Authorization header. Put the query-string token only on tile-host requests, which is the SDK's documented tile auth.

        Usage:
            Bound onto the SDK Client for this process. Callers stay on the published SDK interface.

        Args:
            self: SDK Client instance.
            url: Request URL. The hostname selects header or query authentication.
            params: Optional query parameters. Any caller-supplied `access_token` is replaced by the stored client token only for tile-host requests, and removed otherwise.

        Returns:
            The SDK response object from `_initiate_request`.

        Side effects:
            May update or clear the client session Authorization header. Does not log the token or the request URL.
        """
        if url is None:
            return None
        query = dict(params or {})
        query.pop("access_token", None)
        token = Client.get_token()
        host = _request_host(url)
        if host == _TILE_HOST:
            query["access_token"] = token
            self.session.headers.pop("Authorization", None)
        else:
            self.session.headers.update({"Authorization": f"OAuth {token}"})
        return self._initiate_request(url=url, method="GET", params=query)

    split_auth_get._perseidic_split_auth = True  # type: ignore[attr-defined]
    Client.get = split_auth_get  # type: ignore[method-assign]

    def silent_pprint_request(prepped_req: Any) -> None:
        """Drop SDK request pretty-printing so prepared URLs and headers are never written.

        Purpose:
            Stop the SDK helper that logs `Requesting GET to <url>` and, at DEBUG, Authorization headers or query tokens.

        Usage:
            Bound onto the SDK Client after split authentication is installed.

        Args:
            prepped_req: Prepared request object from the SDK. Ignored.

        Returns:
            none

        Side effects:
            none
        """
        return None

    Client._pprint_request = staticmethod(silent_pprint_request)  # type: ignore[method-assign]


def describe_mapillary_failure(exc: BaseException) -> str:
    """Summarize an SDK or download failure without a URL or token.

    Purpose:
        Give fetch errors a non-secret status code or exception class. Request libraries often put the full URL, including a query token, into the exception text.

    Usage:
        Call from a stills-stage except block. Put the returned text in the FetchError message and raise that error with `from None`.

    Args:
        exc: The caught exception.

    Returns:
        A short phrase such as `HTTP 401, HTTPError`, or `unknown error` when nothing safe is available.

    Side effects:
        none
    """
    status: int | None = None
    names: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        name = type(current).__name__
        if _SAFE_EXCEPTION_NAME.match(name) and name not in names:
            names.append(name)
        response = getattr(current, "response", None)
        response_status = getattr(response, "status_code", None)
        if isinstance(response_status, int) and 100 <= response_status <= 599:
            status = response_status
        direct_status = getattr(current, "status_code", None)
        if isinstance(direct_status, int) and 100 <= direct_status <= 599:
            status = direct_status
        urllib_status = getattr(current, "code", None)
        if isinstance(urllib_status, int) and 100 <= urllib_status <= 599:
            status = urllib_status
        current = current.__cause__ or current.__context__
    parts: list[str] = []
    if status is not None:
        parts.append(f"HTTP {status}")
    if names:
        parts.append(", ".join(names[:3]))
    return ", ".join(parts) if parts else "unknown error"


def configure_mapillary_privacy() -> None:
    """Silence SDK request logs and install split Mapillary authentication.

    Purpose:
        Apply the token-privacy guards the stills stage needs before any Mapillary SDK call. Tile requests use the documented query token. Graph requests use the Authorization header. Neither path prints URLs.

    Usage:
        Call once after the SDK import and before `set_access_token` or any image search.

    Args:
        none

    Returns:
        none

    Raises:
        FetchError: If request authentication cannot be applied.

    Side effects:
        Changes process-wide Mapillary logging and Client GET behavior. Raises FetchError if the SDK Client is missing.
    """
    silence_mapillary_request_logging()
    configure_mapillary_client_auth()
