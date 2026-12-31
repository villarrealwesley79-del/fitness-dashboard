from pathlib import Path


APP_LOADER_JS = Path("static/js/app-loader.js").read_text()
APP_SW_JS = Path("static/js/sw.js").read_text()
APP_HTML = Path("templates/index.html").read_text()

ASSET_VERSION = "20261231-finish"


def test_fit270_asset_versions_are_coordinated():
    assert f"app-loader.js?v={ASSET_VERSION}" in APP_HTML
    assert f"app.js?v={ASSET_VERSION}" in APP_LOADER_JS
    assert f"fitness-dashboard-v{ASSET_VERSION}" in APP_SW_JS


def test_duo_install_metadata_matches_the_manifest_the_browser_requests(monkeypatch):
    import importlib
    import json
    import struct

    monkeypatch.setenv("SECRET_KEY", "manifest-test-only")
    app = importlib.import_module("app").app
    monkeypatch.setitem(app.config, "TESTING", True)
    client = app.test_client()
    response = client.get("/manifest.json")
    assert response.status_code == 200
    manifest = response.get_json()
    assert manifest == json.loads(Path("static/manifest.json").read_text())
    assert response.mimetype == "application/manifest+json"
    assert manifest["orientation"] == "any"
    assert manifest["start_url"] == "/" and manifest["display"] == "standalone"
    assert manifest["theme_color"] == manifest["background_color"]
    for html in (APP_HTML, client.get("/login").get_data(as_text=True)):
        assert '<link rel="manifest" href="/manifest.json">' in html
        assert f'<meta name="theme-color" content="{manifest["theme_color"]}">' in html
    assert {item["sizes"] for item in manifest["icons"]} == {"192x192", "512x512"}
    for item in manifest["icons"]:
        assert item["src"].endswith(f"?v={ASSET_VERSION}")
        icon = client.get(item["src"])
        assert icon.status_code == 200 and icon.mimetype == "image/png"
        width, height = struct.unpack(">II", icon.data[16:24])
        assert f"{width}x{height}" == item["sizes"]
