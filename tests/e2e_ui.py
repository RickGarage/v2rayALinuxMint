#!/usr/bin/env python3
"""End-to-end UI test for V2RayA Desktop (offscreen Qt, mock v2rayA backend).

Exercises the real widgets, controller, theme, dialogs, background services and
error paths against tests/mock_backend.py.  No real v2rayA request is made and
no real keyring entry is written (the remember checkbox stays off).

Run:  QT_QPA_PLATFORM=offscreen python3 tests/e2e_ui.py
Screenshots and a results file are written to a temporary directory printed at
the end.
"""
import os, sys, tempfile, time, socket, threading
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'src')); sys.path.insert(0, str(ROOT))
tmp=Path(tempfile.mkdtemp(prefix='v2raya-e2e-ui-'))
SHOTS=tmp/'screenshots'; SHOTS.mkdir(parents=True, exist_ok=True)
(tmp/'home'/'Desktop').mkdir(parents=True)
os.environ['HOME']=str(tmp/'home')
os.environ['XDG_CONFIG_HOME']=str(tmp/'config'); os.environ['XDG_DATA_HOME']=str(tmp/'data')
os.environ['V2RAYA_DESKTOP_CONFIG_DIR']=str(tmp/'config'/'v2raya-desktop'); os.environ['V2RAYA_DESKTOP_DATA_DIR']=str(tmp/'data'/'v2raya-desktop')
os.environ['V2RAYA_DESKTOP_ALLOW_MULTI']='1'
os.environ['QT_QPA_PLATFORM']='offscreen'

class DummyPorts:
    def __init__(self, count=2):
        self.socks=[]; self.ports=[]
        for i in range(count):
            s=socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('127.0.0.1',0)); s.listen(5)
            self.socks.append(s); self.ports.append(s.getsockname()[1])
            threading.Thread(target=self._serve, args=(s,), daemon=True).start()
    def _serve(self, s):
        while True:
            try: c,_=s.accept(); c.close()
            except OSError: return
    def close(self):
        for s in self.socks:
            try: s.close()
            except OSError: pass

from tests.mock_backend import MockV2RayA
mock=MockV2RayA(port=0).start()
dummy=DummyPorts(2)
mock.state.state['ports'].update({'socks5':dummy.ports[0],'http':dummy.ports[1],'socks5WithPac':0,'httpWithPac':0,'vmess':0})
PORT=mock.port
print('mock', mock.url, 'dummy', dummy.ports)

from PyQt6.QtWidgets import QApplication, QDialog
from PyQt6.QtCore import QTimer
from v2raya_desktop.app import build_application, DesktopRuntime, RuntimeOptions
from v2raya_desktop.ui.pages.servers import ServerRow
from v2raya_desktop.ui.dialogs import AddConfigurationDialog, DeleteConfigurationDialog, UpdateSubscriptionDialog, ConfirmDialog
from v2raya_desktop.ui import theme as theme_mod

app=build_application(['e2e-ui','--allow-multiple'])
rt=DesktopRuntime(app, RuntimeOptions(backend_url=mock.url))
w=rt.window; w.resize(1200,700); rt.start()
results=[]
def check(name, cond, extra=''):
    results.append((name, bool(cond), extra))
    print(('PASS' if cond else 'FAIL'), '-', name, (':: '+str(extra) if extra and not cond else ''))
def wait(cond, timeout=8, label=''):
    end=time.time()+timeout
    while time.time()<end:
        app.processEvents()
        if cond(): return True
        time.sleep(0.02)
    print('TIMEOUT:', label)
    return False
def pump(sec=0.1):
    end=time.time()+sec
    while time.time()<end:
        app.processEvents(); time.sleep(0.01)
def find_row(page, name):
    for row in page.findChildren(ServerRow):
        if row.server.display_name == name:
            return row
    return None
