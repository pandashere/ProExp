from fastapi.testclient import TestClient

from app.main import app


def test_ui_pages_available() -> None:
    with TestClient(app) as client:
        user_resp = client.get('/ui/user')
        assert user_resp.status_code == 200
        assert 'text/html' in user_resp.headers.get('content-type', '')
        assert '登录并进入' in user_resp.text
        assert 'id="chipToken"' in user_resp.text
        assert 'id="copySessionTokenBtn"' in user_resp.text
        assert 'id="sidebarTokenHint"' in user_resp.text

        admin_resp = client.get('/ui/admin')
        assert admin_resp.status_code == 200
        assert 'text/html' in admin_resp.headers.get('content-type', '')
        assert '<table id="projectTable">' in admin_resp.text
        assert '项目总览' in admin_resp.text
        assert '<table id="userTable">' in admin_resp.text
        assert '用户管理' in admin_resp.text
        assert '<select id="shareToUser"></select>' in admin_resp.text
