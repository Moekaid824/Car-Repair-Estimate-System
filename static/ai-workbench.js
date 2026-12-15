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
  const photoSide=byId('photo-side'), evidenceStatus=byId('approved-evidence-status'), clearEvidence=byId('clear-approved-evidence'), restoreEvidence=byId('restore-approved-evidence');
  const photoResult = byId('photo-result'), photoStatus=byId('photo-status'), applyNotes=byId('apply-photo-notes');
  let plan=null, planContext='', observations=null, observationVehicle='', urls=[], photoVersion=0, approvedPhoto=null, detachedPhoto=null;
  const reuse=byId('reuse-history');
  const approvedChecklist=()=>approvedPhoto&&approvedPhoto.identity===identity()&&approvedPhoto.side===photoSide.value?approvedPhoto.components:[];
  const normalizeNotes=value=>value.trim().replace(/\s+/g,' ');
  const format = new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'});
  const context=()=>JSON.stringify({...vehicle(),description:normalizeNotes(repair.value),vin:field('vin').value,configuration:configuration.value,preference:preference.value,confirmed:confirmed(),side:photoSide.value,reuse:reuse.checked,photo:approvedChecklist()});
  function el(tag, content, parent) {const node=document.createElement(tag);node.textContent=content;parent.append(node);return node;}
  function list(parent,title,items){if(!items?.length)return;el('h5',title,parent);const ul=el('ul','',parent);items.forEach(item=>el('li',item,ul));}
  function componentTable(parent,rows){if(!rows?.length)return;const details=el("details","",parent);el("summary",`Component checklist (${rows.length} components)`,details);const ul=el("ul","",details);rows.forEach(r=>el("li",`${r.component} · ${r.status}${r.evidence?" — "+r.evidence:""}`,ul));}
  function selectableList(parent,title,rows,label){if(!rows.length)return;el('h5',title,parent);const ul=el('ul','',parent);rows.forEach((row,i)=>{const li=el('li','',ul);const wrap=el('label','',li);wrap.className='draft-choice';const input=document.createElement('input');input.type='checkbox';input.checked=!row.excluded;input.addEventListener('change',()=>{row.excluded=!input.checked;reviewConfirm.checked=false;refreshDraftTotal();});wrap.append(input,document.createTextNode(label(row)));});}
  let totalNode=null;
  function refreshDraftTotal(){if(!plan||!totalNode)return;const parts=plan.parts.filter(p=>!p.excluded),ops=plan.operations.filter(o=>!o.excluded);const unresolved=parts.filter(p=>Number(p.part_cost)<=0).length+ops.filter(o=>Number(o.hours)<=0).length;const total=parts.reduce((sum,p)=>sum+Number(p.part_cost)*Number(p.quantity),0)+ops.reduce((sum,o)=>sum+Number(o.hours)*Number(o.rate),0)+Number(plan.extra_costs||0);totalNode.textContent=`${unresolved?'Selected known amounts only':'Selected draft subtotal before tax'}: ${format.format(total)}`;}
  function setStatus(node,message,error=false){node.textContent=message;node.classList.toggle('error-text',error);}
  async function send(url, options) {const headers=new Headers(options.headers||{});headers.set("X-CSRF-Token",document.querySelector('meta[name="csrf-token"]').content);const response=await fetch(url,{...options,headers});const result=await response.json();if(!response.ok||!result.success)throw new Error(result.message||'Request failed.');return result;}
  const unresolvedCount = draft => draft.parts.filter(p=>Number(p.part_cost)<=0).length + draft.operations.filter(o=>Number(o.hours)<=0).length;
  function discard(){plan=null;planResult.replaceChildren();planResult.hidden=true;planActions.hidden=true;reviewRow.hidden=true;reviewConfirm.checked=false;}
  function invalidateDraft(){
    if(plan && planContext!==context()){discard();setStatus(planStatus,'Repair details changed. Generate a fresh draft before applying prices.');}
  }
  function showEvidence(){
    const active=approvedChecklist().length>0;
    clearEvidence.hidden=!active;
    restoreEvidence.hidden=active||!detachedPhoto||detachedPhoto.identity!==identity()||detachedPhoto.side!==photoSide.value;
    evidenceStatus.textContent=active?'Reviewed photo checklist is attached to this estimate draft. Editing the description does not remove it. Clear it if the evidence is no longer applicable.':'';
  }
  clearEvidence.addEventListener('click',()=>{detachedPhoto=approvedPhoto;approvedPhoto=null;showEvidence();invalidateDraft();setStatus(photoStatus,'Photo evidence removed from AI estimate input. Existing written notes are unchanged; edit them if needed.');});
  restoreEvidence.addEventListener('click',()=>{if(!detachedPhoto||detachedPhoto.identity!==identity()||detachedPhoto.side!==photoSide.value)return;approvedPhoto=detachedPhoto;detachedPhoto=null;showEvidence();invalidateDraft();setStatus(photoStatus,'Reviewed checklist restored. Written notes were not duplicated.');});
  form.addEventListener('input',()=>{showEvidence();invalidateDraft();});
  form.addEventListener('change',()=>{showEvidence();invalidateDraft();});
  async function requestPlan(mode){
    if(!repair.value.trim()){setStatus(planStatus,'Enter repair notes first.',true);return;}
    if(mode==='gemini'&&(!confirmed()||Object.values(vehicle()).some(v=>!v.trim()))){setStatus(planStatus,'Confirm the year, make, model and configuration first.',true);return;}
    discard();generate.disabled=lookup.disabled=true;setStatus(planStatus,'Preparing draft using your saved AI settings. Existing estimate will not change.');
    const requestedContext=context();
    try {
      const result=await send('/api/generate-estimate-fields',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...vehicle(),description:repair.value,vin:field('vin').value,vehicle_confirmed:confirmed(),configuration:configuration.value,parts_preference:preference.value,reuse_history:reuse.checked,photo_checklist:approvedChecklist(),mode})});
      if(context()!==requestedContext){setStatus(planStatus,'Repair details changed during generation. Finish editing, then generate a fresh draft.',true);return;}
      plan=result.suggestion;planContext=requestedContext;planResult.replaceChildren();
      el('h4',result.source,planResult);el('p',result.message,planResult);
      if(plan.identity_source)el('p','Vehicle identity: '+plan.identity_source,planResult);
      if(plan.inspection_checklist){el('h5','Stage 1 · Evidence inspection',planResult);if(plan.inspection_source)el('p',plan.inspection_source,planResult);list(planResult,'Visible / reported damage',plan.inspection_checklist.filter(r=>['visible damage','reported damage'].includes(r.status)).map(r=>`${r.component} — ${r.evidence}`));list(planResult,'Inspection-only findings',plan.inspection_checklist.filter(r=>r.status==='inspection required').map(r=>`${r.component} — ${r.evidence}`));componentTable(planResult,plan.inspection_checklist);}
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
      if(plan.quality_status){el('h5',plan.quality_status==='local_only'?'Economy · Local quality checks':'Stage 3 · Independent quality review',planResult);el('p',plan.quality_status==='local_only'?'Local completeness and scope checks ran. Independent Gemini quality review was not requested; verify manually.':plan.quality_status==='completed'?'Quality review completed — advisory findings, not verified repair procedures.':'Quality review unavailable — regenerate or manually review before applying.',planResult);list(planResult,'Quality-control findings',(plan.quality_findings||[]).map(r=>`${r.issue} — ${r.action}`));}
      list(planResult,'Technician verification',plan.checks);el('p','Verify prices, labor hours, fitment and repair procedures. No tax settings will change.',planResult);
      planResult.hidden=false;planActions.hidden=false;reviewRow.hidden=false;reviewConfirm.checked=false;setStatus(planStatus,unresolved?'Draft incomplete — missing prices or hours require manual entry.':'Draft ready. Review it before applying.',Boolean(unresolved));
    }catch(error){setStatus(planStatus,error.message||'Unable to generate a draft.',true);}
    finally{generate.disabled=lookup.disabled=false;}
  }
  generate.addEventListener('click',()=>requestPlan('gemini'));lookup.addEventListener('click',()=>requestPlan('database'));
  byId('discard-plan').addEventListener('click',()=>{discard();setStatus(planStatus,'Draft discarded. Estimate unchanged.');});
  byId('apply-plan').addEventListener('click',()=>{
    if(!plan)return;if(planContext!==context()){discard();setStatus(planStatus,'Repair details changed during generation. Finish editing, then generate a fresh draft.',true);return;}
    if(!reviewConfirm.checked){setStatus(planStatus,'Review the scope and check the confirmation box first.',true);return;}
    const selected={...plan,parts:plan.parts.filter(p=>!p.excluded),operations:plan.operations.filter(o=>!o.excluded)};
    if(!selected.parts.length&&!selected.operations.length){setStatus(planStatus,'Select at least one part or operation to apply.',true);return;}
    const unresolved=unresolvedCount(selected);
    if(!window.confirm('Replace current parts, operations and extra costs with this draft? Your tax settings will stay unchanged.'+(unresolved?` ${unresolved} unknown price/time field(s) will be zero placeholders. Enter those amounts manually before finalizing.`:'')))return;
    window.loadGeneratedParts(selected.parts);window.loadGeneratedOperations(selected);field('extra_costs').value=plan.extra_costs;field('extra_cost_notes').value=plan.extra_cost_notes||'';
    form.dispatchEvent(new Event('estimate:updated'));discard();setStatus(planStatus,unresolved?'Draft applied with missing amounts. Enter actual prices and hours before finalizing.':'Draft applied. Review every line before saving.',Boolean(unresolved));
  });
  function clearPhotos(){urls.forEach(URL.revokeObjectURL);urls=[];byId('photo-thumbnails').replaceChildren();observations=null;approvedPhoto=null;detachedPhoto=null;photoResult.hidden=applyNotes.hidden=true;photoResult.replaceChildren();showEvidence();invalidateDraft();}
  photoSide.addEventListener('change',()=>{photoVersion++;observations=null;approvedPhoto=null;detachedPhoto=null;photoResult.hidden=applyNotes.hidden=true;photoResult.replaceChildren();showEvidence();invalidateDraft();setStatus(photoStatus,'Damage location changed. Analyze the selected photos again.');});
  function validateFiles(files){return files.length>=1&&files.length<=3&&files.every(f=>f.size>0&&f.size<=4*1024*1024&&['image/jpeg','image/png','image/webp'].includes(f.type));}
  photoInput.addEventListener('change',()=>{
    photoVersion++;clearPhotos();consent.checked=false;const files=[...photoInput.files];
    if(!files.length){setStatus(photoStatus,'');return;}
    if(!validateFiles(files)){setStatus(photoStatus,'Select 1–3 JPEG, PNG or WebP photos, each up to 4 MB.',true);return;}
    files.forEach(f=>{const img=document.createElement('img');const url=URL.createObjectURL(f);urls.push(url);img.src=url;img.alt='Selected vehicle damage photo';byId('photo-thumbnails').append(img);});setStatus(photoStatus,`${files.length} photo(s) selected.`);
  });
  photoButton.addEventListener('click',async()=>{
    const files=[...photoInput.files];if(!validateFiles(files)||!consent.checked||!photoSide.value){setStatus(photoStatus,'Select valid photos, select the observed damage location, and confirm permission first.',true);return;}
    const version=photoVersion, vehicleContext=JSON.stringify(vehicle());observations=null;approvedPhoto=null;detachedPhoto=null;showEvidence();invalidateDraft();photoResult.hidden=applyNotes.hidden=true;photoResult.replaceChildren();photoButton.disabled=true;setStatus(photoStatus,'Analyzing visible damage…');
    const body=new FormData();files.forEach(f=>body.append('photos',f));body.append('consent','1');body.append('photo_side',photoSide.value);Object.entries(vehicle()).forEach(([k,v])=>body.append(k,v));
    try{const result=await send('/api/analyze-damage',{method:'POST',body});if(version!==photoVersion||vehicleContext!==JSON.stringify(vehicle())){setStatus(photoStatus,'Photos or vehicle changed. Analyze again.',true);return;}
      observations=result.analysis;observationVehicle=vehicleContext;el('h4',result.source||'Photo analysis · Gemini',photoResult);if(observations.vehicle_observation)el('p','Apparent vehicle (unverified): '+observations.vehicle_observation,photoResult);if(observations.identity_warning){const w=el('p','Vehicle identity warning: '+observations.identity_warning,photoResult);w.classList.add('error-text');window.resetVehicleConfirmation();}list(photoResult,'Visible damage',observations.visible_damage);list(photoResult,'Possible inspection checks',observations.possible_checks);list(photoResult,'Limitations',observations.limitations);componentTable(photoResult,observations.components);if(observations.description)el('p',observations.description,photoResult);el('p','Photos cannot confirm hidden damage, structural integrity or roadworthiness.',photoResult);photoResult.hidden=false;const conflicts=observations.side_conflicts||[];applyNotes.hidden=conflicts.length>0||!observations.visible_damage?.length;if(conflicts.length){const warning=el('p','Side conflict: '+conflicts.join('; ')+'. Recheck the selected damage location and analyze again, or enter verified notes manually.',photoResult);warning.classList.add('error-text');setStatus(photoStatus,'AI side conflict — observations cannot be applied.',true);}else setStatus(photoStatus,'Review observations before adding them to your notes.');
    }catch(error){setStatus(photoStatus,error.message||'Photo analysis failed.',true);}finally{photoButton.disabled=false;}
  });
  applyNotes.addEventListener('click',()=>{
    if(!observations?.visible_damage?.length||observations.side_conflicts?.length)return;
    if(observationVehicle!==JSON.stringify(vehicle())){applyNotes.hidden=true;setStatus(photoStatus,'Vehicle changed. Analyze again.',true);return;}
    // Concise observations, not the duplicate narrative + component evidence from earlier versions.
    const visible=[...new Set(observations.visible_damage.map(v=>v.trim()).filter(Boolean))];
    const checks=[...new Set((observations.possible_checks||[]).map(v=>v.trim()).filter(Boolean))];
    const note='Observed damage (photo draft — verify):\n'+visible.map(v=>'• '+v).join('\n')+(checks.length?'\n\nInspection required (not confirmed damage):\n'+checks.map(v=>'• '+v).join('\n'):'');
    if(repair.value.trim()&&!window.confirm('Add these photo findings to your existing notes? Choose Cancel to keep the notes unchanged. To replace old or incorrect notes, clear them first.'))return;
    repair.value=[repair.value.trim(),note].filter(Boolean).join('\n\n');
    approvedPhoto={identity:identity(),side:photoSide.value,components:observations.components||[]};
    repair.dispatchEvent(new Event('input',{bubbles:true}));showEvidence();applyNotes.hidden=true;setStatus(photoStatus,'Concise photo findings added. Verify left/right and finish editing before generating prices.');
  });
  const improve=byId('improve-description'), descMessage=byId('description-ai-message'), previewPanel=byId('description-preview-panel'), preview=byId('description-preview');
  let proposed=null;
  const descContext=()=>JSON.stringify({identity:identity(),notes:repair.value});
  function clearPreview(){proposed=null;previewPanel.hidden=true;preview.textContent='';}
  const formatButton=byId('format-description');
  async function previewDescription(mode){
    if(!repair.value.trim()){setStatus(descMessage,'Enter repair notes first.',true);return;}
    clearPreview();const original=descContext();improve.disabled=formatButton.disabled=true;setStatus(descMessage,'Preparing a cleaner description…');
    try{
      const data=await send('/api/improve-description',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...vehicle(),description:repair.value,mode})});
      if(original!==descContext()){setStatus(descMessage,'Notes changed while improving. Try again.',true);return;}
      proposed={original,description:data.description};preview.textContent=data.description;previewPanel.hidden=false;setStatus(descMessage,(data.source?data.source+' · ':'')+data.message);
    }catch(error){setStatus(descMessage,error.message||'Could not improve description.',true);}finally{improve.disabled=formatButton.disabled=false;}
  }
  improve.addEventListener('click',()=>previewDescription('ai'));
  formatButton.addEventListener('click',()=>previewDescription('format'));
  byId('cancel-description').addEventListener('click',()=>{clearPreview();setStatus(descMessage,'Original notes kept.');});
  byId('apply-description').addEventListener('click',()=>{
    if(!proposed||proposed.original!==descContext()){clearPreview();setStatus(descMessage,'Notes changed. Generate a new description preview.',true);return;}
    if(plan&&!window.confirm('Applying this description will require a fresh estimate draft. Continue?'))return;
    repair.value=proposed.description;clearPreview();repair.dispatchEvent(new Event('input',{bubbles:true}));setStatus(descMessage,'Description updated. Verify the wording, then generate or review your estimate.');
  });
  window.addEventListener('pagehide',()=>urls.forEach(URL.revokeObjectURL));
})();
