"""Local customer directory and additive, idempotent estimate history migration."""
import secrets
from datetime import datetime

STATUSES = ('Draft', 'Sent', 'Approved', 'In progress', 'Completed', 'Declined')
SNAPSHOTS = {'customer_name':'snapshot_name','phone':'snapshot_phone','vin':'snapshot_vin','vehicle_year':'snapshot_year','vehicle_make':'snapshot_make','vehicle_model':'snapshot_model'}

def now():
    return datetime.now().strftime('%Y-%m-%d %I:%M %p')

def migrate_profiles(conn):
    for table, columns in {
        'customers': {'email': "TEXT NOT NULL DEFAULT ''", 'address': "TEXT NOT NULL DEFAULT ''", 'notes': "TEXT NOT NULL DEFAULT ''"},
        'vehicles': {'trim': "TEXT NOT NULL DEFAULT ''", 'plate': "TEXT NOT NULL DEFAULT ''", 'mileage': "TEXT NOT NULL DEFAULT ''"},
        'estimates': {**{col: 'TEXT' for col in SNAPSHOTS.values()}, 'status': "TEXT NOT NULL DEFAULT 'Draft'"},
    }.items():
        existing = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
        for name, definition in columns.items():
            if name not in existing:
                conn.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
    for col, table, field, key in [('snapshot_name','customers','name','customer_id'),('snapshot_phone','customers','phone','customer_id'),('snapshot_vin','vehicles','vin','vehicle_id'),('snapshot_year','vehicles','year','vehicle_id'),('snapshot_make','vehicles','make','vehicle_id'),('snapshot_model','vehicles','model','vehicle_id')]:
        conn.execute(f"UPDATE estimates SET {col} = COALESCE((SELECT {field} FROM {table} WHERE id=estimates.{key}), '') WHERE {col} IS NULL")
    conn.execute('''CREATE TABLE IF NOT EXISTS estimate_status_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, estimate_id INTEGER NOT NULL REFERENCES estimates(id) ON DELETE CASCADE,
        status TEXT NOT NULL, changed_at TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')''')
    conn.execute("""INSERT INTO estimate_status_history(estimate_id,status,changed_at,note)
        SELECT id,status,created_at,'Existing estimate imported; approval not assumed.' FROM estimates
        WHERE NOT EXISTS (SELECT 1 FROM estimate_status_history WHERE estimate_id=estimates.id)""")
    for name, table, col in [('idx_profile_vehicles','vehicles','customer_id'),('idx_profile_estimates','estimates','customer_id'),('idx_vehicle_estimates','estimates','vehicle_id'),('idx_status_history','estimate_status_history','estimate_id')]:
        conn.execute(f'CREATE INDEX IF NOT EXISTS {name} ON {table}({col})')

def record_status(conn, estimate_id, status, note=''):
    if status not in STATUSES: raise ValueError('Invalid estimate status.')
    conn.execute('UPDATE estimates SET status=? WHERE id=?',(status,estimate_id))
    conn.execute('INSERT INTO estimate_status_history(estimate_id,status,changed_at,note) VALUES (?,?,?,?)',(estimate_id,status,now(),note))

def get_selection(conn, customer_id='', vehicle_id=''):
    if not customer_id and not vehicle_id: return None,None
    if not str(customer_id).isdigit() or len(str(customer_id))>18: raise ValueError('Choose a valid customer profile.')
    customer=conn.execute('SELECT * FROM customers WHERE id=?',(customer_id,)).fetchone()
    if not customer: raise ValueError('Customer profile not found.')
    vehicle=None
    if vehicle_id:
        if not str(vehicle_id).isdigit() or len(str(vehicle_id))>18: raise ValueError('Choose a valid vehicle.')
        vehicle=conn.execute('SELECT * FROM vehicles WHERE id=? AND customer_id=?',(vehicle_id,customer_id)).fetchone()
        if not vehicle: raise ValueError('Vehicle does not belong to the selected customer.')
    return customer,vehicle

def profile_fields(form):
    limits={'name':160,'phone':40,'email':254,'address':500,'notes':4000}
    values={k:form.get(k,'').strip() for k in limits}
    if not values['name'] or not values['phone']: raise ValueError('Name and phone are required.')
    if any(len(v)>limits[k] for k,v in values.items()): raise ValueError('A customer field exceeds its length limit.')
    return values

