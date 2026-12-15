import base64, collections, datetime, json, logging, os, secrets, shutil, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = 'TTQ HD720P Camera'
LOG = ROOT / '日志' / 'camera.log'
LOG.parent.mkdir(exist_ok=True)
handler = TimedRotatingFileHandler(LOG, when='midnight', backupCount=0, encoding='utf-8')
handler.setFormatter(logging.Formatter('%(asctime)s | %(message)s', '%Y-%m-%d %H:%M:%S'))
logger = logging.getLogger('usb')
logger.setLevel(logging.INFO)
logger.addHandler(handler)
clock = time.monotonic
lock = threading.RLock()
exit_flag = threading.Event()
messages = collections.deque(maxlen=10)
stamp = lambda: datetime.datetime.now().strftime('%H:%M:%S')
secret = '/' + secrets.token_urlsafe(24) + '/'
html = (ROOT / 'ui.tpl').read_bytes()
opened = last_seen = clock()
state = '等待网页连接'
frame, count, retries, last, last_text, fps = '', 0, 0, 0, '—', 0.0
started = confirmed = False
samples = collections.deque(maxlen=300)

def note(msg):
    with lock:
        logger.info(msg)
        messages.appendleft([stamp(), msg])

def change(msg):
    global state
    with lock:
        if state != msg:
            state = msg
            note(msg)

def status():
    with lock:
        age = clock()-last if last else None
        good = state == '预览中' and age is not None and age < 3
        return dict(ok=good, state='画面中断' if state=='预览中' and not good else state,
                    frames=count, fps=round(fps,1) if good else 0, last=last_text, retries=retries,
                    events=list(messages))

def read_pipe(pipe):
    global frame, count, last, fps, last_text
    while not exit_flag.is_set():
        line = pipe.readline(256)
        if not line:
            return
        if not line.lower().startswith(b'content-length:'):
            continue
        length = int(line.split(b':',1)[1])
        if length <= 0 or length > 16000000 or pipe.readline(8).strip():
            return
        data = pipe.read(length)
        if len(data) != length or not data.startswith(b'\xff\xd8'):
            return
        now = clock()
        with lock:
            frame = base64.b64encode(data).decode('ascii')
            count += 1
            last, last_text = now, stamp()
            samples.append(now)
            while len(samples)>2 and now-samples[0]>5:
                samples.popleft()
            fps = (len(samples)-1)/(now-samples[0]) if len(samples)>1 else 0
            change('预览中')

def capture():
    global retries, frame
    binary = shutil.which('ffmpeg')
    if not binary:
        change('未找到 FFmpeg')
        return
    args = [binary, '-hide_banner', '-loglevel', 'error', '-nostdin', '-f', 'dshow',
            '-i', 'video='+NAME, '-an', '-c:v', 'mjpeg', '-q:v', '5', '-f', 'mpjpeg', 'pipe:1']
    while not exit_flag.is_set():
        change('正在连接摄像头')
        with lock:
            samples.clear()
            before, begin = count, clock()
        proc = None
        try:
            proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
            def errors(p):
                for i, line in enumerate(p.stderr):
                    if i<3:
                        note('设备信息 | '+line.decode('utf-8','replace').strip()[:220])
            threading.Thread(target=errors,args=(proc,),daemon=True).start()
            reader = threading.Thread(target=read_pipe,args=(proc.stdout,),daemon=True)
            reader.start()
            while not exit_flag.wait(.25) and reader.is_alive():
                if clock()-max(begin,last)>8:
                    note('连续 8 秒未收到画面')
                    break
        except Exception as exc:
            note('读取出错 | '+str(exc))
        finally:
            if proc:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait()
                reader.join(2)
                proc.stdout.close()
                proc.stderr.close()
        with lock:
            frame = ''
        if exit_flag.is_set():
            return
        change('设备不可用，等待重试' if before==count else '画面中断，等待重试')
        if exit_flag.wait(5):
            return
        with lock:
            retries += 1

class Page(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def valid(self):
        return (self.headers.get('Host')==host and
                self.headers.get('Sec-Fetch-Site','none') in ('none','same-origin') and
                self.path.startswith(secret))
    def send(self, mime, body):
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; img-src data:; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if not self.valid():
            return self.send_error(404)
        if self.path==secret:
            return self.send('text/html; charset=utf-8',html)
        if self.path!=secret+'view':
            return self.send_error(404)
        self.connection.settimeout(5)
        self.send('text/event-stream',b': local preview\n\n')
        previous = -1
        tick = 0
        try:
            while not exit_flag.wait(.025):
                with lock:
                    if previous==count and clock()-tick<1:
                        continue
                    s = status()
                    if s['ok'] and previous!=count:
                        s['jpeg'] = frame
                    previous, tick = count, clock()
                self.wfile.write(b'data: '+json.dumps(s).encode()+b'\n\n')
                self.wfile.flush()
        except OSError:
            pass
    def do_POST(self):
        global last_seen, started, confirmed
        if not self.valid() or self.headers.get('Origin')!='http://'+host:
            return self.send_error(403)
        action=self.path[len(secret):]
        if action not in ('active','stop','displayed'):
            return self.send_error(404)
        with lock:
            if action=='stop':
                note('网页请求关闭预览')
                exit_flag.set()
            else:
                last_seen=clock()
                if not started:
                    started=True
                    note('本机网页已连接')
                    worker.start()
                if action=='displayed' and not confirmed:
                    confirmed=True
                    note('浏览器已解码并显示首帧')
        self.send('text/plain',b'ok')

def main():
    global host, worker
    server=ThreadingHTTPServer(('127.0.0.1',0),Page)
    host='127.0.0.1:'+str(server.server_port)
    worker=threading.Thread(target=capture,daemon=True)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    note('启动独立 USB 预览 | '+NAME)
    try:
        os.startfile('http://'+host+secret)
        next_log=clock()+10
        while not exit_flag.wait(.5):
            if clock()-last_seen>45:
                note('网页离线超过 45 秒，自动关闭')
                break
            if clock()>=next_log:
                s=status()
                note('{state} | {fps} 帧/秒 | 累计 {frames} 帧 | 重试 {retries} 次 | 最近画面 {last}'.format(**s))
                next_log=clock()+30
    finally:
        exit_flag.set()
        if worker.is_alive():
            worker.join(4)
        server.shutdown()
        server.server_close()
        note('已结束预览 | 共收到 %d 帧'%count)

if __name__=='__main__':
    try:
        main()
    except Exception:
        logger.exception('预览异常结束')
