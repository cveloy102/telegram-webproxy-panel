"""Real browser interactions across the six management routes (synthetic daemon boundaries)."""
import re
from playwright.sync_api import expect

MGMT=('cascade','backups','migration','updates','svalka','buferturn')
def management(pg,base,st,requests,delay_post):
    def assert_shell():
        assert pg.evaluate("window.__docCheck==='stable'&&window.__navHeader===document.querySelector('.fc-header')")
        expect(pg.locator('#rm-open')).to_be_visible()
        expect(pg.locator('#rm-open .rm-dial').first.locator('b')).to_have_text(re.compile(r'^(12|34)%$'))
    def action(path):
        pg.click('.pt-menu')
        pg.locator('#pt-menu a[href="/control/'+path+'"]').click()
    def change(path):
        if pg.url!=base+path:
            if path in MGMT:
                with pg.expect_response(lambda r:r.url==base+path and r.request.resource_type=='fetch') as fresh:
                    action(path)
                html=fresh.value.text()
                assert 'id="rm-cluster"' in html and ('>12%</b>' in html or '>34%</b>' in html),path
            else:
                pg.locator('.fc-protocol[href="/control/'+path+'"]').click()
        expect(pg).to_have_url(base+path)
        assert_shell()
    docs0=sum(d=='document' for _,d in requests)
    selectors={
       'cascade':'#cascade-state','backups':'#backup-status','migration':'#migration-state',
       'updates':'#up-page','svalka':'#svalka-status','buferturn':'#bt-status'}
    for path in MGMT:
        change(path);expect(pg.locator(selectors[path])).to_be_visible()
    # Browser history moves between management and protocols in the same document.
    change('cascade');change('backups');pg.go_back();expect(pg).to_have_url(base+'cascade');assert_shell()
    pg.go_forward();expect(pg).to_have_url(base+'backups');assert_shell()
    change('cascade')
    expect(pg.locator('#cascade-state')).to_contain_text('включён')
    pg.click('#cascade-test');expect(pg.locator('#cascade-message')).to_contain_text('прошла')
    pg.once('dialog',lambda d:d.accept());pg.click('#cascade-disable')
    expect(pg.locator('#cascade-state')).to_contain_text('каскад выключен')
    previous=st.engine.read()
    pg.click('#cascade-config button');expect(pg.locator('#cascade-message')).to_contain_text('не изменены')
    assert st.engine.read()==previous and previous['exit_public_key']
    # Unsubmitted edit is never silently lost; refusing leaves the same page/form.
    pg.fill('#cascade-name','Unsaved fixture')
    pg.once('dialog',lambda d:d.dismiss()); action('backups')
    expect(pg).to_have_url(base+'cascade');expect(pg.locator('#cascade-name')).to_have_value('Unsaved fixture')
    pg.once('dialog',lambda d:d.accept());pg.locator('#pt-menu a[href="/control/backups"]').click()
    expect(pg).to_have_url(base+'backups');assert_shell()
    # Form submission must still reach the real authenticated API, once.
    expect(pg.locator('#backup-settings [name=folder]')).to_have_value('')
    pg.fill('#backup-settings [name=folder]','fixture-directory')
    pg.fill('#backup-settings [name=recipient]','age1-fixture')
    pg.locator('#backup-settings [name=automatic]').check()
    delay_post[0]='/control/api/backup/action'
    with pg.expect_request(lambda r:r.url.endswith('/control/api/backup/action') and r.method=='POST'):
        pg.locator('#backup-settings button[type=submit]').click()
    # Navigation while the mutation is in flight must not abort it.
    pg.once('dialog',lambda d:d.accept())
    action('migration')
    expect(pg).to_have_url(base+'backups')
    expect(pg.locator('#backup-settings-feedback')).to_contain_text('Настройки сохранены')
    assert st.backup['folder']=='fixture-directory' and st.backup['recipient']=='age1-fixture' and st.backup['automatic']
    delay_post[0]=None
    assert st.management_ops.count(('backup','configure'))==1
    # Close menu after the deliberate blocked transition, then interact.
    if pg.locator('#pt-menu').is_visible():pg.keyboard.press('Escape')
    pg.locator('details:has(#backup-connect) > summary').click()
    pg.fill('#backup-connect [name=token]','synthetic-test-token')
    pg.locator('#backup-connect button').click()
    expect(pg.locator('#backup-connect-feedback')).to_contain_text('Токен сохранён')
    expect(pg.locator('#backup-now')).to_be_enabled()
    pg.click('#backup-now')
    for _ in range(50):
        if ('backup','manual') in st.management_ops:break
        pg.wait_for_timeout(50)
    assert ('backup','manual') in st.management_ops
    pg.fill('#backup-settings [name=folder]','discard-me')
    pg.once('dialog',lambda d:d.dismiss());pg.go_back()
    expect(pg).to_have_url(base+'backups');expect(pg.locator('#backup-settings [name=folder]')).to_have_value('discard-me')
    pg.fill('#backup-settings [name=folder]','fixture-directory')
    change('migration')
    # No stale backup poll from old subtree.
    mark=len(requests);pg.wait_for_timeout(5200)
    assert not any(p=='/control/api/backup/state' for p,d in requests[mark:]),requests[mark:]
    expect(pg.locator('#migration-state')).to_contain_text('Сервер работает')
    pg.fill('#migration-confirm','fixture.example.invalid')
    pg.once('dialog',lambda d:d.accept());pg.click('#migration-stop')
    expect(pg.locator('#migration-state')).to_contain_text('Сервер остановлен')
    assert st.migration['phase']=='stopped'
    pg.fill('#migration-confirm','fixture.example.invalid')
    pg.once('dialog',lambda d:d.accept());pg.click('#migration-resume')
    expect(pg.locator('#migration-state')).to_contain_text('Сервер работает')
    assert st.migration['phase']=='running'
    assert st.management_ops.count(('migration','migration_stop'))==1 and st.management_ops.count(('migration','migration_resume'))==1
    change('updates')
    expect(pg.locator('#up-version')).to_have_text('0.8.0')
    before=st.management_ops.count(('updates','updates.check'))
    pg.click('#up-check')
    pg.wait_for_function("document.querySelector('#up-check').disabled")
    # Flask response proves the command crossed the fixture boundary.
    for _ in range(50):
        if st.management_ops.count(('updates','updates.check'))==before+1:break
        pg.wait_for_timeout(50)
    assert st.management_ops.count(('updates','updates.check'))==before+1
    change('svalka')
    expect(pg.locator('#svalka-status')).to_contain_text('Сервер работает')
    pg.fill('#svalka-create [name=email]','navigation-fixture@example.invalid')
    pg.fill('#svalka-create [name=password]','synthetic-password')
    pg.click('#svalka-create button')
    expect(pg.locator('#svalka-users')).to_contain_text('navigation-fixture@example.invalid')
    pg.once('dialog',lambda d:d.accept())
    pg.locator('#svalka-users li').filter(has_text='navigation-fixture@example.invalid').get_by_role('button',name='Удалить').click()
    expect(pg.locator('#svalka-users')).not_to_contain_text('navigation-fixture@example.invalid')
    change('buferturn')
    expect(pg.locator('#bt-feed option')).to_have_count(2)
    pg.select_option('#bt-create-mode','offline')
    pg.fill('#bt-name','Fixture navigation feed');pg.fill('#bt-create-space','a'*64)
    pg.click('#bt-create-button');expect(pg.locator('#bt-feed option')).to_have_count(3)
    assert ('bufer','create') in st.management_ops
    pg.select_option('#bt-issue-mode','offline')
    pg.fill('#bt-issue-space','b'*64);pg.fill('#bt-issue-invite','c'*64)
    pg.click('#bt-issue-button');expect(pg.locator('#bt-result')).to_be_visible()
    assert st.issues[-1][1:]==('b'*64,'c'*64)
    pg.click('#bt-clear-result')
    pg.fill('#bt-issue-space','');pg.fill('#bt-issue-invite','')
    # A generated local recovery code must not survive disposal.
    pg.select_option('#bt-create-mode','here');pg.fill('#bt-name','Unsaved local draft')
    pg.click('#bt-create-button');expect(pg.locator('#bt-recovery')).to_be_visible()
    pg.evaluate("()=>{window.__oldDraft=document.querySelector('#bt-recovery-code')}")
    assert pg.evaluate("window.__oldDraft.textContent.startsWith('ct2.')")
    pg.once('dialog',lambda d:d.dismiss());action('cascade')
    expect(pg).to_have_url(base+'buferturn');expect(pg.locator('#bt-recovery')).to_be_visible()
    pg.once('dialog',lambda d:d.accept());pg.locator('#pt-menu a[href="/control/cascade"]').click()
    expect(pg).to_have_url(base+'cascade')
    assert pg.evaluate("!window.__oldDraft.isConnected && window.__oldDraft.textContent===''")
    pg.evaluate("delete window.__oldDraft")
    assert_shell()
    change('buferturn');expect(pg.locator('#bt-recovery')).to_be_hidden()
    expect(pg.locator('#bt-name')).to_have_value('')
    expect(pg.locator('#bt-feed option')).to_have_count(3)
    change('backups')
    expect(pg.locator('#backup-settings [name=folder]')).to_have_value('fixture-directory')
    # Missing optional daemon state is honest; stale success isn't retained.
    change('hysteria');st.fail.add('svalka')
    change('svalka');expect(pg.locator('#svalka-status')).to_contain_text('Нет свежих данных')
    expect(pg.locator('#svalka-create button')).to_be_disabled()
    st.fail.remove('svalka');change('hysteria')
    st.fail.add('bufer_state');change('buferturn')
    expect(pg.locator('#bt-create-button')).to_be_disabled();expect(pg.locator('#bt-error')).not_to_be_empty()
    st.fail.remove('bufer_state');change('hysteria');change('buferturn')
    expect(pg.locator('#bt-feed option')).to_have_count(3)
    change('hysteria')
    assert docs0==sum(d=='document' for _,d in requests)
    print('PASS: all six management routes soft, same header, real authenticated fixture mutations, unsaved forms, in-flight POST, history, secret disposal, unavailable states',flush=True)