def modal_action(action, delay=120, tries=0):
    def poll():
        dlg=QApplication.activeModalWidget()
        if dlg is None:
            QTimer.singleShot(30, poll); return
        try: action(dlg)
        except Exception as e:
            print('modal action error:', type(e).__name__, e)
            try:
                if isinstance(dlg, QDialog): dlg.reject()
            except Exception: pass
    QTimer.singleShot(delay, poll)

# --- login page
ok=wait(lambda: rt.controller.backend_state=='online' and rt.controller.auth_state=='unauthenticated', 6, 'login page')
check('login page shows', ok and w.stack.currentWidget() is w.login_page)
lp=w.login_page
lp.username_field.setText('admin'); lp.password_field.setText('wrong'); lp.remember_checkbox.setChecked(False); lp.submit_button.click()
wait(lambda: lp.error_label is not None and lp.error_label.isVisible() and not rt.controller.login_busy, 5, 'invalid login error')
pump(0.1)
check('invalid login shows inline error', lp.error_label is not None and lp.error_label.isVisible(), lp.error_label.text() if lp.error_label else '')
check('invalid login message', lp.error_label is not None and 'Incorrect' in lp.error_label.text(), lp.error_label.text() if lp.error_label else '')
check('password cleared after bad login', lp.password_field.text()=='' if lp.password_field else False)
lp.username_field.setText('admin'); lp.password_field.setText('v2raya-demo'); lp.remember_checkbox.setChecked(False); lp.submit_button.click()
ok=wait(lambda: rt.controller.auth_state=='authenticated', 8, 'authenticated')
pump(0.3)
check('login succeeds', ok and w.stack.currentWidget() is w.shell)
check('initial selection resolved', rt.controller.selected_name=='Amsterdam-01', rt.controller.selected_name)
check('sidebar shows backend online', w.sidebar._status_title.text()=='Backend online', w.sidebar._status_title.text())
check('dashboard selected card', w.dashboard_page.hero_headline.text()=='Ready when you are', w.dashboard_page.hero_headline.text())
w.grab().save(str(SHOTS/'dashboard.png'))

# --- proxy health
wait(lambda: not rt.proxy_health.checking and rt.proxy_health.last_checked is not None, 4, 'proxy health')
pump(0.1)
st={ep.key: rt.proxy_health.status_for(ep.key) for ep in rt.proxy_health.endpoints}
check('proxy health detects dummy listeners', st.get('socks5') is True and st.get('http') is True, st)
check('proxy card footer shows check', 'TCP checked' in w.dashboard_page._proxy_footer.text(), w.dashboard_page._proxy_footer.text())
w.grab().save(str(SHOTS/'dashboard-checked.png'))

# --- server selection disconnected
w._navigate('servers'); pump(0.2)
row=find_row(w.servers_page, 'Reykjavik Edge')
check('server rows rendered', row is not None)
if row: row.use_button.click()
wait(lambda: rt.controller.selected_name=='Reykjavik Edge' and rt.controller.busy_action is None, 5, 'select Reykjavik')
pump(0.2)
check('select server while disconnected', rt.controller.selected_name=='Reykjavik Edge' and mock.snapshot()['connected'][0]['_type']=='server', mock.snapshot()['connected'])
check('summary reflects selection', 'Reykjavik Edge' in w.servers_page.summary_title.text(), w.servers_page.summary_title.text())
w.grab().save(str(SHOTS/'servers.png'))

# --- connect via dashboard
w._navigate('dashboard'); pump(0.1)
w.dashboard_page.power_button.clicked.emit()
wait(lambda: rt.controller.running and rt.controller.busy_action is None and rt.controller.connection_state=='connected', 8, 'connected')
pump(0.3)
check('connect works', rt.controller.running and mock.snapshot()['running'])
check('dashboard connected UI', w.dashboard_page.status_pill.text()=='Connected' and w.dashboard_page.hero_headline.text()=="You're protected", (w.dashboard_page.status_pill.text(), w.dashboard_page.hero_headline.text()))
wait(lambda: w.dashboard_page.duration_label.text() != 'Observed for 00:00:00', 4, 'duration tick')
check('duration ticks', '00:00:00' not in w.dashboard_page.duration_label.text(), w.dashboard_page.duration_label.text())
check('duration row visible', w.dashboard_page.duration_row.isVisible())
w.grab().save(str(SHOTS/'dashboard-connected.png'))

