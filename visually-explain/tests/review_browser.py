"""Local HTTP Chromium check, with an in-memory implementation of the documented db API."""
from __future__ import annotations
import base64
import json
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import shutil
import signal
import threading
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

class CDPClient:
    def __init__(self, ws_url: str) -> None:
        assert ws_url.startswith("ws://")
        rest = ws_url[5:]
        host_port, path = rest.split("/", 1)
        host, port_s = host_port.split(":")
        self.sock = socket.create_connection((host, int(port_s)), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self.leftover = buf.split(b"\r\n\r\n", 1)[1]
        self.seq = 0
        self.console_errors: list[str] = []

    def _recv_exact(self, n: int) -> bytes:
        while len(self.leftover) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError("WebSocket closed")
            self.leftover += chunk
        out, self.leftover = self.leftover[:n], self.leftover[n:]
        return out

    def _send_text(self, text: str) -> None:
        data = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(data)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(header) + masked)

    def _recv_frame(self) -> str:
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            payload = self._recv_exact(length)
            if opcode == 0x09:
                continue
            if opcode == 0x01:
                return payload.decode("utf-8")

    def call(self, method: str, params: dict | None = None) -> dict:
        self.seq += 1
        cid = self.seq
        self._send_text(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self._recv_frame())
            if msg.get("id") == cid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})
            m = msg.get("method")
            if m == "Runtime.exceptionThrown":
                self.console_errors.append(f"EXCEPTION: {json.dumps(msg['params'])}")
            elif m == "Runtime.consoleAPICalled":
                t = msg["params"].get("type")
                if t in ("error", "assert"):
                    self.console_errors.append(f"CONSOLE.{t}: {json.dumps(msg['params'].get('args'))}")
            elif m == "Log.entryAdded":
                e = msg["params"].get("entry", {})
                if e.get("level") == "error":
                    self.console_errors.append(f"LOG.error: {e.get('text')}")

    def eval(self, expr: str):
        res = self.call(
            "Runtime.evaluate",
            {"expression": expr, "awaitPromise": True, "returnByValue": True},
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def screenshot(self, path: Path) -> None:
        res = self.call("Page.captureScreenshot", {"format": "png"})
        path.write_bytes(base64.b64decode(res["data"]))


    def close(self) -> None:
        self.sock.close()

STUB = r"""
window.reviewDB = {writes:[], fail:false, subscriptions:0, delay:false, releases:[], active:0, maxActive:0};
const mode=sessionStorage.getItem('reviewMode');
const stored = new Map(), listeners = [];
reviewDB.seed = rows=>{for(const r of rows)stored.set(r.path.split('/')[1],r.data);emit();};
reviewDB.emit=emit;
reviewDB.clear=cache=>{stored.clear();emit(cache);};
reviewDB.remove=id=>{stored.delete(id);emit();};
function emit(fromCache=false) {
 const snapshot = {docs:[...stored].map(([id,data])=>({id,data:()=>data})),
  metadata:{fromCache,hasPendingWrites:false}};
 listeners.forEach(fn=>fn(snapshot));
}
async function write(path,data,merge) {
 reviewDB.active++; reviewDB.maxActive=Math.max(reviewDB.maxActive,reviewDB.active);
 try {
  if(reviewDB.delay) await new Promise(resolve=>reviewDB.releases.push(resolve));
  if(reviewDB.fail) throw {code:'unavailable'};
  const id=path.split('/')[1];
  if(merge && !stored.has(id)) throw {code:'invalid_argument'};
  reviewDB.writes.push({path,data,method:merge?'update':'set'});
  stored.set(id,structuredClone(merge?{...stored.get(id),...data}:data));emit();
 } finally {reviewDB.active--;}
}
reviewDB.read=id=>stored.get(id);
reviewDB.rows=()=>[...stored].map(([id,data])=>({path:'notes/'+id,data}));
window.claude = {use:async name=>name==='user' ? {isOwner:async()=>true} : mode==='null' ? null : {
 doc:path=>({get:async()=>({exists:stored.has(path.split('/')[1])}),
  set:data=>write(path,data,false),update:data=>write(path,data,true)}),
 collection:path=>({onSnapshot:(next,error)=>{
  reviewDB.subscriptions++;listeners.push(next);if(mode!=='timeout')queueMicrotask(()=>emit());return ()=>{};
 }})
}};
"""


def find_chromium():
    # Google Chrome first, as walk-me-through's walklib does: the open-source Chromium on GitHub's
    # Ubuntu runners has no H.264, so the page's video never loads there.
    for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'):
        found = shutil.which(name)
        if found:
            return found
    return None


@contextmanager
def bundle_server(folder):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(folder), **kwargs)

        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == '/':
                fragment = (folder / 'index.html').read_text()
                head, body = fragment.split('</style>', 1)
                content = ('<!doctype html><html><head><meta charset="utf-8">'
                           + head + '</style></head><body>' + body
                           + '</body></html>').encode()
            elif self.path == '/cuts.json':
                timeline = json.loads((folder / 'timeline.json').read_text())
                content = json.dumps({'cuts': {str(c['id']): 'cut-' + str(c['id'])
                                               for c in timeline['cuts']}}).encode()
            elif self.path.startswith('/_blob/cut-'):
                # Asset delivery supports byte ranges, including seeking before full download.
                name = self.path.removeprefix('/_blob/')
                if not name.removeprefix('cut-').isdigit():
                    self.send_error(404)
                    return
                content = (folder / (name + '.mp4')).read_bytes()
                start, end = 0, len(content) - 1
                requested = self.headers.get('Range')
                if requested:
                    first, last = requested.removeprefix('bytes=').split('-', 1)
                    start = int(first or 0)
                    end = min(int(last) if last else end, end)
                self.send_response(206 if requested else 200)
                self.send_header('Content-Type', 'video/mp4')
                self.send_header('Accept-Ranges', 'bytes')
                if requested:
                    self.send_header('Content-Range', f'bytes {start}-{end}/{len(content)}')
                self.send_header('Content-Length', str(end - start + 1))
                self.end_headers()
                try:
                    self.wfile.write(content[start:end + 1])
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            elif self.path == '/favicon.ico':
                self.send_response(204)
                self.end_headers()
                return
            else:
                return super().do_GET()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8' if self.path == '/'
                             else 'application/json')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}/'
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def wait_for(client, expression):
    for _ in range(100):
        if client.eval(expression):
            return
        time.sleep(.1)
    raise AssertionError('Timed out waiting for: ' + expression + '\n'
                         + str(client.eval("location.href + document.documentElement.outerHTML.slice(0,2000)"))
                         + '\n' + str(client.console_errors))


