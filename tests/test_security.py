"""HTTP integration tests against real Flask, using a disposable SQLite database."""
import os, tempfile, unittest, sqlite3
from pathlib import Path
from contextlib import closing
try:
    import flask
except ImportError:
    flask=None

@unittest.skipIf(flask is None,'Flask dependency not installed')
class SecurityTests(unittest.TestCase):
    def setUp(self):
        from flask import Flask, jsonify
        from security import migrate_security, register_security, create_employee
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'test.db'
        def db():
            c=sqlite3.connect(self.path);c.row_factory=sqlite3.Row;return c
        self.db=db
        with closing(db()) as c,c:
            migrate_security(c);self.admin=create_employee(c,'admin','Admin','admin-password-123','admin');self.staff=create_employee(c,'staff','Staff','staff-password-123','staff')
        self.app=Flask(__name__,template_folder=str(Path(__file__).resolve().parents[1]/'templates'),instance_path=self.tmp.name)
        self.app.secret_key='test-only-secret'*4;self.app.testing=True
        self.app.add_url_rule('/','index',lambda:'private')
        self.app.add_url_rule('/admin','shop_settings',lambda:'admin')
        self.app.add_url_rule('/api/check','api_check',lambda:jsonify(success=True),methods=['POST'])
        register_security(self.app,db);self.client=self.app.test_client()
    def token(self,client=None):
        with (client or self.client).session_transaction() as s: return s['request_csrf']
    def login(self,name='admin',client=None):
        client=client or self.client;client.get('/login');return client.post('/login',data={'username':name,'password':name+'-password-123','_request_csrf':self.token(client)})
    def test_six_character_password_policy(self):
        from security import create_employee, reset_password, password_hash
        from werkzeug.security import check_password_hash
        with closing(self.db()) as c,c:
            for role in ('admin','staff'):
                with self.assertRaises(ValueError):
                    create_employee(c,'short-'+role,'Short', 'abc12',role)
                uid=create_employee(c,'six-'+role,'Six', 'abc123',role)
                stored=c.execute('SELECT password_hash FROM employees WHERE id=?',(uid,)).fetchone()[0]
                self.assertTrue(check_password_hash(stored,'abc123'))
                with self.assertRaises(ValueError): reset_password(c,uid,'12345')
                reset_password(c,uid,'xyz789')
                stored=c.execute('SELECT password_hash FROM employees WHERE id=?',(uid,)).fetchone()[0]
                self.assertTrue(check_password_hash(stored,'xyz789'))
        self.client.get('/login')
        self.assertEqual(self.client.post('/login',data={'username':'six-admin','password':'xyz789','_request_csrf':self.token()}).status_code,302)
        self.assertEqual(self.client.get('/admin').status_code,200)
        with self.assertRaises(ValueError): password_hash('a'*129)
    def test_guest_denied(self):
        self.assertEqual(self.client.get('/').status_code,302);self.assertEqual(self.client.post('/api/check').status_code,401)
    def test_login_csrf_and_logout(self):
        self.assertEqual(self.client.post('/login',data={'username':'admin','password':'admin-password-123'}).status_code,403)
        self.assertEqual(self.login().status_code,302);self.assertEqual(self.client.get('/').data,b'private')
        self.assertEqual(self.client.post('/api/check').status_code,403);self.assertEqual(self.client.post('/api/check',headers={'X-CSRF-Token':self.token()}).status_code,200)
        self.assertEqual(self.client.post('/logout',data={'_request_csrf':self.token()}).status_code,302);self.assertEqual(self.client.get('/').status_code,302)
    def test_role_and_session_revocation(self):
        from security import reset_password
        self.login('staff');self.assertEqual(self.client.get('/admin').status_code,403)
        self.assertEqual(self.client.post('/security/backup',data={'_request_csrf':self.token()}).status_code,403)
        with closing(self.db()) as c,c: reset_password(c,self.staff,'new-staff-password')
        self.assertEqual(self.client.get('/').status_code,302)
    def test_throttle(self):
        self.client.get('/login');token=self.token()
        for i in range(10): self.assertEqual(self.client.post('/login',data={'username':'staff','password':'wrong','_request_csrf':token}).status_code,401)
        self.assertEqual(self.client.post('/login',data={'username':'staff','password':'staff-password-123','_request_csrf':token}).status_code,429)
    def test_backup_and_admin_protection(self):
        from security import create_backup, change_employee
        with closing(self.db()) as c,c:
            with self.assertRaises(ValueError): change_employee(c,self.admin,'staff',1,self.admin)
            self.assertNotEqual(c.execute('SELECT password_hash FROM employees WHERE id=?',(self.admin,)).fetchone()[0],'admin-password-123')
        path=create_backup(self.db,Path(self.tmp.name)/'backups')
        with closing(sqlite3.connect(path)) as c:
            self.assertEqual(c.execute('PRAGMA quick_check').fetchone()[0],'ok');self.assertEqual(c.execute('SELECT COUNT(*) FROM employees').fetchone()[0],2)
    def test_security_headers(self):
        r=self.client.get('/login');self.assertEqual(r.headers['X-Frame-Options'],'DENY');self.assertEqual(r.headers['Cache-Control'],'no-store')
