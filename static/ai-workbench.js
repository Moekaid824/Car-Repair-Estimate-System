(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const form = document.querySelector('.estimate-form');
  if (!form || !byId('generate-ai-plan')) return;
  const field = name => form.elements.namedItem(name);
  const vehicle = () => Object.fromEntries(['vehicle_year','vehicle_make','vehicle_model'].map(k=>[k,field(k).value]));
  const repair = field('repair_description');
  const confirmation=byId('vehicle-confirmed'), configuration=byId('vehicle-configuration'), preference=byId('parts-preference');
  const reviewConfirm=byId('review-confirm'), reviewRow=byId('review-confirm-row');
  const identity=()=>JSON.stringify({...vehicle(),vin:field('vin').value.trim(),configuration:configuration.value.trim()});
  let confirmedIdentity='';
  confirmation.addEventListener('change',()=>{confirmedIdentity=confirmation.checked?identity():'';});
  window.resetVehicleConfirmation=()=>{confirmation.checked=false;confirmedIdentity='';};
  form.addEventListener('input', e=>{if(['vin','vehicle_year','vehicle_make','vehicle_model'].includes(e.target.name)||e.target===configuration)window.resetVehicleConfirmation();});
  const confirmed=()=>confirmation.checked&&confirmedIdentity===identity();
  const generate = byId('generate-ai-plan'), lookup = byId('lookup-database');
  const planResult = byId('plan-result'), planActions = byId('plan-actions'), planStatus = byId('estimate-ai-message');
  const photoInput = byId('damage-photos'), consent = byId('photo-consent'), photoButton=byId('analyze-photos');
  const photoResult = byId('photo-result'), photoStatus=byId('photo-status'), applyNotes=byId('apply-photo-notes');
  let plan=null, planContext='', observations=null, observationVehicle='', urls=[], photoVersion=0, approvedPhoto=null;
  const reuse=byId('reuse-history');
  const approvedChecklist=()=>approvedPhoto&&approvedPhoto.identity===identity()&&approvedPhoto.description===repair.value?approvedPhoto.components:[];
  const format = new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'});
  const context=()=>JSON.stringify({...vehicle(),description:repair.value,vin:field('vin').value,configuration:configuration.value,preference:preference.value,confirmed:confirmed(),reuse:reuse.checked,photo:approvedChecklist()});
  function el(tag, content, parent) {const node=document.createElement(tag);node.textContent=content;parent.append(node);return node;}
  function list(parent,title,items){if(!items?.length)return;el('h5',title,parent);const ul=el('ul','',parent);items.forEach(item=>el('li',item,ul));}
  function componentTable(parent,rows){if(!rows?.length)return;const details=el("details","",parent);el("summary",`Component checklist (${rows.length} components)`,details);const ul=el("ul","",details);rows.forEach(r=>el("li",`${r.component} · ${r.status}${r.evidence?" — "+r.evidence:""}`,ul));}
  function selectableList(parent,title,rows,label){if(!rows.length)return;el('h5',title,parent);const ul=el('ul','',parent);rows.forEach((row,i)=>{const li=el('li','',ul);const wrap=el('label','',li);wrap.className='draft-choice';const input=document.createElement('input');input.type='checkbox';input.checked=!row.excluded;input.addEventListener('change',()=>{row.excluded=!input.checked;reviewConfirm.checked=false;refreshDraftTotal();});wrap.append(input,document.createTextNode(label(row)));});}
  let totalNode=null;
  function refreshDraftTotal(){if(!plan||!totalNode)return;const parts=plan.parts.filter(p=>!p.excluded),ops=plan.operations.filter(o=>!o.excluded);const unresolved=parts.filter(p=>Number(p.part_cost)<=0).length+ops.filter(o=>Number(o.hours)<=0).length;const total=parts.reduce((sum,p)=>sum+Number(p.part_cost)*Number(p.quantity),0)+ops.reduce((sum,o)=>sum+Number(o.hours)*Number(o.rate),0)+Number(plan.extra_costs||0);totalNode.textContent=`${unresolved?'Selected known amounts only':'Selected draft subtotal before tax'}: ${format.format(total)}`;}
  function setStatus(node,message,error=false){node.textContent=message;node.classList.toggle('error-text',error);}
  async function send(url, options) {const response=await fetch(url,options);const result=await response.json();if(!response.ok||!result.success)throw new Error(result.message||'Request failed.');return result;}
  const unresolvedCount = draft => draft.parts.filter(p=>Number(p.part_cost)<=0).length + draft.operations.filter(o=>Number(o.hours)<=0).length;
  function discard(){plan=null;planResult.replaceChildren();planResult.hidden=true;planActions.hidden=true;reviewRow.hidden=true;reviewConfirm.checked=false;}
  async function requestPlan(mode){
    if(!repair.value.trim()){setStatus(planStatus,'Enter repair notes first.',true);return;}
    if(mode==='gemini'&&(!confirmed()||Object.values(vehicle()).some(v=>!v.trim()))){setStatus(planStatus,'Confirm the year, make, model and configuration first.',true);return;}
    discard();generate.disabled=lookup.disabled=true;setStatus(planStatus,'Preparing draft — inspection, itemization and quality checks may require several API calls. Existing estimate will not change.');
    const requestedContext=context();
    try {
      const result=await send('/api/generate-estimate-fields',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...vehicle(),description:repair.value,vin:field('vin').value,vehicle_confirmed:confirmed(),configuration:configuration.value,parts_preference:preference.value,reuse_history:reuse.checked,photo_checklist:approvedChecklist(),mode})});
      if(context()!==requestedContext){setStatus(planStatus,'Vehicle or repair notes changed. Generate a new draft.',true);return;}
      plan=result.suggestion;planContext=requestedContext;planResult.replaceChildren();
      el('h4',result.source,planResult);el('p',result.message,planResult);
      if(plan.identity_source)el('p','Vehicle identity: '+plan.identity_source,planResult);
      if(plan.inspection_checklist){el('h5','Stage 1 · Evidence inspection',planResult);list(planResult,'Visible / reported damage',plan.inspection_checklist.filter(r=>['visible damage','reported damage'].includes(r.status)).map(r=>`${r.component} — ${r.evidence}`));list(planResult,'Inspection-only findings',plan.inspection_checklist.filter(r=>r.status==='inspection required').map(r=>`${r.component} — ${r.evidence}`));componentTable(planResult,plan.inspection_checklist);}
      list(planResult,'Local historical references',plan.reference_notes);
      const scope=plan.accuracy||{};
      // Only a conservative textual cross-check; a technician must review all lines.
      const normalize=value=>String(value||'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
      const inspection=(scope.scope_review||[]).filter(x=>x.evidence==='suspected'||x.action==='inspect').map(x=>normalize(x.component)).filter(x=>x.length>=5);
      let excluded=0;
      plan.parts.forEach(p=>{if(inspection.includes(normalize(p.part_name))){p.excluded=true;excluded++;}});
      plan.operations.forEach(o=>{const name=normalize(o.description);if(/^(replace|repair|refinish) /.test(name)&&inspection.some(x=>name.endsWith(' '+x))){o.excluded=true;excluded++;}});
      if(excluded)el('p',`${excluded} possible inspection-only charge(s) are unchecked by default. Add only after confirming the work.`,planResult);
      list(planResult,'Scope assessment — visible or reported (not teardown verified)',(scope.scope_review||[]).filter(x=>x.evidence!=='suspected'&&x.action!=='inspect').map(x=>`${x.component} · ${x.evidence} · ${x.action} — ${x.reason}`));
      list(planResult,'Inspection only — do not charge without confirmation',(scope.scope_review||[]).filter(x=>x.evidence==='suspected'||x.action==='inspect').map(x=>`${x.component} · ${x.evidence} — ${x.reason}`));
      list(planResult,'Possible omissions — verify before adding',scope.possible_omissions);
      list(planResult,'Possible overlaps — verify before billing',scope.possible_overlaps);
      list(planResult,'Automatic completeness checks',plan.review_flags);

      if(plan.inspection_checklist)el('h5','Stage 2 · Itemized estimate',planResult);
      selectableList(planResult,'Suggested parts — uncheck any line to exclude',plan.parts,p=>`${p.quantity} × ${p.part_name} · ${Number(p.part_cost)>0?format.format(p.part_cost)+" each":"Price needed (unknown)"} · ${p.part_type}${p.classification_assumed?" (requested, unverified)":""} · ${p.price_source}`);
      selectableList(planResult,'Suggested operations — uncheck any line to exclude',plan.operations,o=>`${o.description} · ${o.category} · ${o.time_source||"Unverified time"} · ${Number(o.hours)>0?`${o.hours} hr × ${format.format(o.rate)} = ${format.format(o.hours*o.rate)}`:`Hours needed (unknown) · ${format.format(o.rate)}/hr`}`);
      if(plan.extra_costs||plan.extra_cost_notes)el('p',`Extra costs: ${format.format(plan.extra_costs)} — ${plan.extra_cost_notes||'Confirm details'}`,planResult);
      const unresolved=unresolvedCount(plan);
      totalNode=el('p','',planResult);refreshDraftTotal();
      if(unresolved){const warning=el('p',`${unresolved} price/time field(s) still need manual entry. Unknown amounts will be zero placeholders in the form, not free repairs.`,planResult);warning.classList.add('error-text');}
      if(plan.quality_status){el('h5','Stage 3 · Independent quality review',planResult);el('p',plan.quality_status==='completed'?'Quality review completed — advisory findings, not verified repair procedures.':'Quality review unavailable — regenerate or manually review before applying.',planResult);list(planResult,'Quality-control findings',(plan.quality_findings||[]).map(r=>`${r.issue} — ${r.action}`));}
      list(planResult,'Technician verification',plan.checks);el('p','Verify prices, labor hours, fitment and repair procedures. No tax settings will change.',planResult);
      planResult.hidden=false;planActions.hidden=false;reviewRow.hidden=false;reviewConfirm.checked=false;setStatus(planStatus,unresolved?'Draft incomplete — missing prices or hours require manual entry.':'Draft ready. Review it before applying.',Boolean(unresolved));
    }catch(error){setStatus(planStatus,error.message||'Unable to generate a draft.',true);}
    finally{generate.disabled=lookup.disabled=false;}
  }
  generate.addEventListener('click',()=>requestPlan('gemini'));lookup.addEventListener('click',()=>requestPlan('database'));
  byId('discard-plan').addEventListener('click',()=>{discard();setStatus(planStatus,'Draft discarded. Estimate unchanged.');});
  byId('apply-plan').addEventListener('click',()=>{
    if(!plan)return;if(planContext!==context()){discard();setStatus(planStatus,'Vehicle or repair notes changed. Generate a new draft.',true);return;}
    if(!reviewConfirm.checked){setStatus(planStatus,'Review the scope and check the confirmation box first.',true);return;}
    const selected={...plan,parts:plan.parts.filter(p=>!p.excluded),operations:plan.operations.filter(o=>!o.excluded)};
    if(!selected.parts.length&&!selected.operations.length){setStatus(planStatus,'Select at least one part or operation to apply.',true);return;}
    const unresolved=unresolvedCount(selected);
    if(!window.confirm('Replace current parts, operations and extra costs with this draft? Your tax settings will stay unchanged.'+(unresolved?` ${unresolved} unknown price/time field(s) will be zero placeholders. Enter those amounts manually before finalizing.`:'')))return;
    window.loadGeneratedParts(selected.parts);window.loadGeneratedOperations(selected);field('extra_costs').value=plan.extra_costs;field('extra_cost_notes').value=plan.extra_cost_notes||'';
    form.dispatchEvent(new Event('estimate:updated'));discard();setStatus(planStatus,unresolved?'Draft applied with missing amounts. Enter actual prices and hours before finalizing.':'Draft applied. Review every line before saving.',Boolean(unresolved));
  });
  function clearPhotos(){urls.forEach(URL.revokeObjectURL);urls=[];byId('photo-thumbnails').replaceChildren();observations=null;approvedPhoto=null;photoResult.hidden=applyNotes.hidden=true;photoResult.replaceChildren();}
  function validateFiles(files){return files.length>=1&&files.length<=3&&files.every(f=>f.size>0&&f.size<=4*1024*1024&&['image/jpeg','image/png','image/webp'].includes(f.type));}
  photoInput.addEventListener('change',()=>{
    photoVersion++;clearPhotos();consent.checked=false;const files=[...photoInput.files];
    if(!files.length){setStatus(photoStatus,'');return;}
    if(!validateFiles(files)){setStatus(photoStatus,'Select 1–3 JPEG, PNG or WebP photos, each up to 4 MB.',true);return;}
    files.forEach(f=>{const img=document.createElement('img');const url=URL.createObjectURL(f);urls.push(url);img.src=url;img.alt='Selected vehicle damage photo';byId('photo-thumbnails').append(img);});setStatus(photoStatus,`${files.length} photo(s) selected.`);
  });
  photoButton.addEventListener('click',async()=>{
    const files=[...photoInput.files];if(!validateFiles(files)||!consent.checked){setStatus(photoStatus,'Select valid photos and confirm permission first.',true);return;}
    const version=photoVersion, vehicleContext=JSON.stringify(vehicle());observations=null;approvedPhoto=null;photoResult.hidden=applyNotes.hidden=true;photoResult.replaceChildren();photoButton.disabled=true;setStatus(photoStatus,'Analyzing visible damage…');
    const body=new FormData();files.forEach(f=>body.append('photos',f));body.append('consent','1');Object.entries(vehicle()).forEach(([k,v])=>body.append(k,v));
    try{const result=await send('/api/analyze-damage',{method:'POST',body});if(version!==photoVersion||vehicleContext!==JSON.stringify(vehicle())){setStatus(photoStatus,'Photos or vehicle changed. Analyze again.',true);return;}
      observations=result.analysis;observationVehicle=vehicleContext;el('h4','Photo analysis · Gemini',photoResult);if(observations.vehicle_observation)el('p','Apparent vehicle (unverified): '+observations.vehicle_observation,photoResult);if(observations.identity_warning){const w=el('p','Vehicle identity warning: '+observations.identity_warning,photoResult);w.classList.add('error-text');window.resetVehicleConfirmation();}list(photoResult,'Visible damage',observations.visible_damage);list(photoResult,'Possible inspection checks',observations.possible_checks);list(photoResult,'Limitations',observations.limitations);componentTable(photoResult,observations.components);if(observations.description)el('p',observations.description,photoResult);el('p','Photos cannot confirm hidden damage, structural integrity or roadworthiness.',photoResult);photoResult.hidden=false;applyNotes.hidden=!observations.description;setStatus(photoStatus,'Review observations before adding them to your notes.');
    }catch(error){setStatus(photoStatus,error.message||'Photo analysis failed.',true);}finally{photoButton.disabled=false;}
  });
  applyNotes.addEventListener('click',()=>{if(!observations?.description)return;if(observationVehicle!==JSON.stringify(vehicle())){applyNotes.hidden=true;setStatus(photoStatus,'Vehicle changed. Analyze again.',true);return;}const evidence=(observations.components||[]).filter(r=>r.status==='visible damage').map(r=>`${r.component}: ${r.evidence}`).join('; ');repair.value=[repair.value.trim(),'Photo observations (AI draft; verify): '+observations.description,evidence?'Visible findings: '+evidence:''].filter(Boolean).join('\n\n');approvedPhoto={identity:identity(),description:repair.value,components:observations.components||[]};repair.dispatchEvent(new Event('input',{bubbles:true}));applyNotes.hidden=true;setStatus(photoStatus,'Draft observations added. Review and edit before saving.');});
  window.addEventListener('pagehide',()=>urls.forEach(URL.revokeObjectURL));
})();