@contextmanager
def browser_session(chromium: str):
    """Own Chromium, its client and its profile for the same lifetime."""
    with tempfile.TemporaryDirectory(prefix='film-review-chrome-') as profile:
        log = open(Path(profile) / 'chrome.log', 'w+')
        args = [
            chromium, '--headless=new', '--disable-gpu', '--autoplay-policy=no-user-gesture-required',
            '--remote-debugging-port=0', '--no-first-run', '--no-default-browser-check',
            '--user-data-dir=' + profile, 'about:blank',
        ]
        if sys.platform.startswith('linux'):
            # GitHub's Ubuntu runners refuse Chromium's user-namespace sandbox, and Chromium then
            # stalls before opening its debugging port; walk-me-through's walklib does the same.
            args.insert(1, '--no-sandbox')
        proc = subprocess.Popen(args, stdout=log, stderr=log, start_new_session=True)
        client = None
        try:
            port_file = Path(profile) / 'DevToolsActivePort'
            for _ in range(300):
                if port_file.exists() and port_file.read_text().strip():
                    break
                if proc.poll() is not None:
                    log.seek(0)
                    raise RuntimeError(log.read())
                time.sleep(.1)
            else:
                log.seek(0)
                raise RuntimeError('Chromium opened no debugging port in 30 s:\n' + log.read()[-4000:])
            port = int(port_file.read_text().splitlines()[0])
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json') as response:
                pages = json.load(response)
            client = CDPClient(next(p for p in pages if p['type']=='page')['webSocketDebuggerUrl'])
            yield client
        finally:
            # Orderly shutdown waits for profile writers before TemporaryDirectory removes it.
            if client:
                try:
                    client.call('Browser.close')
                except (EOFError, OSError):
                    pass
                finally:
                    client.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=10)
            finally:
                # Also reap any remaining processes in this browser's isolated process group.
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                log.close()


