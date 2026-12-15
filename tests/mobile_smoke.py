import os,sys,tempfile,threading
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path.cwd()))
os.environ['DATABASE_URL']='sqlite:///:memory:'
from app import app,init_db
init_db()
server=make_server('127.0.0.1',0,app,threaded=True)
threading.Thread(target=server.serve_forever,daemon=True).start()
url='http://127.0.0.1:'+str(server.server_port)
with sync_playwright() as pw:
 b=pw.chromium.launch()
 for ios in (True,False):
  ctx=b.new_context(viewport={'width':375,'height':812},user_agent='iPhone Safari' if ios else 'Android Chrome')
  p=ctx.new_page()
  assert p.goto(url+'/install').status==200
  p.wait_for_function('navigator.serviceWorker.controller !== null',timeout=8000)
  p.wait_for_function('navigator.serviceWorker.controller !== null',timeout=6000)
  assert p.locator('#cm-ios' if ios else '#cm-browser').evaluate('el=>el.open')
  assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
  assert p.locator('#cm-android').is_visible() == (not ios)
  download=ctx.request.get(url+'/download/android',max_redirects=0)
  assert download.status==302 and download.headers['location']=='https://github.com/oyj123321/campus-match/releases/latest/download/CampusMatch.apk'
  assert p.goto(url).status==200
  assert p.locator('#cm-install-link').is_visible()
  assert p.evaluate('caches.open("campusmatch-offline-v1").then(c=>c.keys()).then(l=>l.map(x=>new URL(x.url).pathname))')==['/static/mobile-offline.html']
  ctx.set_offline(True);p.goto(url+'/install?offline=1');assert p.get_by_text('重新连接').is_visible()
  ctx.set_offline(False);p.get_by_text('重新连接').click();p.wait_for_selector('#cm-steps',timeout=5000)
  ctx.close()
 b.close()
server.shutdown()
print('PASS')
