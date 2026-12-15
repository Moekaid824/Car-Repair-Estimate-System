"""Local employee authentication, request protection and database backups."""
import os, re, secrets, sqlite3, time, hmac
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
from flask import (abort, flash, g, jsonify, redirect, render_template, request,
                   session, url_for, has_request_context)
from werkzeug.security import generate_password_hash, check_password_hash

ADMIN_ONLY = frozenset({'ai_settings','shop_settings','business_reports','delete_estimate',
    'reverse_payment','cancel_invoice','security_settings','employee_create','employee_update',
    'employee_reset','backup_create'})
PUBLIC = {'login','static'}
DUMMY_HASH = None


def persistent_secret(directory):
    value = os.getenv('FLASK_SECRET_KEY')
    if value:
        if len(value) < 32: raise RuntimeError('FLASK_SECRET_KEY must contain at least 32 characters.')
        return value
    folder = Path(directory); folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'session.key'
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
            f.write(secrets.token_hex(48))
    except FileExistsError:
        pass
    value = path.read_text().strip()
    if len(value) < 32: raise RuntimeError('Invalid local session key. Set FLASK_SECRET_KEY or restore the session.key file.')
    return value


def migrate_security(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS employees(
      id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
      display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('admin','staff')),
      active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
      session_version INTEGER NOT NULL DEFAULT 1,
      created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS security_events(
      id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, employee_id INTEGER,
      action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS login_attempts(
      id INTEGER PRIMARY KEY, username TEXT NOT NULL, address TEXT NOT NULL, attempted REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS login_attempts_time ON login_attempts(attempted);
    ''')


def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')


def audit(c, actor, action, detail=''):
    c.execute('INSERT INTO security_events(created_at,employee_id,action,detail) VALUES(?,?,?,?)', (now(),actor,action,detail[:160]))


def normalize_username(value):
    value = str(value).strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}',value):
        raise ValueError('Username must be 3–40 characters: letters, numbers, period, underscore or hyphen.')
    return value


def password_hash(password):
    if not 6 <= len(password) <= 128: raise ValueError('Use a password of 6–128 characters.')
    return generate_password_hash(password, method='scrypt')


def create_employee(c, username, name, password, role):
    username=normalize_username(username); name=str(name).strip()
    if not name or len(name)>100 or role not in ('admin','staff'): raise ValueError('Provide a display name and a valid role.')
    try:
        return c.execute('INSERT INTO employees(username,display_name,password_hash,role,created_at) VALUES(?,?,?,?,?)',(username,name,password_hash(password),role,now())).lastrowid
    except sqlite3.IntegrityError: raise ValueError('Username is already in use.') from None


def change_employee(c, uid, role, active, actor):
    if role not in ('admin','staff') or active not in (0,1): raise ValueError('Invalid account settings.')
    row=c.execute('SELECT * FROM employees WHERE id=?',(uid,)).fetchone()
    if row is None: raise ValueError('Employee not found.')
    if uid==actor and (role!='admin' or not active): raise ValueError('You cannot disable or demote your own account.')
    if row['role']=='admin' and row['active'] and (role!='admin' or not active):
        if c.execute("SELECT COUNT(*) FROM employees WHERE role='admin' AND active=1").fetchone()[0]<=1: raise ValueError('Keep at least one active administrator.')
    c.execute('UPDATE employees SET role=?,active=?,session_version=session_version+1 WHERE id=?',(role,active,uid))
    audit(c,actor,'employee permissions updated',f'employee {uid}')


def reset_password(c,uid,password):
    if c.execute('UPDATE employees SET password_hash=?,session_version=session_version+1 WHERE id=?',(password_hash(password),uid)).rowcount!=1: raise ValueError('Employee not found.')


def create_backup(db, directory):
    folder=Path(directory);folder.mkdir(parents=True,exist_ok=True)
    name='repair-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)+'.db'
    path=folder/name
    # SQLite's backup API gives a consistent database snapshot even with concurrent writes.
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    try:
        with closing(db()) as source, closing(sqlite3.connect(path)) as target:
            source.backup(target)
            if target.execute('PRAGMA quick_check').fetchone()[0]!='ok': raise RuntimeError('Backup integrity check failed.')
    except Exception:
        path.unlink(missing_ok=True);raise
    return path


def register_security(app, db):
    global DUMMY_HASH
    DUMMY_HASH=generate_password_hash(secrets.token_hex(32),method='scrypt')
    app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.getenv('REPAIR_HTTPS','0')=='1',PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,TRUSTED_HOSTS=[x.strip() for x in os.getenv('REPAIR_ALLOWED_HOSTS','localhost,127.0.0.1,[::1]').split(',') if x.strip()])
    backups=Path(os.getenv('REPAIR_BACKUP_DIR',str(Path(app.instance_path)/'backups'))).expanduser().resolve()

    def csrf():
        if 'request_csrf' not in session: session['request_csrf']=secrets.token_urlsafe(32)
        return session['request_csrf']
    @app.context_processor
    def security_context(): return dict(request_csrf=csrf, employee=g.get('employee'), is_admin=bool(g.get('employee') and g.employee['role']=='admin'))
    def deny(message,status):
        if request.path.startswith('/api/'): return jsonify(success=False,message=message),status
        return message,status
    @app.before_request
    def protect():
        g.employee=None
        if request.endpoint=='static': return
        uid=session.get('employee_id')
        if isinstance(uid,int):
            with closing(db()) as c: user=c.execute('SELECT id,username,display_name,role,active,session_version FROM employees WHERE id=?',(uid,)).fetchone()
            if user and user['active'] and user['session_version']==session.get('employee_version'): g.employee=user
            else: session.clear()
        if request.endpoint not in PUBLIC and not g.employee:
            return deny('Sign in again before using AI.',401) if request.path.startswith('/api/') else redirect(url_for('login'))
        if request.endpoint in ADMIN_ONLY and (not g.employee or g.employee['role']!='admin'): return deny('Administrator permission required.',403)
        if request.method not in ('GET','HEAD','OPTIONS'):
            expected=session.get('request_csrf',''); supplied=request.headers.get('X-CSRF-Token') or request.form.get('_request_csrf','')
            if not expected or not hmac.compare_digest(expected.encode(),supplied.encode()): return deny('Invalid or expired form token. Reload the page and try again.',403)
    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options']='nosniff';response.headers['X-Frame-Options']='DENY';response.headers['Referrer-Policy']='no-referrer'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
        if request.endpoint!='static': response.headers['Cache-Control']='no-store'
        if app.config['SESSION_COOKIE_SECURE']: response.headers['Strict-Transport-Security']='max-age=31536000'
        if g.get('employee') and request.method=='POST' and response.status_code<400 and not request.path.startswith('/api/') and request.endpoint not in {'login','logout','employee_create','employee_update','employee_reset','backup_create','change_password'}:
            # HTTP result is not proof a business mutation succeeded; never record form values.
            try:
                with closing(db()) as c, c: audit(c,g.employee['id'],'request '+str(request.endpoint),f'HTTP {response.status_code}')
            except sqlite3.Error: app.logger.exception('Unable to record request outcome')
        return response
    @app.route('/login',methods=['GET','POST'])
    def login():
        if g.employee: return redirect(url_for('index'))
        if request.method=='POST':
            username=request.form.get('username','').strip().lower()[:40]; password=request.form.get('password',''); addr=(request.remote_addr or 'unknown')[:100]; t=time.time()
            with closing(db()) as c:
                # Reserve an attempt atomically before expensive password verification.
                with c:
                    c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM login_attempts WHERE attempted<?',(t-900,))
                    count=c.execute('SELECT COUNT(*) FROM login_attempts WHERE username=? OR address=?',(username,addr)).fetchone()[0]
                    if count>=10: return render_template('login.html',error='Too many sign-in attempts. Try again in 15 minutes.'),429
                    c.execute('INSERT INTO login_attempts(username,address,attempted) VALUES(?,?,?)',(username,addr,t))
                user=c.execute('SELECT * FROM employees WHERE username=?',(username,)).fetchone()
                valid=len(password)<=128 and check_password_hash(user['password_hash'] if user else DUMMY_HASH,password)
                if user and user['active'] and valid:
                    with c:
                        c.execute('DELETE FROM login_attempts WHERE username=? AND address=?',(username,addr));audit(c,user['id'],'sign in')
                    session.clear();session.permanent=True;session['employee_id']=user['id'];session['employee_version']=user['session_version'];csrf()
                    return redirect(url_for('index'))
                with c: audit(c,None,'failed sign in')
            return render_template('login.html',error='Invalid username or password.'),401
        with closing(db()) as c: setup=c.execute('SELECT COUNT(*) FROM employees').fetchone()[0]==0
        return render_template('login.html',setup=setup)
    @app.post('/logout')
    def logout():
        with closing(db()) as c,c: audit(c,g.employee['id'],'sign out')
        session.clear();return redirect(url_for('login'))
    @app.route('/account',methods=['GET','POST'])
    def change_password():
        if request.method=='POST':
            try:
                new=request.form.get('new_password','')
                if new!=request.form.get('confirm_password',''): raise ValueError('Passwords do not match.')
                with closing(db()) as c,c:
                    user=c.execute('SELECT * FROM employees WHERE id=?',(g.employee['id'],)).fetchone()
                    if not check_password_hash(user['password_hash'],request.form.get('current_password','')[:129]): raise ValueError('Current password is incorrect.')
                    reset_password(c,user['id'],new);audit(c,user['id'],'password changed')
                session.clear();flash('Password changed. Sign in again.','success');return redirect(url_for('login'))
            except ValueError as e: flash(str(e),'error')
        return render_template('account.html')
    @app.get('/security')
    def security_settings():
        with closing(db()) as c:
            users=c.execute('SELECT id,username,display_name,role,active,created_at FROM employees ORDER BY username').fetchall()
            events=c.execute('SELECT e.*,u.username FROM security_events e LEFT JOIN employees u ON u.id=e.employee_id ORDER BY e.id DESC LIMIT 80').fetchall()
        files=sorted(backups.glob('repair-*.db'),reverse=True)[:20]
        return render_template('security_settings.html',users=users,events=events,backups=[(p.name,p.stat().st_size) for p in files],backup_dir=str(backups))
    @app.post('/security/employees')
    def employee_create():
        try:
            with closing(db()) as c,c:
                uid=create_employee(c,request.form.get('username',''),request.form.get('display_name',''),request.form.get('password',''),request.form.get('role','staff'));audit(c,g.employee['id'],'employee created',f'employee {uid}')
            flash('Employee created. Have the employee change the initial password.','success')
        except ValueError as e: flash(str(e),'error')
        return redirect(url_for('security_settings'))
    @app.post('/security/employees/<int:uid>/update')
    def employee_update(uid):
        try:
            with closing(db()) as c,c:
                c.execute('BEGIN IMMEDIATE');change_employee(c,uid,request.form.get('role',''),int(request.form.get('active','0')),g.employee['id'])
            flash('Account permissions updated; existing sessions invalidated.','success')
        except ValueError as e: flash(str(e),'error')
        return redirect(url_for('security_settings'))
    @app.post('/security/employees/<int:uid>/reset')
    def employee_reset(uid):
        try:
            if uid==g.employee['id']: raise ValueError('Change your own password from My account.')
            with closing(db()) as c,c: reset_password(c,uid,request.form.get('password',''));audit(c,g.employee['id'],'password reset',f'employee {uid}')
            flash('Password reset. Previous sessions are invalidated.','success')
        except ValueError as e: flash(str(e),'error')
        return redirect(url_for('security_settings'))
    @app.post('/security/backup')
    def backup_create():
        try:
            path=create_backup(db,backups)
            with closing(db()) as c,c: audit(c,g.employee['id'],'database backup created',path.name)
            flash('Database backup saved on server: '+path.name,'success')
        except (OSError,sqlite3.Error,RuntimeError): flash('Backup failed. Check server storage and permissions.','error')
        return redirect(url_for('security_settings'))
