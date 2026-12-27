#!/usr/bin/env python3
"""Fresh-process startup scenarios for V2RayA Desktop (offscreen Qt + mock backend).

Scenarios:
  setup       First run with no v2rayA account: create the admin account in-app.
  empty       Signed in with zero configurations: empty states and first import.
  offline     Start with backend unreachable, then start it and let the app recover.
  configured  Start with a backend URL saved in settings (no CLI override).

Run:  QT_QPA_PLATFORM=offscreen python3 tests/e2e_startup.py <scenario>
"""
import os, sys, tempfile, time, argparse, socket, threading
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent; sys.path.insert(0,str(ROOT/'src')); sys.path.insert(0,str(ROOT))
ap=argparse.ArgumentParser(); ap.add_argument('scenario', choices=['setup','empty','offline','configured']); args=ap.parse_args()
tmp=Path(tempfile.mkdtemp(prefix='v2raya-startup-'))
(tmp/'home'/'Desktop').mkdir(parents=True)
os.environ['HOME']=str(tmp/'home'); os.environ['XDG_CONFIG_HOME']=str(tmp/'config'); os.environ['XDG_DATA_HOME']=str(tmp/'data')
os.environ['V2RAYA_DESKTOP_CONFIG_DIR']=str(tmp/'config'/'app'); os.environ['V2RAYA_DESKTOP_DATA_DIR']=str(tmp/'data'/'app'); os.environ['V2RAYA_DESKTOP_ALLOW_MULTI']='1'; os.environ['QT_QPA_PLATFORM']='offscreen'
from tests.mock_backend import MockV2RayA
mock=MockV2RayA(port=0).start()
url=mock.url
class Dummy:
    def __init__(self):
        self.s=socket.socket(); self.s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); self.s.bind(('127.0.0.1',0)); self.s.listen(5); self.port=self.s.getsockname()[1]
        threading.Thread(target=self._run,daemon=True).start()
    def _run(self):
        while True:
            try: c,_=self.s.accept(); c.close()
            except OSError: return
    def close(self):
        try: self.s.close()
        except OSError: pass
d=Dummy(); mock.state.state['ports'].update({'socks5':d.port,'http':0,'socks5WithPac':0,'httpWithPac':0,'vmess':0})
if args.scenario=='setup':
    mock.reset(has_accounts=False, keep_tokens=True)
    mock.state.state['ports'].update({'socks5':d.port,'http':0,'socks5WithPac':0,'httpWithPac':0,'vmess':0})
elif args.scenario=='empty':
    mock.reset(empty=True)
    mock.state.state['ports'].update({'socks5':d.port,'http':0,'socks5WithPac':0,'httpWithPac':0,'vmess':0})
elif args.scenario=='offline':
    pass
from v2raya_desktop.app import build_application, DesktopRuntime, RuntimeOptions
if args.scenario == 'configured':
    # Persist the backend URL in the app's own settings, then start with no
    # --backend-url override and no backend environment variable.  This guards
    # the path used by the installed desktop launcher.
    from v2raya_desktop.services.settings import SettingsStore
    store = SettingsStore(tmp/'config'/'app')
    store.update(backend_url=url)
    os.environ.pop('V2RAYA_DESKTOP_BACKEND_URL', None)
app=build_application(['startup','--allow-multiple'])
if args.scenario=='offline':
    mock.stop()
rt=DesktopRuntime(app, RuntimeOptions(backend_url=None if args.scenario=='configured' else url))
w=rt.window; w.resize(1200,700); rt.start()
checks=[]
def check(name, cond, extra=''):
    checks.append((name,bool(cond),extra)); print(('PASS' if cond else 'FAIL'),'-',name,(':: '+str(extra) if extra and not cond else ''))
def wait(cond, timeout=8, label=''):
    end=time.time()+timeout
    while time.time()<end:
        app.processEvents()
        if cond(): return True
        time.sleep(0.02)
    print('TIMEOUT',label); return False
def pump(t=0.15):
    end=time.time()+t
    while time.time()<end: app.processEvents(); time.sleep(0.01)
def login_fields(username='admin', password='v2raya-demo', remember=False):
    lp=w.login_page
    lp.username_field.setText(username); lp.password_field.setText(password)
    if lp.remember_checkbox is not None: lp.remember_checkbox.setChecked(remember)
    lp.submit_button.click()

if args.scenario=='offline':
    ok=wait(lambda: rt.controller.backend_state=='offline' and w.login_page._state_key==('offline','offline'), 6, 'offline login')
    pump(0.3)
    check('offline startup shows offline card', ok)
    check('offline card retry button present', w.login_page.retry_button is not None and w.login_page.retry_button.isEnabled())
    check('offline auto retry scheduled', rt.controller._boot_timer.isActive())
    w.grab().save('/tmp/dev-login-offline.png')
    mock.start()
    ok=wait(lambda: rt.controller.backend_state=='online' and w.login_page._state_key==('login',), 12, 'recover from offline startup')
    pump(0.3)
    check('offline startup recovers automatically', ok, (rt.controller.backend_state, w.login_page._state_key))
    check('login form appears after recovery', w.login_page.username_field is not None and w.login_page.submit_button is not None)
    login_fields(); wait(lambda: rt.controller.auth_state=='authenticated',8); pump(0.2)
    check('can sign in after recovery', rt.controller.auth_state=='authenticated')
