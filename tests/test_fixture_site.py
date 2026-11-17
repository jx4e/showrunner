import urllib.request


def test_site_serves(site_url):
    with urllib.request.urlopen(site_url + "/index.html") as r:
        assert r.status == 200
        assert 'id="inc"' in r.read().decode()


def test_next_page_serves(site_url):
    with urllib.request.urlopen(site_url + "/next.html") as r:
        assert r.status == 200
        assert "Next page" in r.read().decode()
