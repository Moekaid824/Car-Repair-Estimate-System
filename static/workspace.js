(() => {
  'use strict';
  const search = document.getElementById('estimate-search');
  if (search) {
    const rows = [...document.querySelectorAll('#saved-estimates-table tbody tr')];
    const count = document.getElementById('estimate-count');
    const empty = document.getElementById('no-search-results');
    function filter() {
      const query = search.value.trim().toLowerCase();
      let visible = 0;
      rows.forEach(row => {
        const matches = (row.textContent + ' ' + row.dataset.search).toLowerCase().includes(query);
        row.hidden = !matches;
        if (matches) visible++;
      });
      count.textContent = query ? `${visible} of ${rows.length} saved` : `${rows.length} saved`;
      empty.hidden = visible !== 0;
    }
    search.addEventListener('input', filter);
    filter();
  }
  const form = document.querySelector('.estimate-form');
  if (!form) return;
  const partsContainer = form.querySelector('#parts-container');
  const operationsContainer = form.querySelector('#operations-container');
  const config = JSON.parse(document.getElementById('estimate-config').textContent);
  const format = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
  // Integer arithmetic matches server-side half-up cent rounding.
  const scaled = field => {
    const text = String(field?.value || '0');
    if (!/^\d*(?:\.\d{0,2})?$/.test(text) || !Number.isFinite(Number(text))) return 0n;
    const [whole, fraction = ''] = text.split('.');
    return BigInt(whole || '0') * 100n + BigInt(fraction.padEnd(2, '0'));
  };
  const roundedDivide = (n, d) => (n + d / 2n) / d;
  const currency = n => format.format(Number(n) / 100);
  const get = (row, name) => row.querySelector(`[name="${name}"]`);
  const field = name => form.elements.namedItem(name);
  function update() {
    let parts = 0n, labor = 0n, materials = 0n;
    partsContainer.querySelectorAll('.part-row').forEach(row => {
      const amount = get(row,'part_name[]').value.trim() ? roundedDivide(scaled(get(row,'quantity[]')) * scaled(get(row,'part_cost[]')),100n) : 0n;
      parts += amount; row.querySelector('[data-line-total]').textContent = currency(amount);
    });
    operationsContainer.querySelectorAll('.operation-row').forEach(row => {
      const amount = get(row,'operation_description[]').value.trim() ? roundedDivide(scaled(get(row,'operation_hours[]')) * scaled(get(row,'operation_rate[]')),100n) : 0n;
      if (get(row,'operation_category[]').value === 'Paint materials') materials += amount; else labor += amount;
      row.querySelector('[data-line-total]').textContent = currency(amount);
    });
    const extra = scaled(field('extra_costs'));
    const amounts = {parts, labor, materials, extra};
    const subtotal = parts + labor + materials + extra;
    const taxable = Object.entries(amounts).reduce((sum,[key,amount])=>sum+(field('tax_'+key).checked?amount:0n),0n);
    const warning=document.getElementById("labor-tax-warning"); if(warning) warning.hidden=!field("tax_labor").checked;
    const tax = roundedDivide(taxable * scaled(field('tax_rate')),10000n);
    const total = subtotal + tax;
    Object.entries({...amounts, subtotal, taxable, tax, total}).forEach(([key, value]) => {
      form.querySelector(`[data-total="${key}"]`).textContent = currency(value);
    });
  }
  function control(label, name, value, opts={}) {
    const wrap = document.createElement('label'); wrap.textContent = label;
    const input = document.createElement(opts.options ? 'select' : 'input'); input.name=name;
    if(opts.options) opts.options.forEach(option=>input.add(new Option(option,option)));
    else {input.type=opts.numeric?'number':'text'; if(opts.numeric) {input.min=opts.min??'0'; input.max=opts.max??'100000000'; input.step=opts.step??'0.01';} if(opts.placeholder) input.placeholder=opts.placeholder;}
    input.value=value; wrap.append(input); return wrap;
  }
  function end(row, remove) {
    const div=document.createElement('div'); div.className='line-end';
    const span=document.createElement('span'); span.textContent='Line total '; const strong=document.createElement('strong'); strong.dataset.lineTotal=''; strong.textContent='$0.00'; span.append(strong);
    const button=document.createElement('button'); button.type='button'; button.className='remove-part-btn'; button.textContent='Remove'; button.addEventListener('click',()=>remove(button)); div.append(span,button); row.append(div);
  }
  window.addPart = function(part={}) {
    const row=document.createElement('div'); row.className='part-row line-card';
    const name=control('Part name','part_name[]',part.part_name??'',{placeholder:'e.g. Front bumper cover'}); name.className='line-name';
    row.append(name,control('Classification','part_type[]',config.partTypes.includes(part.part_type)?part.part_type:'Unspecified',{options:config.partTypes}),control('Quantity','quantity[]',part.quantity??1,{numeric:true,min:'1',max:'10000',step:'1'}),control('Unit cost ($)','part_cost[]',part.part_cost??'',{numeric:true,placeholder:'0.00'}));
    const source=control('Price source','price_source[]',config.priceSources.includes(part.price_source)?part.price_source:'Manual / unverified',{options:config.priceSources}); source.className='price-source-field'; row.append(source);
    const details=document.createElement('details');details.className='quote-details';const summary=document.createElement('summary');summary.textContent='Part number & supplier quote';details.append(summary);
    const meta=document.createElement('div');meta.className='accuracy-fields';meta.append(control('Verified part number','part_number[]',part.part_number??'',{placeholder:'Supplier-confirmed only'}),control('Supplier','supplier[]',part.supplier??'',{placeholder:'e.g. LKQ / dealer'}),control('Quote reference / date','quote_reference[]',part.quote_reference??'',{placeholder:'Quote ID and date'}));details.append(meta);const hint=document.createElement('p');hint.className='ai-note';hint.textContent='A Supplier quote requires a positive unit price, supplier and quote reference. Otherwise it saves as Manual / unverified.';details.append(hint);row.append(details);
    end(row,window.removePart); partsContainer.append(row); update();
  };
  window.removePart = button => {button.closest('.part-row').remove(); update();};
  window.addOperation = function(op={}) {
    const category = Object.hasOwn(config.rates,op.category)?op.category:'Mechanical';
    const row=document.createElement('div'); row.className='operation-row line-card';
    const name=control('Repair operation','operation_description[]',op.description??'',{placeholder:'e.g. Remove and install bumper'}); name.className='line-name';
    row.append(name,control('Category','operation_category[]',category,{options:Object.keys(config.rates)}),control('Hours','operation_hours[]',op.hours??0,{numeric:true,max:'10000'}),control('Rate ($/hr)','operation_rate[]',op.rate??config.rates[category],{numeric:true}));
    row.append(control("Labor time source","time_source[]",config.timeSources.includes(op.time_source)?op.time_source:"Manual / unverified",{options:config.timeSources}),control("Time reference / date","time_reference[]",op.time_reference??"",{placeholder:"Documented source / operation / date"}));
    end(row,window.removeOperation); operationsContainer.append(row); update();
  };
  window.removeOperation = button => {button.closest('.operation-row').remove(); update();};
  window.loadGeneratedParts = parts => {partsContainer.replaceChildren(); (parts||[]).forEach(p=>window.addPart(p)); update();};
  window.loadGeneratedOperations = suggestion => {
    operationsContainer.replaceChildren();
    if (Array.isArray(suggestion.operations)) suggestion.operations.forEach(op=>window.addOperation(op));
    else if (Number(suggestion.labor_hours)>0) window.addOperation({description:'Suggested labor — verify and itemize',category:'General / other',hours:suggestion.labor_hours,rate:suggestion.labor_rate});
    update();
  };
  form.querySelectorAll('label:not([for])').forEach((label,i)=>{
    const input=label.querySelector('input,textarea,select')||label.parentElement.querySelector('input,textarea,select');
    if(input){if(!input.id)input.id=`estimate-field-${i}`;label.htmlFor=input.id;}
  });
  form.addEventListener('input', event=>{
    if (['part_name[]','part_cost[]','quantity[]','part_type[]','part_number[]','supplier[]','quote_reference[]'].includes(event.target.name)) { const row=event.target.closest('.part-row'); const source=get(row,'price_source[]'); if(source) source.value='Manual / unverified'; if(['part_name[]','part_type[]','part_number[]','part_cost[]','quantity[]'].includes(event.target.name)){get(row,'quote_reference[]').value=''; if(['part_name[]','part_type[]'].includes(event.target.name))get(row,'part_number[]').value='';}  }
    if (['operation_description[]','operation_category[]','operation_hours[]'].includes(event.target.name)) {const row=event.target.closest('.operation-row');get(row,'time_source[]').value='Manual / unverified';get(row,'time_reference[]').value='';}
    if(event.target.name==='time_reference[]') get(event.target.closest('.operation-row'),'time_source[]').value='Manual / unverified';
    update();
  });
  form.addEventListener('change' , event=>{
    if(event.target.name==='operation_category[]') get(event.target.closest('.operation-row'),'operation_rate[]').value=config.rates[event.target.value];
    update();
  });
  form.addEventListener('estimate:updated', update);
  update();
})();
