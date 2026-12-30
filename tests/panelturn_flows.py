"""Interactions through real rendered pages. HTTP is not intercepted by scenario code."""
import re
from playwright.sync_api import expect

def profiles(pg,base,navigate=None):
    def revisit(path):
        if navigate:
            navigate('hysteria' if path=='telegram' else 'telegram')
            navigate(path)
        else: pg.reload()
    for path in ('telegram','hysteria','amnezia','qwdtt'):
        name='Браузер-'+(path or 'telegram')
        navigate(path) if navigate else pg.goto(base+path)
        pg.click('#new')
        form=pg.locator('#dialog form').last
        form.locator('[name=name]').fill(name)
        if path=='qwdtt':
            form.locator('[name=hash]').fill('AbCdEfGh12345678')
            form.locator('[name=days]').fill('3')
        form.locator('button').last.click()
        row=pg.locator('#users [data-user]').filter(has_text=name)
        try: expect(row).to_have_count(1)
        except AssertionError:
            print('Profile create diagnostics:',path,pg.locator('#message').inner_text(),pg.locator('#dialog').get_attribute('open'),flush=True);raise
        # Approved mockup search and status filters: do not classify missing
        # service telemetry as online/offline, and keep the selected card in view.
        search=pg.get_by_role('searchbox',name='Поиск клиентов')
        filters=pg.get_by_label('Статус клиента')
        all_rows=pg.locator('#users button[data-user]')
        visible_rows=pg.locator('#users button[data-user]:visible')
        search.fill(name)
        expect(visible_rows).to_have_count(1)
        expect(row).to_have_attribute('aria-pressed','true')
        expect(pg.locator('#detail')).to_contain_text(name)
        search.fill('no-such-fixture-profile')
        expect(visible_rows).to_have_count(0)
        expect(pg.get_by_text('Совпадений нет',exact=True)).to_be_visible()
        expect(pg.locator('#detail')).to_be_hidden()
        search.fill('')
        expect(visible_rows).to_have_count(2)
        expected={}
        for el in all_rows.all():
            status=el.locator('.fc-status').inner_text()
            expected[el.get_attribute('data-user')]=status
        for opt in ('online','offline','paused'):
            filters.select_option(opt)
            def wanted(label):
                if opt=='online':return label=='● Онлайн' or label.startswith('● Подключено:')
                if opt=='offline':return label in ('○ Офлайн','○ Не подключён')
                return label in ('Ⅱ Приостановлен','Ⅱ Всё на паузе','Ⅱ Доступ отключён',
                                 '× Приостановлен','× Прокси на паузе')
            ids={k for k,label in expected.items() if wanted(label)}
            expect(visible_rows).to_have_count(len(ids))
            assert set(visible_rows.evaluate_all('rows=>rows.map(r=>r.dataset.user)'))==ids
        if path=='qwdtt':
            filters.select_option('soon')
            expect(visible_rows).to_have_count(1)
            expect(row).to_be_visible()
        filters.select_option('all')
        expect(visible_rows).to_have_count(2)
        row.click()
        uid=row.get_attribute('data-user')
        rename='[data-op=update]' if path=='qwdtt' else '[data-op=rename]' if path=='amnezia' else '[data-rename]'
        pg.locator('#detail '+rename).click()
        pg.locator('#dialog [name=name]').fill(name+' v2')
        pg.locator('#dialog form [name=name]').locator('xpath=ancestor::form').locator('button').last.click()
        named=pg.locator('#users [data-user]').filter(has_text=name+' v2')
        expect(named).to_have_count(1)
        revisit(path)
        expect(named).to_have_attribute('data-user',uid)
        named.click()
        if path in ('amnezia','qwdtt'):
            pg.once('dialog',lambda dlg:dlg.accept(name+' v2'))
            pg.locator('#detail [data-op=delete]').click()
        else:
            pg.locator('#detail [data-delete]').click()
            pg.fill('#deleteform [name=confirm_name]',name+' v2')
            pg.click('#deleteform button')
        expect(named).to_have_count(0)
        revisit(path)
        expect(pg.locator('#users [data-user]')).to_have_count(1)
        print('PASS: real profile CRUD '+(path or 'telegram'),flush=True)

