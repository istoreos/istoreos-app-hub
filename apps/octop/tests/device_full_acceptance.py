"""Real full-image capabilities, separate processes to respect the 1 GiB budget."""
import base64
from contextlib import redirect_stdout
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

assert os.environ.get('OCTOP_ACCEPTANCE') == 'M5'
phase = sys.argv[1]
root = Path('/data/.octop')
directory = Path('/workspace/m5-full')
directory.mkdir(exist_ok=True, mode=0o700)
record = root / '.acceptance-full.json'
state = json.loads(record.read_text()) if record.exists() else {}
result = {'phase': phase, 'status': 'PASS'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save():
    record.write_text(json.dumps(state))
    record.chmod(0o600)


def deny_network():
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    def blocked(*args, **kwargs):
        raise AssertionError('Local inference attempted a network connection')
    socket.socket.connect = blocked
    socket.socket.connect_ex = blocked


if phase == 'browser':
    from playwright.sync_api import sync_playwright
    page_html = b'''<title>Octop full integration</title><input id="text"><button id="go" onclick="document.querySelector('#result').textContent=document.querySelector('#text').value.toUpperCase()">Run</button><p id="result"></p><input id="upload" type="file" onchange="this.files[0].text().then(t=>document.querySelector('#uploaded').textContent=t)"><p id="uploaded"></p><a id="download" href="/file" download="download.txt">Download</a>'''
    payload = b'octop-full-download-4827\n'
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain' if self.path == '/file' else 'text/html')
            self.end_headers()
            self.wfile.write(payload if self.path == '/file' else page_html)
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 19097), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(str(root / '.acceptance-browser-profile'),
                executable_path='/usr/bin/chromium', headless=True, args=['--no-sandbox'],
                accept_downloads=True, viewport={'width': 900, 'height': 600})
            page = context.new_page()
            page.goto('http://127.0.0.1:19097/')
            assert page.title() == 'Octop full integration'
            if state.get('browser_profile_seeded'):
                assert page.evaluate("localStorage.getItem('octop-m5')") == 'persistent-profile'
                assert any(c['name'] == 'octop-m5' and c['value'] == 'persistent-cookie' for c in context.cookies())
            else:
                page.evaluate("localStorage.setItem('octop-m5','persistent-profile')")
                context.add_cookies([{'name': 'octop-m5', 'value': 'persistent-cookie',
                    'url': 'http://127.0.0.1:19097', 'expires': int(time.time()) + 86400}])
            page.locator('#text').fill('octop browser 4827')
            page.locator('#go').click()
            assert page.locator('#result').inner_text() == 'OCTOP BROWSER 4827'
            upload = directory / 'upload.txt'
            upload.write_text('real full browser upload\n')
            page.locator('#upload').set_input_files(str(upload))
            page.wait_for_function("document.querySelector('#uploaded').textContent === 'real full browser upload\\n'")
            with page.expect_download() as event:
                page.locator('#download').click()
            event.value.save_as(str(directory / 'download.txt'))
            assert (directory / 'download.txt').read_bytes() == payload
            page.screenshot(path=str(directory / 'browser.png'))
            context.close()
        state['browser_profile_seeded'] = True
        state['browser_files'] = {name: sha(directory / name) for name in ('upload.txt', 'download.txt', 'browser.png')}
        result['checks'] = ['real_page_input_click_screenshot_upload_download', 'persistent_profile_and_cookie']
        result['files_sha256'] = state['browser_files']
    finally:
        server.shutdown()
        server.server_close()