# --- select while connected via dialog
w._navigate('servers'); pump(0.2)
def confirm_switch(dlg):
    print('confirm dialog:', type(dlg).__name__, getattr(dlg,'confirm_button',None) is not None)
    if isinstance(dlg, ConfirmDialog):
        dlg.confirm_button.click()
    else:
        dlg.reject()
row=find_row(w.servers_page, 'Oslo Relay')
modal_action(confirm_switch, 150)
if row: row.use_button.click()
pump(0.2)
ok=wait(lambda: rt.controller.selected_name=='Oslo Relay' and rt.controller.running and rt.controller.busy_action is None and rt.controller.connection_state=='connected', 8, 'switch while connected')
pump(0.3)
check('switch while connected', ok and mock.snapshot()['connected'][0]['id']==2, (mock.snapshot()['connected'], rt.controller.selected_name, rt.controller.connection_state))
w.grab().save(str(SHOTS/'servers-connected.png'))

# --- add config (success)
def fill_add(dlg):
    if not isinstance(dlg, AddConfigurationDialog):
        dlg.reject(); return
    dlg.editor.setPlainText('https://provider.example/sub')
    dlg.import_button.click()
modal_action(fill_add, 150)
w.servers_page._add_configuration()
wait(lambda: mock.snapshot()['subscription_count']==3 and rt.controller.busy_action is None, 8, 'import success')
pump(0.4)
check('add subscription updates backend', mock.snapshot()['subscription_count']==3, mock.snapshot())
check('new subscription rendered', any('provider.example' in (s.label+s.host) for s in rt.controller.touch.subscriptions), [s.label for s in rt.controller.touch.subscriptions])

# --- add config (failure, inline, cancel)
def fill_bad(dlg):
    if not isinstance(dlg, AddConfigurationDialog):
        dlg.reject(); return
    dlg.editor.setPlainText('invalid://definitely-bad')
    dlg.import_button.click()
    def check_err():
        if dlg.isVisible():
            print('add error shown:', dlg.error_label.isVisible(), dlg.error_label.text())
            check('add failure shows inline error', dlg.error_label.isVisible() and 'couldn' in dlg.error_label.text().lower(), dlg.error_label.text())
            dlg.cancel_button.click()
        else:
            QTimer.singleShot(40, check_err)
    QTimer.singleShot(500, check_err)
modal_action(fill_bad, 150)
w.servers_page._add_configuration()
pump(0.5)
check('cancel keeps backend unchanged', mock.snapshot()['subscription_count']==3, mock.snapshot())

# --- delete the imported subscription (dialog + controller + backend)
imported_sub = next((s for s in rt.controller.touch.subscriptions if 'provider.example' in s.label), None)
check('imported subscription present before delete', imported_sub is not None)
def confirm_delete_sub(dlg):
    if isinstance(dlg, DeleteConfigurationDialog):
        dlg.delete_button.click()
    else:
        dlg.reject()
if imported_sub:
    modal_action(confirm_delete_sub, 150)
    w.servers_page._delete_subscription(imported_sub)
    wait(lambda: mock.snapshot()['subscription_count'] == 2 and rt.controller.busy_action is None, 8, 'subscription delete done')
    pump(0.4)
check('delete subscription removes it and its nodes', mock.snapshot()['subscription_count'] == 2 and not any('provider.example' in s.label for s in rt.controller.touch.subscriptions), (mock.snapshot(), [s.label for s in rt.controller.touch.subscriptions]))

