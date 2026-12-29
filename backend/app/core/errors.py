import httpx


class ConnectorError(Exception):
    """Raised when a plugin is not configured or its upstream API fails."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def raise_for(resp: httpx.Response, service: str) -> None:
    if resp.status_code >= 400:
        raise ConnectorError(f"{service} {resp.status_code}: {resp.text[:500]}", status=resp.status_code)
