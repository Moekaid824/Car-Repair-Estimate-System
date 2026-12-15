"""Offline billing tests: real SQLite, no payment gateway or network."""
import sqlite3
import unittest
from datetime import date
from business import (migrate_business, snapshot, scope_hash, authorize, issue, invoice,
                      add_payment, void_payment, void_invoice, ledger, invalidate_authorizations,
                      active_authorization, money_cents, shop)
from document_export import make_pdf

class BillingTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row;self.c.execute('PRAGMA foreign_keys=ON')
        self.c.executescript('''CREATE TABLE estimates(id INTEGER PRIMARY KEY,supplement_of INTEGER,snapshot_name TEXT,snapshot_phone TEXT,snapshot_vin TEXT,snapshot_year TEXT,snapshot_make TEXT,snapshot_model TEXT,repair_description TEXT,parts_total REAL,labor_total REAL,materials_total REAL,extra_costs REAL,extra_cost_notes TEXT,subtotal REAL,taxable_subtotal REAL,tax_rate REAL,tax_amount REAL,total REAL,tax_parts INTEGER,tax_labor INTEGER,tax_materials INTEGER,tax_extra INTEGER,created_at TEXT,status TEXT);
        INSERT INTO estimates VALUES(1,NULL,'Example Customer','555-0100','','2020','Ford','Expedition','Replace bumper',200,190,0,0,'',390,200,6,12,402,1,0,0,0,'2026-01-01','Completed');
        CREATE TABLE parts(id INTEGER PRIMARY KEY,estimate_id INTEGER,part_name TEXT,part_type TEXT,quantity INTEGER,part_cost REAL,line_total REAL,part_number TEXT,price_source TEXT);
        INSERT INTO parts VALUES(1,1,'Bumper','OEM',1,200,200,'','Supplier quote');
        CREATE TABLE labor_operations(id INTEGER PRIMARY KEY,estimate_id INTEGER,description TEXT,category TEXT,hours REAL,rate REAL,line_total REAL,time_source TEXT);
        INSERT INTO labor_operations VALUES(1,1,'Replace bumper','Body',2,95,190,'Documented labor time');''')
        migrate_business(self.c);migrate_business(self.c)
    def tearDown(self): self.c.close()
    def form(self): return {'scope_hash':scope_hash(snapshot(self.c,1)),'confirm':'yes','authorized_by':'Example Customer','method':'Written','reference':'Sample consent record'}
    def issue(self): authorize(self.c,1,self.form());return issue(self.c,1,self.form())
    def payment(self,amount='100'): return {'amount':amount,'method':'Cash','paid_on':date.today().isoformat()}
    def test_authorization_and_scope(self):
        with self.assertRaises(ValueError):issue(self.c,1,self.form())
        authorize(self.c,1,self.form());self.c.execute("UPDATE estimates SET repair_description='New scope'")
        self.assertIsNone(active_authorization(self.c,1))
        with self.assertRaises(ValueError):issue(self.c,1,self.form())
    def test_status_and_duplicate_invoice(self):
        authorize(self.c,1,self.form());self.c.execute("UPDATE estimates SET status='Approved'")
        with self.assertRaises(ValueError):issue(self.c,1,self.form())
        self.c.execute("UPDATE estimates SET status='Completed'");issue(self.c,1,self.form())
        with self.assertRaises(ValueError):issue(self.c,1,self.form())
    def test_payments_and_overpayment(self):
        iid=self.issue();add_payment(self.c,iid,self.payment());self.assertEqual(invoice(self.c,iid)['balance_cents'],30200)
        with self.assertRaises(ValueError):add_payment(self.c,iid,self.payment('302.01'))
        add_payment(self.c,iid,self.payment('302'));self.assertEqual(invoice(self.c,iid)['status'],'Paid')
    def test_voids_and_audit_history(self):
        iid=self.issue();pid=add_payment(self.c,iid,self.payment())
        with self.assertRaises(ValueError):void_invoice(self.c,iid,'Correction')
        void_payment(self.c,iid,pid,'Correction');void_invoice(self.c,iid,'Correction')
        self.assertEqual(invoice(self.c,iid)['status'],'Void');self.assertEqual(ledger(self.c)[1]['paid'],0)
        self.assertIsNone(active_authorization(self.c,1));self.assertEqual(self.c.execute('SELECT COUNT(*) FROM invoice_payments').fetchone()[0],1)
    def test_snapshot_and_pdf(self):
        iid=self.issue();self.c.execute("UPDATE shop_profile SET name='Changed'");self.c.execute("UPDATE estimates SET snapshot_name='Changed'")
        i=invoice(self.c,iid);self.assertEqual(i['doc']['shop']['name'],'TJ Motors');self.assertEqual(i['doc']['estimate']['snapshot_name'],'Example Customer')
        self.assertTrue(make_pdf(i['doc'],i).getvalue().startswith(b'%PDF-'))
    def test_money_validation(self):
        self.assertEqual(money_cents('1.005'),101)
        for x in ('NaN','Infinity','-1','not money'):
            with self.assertRaises(ValueError):money_cents(x)

if __name__=='__main__':unittest.main()