# --- search
w.servers_page.search_field.setText('oslo'); pump(0.3)
check('search filters list', w.servers_page.count_label.text().startswith('1 of '), w.servers_page.count_label.text())
w.servers_page.search_field.setText('zzzz'); pump(0.2)
check('search empty state', 'Nothing matches' in [l.text() for l in w.servers_page.findChildren(__import__('PyQt6.QtWidgets', fromlist=['QLabel']).QLabel)], w.servers_page.count_label.text())
w.servers_page.search_field.setText(''); pump(0.3)

# --- delete standalone server
target=None
for row in w.servers_page.findChildren(ServerRow):
    if row.server.display_name=='Tokyo Core': target=row.server
check('Tokyo server present', target is not None)
def confirm_delete(dlg):
    if isinstance(dlg, DeleteConfigurationDialog):
        print('delete dialog:', dlg.delete_button.text())
        dlg.delete_button.click()
    else:
        dlg.reject()
if target:
    modal_action(confirm_delete, 150)
    w.servers_page._delete_server(target)
    wait(lambda: mock.snapshot()['server_count']==2 and rt.controller.busy_action is None, 8, 'delete done')
    pump(0.4)
check('delete server works', mock.snapshot()['server_count']==2, mock.snapshot())

# --- update subscription
sub = next((s for s in rt.controller.touch.subscriptions if s.label=='Aurora Network'), None)
check('Aurora sub present', sub is not None)
def confirm_update(dlg):
    if isinstance(dlg, UpdateSubscriptionDialog):
        print('update dialog:', dlg.update_button.text())
        dlg.update_button.click()
    else:
        dlg.reject()
if sub:
    modal_action(confirm_update, 150)
    w.servers_page._update_subscription(sub)
    wait(lambda: any('(refreshed)' in s.name for s in rt.controller.touch.all_servers()) and rt.controller.busy_action is None, 8, 'update done')
    pump(0.4)
check('update subscription refreshes nodes', any('(refreshed)' in s.name for s in rt.controller.touch.all_servers()))

# --- manual refresh button performs a real GET /api/touch, then disconnects
before_refresh = len(mock.state.request_log)
w.servers_page.refresh_button.click()
pump(0.1)
ok = wait(lambda: len([r for r in mock.state.request_log[before_refresh:] if r['path'] == '/api/touch']) >= 1 and not rt.controller.manual_refreshing, 6, 'manual refresh')
pump(0.3)
check('Refresh button triggers a real /api/touch fetch', ok, (rt.controller.manual_refreshing, mock.state.request_log[before_refresh:]))
check('Refresh button returns to its idle label', w.servers_page.refresh_button.text() == 'Refresh' and w.servers_page.refresh_button.isEnabled(), (w.servers_page.refresh_button.text(), w.servers_page.refresh_button.isEnabled()))

# --- disconnect
w._navigate('dashboard'); pump(0.2)
w.dashboard_page.power_button.clicked.emit()
ok=wait(lambda: not rt.controller.running and rt.controller.busy_action is None and rt.controller.connection_state=='disconnected', 8, 'disconnected')
pump(0.3)
check('disconnect works', ok and not mock.snapshot()['running'], (rt.controller.connection_state, mock.snapshot()['running']))
check('dashboard disconnected UI', w.dashboard_page.status_pill.text()=='Disconnected', w.dashboard_page.status_pill.text())

# --- export results so far, then settings etc.
print('\n--- PART 1 done; failures:', [r for r in results if not r[1]])
(tmppath:=tmp/'partial_results.txt').write_text('\n'.join(f'{n}: {ok} {e}' for n,ok,e in results))
# keep app running for further manual steps? finish cleanly

# ============================== PART 2 ==============================
print('\n--- PART 2 ---')

# --- reconnect for expiry + offline tests
w._navigate('dashboard'); pump(0.2)
w.dashboard_page.power_button.clicked.emit()
wait(lambda: rt.controller.running and rt.controller.busy_action is None and rt.controller.connection_state=='connected', 8, 'connected again')
pump(0.3)
check('reconnect before expiry', rt.controller.running and mock.snapshot()['running'])

