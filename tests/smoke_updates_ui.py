"""Browser check against rendered templates, without network or a systemd host."""
import os
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from test_panel import PanelTests, BASE


def main():
    case = PanelTests()
    case.setUp()
    try:
        case.setup_owner()
        url = 'https://proxy.example.com/control/updates'
        with patch('buferturn_routes.config', return_value=None):
            html = case.client.get(url).text
        state = dict(job={}, history=[], checked=1700000000, current='v0.7.0', available=True,
                     tag='v0.8.0', packaged=True, key=True, notes='Проверка <script>alert(1)</script>')
        calls = []
        def route(r):
            path = r.request.url.split('?')[0]
            if path == url:
                return r.fulfill(body=html,content_type='text/html')
            if '/static/' in path:
                return r.fulfill(path=BASE/'static'/path.split('/')[-1])
            if path.endswith('/api/updates'):
                if r.request.method=='POST':
                    calls.append(r.request.post_data_json)
                    state['job'] = dict(status='running',step=5,target=state['tag'])
                elif state['job'].get('status')=='running':
                    state.update(current=state['tag'],available=False,job=dict(status='success'))
                    return r.fulfill(status=503)
                return r.fulfill(json=state)
            return r.fulfill(status=404)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chromium', executable_path=os.getenv('CHROMIUM_BIN'))
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.route('**/*', route)
            page.goto(url)
            page.locator('#up-open').wait_for(timeout=5000)
            assert page.locator('#up-notes').inner_text() == state['notes']
            for width in (1280,390,320):
                page.set_viewport_size(dict(width=width,height=820))
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
            page.click('#up-open')
            page.fill('#up-form [name=password]', 'test')
            page.fill('#up-form [name=otp]', '123456')
            page.click('#up-form .fc-primary')
            page.get_by_text('Создание копии',exact=False).wait_for(timeout=3000)
            page.get_by_text('Ожидаю подключения',exact=False).wait_for(timeout=5000)
            page.get_by_text('Проверки пройдены',exact=False).wait_for(timeout=6000)
            assert len(calls)==1 and calls[0]['tag']=='v0.8.0'
            assert not errors, errors
            browser.close()
    finally:
        case.doCleanups()


if __name__ == '__main__':
    main()
