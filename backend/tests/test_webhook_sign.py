from app.integration.webhook import sign


def test_signature_is_deterministic() -> None:
    body = b'{"taskId":"t1"}'
    first = sign("secret", "1700000000", body)
    second = sign("secret", "1700000000", body)
    assert first == second
    assert len(first) == 64
    assert sign("other", "1700000000", body) != first


def test_timestamp_changes_signature() -> None:
    body = b"{}"
    assert sign("secret", "1", body) != sign("secret", "2", body)