elif phase == 'desktop':
    scripts = '/app/src/octop/infra/control/desktop/scripts/linux/v1.0/'
    try:
        subprocess.run(['bash', scripts + 'start.sh'], check=True, capture_output=True, timeout=45)
        subprocess.run(['getent', 'passwd', '1000'], check=True, capture_output=True)
        for attempt in range(45):
            services = [subprocess.run(['pgrep', '-x', name], capture_output=True).returncode == 0
                        for name in ('openbox', 'xfdesktop', 'xfce4-panel', 'dbus-daemon')]
            if all(services):
                break
            time.sleep(1)
        else:
            raise AssertionError('Full desktop session services did not start')
        from octop.infra.control.desktop.capture import ScreenCapture
        # A decodable all-black Xvnc frame is insufficient. Launch an actual
        # application and verify its visible window and non-uniform pixels.
        window = subprocess.Popen(['mousepad', '--disable-server'],
            env={**os.environ, 'DISPLAY': ':99'}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for attempt in range(30):
            found = subprocess.run(['xdotool', 'search', '--onlyvisible', '--class', 'mousepad'],
                env={**os.environ, 'DISPLAY': ':99'}, capture_output=True)
            if found.returncode == 0:
                break
            time.sleep(1)
        else:
            raise AssertionError('Desktop application window did not become visible')
        capture = ScreenCapture(display=':99')
        frame = capture.capture_jpeg()
        capture.close()
        assert frame and frame.width == 1920 and frame.height == 1080
        raw = base64.b64decode(frame.jpeg_b64)
        from PIL import Image
        image = Image.open(io.BytesIO(raw))
        assert image.size == (1920, 1080)
        assert any(high - low > 32 for low, high in image.convert('RGB').getextrema()), 'Desktop capture is blank'
        window.terminate()
        window.wait(timeout=10)
        (directory / 'desktop.jpg').write_bytes(raw)
        state['desktop_sha256'] = sha(directory / 'desktop.jpg')
        result['checks'] = ['native_xvnc_dbus_window_manager_panel_and_desktop_services',
                            'visible_application_and_nonblank_desktop_capture']
        result['dimensions'] = list(image.size)
    finally:
        subprocess.run(['bash', scripts + 'stop.sh'], check=True, capture_output=True, timeout=30)
elif phase == 'ocr':
    from PIL import Image, ImageDraw, ImageFont
    import pymupdf
    # Use a normal page aspect ratio. RapidOCR's minimum-side resize expands a
    # panoramic one-line image to several thousand pixels wide and can exceed
    # the frozen 1 GiB container budget. That boundary remains documented.
    image = Image.new('RGB', (800, 1000), 'white')
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 64)
    ImageDraw.Draw(image).text((40, 100), 'OCTOP OCR 4827', font=font, fill='black')
    png = directory / 'ocr.png'
    image.save(png)
    pdf = directory / 'scan.pdf'
    document = pymupdf.open()
    page = document.new_page(width=800, height=1000)
    page.insert_image(page.rect, filename=str(png))
    document.save(pdf)
    document.close()
    # Exercise Octop's actual extraction function, not an OCR import probe.
    from octop.infra.knowledge.ocr import _extract_local
    extracted = {}
    with redirect_stdout(sys.stderr):
        for path in (png, pdf):
            text = _extract_local(path)
            assert 'OCTOPOCR4827' in ''.join(text.upper().split()), 'OCR did not recognize fixed sample'
            extracted[path.name] = text.strip()
    state['ocr_files'] = {path.name: sha(path) for path in (png, pdf)}
    result['checks'] = ['native_local_ocr_image_and_scanned_pdf_exact_text']
    result['recognized_fixture_text'] = extracted
elif phase in ('vector-download', 'vector'):
    from octop.infra.agents.providers.onnx_service import (
        DOWNLOAD_MANAGER, embed_texts, embedding_models_dir, is_model_downloaded,
    )
    model = 'BAAI/bge-small-en-v1.5'
    started = time.monotonic()
    if phase == 'vector-download':
        with redirect_stdout(sys.stderr):
            DOWNLOAD_MANAGER._download_sync(model)
        assert is_model_downloaded(model)
    else:
        deny_network()
    corpus = ['The router configuration is backed up to an external disk.',
              'Apples and oranges are fresh fruit sold at the market.',
              'The dog is playing with a ball in the park.']
    with redirect_stdout(sys.stderr):
        vectors = embed_texts(model, corpus + ['Where is the backup of my router settings stored?'])
    import numpy as np
    matrix = np.asarray(vectors, dtype=np.float32)
    assert matrix.shape[0] == 4 and matrix.shape[1] > 0 and np.isfinite(matrix).all()
    scores = matrix[:3] @ matrix[3]
    assert int(np.argmax(scores)) == 0, 'Local semantic retrieval missed known router document'
    cache = embedding_models_dir()
    weights = {str(path.relative_to(cache)): sha(path) for path in sorted(cache.rglob('*.onnx'))}
    assert weights, 'No real ONNX model weights downloaded'
    if phase == 'vector':
        assert weights == state['vector_weights_sha256'], 'Model cache changed across recreation'
    state['vector_weights_sha256'] = weights
    state['vector_model'] = model
    result.update(checks=['real_local_embedding_and_semantic_document_retrieval'], model=model,
        dimensions=matrix.shape[1], top_document=0, scores=[round(float(x), 5) for x in scores],
        seconds=round(time.monotonic() - started, 2), weights_sha256=weights,
        network='Python socket connections blocked; HF_HUB_OFFLINE=1' if phase == 'vector' else 'public model download')
elif phase == 'verify-files':
    for name, expected in state['browser_files'].items():
        assert sha(directory / name) == expected
    for name, expected in state['ocr_files'].items():
        assert sha(directory / name) == expected
    assert sha(directory / 'desktop.jpg') == state['desktop_sha256']
    result['checks'] = ['browser_download_screenshots_ocr_inputs_persist']
else:
    raise AssertionError('Unknown full acceptance phase')
save()
print(json.dumps(result))
