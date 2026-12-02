import pytest

from app.api.errors import AppError
from app.integration.download import _assert_public_host


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/a.mp4",
        "http://127.0.0.1/a.mp4",
        "http://10.0.0.1/a.mp4",
        "http://192.168.1.1/a.mp4",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/a.mp4",
    ],
)
def test_blocked_urls(url: str) -> None:
    with pytest.raises(AppError):
        _assert_public_host(url)


def test_missing_host() -> None:
    with pytest.raises(AppError):
        _assert_public_host("http:///a.mp4")
