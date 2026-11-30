"""Native M4 login/logout UI; CONFIG is supplied privately by the controller."""
import json
import re
import sys
from playwright.sync_api import sync_playwright, expect

checks = {}
def mark(name):
    checks[name] = 'PASS'
    print('CHECK: ' + name, file=sys.stderr, flush=True)

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                         args=['--no-sandbox', '--disable-dev-shm-usage'])
    context = browser.new_context(viewport={'width': 1280, 'height': 900})
    page = context.new_page()
    page.goto(CONFIG['app'] + '/', wait_until='domcontentloaded')
    page.locator('input[name=username]').wait_for()

    def slide():
        track = page.get_by_test_id('slide-captcha-track')
        expect(track).to_have_attribute('aria-valuenow', '0')
        handle = page.get_by_test_id('slide-captcha-thumb').bounding_box()
        area = track.bounding_box()
        page.mouse.move(handle['x'] + handle['width'] / 2, handle['y'] + handle['height'] / 2)
        page.mouse.down()
        page.mouse.move(area['x'] + area['width'] - 15, handle['y'] + handle['height'] / 2, steps=20)
        page.mouse.up()
        expect(track).to_have_attribute('aria-valuenow', '100')

    def fill(password):
        page.locator('input[name=username]').fill(CONFIG['account']['username'])
        page.locator('input[name=password]').fill(password)
        slide()

    fill('definitely-incorrect-account-password')
    with page.expect_response(lambda response: response.url.endswith('/api/auth/login')) as response:
        page.locator('input[name=password]').press('Enter')
    assert response.value.status in (401, 403)
    assert '/login' in page.url
    mark('native_ui_bad_password_rejected')
    fill(CONFIG['account']['password'])
    page.locator('input[name=password]').press('Enter')
    page.wait_for_url('**/chat**', timeout=60000)
    mark('native_ui_login')
    page.get_by_role('button', name=CONFIG['account']['username'], exact=True).first.click()
    page.get_by_role('button', name=re.compile(r'log\s*out|sign\s*out', re.I)).click()
    page.wait_for_url('**/login**', timeout=30000)
    assert page.evaluate("localStorage.getItem('auth_token') === null && sessionStorage.getItem('auth_token') === null")
    assert page.evaluate("fetch('/api/auth/me').then(r => r.status)") == 401
    mark('native_ui_logout_clears_token_and_protected_api_denied')
    fill(CONFIG['account']['password'])
    page.locator('input[name=password]').press('Enter')
    page.wait_for_url('**/chat**', timeout=60000)
    mark('native_ui_relogin')
    context.close()
    browser.close()
print(json.dumps({'status':'PASS', 'checks': checks,
                  'logout_contract':'Native client clears token; upstream JWTs are stateless'}))
