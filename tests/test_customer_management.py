"""Database-level regression tests. No network or live customer data required."""
import sqlite3
import unittest
from customer_management import migrate_profiles, get_selection, record_status, ensure_unique_vehicle, profile_fields, vehicle_fields

class ProfileMigrationTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''CREATE TABLE customers(id INTEGER PRIMARY KEY,name TEXT NOT NULL,phone TEXT NOT NULL);
        CREATE TABLE vehicles(id INTEGER PRIMARY KEY,customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,vin TEXT,year TEXT,make TEXT,model TEXT);
        CREATE TABLE estimates(id INTEGER PRIMARY KEY,customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE,vehicle_id INTEGER REFERENCES vehicles(id) ON DELETE CASCADE,total REAL,created_at TEXT);
        INSERT INTO customers VALUES(1,'Example','555-0100'),(2,'Other','555-0101');
        INSERT INTO vehicles VALUES(1,1,'TESTVIN','2020','Ford','Expedition'),(2,2,'','2019','Honda','Civic');
        INSERT INTO estimates VALUES(1,1,1,3503.30,'2026-12-14');''')
        migrate_profiles(self.db);self.db.commit()
    def tearDown(self):self.db.close()
    def test_migration_is_idempotent_and_preserves_snapshots(self):
        self.db.execute("UPDATE customers SET name='Changed' WHERE id=1")
        self.db.execute("UPDATE vehicles SET vin='CHANGED' WHERE id=1")
        migrate_profiles(self.db)
        row=self.db.execute('SELECT * FROM estimates').fetchone()
        self.assertEqual(row['snapshot_name'],'Example');self.assertEqual(row['snapshot_vin'],'TESTVIN');self.assertEqual(row['total'],3503.30)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM estimate_status_history').fetchone()[0],1)
    def test_selection_and_duplicate_vin(self):
        self.assertEqual(get_selection(self.db,1,1)[1]['id'],1)
        with self.assertRaises(ValueError):get_selection(self.db,1,2)
        with self.assertRaises(ValueError):ensure_unique_vehicle(self.db,1,'TESTVIN')
        ensure_unique_vehicle(self.db,1,'TESTVIN',exclude=1)
    def test_status_history(self):
        record_status(self.db,1,'Approved','Internal approval reference')
        self.assertEqual(self.db.execute('SELECT status FROM estimates').fetchone()[0],'Approved')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM estimate_status_history').fetchone()[0],2)
        with self.assertRaises(ValueError):record_status(self.db,1,'Invalid')
    def test_delete_estimate_keeps_profiles(self):
        self.db.execute('DELETE FROM estimates WHERE id=1')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM customers').fetchone()[0],2)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM vehicles').fetchone()[0],2)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM estimate_status_history').fetchone()[0],0)
    def test_profile_validation(self):
        self.assertEqual(profile_fields({'name':' Example ','phone':'555-0100'})['name'],'Example')
        with self.assertRaises(ValueError):profile_fields({'name':'','phone':'123'})
        with self.assertRaises(ValueError):vehicle_fields({'year':'2020','make':'Ford','model':'Expedition','vin':'invalid'})
        self.assertEqual(vehicle_fields({'year':'2020','make':'Ford','model':'Expedition','mileage':'45000'})['mileage'],'45000')

if __name__=='__main__':unittest.main()
