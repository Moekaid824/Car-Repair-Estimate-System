"""PDF exports from the persisted estimate or immutable invoice snapshot."""
from io import BytesIO
from pathlib import Path
import os
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether

NAVY=colors.HexColor('#17324A'); TEAL=colors.HexColor('#086A73'); PALE=colors.HexColor('#EDF5F5'); GRAY=colors.HexColor('#526575')
def document_fonts():
    # Use locally installed Times New Roman on Windows; never distribute font files.
    folder=Path(os.getenv('REPAIR_FONT_DIR', str(Path(os.getenv('WINDIR','C:/Windows'))/'Fonts')))
    regular,bold=folder/'times.ttf',folder/'timesbd.ttf'
    if regular.is_file() and bold.is_file():
        try:
            for name,path in [('RepairTimes',regular),('RepairTimes-Bold',bold)]:
                if name not in pdfmetrics.getRegisteredFontNames(): pdfmetrics.registerFont(TTFont(name,str(path)))
            return 'RepairTimes','RepairTimes-Bold'
        except Exception: pass
    return 'Times-Roman','Times-Bold'

def make_pdf(doc, invoice=None):
    regular,bold=document_fonts()
    buf=BytesIO(); e=doc['estimate']; shop=doc['shop']; styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='Cell',fontName=regular,fontSize=9,leading=11,textColor=NAVY,spaceAfter=0,splitLongWords=True))
    styles.add(ParagraphStyle(name='RightCell',parent=styles['Cell'],alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name='HeaderCell',parent=styles['Cell'],fontName=bold,textColor=colors.white))
    styles.add(ParagraphStyle(name='Section',fontName=bold,fontSize=12,leading=14,textColor=TEAL,spaceBefore=9,spaceAfter=4,keepWithNext=True))
    styles.add(ParagraphStyle(name='Shop',fontName=bold,fontSize=20,leading=23,textColor=NAVY,spaceAfter=6))
    def p(v,style='Cell'):
        return Paragraph(escape(str(v if v is not None else '')).replace('\n','<br/>'),styles[style])
    def money(v): return f'${float(v):,.2f}'
    def cash(v): return money(v/100)
    def table(headers,rows,widths):
        data=[[p(h,'HeaderCell') for h in headers]]+[[p(x,'RightCell' if j==len(row)-1 else 'Cell') for j,x in enumerate(row)] for row in rows]
        t=Table(data,colWidths=widths,repeatRows=1, hAlign='LEFT',splitByRow=1,splitInRow=1)
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),NAVY),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,PALE]),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4),('LINEBELOW',(0,0),(-1,-1),.3,colors.HexColor('#D9E4E8'))]))
        return t
    title=f"Invoice #{invoice['id']:06d}" if invoice else f"Estimate #{e['id']:06d}"
    if invoice and invoice['voided_at']: title='VOID — '+title
    story=[p(shop['name'],'Shop'),p(' | '.join(v for v in (shop['address'],shop['phone'],shop['email']) if v)),Spacer(1,9),p(title,'Shop'),p('Issued: '+invoice['issued_at'] if invoice else 'Created: '+e['created_at'])]
    if invoice: story.append(p(f"Original estimate #{e['id']} | Payment status: {invoice['status']}"))
    if e.get('supplement_of'): story.append(p(f"Supplement to estimate #{e['supplement_of']} — additional charges only"))
    story += [p('Customer & vehicle','Section'),p(e['snapshot_name']),p(e['snapshot_phone']),p(' '.join(str(e[k] or '') for k in ('snapshot_year','snapshot_make','snapshot_model'))),p('VIN: '+(e['snapshot_vin'] or 'Not supplied')),p('Repair scope','Section'),p(e['repair_description'])]
    if doc['parts']:
        story += [p('Parts','Section'),table(['Part / classification','Qty','Unit price','Total'],[(r['part_name']+' / '+r['part_type']+((' / '+r['part_number']) if r['part_number'] else '')+((' / '+r['price_source']) if not invoice and r.get('price_source') else ''),r['quantity'],money(r['part_cost']),money(r['line_total'])) for r in doc['parts']],[282,44,96,94])]
    if doc['operations']:
        story += [p('Labor & materials','Section'),table(['Operation / category','Hours','Rate','Total'],[(r['description']+' / '+r['category']+((' / '+r['time_source']) if not invoice and r.get('time_source') else ''),r['hours'],money(r['rate']),money(r['line_total'])) for r in doc['operations']],[282,44,96,94])]
    totals=[('Parts',money(e['parts_total'])),('Labor',money(e['labor_total'])),('Paint materials',money(e['materials_total'])),('Extra costs',money(e['extra_costs'])),('Subtotal',money(e['subtotal'])),('Taxable subtotal',money(e['taxable_subtotal'] or 0)),(f"Sales tax ({e['tax_rate']}%)",money(e['tax_amount'])),('Total',money(e['total']))]
    if invoice: totals += [('Recorded payments',cash(invoice['paid_cents'])),('Balance due',cash(invoice['balance_cents']))]
    totals_table=table(['Description','Amount'],totals,[330,186]); totals_table.setStyle(TableStyle([('BACKGROUND',(0,-1),(-1,-1),colors.HexColor('#DCEEEE')),('LINEABOVE',(0,-1),(-1,-1),1,TEAL)])); story += [KeepTogether([p('Totals','Section'),totals_table])]
    if e['extra_cost_notes']: story += [p('Extra cost notes','Section'),p(e['extra_cost_notes'])]
    if invoice and invoice['voided_at']: story += [p('Void notice','Section'),p('This invoice is void. Do not collect payment.')]
    if not invoice: story += [p('Estimate notice','Section'),p('Proposed charges only. Verify parts, labor and repair scope. Additional damage requires separate review and authorization.')]
    if shop['document_note']: story += [p('Shop note','Section'),p(shop['document_note'])]
    def footer(canvas,d):
        canvas.saveState();canvas.setStrokeColor(TEAL);canvas.line(48,39,564,39);canvas.setFont(regular,8);canvas.setFillColor(GRAY);canvas.drawString(48,26,title);canvas.drawRightString(564,26,f'Page {d.page}');canvas.restoreState()
    SimpleDocTemplate(buf,pagesize=letter,leftMargin=48,rightMargin=48,topMargin=45,bottomMargin=54,title=title,author=shop['name']).build(story,onFirstPage=footer,onLaterPages=footer)
    buf.seek(0);return buf
