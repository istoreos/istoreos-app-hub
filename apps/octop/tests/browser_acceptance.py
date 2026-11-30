"""Executed by Playwright in the verified full image as a browser test client.

The controller prepends CONFIG in memory. Never print URLs containing tokens,
request headers, cookies, native account credentials or page console payloads.
"""
import base64
import json
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

result = {'checks': {}}
checks = result['checks']
def mark(name):
    checks[name] = 'PASS'
    print('CHECK: ' + name, file=sys.stderr, flush=True)
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                                         args=['--no-sandbox', '--disable-dev-shm-usage'])
    context = browser.new_context(ignore_https_errors=True, viewport={'width': 1280, 'height': 900})
    context.add_cookies([{'name': 'sysauth_http', 'value': CONFIG['sid'], 'url': CONFIG['router']}])
    page = context.new_page()
    assets = []
    page.on('response', lambda response: assets.append((urlsplit(response.url).path, response.status))
            if '/assets/' in urlsplit(response.url).path else None)
    page.goto(CONFIG['router'] + '/cgi-bin/luci/admin/services/octop', wait_until='networkidle', timeout=90000)
    mark('management_document')
    page.locator('#octop-status').wait_for()
    assert page.locator('#octop-state').inner_text().startswith('running')
    assert page.locator('#octop-port').inner_text().startswith(CONFIG['port'] + ' / ')
    assert page.locator('#octop-open').get_attribute('target') == '_blank'
    assert page.locator('#octop-password').inner_text() == ''
    if CONFIG['last_task_failed']:
        assert page.locator('#octop-task').inner_text().startswith('Failed')
        mark('failed_operation_visible')
    mark('luci_browser_render')
    with context.expect_page() as popup:
        page.locator('#octop-open').click()
    app = popup.value
    app.on('response', lambda response: assets.append((urlsplit(response.url).path, response.status))
           if '/assets/' in urlsplit(response.url).path else None)
    app.wait_for_url(CONFIG['app'] + '/**', timeout=60000)
    mark('shared_entry_redirect')
    app.locator('input[name=username]').wait_for(timeout=60000)
    assert urlsplit(app.url).port == int(CONFIG['port']) and not urlsplit(app.url).path.startswith('/apps/')
    app.locator('input[name=username]').fill(CONFIG['account']['username'])
    app.locator('input[name=password]').fill(CONFIG['account']['password'])
    track = app.get_by_test_id('slide-captcha-track')
    thumb = app.get_by_test_id('slide-captcha-thumb')
    track.wait_for()
    area, handle = track.bounding_box(), thumb.bounding_box()
    app.mouse.move(handle['x'] + handle['width'] / 2, handle['y'] + handle['height'] / 2)
    app.mouse.down()
    app.mouse.move(area['x'] + area['width'] - 15, handle['y'] + handle['height'] / 2, steps=20)
    app.mouse.up()
    assert track.get_attribute('aria-valuenow') == '100'
    app.locator('input[name=password]').press('Enter')
    app.wait_for_url('**/chat**', timeout=60000)
    app.wait_for_timeout(3000)
    mark('shared_entry_native_login_new_tab')
    assert len(assets) >= 4 and not [(path, code) for path, code in assets if code >= 400]
    assert not [path for path, _ in assets if path.startswith('/apps/octop/')]
    result['asset_responses'] = len(assets)
    mark('native_root_assets')
    # Authenticate the API independently without depending on a private
    # frontend localStorage key. Request bodies remain in browser memory.
    authenticated = app.evaluate('''async (account) => {
      let response = await fetch('/api/auth/login', {method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify(account)});
      if (!response.ok) throw new Error('Native API login failed');
      let login = await response.json();
      let headers = {Authorization: 'Bearer ' + login.access_token};
      let agents = await fetch('/api/agents', {headers}).then(r => r.json());
      let agent = agents[0].agent_id;
      let payload = 'octop-browser-upload-v1\\n';
      let form = new FormData(); form.append('file', new File([payload], 'octop-entry-test.txt', {type:'text/plain'}));
      response = await fetch('/api/agents/' + agent + '/upload', {method:'POST', headers, body:form});
      if (!response.ok) throw new Error('Upload failed: ' + response.status);
      let uploaded = await response.json();
      response = await fetch(uploaded.access_url, {headers});
      if (!response.ok || await response.text() !== payload) throw new Error('Download bytes differ');
      async function ping(path) {
        return await new Promise((resolve, reject) => {
          let socket = new WebSocket(location.origin.replace('http','ws') + path + '?token=' + encodeURIComponent(login.access_token));
          let timeout = setTimeout(() => {socket.close();reject(new Error('WebSocket timed out'));},10000);
          socket.onopen = () => socket.send(JSON.stringify({type:'ping'}));
          socket.onmessage = event => {if(JSON.parse(event.data).type==='pong') {clearTimeout(timeout);socket.close();resolve(true);}};
          socket.onerror = () => {clearTimeout(timeout);reject(new Error('WebSocket failed'));};
        });
      }
      await ping('/api/notifications/ws');
      await ping('/api/agents/' + agent + '/chat/ws');
      return {upload_download:true, notifications_ws:true, chat_ws:true};
    }''', CONFIG['account'])
    assert all(authenticated.values())
    mark('native_api_upload_download_websockets')
    # Test the manifest's browser-direct iframe capability in a real HTTP
    # management parent, in addition to the new-tab launch contract.
    page.evaluate('''url => {
      let frame=document.createElement('iframe');frame.id='octop-frame-test';
      frame.src=url;frame.style.width='900px';frame.style.height='500px';
      document.body.appendChild(frame);
    }''', CONFIG['app'] + '/')
    frame = page.locator('#octop-frame-test').element_handle().content_frame()
    frame.wait_for_function("document.getElementById('root') && document.getElementById('root').children.length > 0", timeout=30000)
    assert urlsplit(frame.url).port == int(CONFIG['port'])
    page.locator('#octop-frame-test').evaluate('(frame) => frame.remove()')
    mark('desktop_iframe_render')
    # Reach the native SSE endpoint with a nonexistent paused turn. This
    # validates event framing only; real model streaming is a separate M4 gate.
    transport = app.evaluate('''async (account) => {
      let login = await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(account)}).then(r=>r.json());
      let headers = {Authorization:'Bearer '+login.access_token,'Content-Type':'application/json'};
      let agents = await fetch('/api/agents',{headers}).then(r=>r.json());
      let threads = await fetch('/api/agents/'+agents[0].agent_id+'/threads',{headers}).then(r=>r.json());
      let thread = Array.isArray(threads) ? threads[0] : (threads.threads || threads.items)[0];
      let response = await fetch('/api/agents/'+agents[0].agent_id+'/chat/hitl/resume',{method:'POST',headers,body:JSON.stringify({thread_id:thread.thread_id,pending_id:'octop-entry-expired',decisions:[{type:'approve'}]})});
      return {code:response.status,type:response.headers.get('content-type'),body:await response.text()};
    }''', CONFIG['account'])
    result['sse_transport'] = {'code': transport['code'], 'type': transport['type']}
    assert transport['code'] == 200 and transport['type'].startswith('text/event-stream') and 'event: chunk' in transport['body']
    mark('sse_event_framing')
    result['luci_screenshot'] = base64.b64encode(page.screenshot(full_page=True)).decode()
    # A separate HTTPS router context must also launch the HTTP application
    # as a top-level page, avoiding iframe mixed-content restrictions.
    secure = browser.new_context(ignore_https_errors=True)
    secure.add_cookies([{'name':'sysauth_https','value':CONFIG['sid'], 'url': CONFIG['router'].replace('http:', 'https:')}])
    manager = secure.new_page()
    manager.goto(CONFIG['router'].replace('http:', 'https:') + '/cgi-bin/luci/admin/services/octop', wait_until='networkidle')
    with secure.expect_page() as popup:
        manager.locator('#octop-open').click()
    popup.value.wait_for_url(CONFIG['app'] + '/**', timeout=60000)
    popup.value.locator('input[name=username]').wait_for(timeout=60000)
    mark('https_management_external_open')
    secure.close()
    context.close()
    browser.close()
result['status'] = 'PASS'
print(json.dumps(result))
