from app.providers.volcengine_search import _is_public_url


def test_public_url_guard_blocks_private_hosts_and_ips():
    assert not _is_public_url("http://localhost/page")
    assert not _is_public_url("http://127.0.0.1/page")
    assert not _is_public_url("http://10.0.0.1/page")
    assert _is_public_url("https://8.8.8.8/page")
