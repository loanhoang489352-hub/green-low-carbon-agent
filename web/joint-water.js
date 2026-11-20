/* Explicit-input joint-water estimates for an owned saved household plan. */
(function(global){
 'use strict';
 function mount(host,options){
  var context=null,epoch=0,serial=0,busy=false,pending=null,confirmation=null,blockedIdentity='';
  function el(tag,text){var n=document.createElement(tag);if(text)n.textContent=text;if(tag==='p')n.style.margin='10px 0';return n;}
  var panel=el('details'),heading=el('summary','联合节水情景估算');panel.appendChild(heading);
  panel.appendChild(el('p','仅试算同一花洒、同一窗口且次数不变的流量与时长变化。输入是本次自述或计划情景，不是设备档案或实测收益；不自动全年化。'));
  panel.style.cssText='margin-top:18px;padding-top:12px;border-top:1px solid #cbd5e1;overflow-wrap:anywhere';heading.style.cssText='font-weight:600;cursor:pointer';
  var form=el('form');form.noValidate=true;var fields={};
  var specs=[['q0','基线流量（升/分钟）','number'],['t0','基线时长（分钟/次）','number'],
   ['q1','目标流量（升/分钟）','number'],['t1','目标时长（分钟/次）','number'],
   ['n','该窗口整户淋浴总次数','number'],['start','窗口开始日期（含）','date'],['end','窗口结束日期（不含）','date']];
  var grid=el('div');grid.style.cssText='display:flex;flex-wrap:wrap;gap:12px;max-width:100%';
  specs.forEach(function(spec){var label=el('label',spec[1]),input=el('input');input.type=spec[2];input.name=spec[0];input.setAttribute('aria-label',spec[1]);input.required=true;input.value='';
   if(input.type==='number'){input.min='0';input.step=spec[0]==='n'?'1':'any';}
   label.className='field';label.style.cssText='display:flex;flex-direction:column;flex:1 1 220px;min-width:0';input.style.cssText='width:100%;box-sizing:border-box';label.appendChild(input);fields[spec[0]]=input;grid.appendChild(label);});form.appendChild(grid);
  var checkLabel=el('label'),check=el('input');check.type='checkbox';check.setAttribute('aria-label','确认同一花洒且前后次数不变');checkLabel.append(check,document.createTextNode('我确认前后是同一花洒、同一窗口，整户总次数不变；目标值是我选择的情景。'));form.appendChild(checkLabel);
  var submit=el('button','估算');submit.type='submit';submit.className='primary';var confirm=el('button','确认保存这份情景');confirm.type='button';confirm.className='secondary';confirm.hidden=true;form.append(submit,confirm);panel.appendChild(form);
  var message=el('p');message.setAttribute('role','status');message.setAttribute('aria-live','polite');var output=el('div');panel.append(message,output);
  var restore=el('div'),artifactInput=el('input'),restoreButton=el('button','读取已保存情景');restore.style.cssText='display:flex;flex-wrap:wrap;gap:8px';artifactInput.style.cssText='flex:1 1 180px;min-width:0';artifactInput.setAttribute('aria-label','已保存情景编号');artifactInput.placeholder='粘贴已保存情景编号';restoreButton.type='button';restoreButton.className='secondary';restore.append(artifactInput,restoreButton);panel.appendChild(restore);
  host.replaceChildren(panel);panel.hidden=true;
  function identity(c){return c?[c.token,c.userId,c.planId,c.level].join('|'):'';}
  function validContext(c){return c&&typeof c.token==='string'&&c.token&&typeof c.userId==='string'&&c.userId&&typeof c.planId==='string'&&/^[A-Za-z0-9_.:-]{1,128}$/.test(c.planId)&&Number.isInteger(c.level)&&c.level>=0&&c.level<=3;}
  function enabled(value){busy=value;submit.disabled=confirm.disabled=restoreButton.disabled=value;}
  function clear(){serial++;pending=null;confirmation=null;confirm.hidden=true;output.replaceChildren();message.textContent='';enabled(false);}
  function setContext(next){if(next&&blockedIdentity&&next.token+'|'+next.userId===blockedIdentity)return;if(identity(next)===identity(context))return;epoch++;clear();context=validContext(next)?Object.assign({},next):null;panel.hidden=!context;form.hidden=false;restore.hidden=false;
   specs.forEach(function(s){fields[s[0]].value='';});check.checked=false;artifactInput.value='';
   submit.textContent=context&&context.level<2?'估算并按当前委托保存':'预览估算';}
  function capture(){return {epoch:epoch,serial:++serial,identity:identity(context)};}
  function active(ticket){return context&&ticket.epoch===epoch&&ticket.serial===serial&&ticket.identity===identity(context);}
  function freshId(prefix){return prefix+'-'+global.crypto.randomUUID().replace(/-/g,'');}
  function localDay(){var d=new Date();return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');}
  function build(){
   if(!check.checked)throw Error('请先确认同一花洒、同一窗口且前后次数不变。');
   var values={};['q0','t0','q1','t1','n'].forEach(function(k){var raw=fields[k].value.trim();if(raw==='')throw Error('请填写所有数值，未知时先保留空白。');var number=Number(raw);if(!Number.isFinite(number)||number<0||(k==='n'&&!Number.isSafeInteger(number)))throw Error('数值须非负且有限，整户次数须为安全整数。');values[k]=number;});
   var start=fields.start.value,end=fields.end.value;
   function day(s){if(!/^\d{4}-\d{2}-\d{2}$/.test(s))return false;var d=new Date(s+'T00:00:00Z');return Number.isFinite(d.getTime())&&d.toISOString().slice(0,10)===s;}
   if(!day(start)||!day(end)||start>=end)throw Error('请填写有效的起止日期，结束日期须晚于开始日期。');
   var baseId=freshId('baseline'),instance=freshId('activity'),stamp=localDay();
   function evidence(names,kind){var result={};names.forEach(function(name){result[name]={source_ref:freshId('entry'),source_kind:kind,observed_on:stamp,state:'active'};});return result;}
   var common={schema_version:1,baseline_id:baseId,baseline_revision:1,instance_id:instance,period_start:start,period_end:end,household_shower_count:values.n,input_units:{flow:'L/min',duration:'min',count:'household_events'}};
   return {request_id:freshId('request'),plan_id:context.planId,
    baseline:Object.assign({},common,{end_use:'shower_water',population_scope:'household_total',flow_lpm_before:values.q0,minutes_before:values.t0,input_evidence:evidence(['flow_lpm_before','minutes_before','household_shower_count'],'self_reported')}),
    intervention:Object.assign({},common,{intervention_id:freshId('intervention'),flow_lpm_after:values.q1,minutes_after:values.t1,effect_refs:[{effect_id:freshId('flow'),kind:'flow'},{effect_id:freshId('duration'),kind:'duration'}],input_evidence:evidence(['flow_lpm_after','minutes_after','household_shower_count'],'scenario')})};
  }
  function request(method,path,body,ticket){return global.fetch('/api/energy/joint-water'+path,{method:method,credentials:'same-origin',headers:{'Authorization':'Bearer '+context.token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)}).then(function(r){return r.json().catch(function(){return {};}).then(function(j){
   if(!active(ticket))return null;
   if(!r.ok){var text={401:'登录已失效，请重新登录。',404:'记录不存在或不属于当前账号。',409:'方案已变化或请求编号冲突，请重新核对后再试。',503:'服务暂不可用，可稍后重试原请求。'}[r.status]||'请求未完成，请核对输入或稍后重试。';if(r.status===401){blockedIdentity=context.token+'|'+context.userId;setContext(null);panel.hidden=false;form.hidden=true;restore.hidden=true;message.textContent=text;}if(r.status===409)pending=null;throw Error(text);}
   if(!j||j.ok!==true)throw Error('返回内容无法核对，请稍后重试。');return j;
  });});}
  function display(value){var a=value&&value.artifact,c=a&&a.calculation,ref=a&&a.source_plan_reference,v=c&&c.metrics&&c.metrics.water_m3;
   if(!a||a.artifact_version!==1||typeof a.artifact_id!=='string'||!/^joint-[0-9a-f]{32}$/.test(a.artifact_id)||!ref||ref.plan_id!==context.planId||typeof ref.plan_revision_sha256!=='string'||!/^[0-9a-f]{64}$/.test(ref.plan_revision_sha256)||!c||!c.bindings||c.bindings.artifact_id!==a.artifact_id||c.bindings.artifact_version!==1||c.bindings.source_plan_id!==context.planId||c.bindings.source_plan_snapshot_sha256!==ref.plan_revision_sha256||!v||v.unit!=='m3'||!['estimated_from_explicit_inputs','estimated_increase'].includes(c.status)||!['before_value','after_value','combined_saving','independent_reference_sum','overlap_amount'].every(function(k){return typeof v[k]==='number'&&Number.isFinite(v[k]);}))throw Error('结果绑定或数值无法核对，暂不显示。');
   output.replaceChildren();[['窗口内基线用水',v.before_value],['窗口内目标用水',v.after_value],[v.combined_saving<0?'预计增耗（负节省）':'联合节水估计',v.combined_saving],['两项独立参考之和',v.independent_reference_sum],['代数重叠项',v.overlap_amount]].forEach(function(pair){output.appendChild(el('p',pair[0]+'：'+String(pair[1])+' m³'));});
   output.appendChild(el('p','全计划收益、费用与碳排仍未知；本情景不是实测，不计入行动或减排账本，不自动换算全年。'));
   if(value.persisted===true||value.current_plan_revision!==undefined){artifactInput.value=a.artifact_id;output.appendChild(el('p','已保存情景编号：'+a.artifact_id));}
   if(value.current_plan_revision===false)output.appendChild(el('p','这是源方案旧修订的历史情景，当前方案已变化。'));
  }
  function run(save){if(busy||!context)return;var payload;
   try{if(save){if(!confirmation)throw Error('请先预览并核对本次情景。');payload=Object.assign({},confirmation,{confirm:true});}else payload=pending||build();}catch(e){message.textContent=e.message;return;}
   var ticket=capture();enabled(true);message.textContent='正在核对方案与估算…';output.replaceChildren();confirm.hidden=true;
   var reference=payload.plan_revision_sha256?Promise.resolve(payload):request('GET','/reference?plan_id='+encodeURIComponent(context.planId),undefined,ticket).then(function(j){if(!j)return null;if(j.plan_id!==context.planId||!/^[0-9a-f]{64}$/.test(j.plan_revision_sha256))throw Error('方案引用无法核对。');return Object.assign({},payload,{plan_revision_sha256:j.plan_revision_sha256});});
   reference.then(function(bound){if(!bound||!active(ticket))return null;pending=bound;return request('POST','',bound,ticket);}).then(function(value){if(!value||!active(ticket))return;display(value);message.textContent=value.persisted===true?'情景已保存。':value.echo_only?'仅预览，未保存。':'情景预览，尚未保存。';confirmation=value.confirmation_required===true&&!value.echo_only?Object.assign({},pending):null;confirm.hidden=!confirmation;pending=null;}).catch(function(error){if(active(ticket))message.textContent=error.message||'连接未完成，可重试原请求。';}).finally(function(){if(active(ticket))enabled(false);});
  }
  form.addEventListener('submit',function(event){event.preventDefault();run(false);});confirm.addEventListener('click',function(){run(true);});
  specs.forEach(function(s){fields[s[0]].addEventListener('input',clear);});check.addEventListener('change',clear);
  restoreButton.addEventListener('click',function(){if(busy||!context)return;var id=artifactInput.value.trim();if(!/^joint-[0-9a-f]{32}$/.test(id)){message.textContent='请填写有效的已保存情景编号。';return;}clear();var ticket=capture();enabled(true);request('GET','?artifact_id='+encodeURIComponent(id),undefined,ticket).then(function(value){if(value&&active(ticket)){display(value);message.textContent='已读取固定情景记录。';}}).catch(function(error){if(active(ticket))message.textContent=error.message;}).finally(function(){if(active(ticket))enabled(false);});});
  function storage(event){var identityKeys=['green_agent_session_id','green_agent_user_id','green_agent_account_id','green_energy_token','green_energy_user'];if((event.key===null||identityKeys.indexOf(event.key)!==-1)&&(event.key===null||event.oldValue!==event.newValue)){if(context)blockedIdentity=context.token+'|'+context.userId;setContext(null);}}
  global.addEventListener('storage',storage);
  return {setContext:setContext,clear:function(){setContext(null);},destroy:function(){setContext(null);global.removeEventListener('storage',storage);host.replaceChildren();}};
 }
 global.GreenJointWater={mount:mount};
})(window);