elif args.scenario=='setup':
    ok=wait(lambda: rt.controller.backend_state=='online' and w.login_page._state_key==('setup',), 6, 'setup page')
    pump(0.3)
    check('first-run setup page shown', ok, w.login_page._state_key)
    check('setup fields present', w.login_page.username_field is not None and w.login_page.password_field is not None and w.login_page.confirm_field is not None)
    w.grab().save('/tmp/dev-setup.png')
    lp=w.login_page
    lp.username_field.setText('owner'); lp.password_field.setText('secret12'); lp.confirm_field.setText('secret99'); lp.submit_button.click(); pump(0.2)
    check('mismatched passwords rejected locally', lp._local_error=='The passwords don\'t match.', lp._local_error)
    lp.confirm_field.setText('secret12')
    if lp.remember_checkbox is not None: lp.remember_checkbox.setChecked(False)
    lp.submit_button.click()
    ok=wait(lambda: rt.controller.auth_state=='authenticated', 8, 'registered and signed in')
    pump(0.4)
    check('register creates account and signs in', ok and mock.snapshot()['has_accounts'] is True)
    check('new username is stored in mock backend', mock.state.state['username']=='owner', mock.state.state['username'])
    check('dashboard shows disconnected when tunnel is off', w.dashboard_page.hero_headline.text() in ('Ready when you are',) and w.dashboard_page.status_pill.text()=='Disconnected', (w.dashboard_page.hero_headline.text(), w.dashboard_page.status_pill.text()))
elif args.scenario=='empty':
    wait(lambda: rt.controller.backend_state=='online' and w.login_page._state_key==('login',), 6, 'login')
    login_fields(); wait(lambda: rt.controller.auth_state=='authenticated', 8); pump(0.3)
    check('signed in with empty configurations', rt.controller.auth_state=='authenticated')
    check('no server selected', rt.controller.selected_name=='')
    check('connect disabled with no server', not w.dashboard_page.power_button._enabled and w.dashboard_page.power_button._label=='Connect', (w.dashboard_page.power_button._label, w.dashboard_page.power_button._enabled))
    check('connect button has no selection action', w.dashboard_page.browse_button.isVisible())
    w._navigate('servers'); pump(0.3)
    sp=w.servers_page
    from PyQt6.QtWidgets import QLabel
    texts=[l.text() for l in sp.findChildren(QLabel)]
    check('servers empty state shown', 'No configurations yet' in texts, [t for t in texts if 'configuration' in t.lower()][:3])
    check('add configuration enabled', sp.add_button.isEnabled())
    sp.add_button.click if False else None
    # Add a manual share link via the controller to verify refresh; dialog itself is covered by E2E main.
    ok_result={}
    sp.controller.add_configuration('vmess://demo-link', lambda ok,msg: ok_result.update(ok=ok,msg=msg))
    wait(lambda: ok_result.get('ok') is True and rt.controller.busy_action is None, 8, 'add from empty')
    pump(0.4)
    check('configuration added from empty state', ok_result.get('ok') is True and len(rt.controller.touch.servers)==1, (ok_result, len(rt.controller.touch.servers)))
    # now connect should be possible after selection
    from v2raya_desktop.ui.pages.servers import ServerRow
    rows=sp.findChildren(ServerRow)
    check('imported server row rendered', len(rows)==1, len(rows))
    if rows:
        rows[0].use_button.click(); wait(lambda: rt.controller.selected_name!='' and rt.controller.busy_action is None, 6, 'select imported')
        pump(0.3)
        check('server can be selected', rt.controller.selected_name!='' and rt.controller.can_connect, (rt.controller.selected_name, rt.controller.can_connect))
        w._navigate('dashboard'); pump(0.2)
        check('connect enabled after selection', w.dashboard_page.power_button._enabled and w.dashboard_page.power_button._label=='Connect')

if args.scenario == 'configured':
    ok = wait(lambda: rt.controller.backend_state == 'online' and rt.controller.auth_state == 'unauthenticated' and w.login_page._state_key == ('login',), 6, 'configured login page')
    pump(0.2)
    check('saved backend URL used without override', rt.controller.backend_url == url, rt.controller.backend_url)
    check('login page appears using saved settings', ok and w.login_page._state_key == ('login',), (rt.controller.backend_state, rt.controller.auth_state, w.login_page._state_key))
print('FAILURES:', [c for c in checks if not c[1]])
print(f'RESULT: {sum(1 for c in checks if c[1])}/{len(checks)} passed')
rt.window.quit_application(); pump(0.2); mock.stop(); d.close()
sys.exit(1 if any(not c[1] for c in checks) else 0)