# --- session expiry keeps VPN running; login again restores view
mock.expire_tokens()
rt.controller.refresh_now(manual=True)
ok=wait(lambda: rt.controller.auth_state=='unauthenticated' and w.stack.currentWidget() is w.login_page, 8, 'expired to login')
pump(0.4)
check('expired session goes to login', ok)
check('expired login page shows notice', w.login_page._state_key==('login',) and 'expired' in (w.login_page._notice_text or '').lower(), (w.login_page._state_key, w.login_page._notice_text))
check('expiry leaves backend tunnel running', mock.snapshot()['running'] is True, mock.snapshot())
check('expiry clears local selected cache', rt.controller.touch.server_count==0)
lp=w.login_page
lp.username_field.setText('admin'); lp.password_field.setText('v2raya-demo')
if lp.remember_checkbox is not None: lp.remember_checkbox.setChecked(False)
lp.submit_button.click()
wait(lambda: rt.controller.auth_state=='authenticated', 8, 'login after expiry')
pump(0.5)
check('login after expiry restores connected state', rt.controller.running and rt.controller.connection_state=='connected', (rt.controller.running, rt.controller.connection_state))
check('dashboard shows connected after expiry', w.dashboard_page.status_pill.text()=='Connected', w.dashboard_page.status_pill.text())

# --- backend offline while authenticated, then recovery
mock.stop()
rt.controller.refresh_now(manual=True)
ok=wait(lambda: rt.controller.backend_state=='offline' and rt.controller.auth_state=='authenticated', 6, 'offline state')
pump(0.4)
check('backend offline detected while authenticated', ok)
check('offline banner visible', w._banner_wrap.isVisible(), w._banner_wrap.isVisible())
check('hero shows reconnecting while offline', w.dashboard_page.status_pill.text()=='Reconnecting', w.dashboard_page.status_pill.text())
check('power button shows reconnecting', w.dashboard_page.power_button._label=='Reconnecting…' and not w.dashboard_page.power_button._enabled, w.dashboard_page.power_button._label)
check('offline disables add button', not w.servers_page.add_button.isEnabled())
check('sidebar shows backend offline', w.sidebar._status_title.text()=='Backend offline', w.sidebar._status_title.text())
w.grab().save(str(SHOTS/'offline.png'))
# bring the same state back on the same port
mock.start()
ok=wait(lambda: rt.controller.backend_state=='online' and rt.controller.running and rt.controller.connection_state=='connected', 12, 'offline recovery')
pump(0.4)
check('backend recovery restores connected state', ok, (rt.controller.backend_state, rt.controller.running, rt.controller.connection_state))
check('offline banner hidden after recovery', not w._banner_wrap.isVisible())
check('sidebar online after recovery', w.sidebar._status_title.text()=='Backend online', w.sidebar._status_title.text())

# disconnect before settings tests
w.dashboard_page.power_button.clicked.emit()
wait(lambda: not rt.controller.running and rt.controller.busy_action is None, 8, 'disconnected before settings')
pump(0.3)

# --- settings / appearance
w._navigate('settings'); pump(0.3)
wait(lambda: rt.controller.routing_setting is not None, 5, 'routing info')
wait(lambda: not rt.proxy_health.checking and rt.proxy_health.last_checked is not None, 5, 'proxy check settings')
pump(0.4)
sp=w.settings_page
check('settings theme cards', set(sp.theme_choices)=={'dark','light','system'})
check('routing loaded in diagnostics', 'Profile: Allowlist' in sp.diag_values['routing'].text(), sp.diag_values['routing'].text())
for _ in range(5): app.processEvents(); time.sleep(0.02)
# proxy rows show Available
from PyQt6.QtWidgets import QLabel
from v2raya_desktop.ui.components import Pill
proxy_texts=[p.text() for p in sp.findChildren(Pill)]
check('proxy rows show Available', proxy_texts.count('Available')>=2, proxy_texts)
w.grab().save(str(SHOTS/'settings-dark.png'))

