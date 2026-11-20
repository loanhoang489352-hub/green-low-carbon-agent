/* Household plans use the same server-calculated variants as the full report. */
(function(global){
 'use strict';
 function mountEnergyCard(host,data){
  var plan=data&&data.energy;if(!host||!plan||plan.schema_version!==1||!plan.variants)return false;
  function el(tag,text,cls){var n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n;}
  host.replaceChildren();host.appendChild(el('h3',plan.title));host.appendChild(el('p',plan.basis,'energy-card-basis'));
  var tabs=el('div','','energy-card-tabs');tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','家庭行动方案');
  var panel=el('section','','energy-card-panel');panel.setAttribute('role','tabpanel');
  var variants=plan.variants,keys=['recommended','easy','money','carbon'].filter(function(k){return variants[k];});
  function draw(key){
   var v=variants[key];tabs.querySelectorAll('button').forEach(function(b){var yes=b.dataset.variant===key;b.setAttribute('aria-selected',String(yes));b.tabIndex=yes?0:-1;});
   panel.replaceChildren();panel.appendChild(el('h4',v.title));panel.appendChild(el('p',v.description));
   var list=el('ol','','energy-card-actions');
   (Array.isArray(v.actions)?v.actions:[]).slice(0,3).forEach(function(a){
    var item=el('li');item.appendChild(el('strong',a.title));item.appendChild(el('p',a.description));item.appendChild(el('p',a.estimate_label,'energy-card-estimate'));
    var detail=el('details');detail.appendChild(el('summary','适合我的原因与依据'));detail.appendChild(el('p',a.fit_reason));
    if(a.source_ref)detail.appendChild(el('p','来源：'+a.source_ref,'energy-card-source'));
    if(Array.isArray(a.missing_information)&&a.missing_information.length)detail.appendChild(el('p','可补充以提高估算质量：'+a.missing_information.join('、')));
    item.appendChild(detail);list.appendChild(item);
   });
   if(!list.children.length)panel.appendChild(el('p','当前资料不足以按这个目标比较收益，可先查看少折腾方案。'));
   else panel.appendChild(list);
   panel.appendChild(el('p',v.rationale,'energy-card-basis'));if(v.distinction_note)panel.appendChild(el('p',v.distinction_note,'energy-card-basis'));
  }
  keys.forEach(function(key,index){var b=el('button',variants[key].title);b.type='button';b.dataset.variant=key;b.setAttribute('role','tab');
   b.addEventListener('click',function(){draw(key);});b.addEventListener('keydown',function(e){if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;e.preventDefault();var i=e.key==='Home'?0:e.key==='End'?keys.length-1:(index+(e.key==='ArrowLeft'?-1:1)+keys.length)%keys.length;draw(keys[i]);tabs.children[i].focus();});tabs.appendChild(b);});
  host.appendChild(tabs);host.appendChild(panel);host.appendChild(el('p',plan.estimate_note,'energy-card-basis'));
  var adjust=el('div','','energy-card-adjust');adjust.appendChild(el('span','调整本次方案：'));
  [['保持舒适优先','节能建议保持舒适优先'],['少折腾优先','节能建议少折腾优先'],['省钱优先','节能建议省钱优先']].forEach(function(choice){
   var b=el('button',choice[0],'suggestion-btn');b.type='button';b.dataset.suggestion=choice[1];adjust.appendChild(b);
  });host.appendChild(adjust);draw(keys.includes(plan.default_variant)?plan.default_variant:keys[0]);return true;
 }
 global.mountEnergyCard=mountEnergyCard;
})(window);