def check(folder: Path, chromium: str) -> None:
    shots = folder / 'shots'
    shots.mkdir(exist_ok=True)
    with bundle_server(folder) as url:
        with browser_session(chromium) as client:
            client.call('Runtime.enable')
            client.call('Page.enable')
            client.call('Emulation.setDeviceMetricsOverride', {
                'width':1440,'height':900,'deviceScaleFactor':1,'mobile':False})
            client.call('Page.addScriptToEvaluateOnNewDocument', {'source':STUB})
            navigation = client.call('Page.navigate', {'url':url})
            assert not navigation.get('errorText'), navigation
            wait_for(client, "document.querySelector('#hits button') !== null")
            if not client.eval("document.createElement('video').canPlayType('video/mp4; codecs=\"avc1.640028\"')"):
                raise AssertionError(chromium + ' cannot play H.264, so the film never loads: '
                                     'install Google Chrome, or a Chromium built with proprietary codecs')
            wait_for(client, "document.getElementById('video').readyState >= 2")
            timeline = json.loads((folder / 'timeline.json').read_text())
            cut = next(c for c in timeline['cuts'] if c['id'] == timeline['current'])
            candidates = [s for s in cut['sentences']
                          if s['end'] < cut['duration'] - 10
                          and any('blob_auth' in p['id'] for p in s['parts'])]
            sentence = candidates[-1] if candidates else cut['sentences'][0]
            moment = max(sentence['start'], min(sentence['end'] - .5, cut['duration'] - 10))
            client.eval(f"document.getElementById('video').currentTime={moment}")
            wait_for(client, "!document.getElementById('video').seeking && "
                     f"Math.abs(document.getElementById('video').currentTime-{moment})<.2")
            part = client.eval("""(()=>{
              const b=[...document.querySelectorAll('#hits button')].find(
                b=>b.dataset.partId.includes('blob_auth')) || document.querySelector('#hits button');
              return {id:b.dataset.partId, x:b.getBoundingClientRect().x +
                b.getBoundingClientRect().width/2, y:b.getBoundingClientRect().y +
                b.getBoundingClientRect().height/2};
            })()""")
            for kind in ('mousePressed', 'mouseReleased'):
                client.call('Input.dispatchMouseEvent', {'type':kind, 'x':part['x'],
                            'y':part['y'], 'button':'left', 'clickCount':1})
            chip = client.eval("""(()=>{const r=document.querySelector('#chips button')
                                .getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()""")
            for kind in ('mousePressed', 'mouseReleased'):
                client.call('Input.dispatchMouseEvent', {'type':kind, **chip,
                            'button':'left', 'clickCount':1})
            time.sleep(.1)
            writes = client.eval('reviewDB.writes')
            assert len(writes) == 1, writes
            assert writes[0]['method'] == 'set'
            assert not {'status', 'reply', 'reason'} & writes[0]['data'].keys()
            assert writes[0]['data']['anchor']['part_id'] == part['id']
            anchor = writes[0]['data']['anchor']
            index = cut['sentences'].index(sentence)
            assert anchor['prefix'] == (cut['sentences'][index-1]['text'] if index else '')
            assert anchor['suffix'] == (cut['sentences'][index+1]['text']
                                        if index+1 < len(cut['sentences']) else '')
            assert len(writes[0]['data']['term_ids']) == 1
            # Two edits while the first write is deliberately outstanding.
            client.eval("""reviewDB.delay=true;
              document.getElementById('words').value='first overlapping edit';
              document.getElementById('words').dispatchEvent(new Event('input'));
              document.getElementById('save').click();
              document.getElementById('words').value='second overlapping edit';
              document.getElementById('words').dispatchEvent(new Event('input'));
              document.getElementById('save').click();""")
            assert client.eval('reviewDB.releases.length') == 1
            assert client.eval('reviewDB.writes.length') == 1
            client.eval('reviewDB.releases.shift()()')
            wait_for(client, 'reviewDB.releases.length===1')
            assert client.eval('reviewDB.writes.at(-1).data.text') == 'first overlapping edit'
            client.eval('reviewDB.delay=false;reviewDB.releases.shift()()')
            wait_for(client, 'reviewDB.writes.length===3')
            assert client.eval('reviewDB.writes.at(-1).data.text') == 'second overlapping edit'
            assert client.eval('reviewDB.maxActive') == 1
            # Fail offline, reload after coordinator completion, then retry the pending edit.
            stored = client.eval('reviewDB.rows()')
            stored[-1]['data'].update(status='done', reply='Changed by coordinator.',
                                      reason='Preserve coordinator fields.')
            seed = client.call('Page.addScriptToEvaluateOnNewDocument', {
                'source':'reviewDB.seed(' + json.dumps(stored) + ');'})['identifier']
            client.eval("""reviewDB.fail=true;
              document.getElementById('words').value='a wobbling label';
              document.getElementById('words').dispatchEvent(new Event('input'));
              document.getElementById('save').click();""")
            wait_for(client, "document.getElementById('list').textContent.includes('Unsent')")
            client.call('Page.reload')
            wait_for(client, "document.getElementById('list')?.textContent.includes('Unsent')")
            assert client.eval('reviewDB.writes.length') == 0
            assert client.eval("document.getElementById('list').textContent.includes('wobbling')")
            client.eval("document.querySelector('#list .note button').click()")
            wait_for(client, 'reviewDB.writes.length===1')
            assert client.eval('reviewDB.writes[0].path') == stored[0]['path']
            assert client.eval('reviewDB.writes[0].data.text') == 'a wobbling label'
            assert client.eval('reviewDB.subscriptions') == 1
            assert client.eval('reviewDB.writes[0].method') == 'update'
            payload = client.eval('reviewDB.writes[0].data')
            assert not {'status', 'reply', 'reason'} & payload.keys()
            saved = client.eval('reviewDB.read(reviewDB.writes[0].path.split("/")[1])')
            assert saved['status'] == 'done' and saved['reply'] == 'Changed by coordinator.'
            assert saved['reason'] == 'Preserve coordinator fields.'
            assert client.eval("document.getElementById('list').textContent.includes('Changed by coordinator.')")
            client.call('Page.removeScriptToEvaluateOnNewDocument', {'identifier':seed})
            wait_for(client, "document.getElementById('video').readyState >= 2")
            client.eval(f"document.getElementById('video').currentTime={moment}")
            wait_for(client, "!document.getElementById('video').seeking && "
                     f"Math.abs(document.getElementById('video').currentTime-{moment})<.2")
            client.eval("([...document.querySelectorAll('#hits button')].find("
                        "b=>b.dataset.partId.includes('blob_auth')) || "
                        "document.querySelector('#hits button')).click();"
                        "document.querySelector('#chips button').click()")
            for width, height in [(390,844),(1440,900)]:
                client.call('Emulation.setDeviceMetricsOverride', {
                    'width':width,'height':height,'deviceScaleFactor':1,'mobile':False})
                time.sleep(.2)
                assert client.eval('document.documentElement.scrollWidth <= innerWidth')
                assert client.eval("""[...document.querySelectorAll('button')].filter(
                 b=>b.offsetParent && !b.classList.contains('part')).every(
                 b=>b.getBoundingClientRect().height>=44)""")
                client.eval("document.getElementById('words').value=''; "
                            "document.getElementById('search').value=''; "
                            "document.getElementById('search').dispatchEvent(new Event('input'))")
                assert client.eval("document.querySelectorAll('#chips button').length > 0")
                assert client.eval("[...document.querySelectorAll('#chips button')].every("
                                   "b=>b.getBoundingClientRect().bottom<=innerHeight)")
                client.screenshot(shots / f'rail-paused-{width}.png')
                client.eval("document.getElementById('video').play()")
                wait_for(client, "!document.getElementById('video').paused")
                wait_for(client, "getComputedStyle(document.getElementById('rail')).visibility"
                         " === 'hidden'")
                client.screenshot(shots / f'rail-{width}.png')
                client.eval("document.getElementById('video').pause()")
                wait_for(client, "getComputedStyle(document.getElementById('rail')).visibility"
                         " === 'visible'")
            client.eval("document.getElementById('words').value='a wobbling label'; "
                        "document.getElementById('close').click()")
            assert client.eval("document.getElementById('composer').hidden && "
                               "!document.getElementById('notes').hidden && "
                               "document.getElementById('notes').lastElementChild.id==='round'")
            client.eval("document.querySelector('[data-verdict]').click()")
            wait_for(client, "reviewDB.writes.some(w=>w.data.intent==='verdict')")
            assert client.eval("document.querySelector('#list .note:last-child').textContent"
                               ".includes('verdict')")
            client.eval("document.getElementById('done').click()")
            assert client.eval("!document.getElementById('summary').hidden")
            assert client.eval("document.getElementById('candidates').textContent.includes('wobbling')")
            stored = client.eval('reviewDB.rows()')
            reload_seed = client.call('Page.addScriptToEvaluateOnNewDocument', {
                'source':'reviewDB.seed(' + json.dumps(stored) + ');'})['identifier']
            client.call('Page.reload')
            for _ in range(100):
                if client.eval("document.getElementById('list')?.textContent.includes('wobbling')"):
                    break
                time.sleep(.1)
            assert client.eval("document.getElementById('list').textContent.includes('wobbling')")
            page = (folder / 'index.html').read_text()
            placement = page[page.index('function placement('):page.index('function renderNotes(')]
            assert client.eval(r"""(()=>{
              const norm=s=>String(s||'').toLowerCase().replace(/\s+/g,' ').trim();
              const s=(id,text,start)=>({id,text,start,parts:[]});
              const source={id:1,sentences:[s('s1','Repeated.',0),s('s2','Repeated.',2)]};
              const timeline={cuts:[source]};
              let cut={id:2,sentences:[s('s1','Repeated.',5)]};
              const n={anchor:{cut:1,sentence_id:'s1',quote:'Repeated.'}};
            """ + placement + """
              if(placement(n)!==null)return false;
              const run={scope:'run',anchor:{sentence_ids:['a','b'],quote:'Alpha. Beta.'}};
              for(const rows of [
               [s('b','Beta.',0),s('x','Unrelated.',1),s('a','Alpha.',2)],
               [s('a','Alpha.',0),s('x','Unrelated.',1),s('b','Beta.',2)],
               [s('b','Beta.',0),s('a','Alpha.',1)]]) {
                cut.sentences=rows;if(placement(run)!==null)return false;
              }
              cut.sentences=[s('a','Alpha.',0),s('b','Beta.',1)];
              if(placement(run)?.start!==0)return false;
              cut.sentences=[s('s1','Repeated.',5)];
              cut.sentences.push(s('s2','Repeated.',8));
              if(placement(n)!==null)return false;
              cut.sentences[0].id='changed';
              if(placement(n)!==null)return false;
              cut.sentences=[s('new','Repeated. Extra words.',0)];
              if(placement(n)!==null)return false;
              source.sentences=[s('a','Chapter A.',0),s('s1','Try again.',1),
                s('b','Chapter B.',2),s('s2','Try again.',3)];
              cut.sentences=[s('b','Chapter B.',0),s('s1','Try again.',1),
                s('a','Chapter A.',2),s('s2','Try again.',3)];
              n.anchor.quote='Try again.';
              if(placement(n)!==null)return false;
              n.anchor.prefix='Chapter A.';
              if(placement(n)?.start!==3)return false;
              n.anchor.suffix='Chapter A.';
              if(placement(n)!==null)return false;
              delete n.anchor.prefix;
              if(placement(n)?.start!==1)return false;
              n.anchor={cut:1,sentence_id:'a',quote:'Chapter A.'};
              return placement(n)?.start===2;
            })()""")
            # Cached omissions retain notes; authoritative deletions remove notes and closure.
            client.eval("reviewDB.clear(true)")
            assert client.eval("document.getElementById('list').textContent.includes('wobbling')")
            client.eval("reviewDB.emit(false)")
            assert client.eval("document.getElementById('summary').hidden")
            assert client.eval("document.querySelectorAll('#list .note').length") == 0
            # Clear server fixtures for independent draft and unavailable-db cases.
            client.call('Page.removeScriptToEvaluateOnNewDocument', {'identifier':reload_seed})
            client.eval("localStorage.clear()")
            client.call('Page.reload')
            wait_for(client, "document.querySelector('#hits button') !== null")
            client.eval("""document.getElementById('moment').click();
              document.getElementById('scope').value='run';
              document.getElementById('scope').dispatchEvent(new Event('change'));
              const end=document.getElementById('endSentence');end.selectedIndex=end.options.length-1;
              end.dispatchEvent(new Event('change'));
              document.getElementById('words').value='range draft';
              document.getElementById('words').dispatchEvent(new Event('input'));""")
            end_id = client.eval("document.getElementById('endSentence').value")
            client.call('Page.reload')
            wait_for(client, "document.getElementById('words')?.value==='range draft'")
            assert client.eval("document.getElementById('endSentence').value") == end_id
            client.eval("document.getElementById('save').click()")
            wait_for(client, 'reviewDB.writes.length===1')
            assert client.eval('reviewDB.writes[0].data.anchor.sentence_ids.at(-1)') == end_id
            client.eval("reviewDB.fail=true;document.getElementById('words').value='pending edit';"
                        "document.getElementById('save').click()")
            wait_for(client, "document.getElementById('list').textContent.includes('Unsent')")
            client.eval('reviewDB.clear(false)')
            assert client.eval("document.getElementById('list').textContent.includes('pending edit')")
            for mode in ('null', 'timeout'):
                client.eval("localStorage.clear();sessionStorage.setItem('reviewMode'," +
                            json.dumps(mode) + ")")
                client.call('Page.reload')
                wait_for(client, "document.querySelector('#hits button') !== null")
                if mode == 'null':
                    wait_for(client, "document.getElementById('connection').textContent.includes('unavailable')")
                    client.eval("document.getElementById('whole').click();"
                                "document.getElementById('words').value='offline note';"
                                "document.getElementById('save').click()")
                    assert client.eval("document.getElementById('list').textContent.includes('Unsent')")
                else:
                    assert 'out of date' not in client.eval("document.getElementById('connection').textContent")
                    time.sleep(10.1)
                    assert client.eval("document.getElementById('connection').textContent.includes('out of date')")
                assert client.eval('reviewDB.writes.length') == 0
            assert not client.console_errors, client.console_errors
            print('passed browser: HTTP assets, two taps, retry, reload, one subscription, '
                  'overlapping saves, failed-save reload, range reload, snapshots, null db, 10s timeout, '
                  'candidates, playing/paused 390/1440 layouts')



if __name__ == '__main__':
    import sys
    chromium = find_chromium()
    if chromium is None:
        print('skip review browser: install Chromium and put chromium on PATH')
    else:
        check(Path(sys.argv[1]).resolve(), chromium)