def workflows(pg,base,st):
    pg.goto(base+'cascade')
    expect(pg.locator('#cascade-state')).to_contain_text('включён')
    expect(pg.locator('#cascade-config button')).to_be_disabled()
    st.fail.add('cascade')
    pg.click('#cascade-test')
    expect(pg.locator('#cascade-error')).to_contain_text('unavailable')
    expect(pg.locator('#cascade-message')).to_be_empty()
    st.fail.remove('cascade')
    pg.click('#cascade-test')
    expect(pg.locator('#cascade-message')).to_contain_text('прошла')
    pg.once('dialog',lambda dlg:dlg.accept())
    pg.click('#cascade-disable')
    expect(pg.locator('#cascade-state')).to_contain_text('каскад выключен')
    before=st.engine.read()
    pg.click('#cascade-config button')
    expect(pg.locator('#cascade-message')).to_contain_text('не изменены')
    assert st.engine.read()==before and before['exit_public_key']
    pg.reload()
    expect(pg.locator('#cascade-state')).to_contain_text('Узел подключён')
    pg.goto(base+'updates')
    expect(pg.locator('#up-version')).to_have_text('0.8.0')
    expect(pg.locator('#up-open')).to_be_hidden()
    st.fail.add('updates')
    pg.click('#up-check')
    expect(pg.locator('#up-state')).to_contain_text('Связь прервана')
    expect(pg.locator('#up-open')).to_be_hidden()
    st.fail.remove('updates')
    pg.goto(base+'backups')
    expect(pg.locator('#backup-status')).to_contain_text('Успешных загрузок пока нет')
    expect(pg.locator('#backup-now')).to_be_disabled()
    st.backup.update(connected=True,folder='fixture-folder',recipient='age1-fixture')
    pg.reload();expect(pg.locator('#backup-now')).to_be_enabled()
    st.fail.add('backup')
    pg.click('#backup-now')
    expect(pg.locator('#backup-error')).to_contain_text('unavailable')
    st.fail.remove('backup')
    pg.goto(base+'migration')
    expect(pg.locator('#migration-state')).to_contain_text('Сервер работает')
    expect(pg.locator('#migration-resume')).to_be_disabled()
    pg.goto(base+'buferturn')
    first,second=list(st.feeds)
    expect(pg.locator('#bt-feed option')).to_have_count(2)
    pg.select_option('#bt-feed',first); pg.select_option('#bt-issue-mode','offline')
    pg.fill('#bt-issue-space','a'*64);pg.fill('#bt-issue-invite','b'*64)
    st.fail.add('bufer')
    pg.click('#bt-issue-button');expect(pg.locator('#bt-retry')).to_be_visible()
    expect(pg.locator('#bt-result')).to_be_hidden()
    pg.select_option('#bt-feed',second)
    expect(pg.locator('#bt-retry')).to_be_hidden()
    assert [r[0] for r in st.issues]==[first]
    st.fail.remove('bufer')
    pg.fill('#bt-issue-space','c'*64);pg.fill('#bt-issue-invite','d'*64)
    pg.click('#bt-issue-button')
    expect(pg.locator('#bt-result')).to_be_visible()
    assert st.issues[-1]==(second,'c'*64,'d'*64)
    pg.goto(base+'svalka')
    expect(pg.locator('#svalka-status')).to_contain_text('Сервер работает')
    pg.fill('#svalka-create [name=email]','fixture@example.invalid')
    pg.fill('#svalka-create [name=password]','not-a-real-password')
    pg.click('#svalka-create button')
    expect(pg.locator('#svalka-users')).to_contain_text('fixture@example.invalid')
    st.fail.add('svalka');pg.click('#svalka-signup')
    expect(pg.locator('#svalka-error')).to_contain_text('unavailable')
    expect(pg.locator('#svalka-status')).not_to_have_text('Сервер работает.')
    st.fail.remove('svalka')
    print('PASS: cascade, updater, backups, migration, BuferTURN cross-feed, Svalka/PocketBase, honest failure states',flush=True)
