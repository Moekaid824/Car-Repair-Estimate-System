"""Local billing ledger. Monetary amounts are integer cents; issued documents are snapshots."""
import json
import hashlib
import secrets
from datetime import datetime, date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from contextlib import closing

DEFAULT_SHOP = {'name':'TJ Motors','address':'','phone':'','email':'','document_note':''}
METHODS = ('Cash','Card (external)','Check','Bank transfer','Other')

def timestamp(): return datetime.now().isoformat(timespec='seconds')
def money_cents(value):
    try:
        amount=Decimal(str(value))
        if not amount.is_finite() or amount<0 or amount>Decimal('100000000'): raise ValueError()
        return int((amount*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    except (InvalidOperation,ValueError,TypeError,OverflowError): raise ValueError('Enter a valid nonnegative dollar amount.')

def migrate_business(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS shop_profile(id INTEGER PRIMARY KEY CHECK(id=1),name TEXT NOT NULL,address TEXT NOT NULL,phone TEXT NOT NULL,email TEXT NOT NULL,document_note TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS repair_authorizations(id INTEGER PRIMARY KEY AUTOINCREMENT,estimate_id INTEGER NOT NULL REFERENCES estimates(id) ON DELETE RESTRICT,scope_hash TEXT NOT NULL,amount_cents INTEGER NOT NULL,authorized_by TEXT NOT NULL,method TEXT NOT NULL,reference TEXT NOT NULL,recorded_at TEXT NOT NULL,revoked_at TEXT);
    CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY AUTOINCREMENT,estimate_id INTEGER NOT NULL REFERENCES estimates(id) ON DELETE RESTRICT,authorization_id INTEGER NOT NULL REFERENCES repair_authorizations(id),snapshot TEXT NOT NULL,total_cents INTEGER NOT NULL CHECK(total_cents>=0),issued_at TEXT NOT NULL,voided_at TEXT,void_reason TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS one_active_invoice ON invoices(estimate_id) WHERE voided_at IS NULL;
    CREATE TABLE IF NOT EXISTS invoice_payments(id INTEGER PRIMARY KEY AUTOINCREMENT,invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE RESTRICT,amount_cents INTEGER NOT NULL CHECK(amount_cents>0),method TEXT NOT NULL,reference TEXT NOT NULL,paid_on TEXT NOT NULL,recorded_at TEXT NOT NULL,voided_at TEXT,void_reason TEXT);
    CREATE INDEX IF NOT EXISTS payment_invoice_idx ON invoice_payments(invoice_id);
    ''')
    c.execute('INSERT OR IGNORE INTO shop_profile VALUES(1,?,?,?,?,?)',tuple(DEFAULT_SHOP.values()))

def shop(c): return dict(c.execute('SELECT * FROM shop_profile WHERE id=1').fetchone())
def snapshot(c,estimate_id):
    e=c.execute('SELECT * FROM estimates WHERE id=?',(estimate_id,)).fetchone()
    if not e: raise ValueError('Estimate not found.')
    fields=('id','supplement_of','snapshot_name','snapshot_phone','snapshot_vin','snapshot_year','snapshot_make','snapshot_model','repair_description','parts_total','labor_total','materials_total','extra_costs','extra_cost_notes','subtotal','taxable_subtotal','tax_rate','tax_amount','total','tax_parts','tax_labor','tax_materials','tax_extra','created_at')
    return {'estimate':{k:e[k] for k in fields},'parts':[dict(r) for r in c.execute('SELECT part_name,part_type,quantity,part_cost,line_total,part_number,price_source FROM parts WHERE estimate_id=? ORDER BY id',(estimate_id,))],'operations':[dict(r) for r in c.execute('SELECT description,category,hours,rate,line_total,time_source FROM labor_operations WHERE estimate_id=? ORDER BY id',(estimate_id,))]}

def scope_hash(doc): return hashlib.sha256(json.dumps({k:doc[k] for k in ('estimate','parts','operations')},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def active_invoice(c,eid): return c.execute('SELECT * FROM invoices WHERE estimate_id=? AND voided_at IS NULL',(eid,)).fetchone()
def active_authorization(c,eid,doc=None):
    doc=doc or snapshot(c,eid)
    return c.execute('SELECT * FROM repair_authorizations WHERE estimate_id=? AND scope_hash=? AND revoked_at IS NULL ORDER BY id DESC LIMIT 1',(eid,scope_hash(doc))).fetchone()
def invalidate_authorizations(c,eid): c.execute('UPDATE repair_authorizations SET revoked_at=? WHERE estimate_id=? AND revoked_at IS NULL',(timestamp(),eid))
def clean(form,key,maxlen=250,required=False):
    v=form.get(key,'').strip()
    if len(v)>maxlen or (required and not v): raise ValueError('Check the '+key.replace('_',' ')+' field.')
    return v

def authorize(c,eid,form):
    if active_invoice(c,eid): raise ValueError('An active invoice already exists.')
    doc=snapshot(c,eid)
    if form.get('confirm')!='yes': raise ValueError('Confirm that the customer actually authorized this scope and amount.')
    if form.get('scope_hash')!=scope_hash(doc): raise ValueError('Estimate changed. Review it again before recording authorization.')
    if c.execute('SELECT status FROM estimates WHERE id=?',(eid,)).fetchone()[0]=='Declined': raise ValueError('Change the declined workflow status before recording authorization.')
    name=clean(form,'authorized_by',160,True); method=clean(form,'method',40,True); ref=clean(form,'reference',500,True)
    if method not in ('Written','Verbal','Electronic / external'): raise ValueError('Choose an authorization method.')
    invalidate_authorizations(c,eid)
    return c.execute('INSERT INTO repair_authorizations(estimate_id,scope_hash,amount_cents,authorized_by,method,reference,recorded_at) VALUES(?,?,?,?,?,?,?)',(eid,scope_hash(doc),money_cents(doc['estimate']['total']),name,method,ref,timestamp())).lastrowid

def issue(c,eid,form):
    if active_invoice(c,eid): raise ValueError('This estimate already has an active invoice.')
    doc=snapshot(c,eid); auth=active_authorization(c,eid,doc)
    if not auth: raise ValueError('Record current customer authorization before invoicing.')
    if c.execute('SELECT status FROM estimates WHERE id=?',(eid,)).fetchone()[0]!='Completed': raise ValueError('Mark repairs Completed before issuing the final invoice.')
    if form.get('confirm')!='yes' or form.get('scope_hash')!=scope_hash(doc): raise ValueError('Review the current estimate and confirm final charges.')
    doc['shop']=shop(c); doc['authorization']={k:auth[k] for k in ('authorized_by','method','recorded_at','amount_cents')}
    return c.execute('INSERT INTO invoices(estimate_id,authorization_id,snapshot,total_cents,issued_at) VALUES(?,?,?,?,?)',(eid,auth['id'],json.dumps(doc,ensure_ascii=False),money_cents(doc['estimate']['total']),timestamp())).lastrowid

def invoice(c,iid):
    row=c.execute('''SELECT i.*,COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id=i.id AND voided_at IS NULL),0) AS paid_cents FROM invoices i WHERE i.id=?''',(iid,)).fetchone()
    if not row: raise ValueError('Invoice not found.')
    d=dict(row); d['doc']=json.loads(d.pop('snapshot')); d['balance_cents']=0 if d['voided_at'] else d['total_cents']-d['paid_cents']; d['status']='Void' if d['voided_at'] else 'Paid' if d['balance_cents']==0 else 'Partial' if d['paid_cents'] else 'Unpaid'; return d

def add_payment(c,iid,form):
    i=invoice(c,iid); amount=money_cents(form.get('amount',''))
    if i['voided_at'] or not 0<amount<=i['balance_cents']: raise ValueError('Payment must be positive and cannot exceed an active invoice balance.')
    method=clean(form,'method',40,True); ref=clean(form,'reference',200)
    if method not in METHODS: raise ValueError('Choose a payment method.')
    paid_on=date.fromisoformat(form.get('paid_on',''))
    if paid_on>date.today(): raise ValueError('Payment date cannot be in the future.')
    return c.execute('INSERT INTO invoice_payments(invoice_id,amount_cents,method,reference,paid_on,recorded_at) VALUES(?,?,?,?,?,?)',(iid,amount,method,ref,paid_on.isoformat(),timestamp())).lastrowid

def void_payment(c,iid,pid,reason):
    if invoice(c,iid)['voided_at']: raise ValueError('Invoice is void.')
    cur=c.execute('UPDATE invoice_payments SET voided_at=?,void_reason=? WHERE id=? AND invoice_id=? AND voided_at IS NULL',(timestamp(),reason,pid,iid))
    if cur.rowcount!=1: raise ValueError('Payment not found or already voided.')

def void_invoice(c,iid,reason):
    i=invoice(c,iid)
    if i['voided_at'] or i['paid_cents']: raise ValueError('Only an active invoice with no recorded payments can be voided.')
    c.execute('UPDATE invoices SET voided_at=?,void_reason=? WHERE id=?',(timestamp(),reason,iid))
    invalidate_authorizations(c,i['estimate_id'])

def ledger(c):
    rows=[invoice(c,r[0]) for r in c.execute('SELECT id FROM invoices ORDER BY id DESC')]
    active=[i for i in rows if not i['voided_at']]
    return rows,{'count':len(active),'billed':sum(i['total_cents'] for i in active),'paid':sum(i['paid_cents'] for i in active),'outstanding':sum(i['balance_cents'] for i in active)}

def register_business_routes(app,db):
    from flask import render_template,request,redirect,url_for,flash,session,abort,send_file
    from document_export import make_pdf
    def csrf():
        if 'business_csrf' not in session: session['business_csrf']=secrets.token_urlsafe(32)
        return session['business_csrf']
    def verify():
        if not secrets.compare_digest(csrf(),request.form.get('csrf','')): abort(403)
    @app.context_processor
    def business_context():
        with closing(db()) as c: profile=shop(c)
        return {'business_csrf':csrf,'shop_profile':profile,'cent_money':lambda cents:f'${cents/100:,.2f}'}
    @app.route('/shop-settings',methods=['GET','POST'])
    def shop_settings():
        with closing(db()) as c:
            if request.method=='POST':
                verify()
                try:
                    values={k:clean(request.form,k,lim,k=='name') for k,lim in {'name':120,'address':300,'phone':40,'email':254,'document_note':500}.items()}
                    with c: c.execute('UPDATE shop_profile SET name=?,address=?,phone=?,email=?,document_note=? WHERE id=1',tuple(values.values()))
                    flash('Shop branding saved. Issued invoices retain their original branding.','success')
                    return redirect(url_for('shop_settings'))
                except ValueError as e: flash(str(e),'error')
            return render_template('shop_settings.html',profile=shop(c))
    @app.post('/estimate/<int:estimate_id>/authorize')
    def record_authorization(estimate_id):
        verify()
        with closing(db()) as c:
            try:
                with c:
                    c.execute('BEGIN IMMEDIATE'); authorize(c,estimate_id,request.form)
                flash('Customer authorization recorded.','success')
            except ValueError as e: flash(str(e),'error')
        return redirect(url_for('view_estimate',estimate_id=estimate_id))
    @app.post('/estimate/<int:estimate_id>/invoice')
    def create_invoice(estimate_id):
        verify()
        with closing(db()) as c:
            try:
                with c: c.execute('BEGIN IMMEDIATE'); iid=issue(c,estimate_id,request.form)
                return redirect(url_for('invoice_detail',invoice_id=iid))
            except ValueError as e: flash(str(e),'error')
        return redirect(url_for('view_estimate',estimate_id=estimate_id))
    @app.get('/invoices')
    def invoices():
        with closing(db()) as c: rows,stats=ledger(c)
        status=request.args.get('status',''); q=request.args.get('q','').strip()[:160]
        rows=[i for i in rows if (not status or i['status']==status) and (not q or q.lower() in (str(i['id'])+' '+i['doc']['estimate']['snapshot_name']+' '+i['doc']['estimate']['snapshot_make']+' '+i['doc']['estimate']['snapshot_model']).lower())]
        return render_template('invoices.html',invoices=rows,stats=stats,status=status,q=q)
    @app.get('/invoice/<int:invoice_id>')
    def invoice_detail(invoice_id):
        with closing(db()) as c:
            try: i=invoice(c,invoice_id)
            except ValueError: abort(404)
            payments=c.execute('SELECT * FROM invoice_payments WHERE invoice_id=? ORDER BY id DESC',(invoice_id,)).fetchall()
        return render_template('invoice_detail.html',i=i,payments=payments,methods=METHODS,today=date.today().isoformat())
    @app.post('/invoice/<int:invoice_id>/payment')
    def record_payment(invoice_id):
        verify()
        with closing(db()) as c:
            try:
                with c: c.execute('BEGIN IMMEDIATE'); add_payment(c,invoice_id,request.form)
                flash('Payment recorded. No funds were processed.','success')
            except ValueError as e: flash(str(e),'error')
        return redirect(url_for('invoice_detail',invoice_id=invoice_id))
    @app.post('/invoice/<int:invoice_id>/payment/<int:payment_id>/void')
    def reverse_payment(invoice_id,payment_id):
        verify()
        with closing(db()) as c:
            try:
                with c: c.execute('BEGIN IMMEDIATE'); void_payment(c,invoice_id,payment_id,clean(request.form,'reason',500,True))
                flash('Payment record voided. No refund was processed.','success')
            except ValueError as e: flash(str(e),'error')
        return redirect(url_for('invoice_detail',invoice_id=invoice_id))
    @app.post('/invoice/<int:invoice_id>/void')
    def cancel_invoice(invoice_id):
        verify()
        with closing(db()) as c:
            try:
                with c: c.execute('BEGIN IMMEDIATE'); void_invoice(c,invoice_id,clean(request.form,'reason',500,True))
                flash('Invoice voided. A fresh authorization is required for reissue.','success')
            except ValueError as e: flash(str(e),'error')
        return redirect(url_for('invoice_detail',invoice_id=invoice_id))
    @app.get('/reports')
    def business_reports():
        with closing(db()) as c:
            rows,stats=ledger(c)
            monthly=c.execute('''SELECT substr(paid_on,1,7) AS month,SUM(amount_cents) AS amount,COUNT(*) AS payments FROM invoice_payments WHERE voided_at IS NULL GROUP BY month ORDER BY month DESC LIMIT 24''').fetchall()
            statuses=c.execute('SELECT status,COUNT(*) AS count,COALESCE(SUM(total),0) AS total FROM estimates GROUP BY status ORDER BY status').fetchall()
        return render_template('business_reports.html',stats=stats,monthly=monthly,statuses=statuses,outstanding=[i for i in rows if i['balance_cents']>0])
    @app.get('/estimate/<int:estimate_id>/pdf')
    def estimate_pdf(estimate_id):
        with closing(db()) as c:
            try: doc=snapshot(c,estimate_id)
            except ValueError: abort(404)
            doc['shop']=shop(c)
        return send_file(make_pdf(doc),mimetype='application/pdf',as_attachment=True,download_name=f'estimate-{estimate_id}.pdf',max_age=0)
    @app.get('/invoice/<int:invoice_id>/pdf')
    def invoice_pdf(invoice_id):
        with closing(db()) as c:
            try: i=invoice(c,invoice_id)
            except ValueError: abort(404)
        return send_file(make_pdf(i['doc'],i),mimetype='application/pdf',as_attachment=True,download_name=f'invoice-{invoice_id}.pdf',max_age=0)