def vehicle_fields(form):
    limits={'vin':17,'year':4,'make':80,'model':100,'trim':120,'plate':30,'mileage':12}
    values={k:form.get(k,'').strip() for k in limits}; values['vin']=values['vin'].upper()
    if not all(values[k] for k in ('year','make','model')): raise ValueError('Year, make and model are required.')
    if any(len(v)>limits[k] for k,v in values.items()): raise ValueError('A vehicle field exceeds its length limit.')
    if not (values['year'].isdigit() and 1886<=int(values['year'])<=datetime.now().year+2): raise ValueError('Enter a valid model year.')
    if values['vin'] and (len(values['vin'])!=17 or any(c not in '0123456789ABCDEFGHJKLMNPRSTUVWXYZ' for c in values['vin'])): raise ValueError('Enter a valid 17-character VIN or leave it blank.')
    if values['mileage'] and not values['mileage'].isdigit(): raise ValueError('Mileage must be a whole nonnegative number.')
    return values

def ensure_unique_vehicle(conn, customer_id, vin, exclude=0):
    if vin and conn.execute('SELECT 1 FROM vehicles WHERE customer_id=? AND UPPER(TRIM(vin))=? AND id<>?',(customer_id,vin,exclude)).fetchone():
        raise ValueError('This VIN already exists for this customer. Select the saved vehicle instead.')

