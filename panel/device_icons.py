"""Owner-only icon catalogue. Uploaded bytes never become static assets."""
import hashlib
import io
import json
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import abort, jsonify, request, Response
from PIL import Image, ImageOps

ROOT = Path(__file__).parent / 'device-icons'
STOCK = {p.stem: p for p in ROOT.glob('*.ico')}
MAX_UPLOAD = 2 * 1024**2
MAX_COUNT = 128
MAX_STORAGE = 16 * 1024**2
BASE = '/control/api/device-icons'
TYPES = {'PNG': {'image/png'}, 'JPEG': {'image/jpeg'}, 'WEBP': {'image/webp'},
         'ICO': {'image/x-icon', 'image/vnd.microsoft.icon', 'image/ico'}}


def decode(raw, mime):
    if not raw or len(raw) > MAX_UPLOAD:
        raise ValueError('Размер файла должен быть от 1 байта до 2 МиБ.')
    try:
        with Image.open(io.BytesIO(raw), formats=list(TYPES)) as im:
            if mime not in TYPES[im.format] or max(im.size) > 2048 or getattr(im, 'is_animated', False):
                raise ValueError()
            im.verify()
        with Image.open(io.BytesIO(raw), formats=list(TYPES)) as im:
            im.load()
            image = ImageOps.exif_transpose(im).convert('RGBA')
            image.thumbnail((256, 256), Image.Resampling.LANCZOS)
            image.info.clear()
            out = io.BytesIO()
            image.save(out, 'PNG')
            return out.getvalue()
    except (OSError, ValueError, SyntaxError, EOFError, IndexError, KeyError, Image.DecompressionBombError) as exc:
        raise ValueError('Нужен корректный статичный ICO, PNG, JPEG или WebP до 2048 × 2048 с верным типом файла.') from exc