# switch to light and verify
sp.theme_choices['light'].click(); pump(0.4)
check('light theme applies', theme_mod.theme_manager().effective_name=='light', theme_mod.theme_manager().effective_name)
check('light mode setting persisted', rt.settings_store.settings.theme=='light', rt.settings_store.settings.theme)
check('light stylesheet active', '#F2F5FA' in app.styleSheet())
w._navigate('dashboard'); pump(0.4)
w.grab().save(str(SHOTS/'dashboard-light.png'))
w._navigate('settings'); pump(0.3)
w.grab().save(str(SHOTS/'settings-light.png'))
# system follows real desktop theme (dark in this test environment)
sp.theme_choices['system'].click(); pump(0.4)
check('system theme resolves', theme_mod.theme_manager().mode=='system' and theme_mod.theme_manager().effective_name in ('dark','light'), (theme_mod.theme_manager().mode, theme_mod.theme_manager().effective_name))
check('system hint shown', 'System currently resolves' in sp.theme_hint.text(), sp.theme_hint.text())
sp.theme_choices['dark'].click(); pump(0.3)
check('back to dark', theme_mod.theme_manager().effective_name=='dark')
# light audit labels (switch again just for checks then back)
sp.theme_choices['light'].click(); pump(0.3)
w._navigate('about'); pump(0.3)
w.grab().save(str(SHOTS/'about-light.png'))
w._navigate('servers'); pump(0.3)
w.grab().save(str(SHOTS/'servers-light.png'))
w._navigate('traffic'); pump(0.3)
w.grab().save(str(SHOTS/'traffic-light.png'))
sp.theme_choices['dark'].click(); pump(0.3)

# --- startup toggle + autostart
sp.launch_toggle.click(); pump(0.3)
auto_file=tmp/'config'/'autostart'/'v2raya-desktop.desktop'
check('autostart file created', auto_file.exists(), auto_file)
if auto_file.exists():
    txt=auto_file.read_text()
    check('autostart Exec points at source', str(ROOT/'src'/'main.py') in txt and '--minimized' not in txt, txt)
    check('autostart owned marker', 'X-V2RayA-Desktop-Owned=true' in txt)
    check('autostart setting saved', rt.settings_store.settings.launch_at_startup is True)
check('start minimized disabled without tray', not sp.start_minimized_toggle.isEnabled() and not sp.minimize_toggle.isEnabled())
sp.launch_toggle.click(); pump(0.3)
check('autostart file removed on toggle off', not auto_file.exists())
check('autostart setting false', rt.settings_store.settings.launch_at_startup is False)

# --- diagnostics
sp.run_diag_button.click(); pump(0.2)
ok=wait(lambda: not sp._diag_running, 10, 'diagnostics finished')
pump(0.3)
check('diagnostics finish', ok and sp._diag_last_run is not None)
check('diagnostics backend value', 'Online' in sp.diag_values['backend'].text() and 'v2rayA 2.4.20' in sp.diag_values['v2raya'].text(), (sp.diag_values['backend'].text(), sp.diag_values['v2raya'].text()))
check('diagnostics proxy values', 'Available' in sp.proxy_footer.text() or 'checked' in sp.proxy_footer.text().lower(), sp.proxy_footer.text())
sp.copy_report_button.click(); pump(0.2)
report=sp._last_report
check('diagnostic report generated', 'V2RayA Desktop diagnostics' in report and 'v2rayA version: 2.4.20' in report, report[:160])
check('report redacts sensitive details', 'secret-token-value' not in report and 'aurora.example' not in report and 'admin' not in report.lower() and 'mock-jwt' not in report)
check('report includes proxy addresses', str(dummy.ports[0]) in report and 'SOCKS5' in report)
w.grab().save(str(SHOTS/'settings-diagnostics.png'))

# --- sign out keeps mock running state unaffected (disconnected currently), login page
def confirm_logout(dlg):
    if isinstance(dlg, ConfirmDialog):
        dlg.confirm_button.click()
    else:
        dlg.reject()