def register_customer_routes(app, db):
    from flask import render_template, request, redirect, url_for, flash, session, abort
    def csrf():
        if 'profile_csrf' not in session: session['profile_csrf']=secrets.token_urlsafe(32)
        return session['profile_csrf']
    def verify():
        if not secrets.compare_digest(csrf(),request.form.get('csrf','')): abort(403)
    @app.context_processor
    def customer_context(): return {'profile_csrf':csrf,'estimate_statuses':STATUSES}
    @app.get('/customers')
    def customers():
        q=request.args.get('q','').strip()[:160]
        conn=db()
        try:
            rows=conn.execute('''SELECT c.*, (SELECT COUNT(*) FROM vehicles WHERE customer_id=c.id) AS vehicle_count,
             (SELECT COUNT(*) FROM estimates WHERE customer_id=c.id) AS estimate_count,
             (SELECT COALESCE(SUM(total),0) FROM estimates WHERE customer_id=c.id) AS quoted_total
             FROM customers c WHERE ?='' OR instr(lower(c.name),lower(?))>0 OR instr(lower(c.phone),lower(?))>0
              OR instr(lower(c.email),lower(?))>0 OR EXISTS (SELECT 1 FROM vehicles v WHERE v.customer_id=c.id AND instr(lower(COALESCE(v.vin,'')||' '||v.year||' '||v.make||' '||v.model||' '||v.plate),lower(?))>0)
             ORDER BY c.name COLLATE NOCASE,c.id''',(q,q,q,q,q)).fetchall()
            stats=conn.execute('SELECT (SELECT COUNT(*) FROM customers) AS customers,(SELECT COUNT(*) FROM vehicles) AS vehicles,(SELECT COUNT(*) FROM estimates) AS estimates').fetchone()
        finally: conn.close()
        return render_template('customers.html',customers=rows,stats=stats,q=q)
    @app.route('/customers/new',methods=['GET','POST'])
    @app.route('/customers/<int:customer_id>/edit',methods=['GET','POST'])
    def customer_form(customer_id=None):
        conn=db()
        try:
            customer=conn.execute('SELECT * FROM customers WHERE id=?',(customer_id,)).fetchone() if customer_id else None
            if customer_id and not customer: abort(404)
            values=dict(customer) if customer else {}
            if request.method=='POST':
                verify(); values=dict(request.form)
                try:
                    values=profile_fields(request.form)
                    with conn:
                        if customer_id: conn.execute('UPDATE customers SET name=?,phone=?,email=?,address=?,notes=? WHERE id=?',(*values.values(),customer_id))
                        else: customer_id=conn.execute('INSERT INTO customers(name,phone,email,address,notes) VALUES (?,?,?,?,?)',tuple(values.values())).lastrowid
                    flash('Customer profile saved. Previous estimates retain their recorded contact details.','success')
                    return redirect(url_for('customer_detail',customer_id=customer_id))
                except ValueError as e: flash(str(e),'error')
            return render_template('customer_form.html',customer_id=customer_id,values=values)
        finally: conn.close()
    @app.get('/customers/<int:customer_id>')
    def customer_detail(customer_id):
        conn=db()
        try:
            customer=conn.execute('SELECT * FROM customers WHERE id=?',(customer_id,)).fetchone()
            if not customer: abort(404)
            vehicles=conn.execute('''SELECT v.*, (SELECT COUNT(*) FROM estimates WHERE vehicle_id=v.id) AS estimate_count FROM vehicles v WHERE customer_id=? ORDER BY id DESC''',(customer_id,)).fetchall()
            vehicle_id=request.args.get('vehicle_id','')
            if vehicle_id:
                try: get_selection(conn,customer_id,vehicle_id)
                except ValueError: abort(404)
            history=conn.execute('''SELECT id,snapshot_year AS year,snapshot_make AS make,snapshot_model AS model,repair_description,total,status,created_at,supplement_of FROM estimates WHERE customer_id=? AND (?='' OR vehicle_id=?) ORDER BY id DESC''',(customer_id,vehicle_id,vehicle_id)).fetchall()
        finally: conn.close()
        return render_template('customer_detail.html',customer=customer,vehicles=vehicles,history=history,vehicle_filter=str(vehicle_id))
    @app.route('/customers/<int:customer_id>/vehicles/new',methods=['GET','POST'])
    @app.route('/customers/<int:customer_id>/vehicles/<int:vehicle_id>/edit',methods=['GET','POST'])
    def vehicle_form(customer_id,vehicle_id=None):
        conn=db()
        try:
            try: customer,vehicle=get_selection(conn,customer_id,vehicle_id)
            except ValueError: abort(404)
            values=dict(vehicle) if vehicle else {}
            if request.method=='POST':
                verify(); values=dict(request.form)
                try:
                    values=vehicle_fields(request.form)
                    with conn:
                        conn.execute("BEGIN IMMEDIATE")
                        ensure_unique_vehicle(conn,customer_id,values['vin'],vehicle_id or 0)
                        if vehicle_id: conn.execute('UPDATE vehicles SET vin=?,year=?,make=?,model=?,trim=?,plate=?,mileage=? WHERE id=? AND customer_id=?',(*values.values(),vehicle_id,customer_id))
                        else: conn.execute('INSERT INTO vehicles(vin,year,make,model,trim,plate,mileage,customer_id) VALUES (?,?,?,?,?,?,?,?)',(*values.values(),customer_id))
                    flash('Vehicle saved. Earlier estimate snapshots are unchanged.','success')
                    return redirect(url_for('customer_detail',customer_id=customer_id))
                except ValueError as e: flash(str(e),'error')
            return render_template('vehicle_form.html',customer=customer,vehicle_id=vehicle_id,values=values)
        finally: conn.close()
    @app.post('/estimate/<int:estimate_id>/status')
    def change_estimate_status(estimate_id):
        verify(); conn=db()
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                estimate=conn.execute('SELECT status FROM estimates WHERE id=?',(estimate_id,)).fetchone()
                if not estimate: abort(404)
                status=request.form.get('status',''); note=request.form.get('note','').strip()
                if status not in STATUSES or len(note)>500: flash('Invalid status or note (maximum 500 characters).','error')
                elif conn.execute("SELECT 1 FROM invoices WHERE estimate_id=? AND voided_at IS NULL",(estimate_id,)).fetchone() and status!='Completed': flash('An active invoice requires Completed status. Void it before reopening the estimate.','error')
                elif status!=estimate['status']:
                    record_status(conn,estimate_id,status,note)
                    if status=='Declined':
                        from business import invalidate_authorizations
                        invalidate_authorizations(conn,estimate_id)
                    flash('Estimate status updated.','success')
                else: flash('Status is already '+status+'.','success')
        finally: conn.close()
        return redirect(url_for('view_estimate',estimate_id=estimate_id))