def removal_token(instance, refs):
    # The catalogue is a snapshot: never delete an icon re-uploaded since it was
    # displayed, or silently detach profiles changed in a different browser.
    encoded = json.dumps([instance, sorted(refs)], ensure_ascii=True,
                         separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def register_icons(app, db, changed):
    with closing(db()) as conn, conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS pt_images(
          id TEXT PRIMARY KEY, label TEXT NOT NULL, data BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS pt_image_instances(id TEXT PRIMARY KEY, instance TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS pt_image_insert AFTER INSERT ON pt_images
          BEGIN INSERT OR REPLACE INTO pt_image_instances VALUES(NEW.id, lower(hex(randomblob(16)))); END;
        CREATE TRIGGER IF NOT EXISTS pt_image_delete AFTER DELETE ON pt_images
          BEGIN DELETE FROM pt_image_instances WHERE id=OLD.id; END;
        INSERT OR IGNORE INTO pt_image_instances SELECT id,lower(hex(randomblob(16))) FROM pt_images;
        CREATE TABLE IF NOT EXISTS pt_devices(
          profile TEXT PRIMARY KEY, device TEXT NOT NULL, icon TEXT NOT NULL, revision TEXT NOT NULL);
        """)

    @app.get(BASE)
    def icon_index():
        icons = [dict(id=k, name=k.replace('_',' '), stock=True) for k in sorted(STOCK)]
        with closing(db()) as conn:
            conn.execute('BEGIN')
            devices = {k:dict(device=d, icon=i, revision=r) for k,d,i,r in conn.execute(
                'SELECT profile,device,icon,revision FROM pt_devices')}
            refs = {}
            for profile, row in devices.items():
                refs.setdefault(row['icon'], []).append((profile, row['revision']))
            for key, label, instance in conn.execute(
                    'SELECT i.id,i.label,v.instance FROM pt_images i JOIN pt_image_instances v ON i.id=v.id ORDER BY i.label,i.id'):
                links = refs.get(key, [])
                icons.append(dict(id=key, name=label, stock=False, uses=len(links),
                                  remove_revision=removal_token(instance, links)))
        return jsonify(icons=icons, devices=devices)

    @app.get(BASE+'/<name>')
    def icon_file(name):
        if name in STOCK:
            return Response(STOCK[name].read_bytes(), mimetype='image/x-icon')
        with closing(db()) as conn:
            row = conn.execute('SELECT data FROM pt_images WHERE id=?',(name,)).fetchone()
        if not row:
            abort(404)
        return Response(row[0], mimetype='image/png')

    @app.post(BASE+'/upload')
    def icon_upload():
        label = request.args.get('name','').strip()
        if not 1 <= len(label) <= 80:
            return jsonify(error='Название должно содержать от 1 до 80 символов.'),400
        try:
            data = decode(request.get_data(),request.mimetype)
        except ValueError as exc:
            return jsonify(error=str(exc)),400
        key = 'img-'+hashlib.sha256(data).hexdigest()
        with closing(db()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM pt_images WHERE id=?',(key,)).fetchone():
                return jsonify(id=key,duplicate=True)
            count,total = conn.execute('SELECT count(*),coalesce(sum(length(data)),0) FROM pt_images').fetchone()
            if count >= MAX_COUNT or total+len(data)>MAX_STORAGE:
                return jsonify(error='Личная библиотека заполнена (128 файлов или 16 МиБ).'),413
            conn.execute('INSERT INTO pt_images VALUES(?,?,?)',(key,label,data))
        changed()
        return jsonify(id=key),201

    @app.post(BASE)
    def icon_edit():
        payload=request.get_json()
        if not isinstance(payload,dict):
            abort(400)
        with closing(db()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            if set(payload)=={'remove','expected'} and isinstance(payload['remove'],str) and isinstance(payload['expected'],str):
                key=payload['remove']
                instance=conn.execute('SELECT instance FROM pt_image_instances WHERE id=?',(key,)).fetchone()
                refs=conn.execute('SELECT profile,revision FROM pt_devices WHERE icon=?',(key,)).fetchall()
                if not instance or payload['expected']!=removal_token(instance[0], [tuple(r) for r in refs]):
                    return jsonify(error='Список назначений изменился. Проверьте его и подтвердите удаление заново.'),409
                if not conn.execute('DELETE FROM pt_images WHERE id=?',(key,)).rowcount:
                    return jsonify(error='Иконка уже удалена.'),409
                conn.execute("UPDATE pt_devices SET icon='',revision=lower(hex(randomblob(16))) WHERE icon=?",(key,))
            else:
                if set(payload)!={'profile','patch','expected'}:
                    abort(400)
                key,patch,expected=payload['profile'],payload['patch'],payload['expected']
                if (not isinstance(key,str) or not re.fullmatch(r'(?:tg|hy2|awg|qwdtt):[A-Za-z0-9_.:-]{1,128}',key)
                    or not isinstance(patch,dict) or not patch or set(patch)-{'device','icon'}
                    or any(not isinstance(v,str) or len(v)>96 for v in patch.values())
                    or (expected is not None and not isinstance(expected,str))):
                    abort(400)
                row=conn.execute('SELECT device,icon,revision FROM pt_devices WHERE profile=?',(key,)).fetchone()
                device,icon,revision=row or ('','',None)
                if expected!=revision:
                    return jsonify(error='Назначение изменено. Проверьте обновлённую карточку.'),409
                device=patch.get('device',device).strip()
                icon=patch.get('icon',icon)
                if icon and icon not in STOCK and not conn.execute('SELECT 1 FROM pt_images WHERE id=?',(icon,)).fetchone():
                    return jsonify(error='Иконка больше недоступна.'),409
                if row and (device,icon)==(row[0],row[1]):
                    return jsonify(ok=True)
                conn.execute('INSERT OR REPLACE INTO pt_devices VALUES(?,?,?,?)',
                             (key,device,icon,secrets.token_hex(16)))
        changed()
        return jsonify(ok=True)

    def profile_deleted(protocol, profile_id):
        # The caller invokes this only *after* a successful controller reply,
        # never from a generic POST hook or an optimistic browser update.
        if protocol not in ('tg','hy2','awg','qwdtt') or not isinstance(profile_id,str):
            return
        try:
            with closing(db()) as conn, conn:
                removed=conn.execute('DELETE FROM pt_devices WHERE profile=?',
                                     (protocol+':'+profile_id,)).rowcount
        except sqlite3.Error:
            # The protocol controller already committed. Retrying that destructive
            # operation would be misleading; leave the last metadata intact.
            app.logger.exception('Profile removed; its local device metadata could not be retired')
            return
        if removed:
            changed()
    return profile_deleted
