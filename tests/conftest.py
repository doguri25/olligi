import pytest


@pytest.fixture(autouse=True)
def _no_real_chrome(monkeypatch):
    """테스트가 이 PC에서 실제로 켜진 Chrome 원격 디버깅(DevToolsActivePort)에 영향받지 않게 막는다."""
    monkeypatch.setattr("olligi.browser.chrome_manager.real_chrome_ws_endpoint", lambda *a: None)