modal_action(confirm_logout, 150)
sp.sign_out_button.click()
ok=wait(lambda: rt.controller.auth_state=='unauthenticated' and w.stack.currentWidget() is w.login_page, 6, 'signed out')
pump(0.3)
check('sign out returns to login', ok)
check('sign out did not touch backend', mock.snapshot()['has_accounts'] and not mock.snapshot()['running'])
lp=w.login_page
lp.username_field.setText('admin'); lp.password_field.setText('v2raya-demo')
if lp.remember_checkbox is not None: lp.remember_checkbox.setChecked(False)
lp.submit_button.click()
wait(lambda: rt.controller.auth_state=='authenticated', 8, 'login after sign out')
pump(0.4)
# navigate to about and test version copy
w._navigate('about'); pump(0.3)
check('about version pill', w.about_page.version_pill.text()=='v1.0.0', w.about_page.version_pill.text())
w.about_page.copy_version_button.click(); pump(0.2)
clip=QApplication.clipboard().text()
check('about copies version info', 'V2RayA Desktop 1.0.0' in clip and 'v2rayA 2.4.20' in clip, clip)
check('about open panel enabled when online', w.about_page.open_panel_button.isEnabled())
w.grab().save(str(SHOTS/'about-dark.png'))
# traffic
w._navigate('traffic'); pump(0.5)
check('traffic usage rendered', w.traffic_page._usage_sig is not None and len(w.traffic_page._usage_sig)>=2, w.traffic_page._usage_sig)
w.grab().save(str(SHOTS/'traffic-dark.png'))

# --- backend address dialog validation (no controller change / no writes)
from v2raya_desktop.ui.dialogs import BackendAddressDialog
dlg = BackendAddressDialog(w, rt.controller.backend_url)
dlg.show(); pump(0.15)
dlg.field.setText('ftp://not-allowed'); dlg._submit(); pump(0.1)
check('backend address rejects non-http scheme', dlg.url is None and dlg.error_label.isVisible(), (dlg.url, dlg.error_label.text()))
dlg.field.setText('127.0.0.1:2017/'); dlg._submit(); pump(0.15)
check('backend address normalizes input', dlg.url == 'http://127.0.0.1:2017', dlg.url)
dlg.deleteLater(); pump(0.1)

# --- resize tests
for (ww,hh) in [(1040,640),(1360,760),(1180,700)]:
    w.resize(ww,hh); pump(0.3)
    for pname in ['dashboard','servers','traffic','settings','about']:
        w._navigate(pname, persist=False); pump(0.2)
        page=w.pages[pname]
        if hasattr(page,'scroll'):
            vp=page.scroll.viewport().width(); cw=page.content.width()
            check(f'no horizontal overflow {pname} @{ww}', page.scroll.horizontalScrollBar().maximum()==0 and cw<=vp+1, (vp,cw,page.scroll.horizontalScrollBar().maximum()))
w.resize(1200,700); pump(0.3)
check('window min size enforced', w.minimumWidth()==1040 and w.minimumHeight()==640, (w.minimumWidth(), w.minimumHeight()))

# --- close without tray should quit (and never call backend disconnect)
before=mock.state.request_log.copy()
w.close(); pump(0.4)
check('close without tray sets quitting', w._quitting is True)
check('quit sends no disconnect request', not any(r['path']=='/api/v2ray' and r['method']=='DELETE' for r in mock.state.request_log[len(before):]), mock.state.request_log[-5:])
check('backend running state untouched by quit', mock.snapshot()['running'] is False)  # was disconnected; no writes
print('\n--- FINAL failures:', [r for r in results if not r[1]])
(tmp/'results.txt').write_text('\n'.join(f'{n}: {ok} {e}' for n,ok,e in results))
app.processEvents(); time.sleep(0.2)
mock.stop(); dummy.close()
print('Screenshots & results:', tmp)
print(f"RESULT: {sum(1 for _, ok_, _ in results if ok_)}/{len(results)} passed")
sys.exit(0 if all(ok_ for _, ok_, _ in results) else 1)
