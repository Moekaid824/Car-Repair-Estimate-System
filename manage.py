"""Run on the trusted host computer, never as a public web endpoint."""
import argparse, getpass
from contextlib import closing
from app import init_db, get_db_connection, app
from security import create_employee, reset_password, create_backup, audit
from pathlib import Path
import os

def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['create-admin','reset-password','backup']);args=p.parse_args();init_db()
    if args.action=='backup':
        print('Backup saved:',create_backup(get_db_connection,os.getenv('REPAIR_BACKUP_DIR',str(Path(app.instance_path)/'backups'))));return
    username=input('Username: ').strip().lower();name=input('Display name: ').strip() if args.action=='create-admin' else ''
    password=getpass.getpass('Password (6+ characters): ')
    if password!=getpass.getpass('Confirm password: '): raise SystemExit('Passwords do not match.')
    try:
        with closing(get_db_connection()) as c,c:
            if args.action=='create-admin': uid=create_employee(c,username,name,password,'admin');audit(c,uid,'administrator created from host')
            else:
                user=c.execute('SELECT id FROM employees WHERE username=?',(username,)).fetchone()
                if not user: raise ValueError('Account not found.')
                reset_password(c,user['id'],password);audit(c,user['id'],'password reset from host')
    except ValueError as e: raise SystemExit(str(e))
    print('Account saved successfully.')
if __name__=='__main__': main()
