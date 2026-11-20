(function () {
    'use strict';
    let owner = null, epoch = 0, pageVersion = 0, statusData = {}, pageList = [];
    let selectedPageId = null, reloadVersion = 0, entryVersion = 0;
    let pollTimer = null, pollGeneration = 0, pollsLeft = 0;
    const requests = new Set();
    const labels = {confirmed_projection:'已存画像',llm_summary:'模型总结',user_note:'我的补充',history:'历史变化'};
    const domainLabels = {basic:'基础与家庭',travel:'日常出行',home_energy:'家庭能源',diet_consumption:'饮食与消费',preferences:'回答与兴趣偏好'};
    const modelLabels = {queued:'等待生成',running:'正在生成',success:'已生成',unavailable:'模型暂不可用',invalid_output:'输出未通过核验',stale:'资料已变，等待更新',failed:'生成失败',capacity:'等待空闲名额'};
    const optionLabels = {short:'简短',medium:'适中',long:'详细',simple:'简单易懂',balanced:'均衡',detailed:'详细解释',
        easy:'轻松易做',money:'省钱优先',eco:'减排优先',comfort:'舒适优先',peak:'高峰用电',offpeak:'低谷用电',mixed:'混合',
        subway:'地铁',bus:'公交',bike:'骑行',walk:'步行',drive:'自驾',none:'暂无',vegetarian:'素食',vegan:'纯素',omnivore:'均衡饮食',
        flexitarian:'弹性素食',secondhand:'优先二手',durable:'耐用产品',repair:'维修再用',new:'新产品',local:'本地产品',text:'文字',list:'列表',table:'表格',
        encouraging:'鼓励',friendly:'友好',professional:'专业',gentle:'温和',analytical:'数据分析'};
    const dialog = document.createElement('dialog'); dialog.className = 'wiki-panel';
    dialog.setAttribute('aria-labelledby','wiki-heading');
    dialog.innerHTML = `<div class="wiki-panel-header"><h2 id="wiki-heading">我的资料图谱</h2><button type="button" data-close>关闭</button></div>
        <p class="wiki-status" id="wiki-status" role="status"></p>
        <details class="wiki-sync-detail"><summary>事实来源与模型总结</summary><p class="wiki-status" id="wiki-facts-state"></p><div class="wiki-synthesis" aria-label="分域模型总结状态"></div></details>
        <div class="wiki-actions"><button type="button" data-graph>画像图谱</button><button type="button" data-sync>同步与检查</button><button type="button" data-note>我的补充</button>
        <button type="button" data-edit>更正画像字段</button><button type="button" data-proposals>待确认更正</button></div>
        <form class="wiki-search"><input aria-label="搜索本人的画像Wiki" maxlength="200" placeholder="搜索自己的习惯、设备或偏好"><button type="submit">搜索</button></form>
        <div class="wiki-workspace"><nav class="wiki-navigation" aria-label="Wiki页面"></nav><section class="wiki-content"></section></div>`;
    document.body.appendChild(dialog);
    const status = dialog.querySelector('#wiki-status'), nav = dialog.querySelector('nav'), content = dialog.querySelector('section'), synthesis = dialog.querySelector('.wiki-synthesis');
    const factsState = dialog.querySelector('#wiki-facts-state');
    const showError = (error, expected=epoch) => { if(expected === epoch && owner === sessionId) status.textContent = error.message || 'Wiki暂不可用'; };
    async function api(url, data) {
        const token = owner, generation = epoch;
        if(!token || token !== sessionId) throw new Error('请登录后打开画像 Wiki');
        const controller = new AbortController();requests.add(controller);
        try {
            const response = await fetch(url,{method:data===undefined?'GET':'POST',cache:'no-store',signal:controller.signal,
                headers:{'Content-Type':'application/json','Authorization':'Bearer '+token},
                ...(data===undefined?{}:{body:JSON.stringify(data)})});
            const payload = await response.json();
            if(token !== sessionId || generation !== epoch) throw new Error('账号或页面已切换');
            if(!response.ok || payload.ok === false) {const error = new Error(payload.message || payload.error?.message || '操作未完成，请重试');error.status=response.status;throw error;}
            return payload;
        } finally {requests.delete(controller);}
    }
    const text = value => value === null ? '清除' : typeof value === 'object' ? JSON.stringify(value) : String(value ?? '未填写');
    function stopStatusPolling() {
        ++pollGeneration;
        clearTimeout(pollTimer);pollTimer=null;pollsLeft=0;
    }
    function hasPendingWork() {
        const states=Array.isArray(statusData.synthesis)?statusData.synthesis:Object.values(statusData.synthesis||{});
        return states.some(item=>['queued','running','capacity','stale'].includes(item.status)) ||
            pageList.some(page=>page.kind==='confirmed_projection' && page.profile_revision && page.profile_revision!==statusData.profile_revision);
    }
    function startStatusPolling() {
        stopStatusPolling();pollsLeft=15;
        const generation=pollGeneration, expected=epoch;
        function schedule() {
            if(generation!==pollGeneration||expected!==epoch||!dialog.open||owner!==sessionId||!hasPendingWork())return;
            if(!pollsLeft){status.textContent+=' 自动刷新已暂停，可点击“同步与检查”继续。';return;}
            pollTimer=setTimeout(async()=>{
                pollTimer=null;--pollsLeft;
                try {await reload({refreshCurrentPage:true});}
                catch(error){showError(error,expected);}
                schedule();
            },4000);
        }
        schedule();
    }
    function clear() {
        stopStatusPolling();++entryVersion;++reloadVersion;
        ++epoch; ++pageVersion; owner=null; statusData={}; pageList=[];selectedPageId=null;
        requests.forEach(request=>request.abort());requests.clear();
        content.replaceChildren();nav.replaceChildren();synthesis.replaceChildren();status.textContent='';factsState.textContent='';dialog.querySelector('.wiki-search input').value='';dialog.close();
        document.getElementById('profile-wiki-entry')?.remove();
    }
    window.clearProfileWiki = clear;
    function renderStatus() {
        const synced=statusData.last_success_at || statusData.last_sync_at || statusData.updated_at || statusData.last_success;
        status.textContent = statusData.enabled === false ? '画像Wiki尚未启用，当前仍使用结构化画像。'
            : `${statusData.page_count ?? statusData.pages ?? pageList.length} 份资料${synced?' · 最近同步 '+String(synced).slice(0,19).replace('T',' '):''}`;
        const projected=pageList.filter(page=>page.kind==='confirmed_projection');
        const pending=projected.some(page=>page.profile_revision && page.profile_revision!==statusData.profile_revision);
        factsState.textContent=statusData.enabled===false?'':`确认事实来自主画像；Wiki事实页面${!projected.length?'尚未生成':pending?'等待同步':'已同步'}。模型总结单独在后台生成，排队或失败不表示已保存的事实丢失。`;
        synthesis.replaceChildren();
        const states = Array.isArray(statusData.synthesis) ? statusData.synthesis : Object.values(statusData.synthesis || {});
        if(!states.length) {const note=document.createElement('span');note.textContent='模型总结：尚无生成记录';synthesis.append(note);}
        for(const item of states) {
            const badge=document.createElement('span');badge.className='wiki-model-state';
            let label=modelLabels[item.status] || '状态待检查';
            if(item.status==='success' && item.profile_revision && item.profile_revision!==statusData.profile_revision) {
                const current=pageList.some(p=>p.page_id==='summary.'+item.domain && p.profile_revision===statusData.profile_revision);
                label=current?'已生成（该领域未变）':'等待资料更新';
            }
            badge.textContent=(domainLabels[item.domain]||item.domain||'总结')+' · '+label;
            if(item.model)badge.title='生成模型：'+String(item.model);
            synthesis.append(badge);
        }
        dialog.querySelectorAll('.wiki-actions > button').forEach(button=>button.disabled=statusData.enabled===false);
    }
    function renderNavigation() {
        nav.replaceChildren();
        for(const page of pageList) {
            const button=document.createElement('button');button.type='button';button.textContent=page.title||page.page_id;
            button.dataset.pageId=page.page_id;
            button.addEventListener('click',()=>openPage(page.page_id));nav.append(button);
        }
    }
    async function reload({refreshCurrentPage=false}={}) {
        const expected=epoch, version=++reloadVersion, current=selectedPageId, viewVersion=pageVersion;
        const previous=pageList.find(page=>page.page_id===current);
        const state=await api('/api/profile/wiki/status');
        if(expected!==epoch||version!==reloadVersion)return;
        const next={...state,...(state.status||{}),editable_fields:state.editable_fields ?? state.status?.editable_fields ?? [],synthesis:state.synthesis ?? state.status?.synthesis ?? []};
        if(state.profile_revision)next.profile_revision=state.profile_revision;
        const pages=next.enabled===false?{pages:[]}:await api('/api/profile/wiki/pages');
        if(expected!==epoch||version!==reloadVersion)return;statusData=next;pageList=pages.pages || [];
        renderStatus();renderNavigation();
        const updated=pageList.find(page=>page.page_id===current);
        if(refreshCurrentPage&&current&&current===selectedPageId&&viewVersion===pageVersion&&updated&&
            JSON.stringify([previous?.content_hash,previous?.profile_revision,previous?.updated_at])!==JSON.stringify([updated.content_hash,updated.profile_revision,updated.updated_at]))await openPage(current);
    }
    async function openPage(pageId) {
        selectedPageId=pageId;
        const version=++pageVersion, expected=epoch;content.textContent='正在读取页面…';
        try {
            const result=await api('/api/profile/wiki/page',{page_id:pageId});
            if(version!==pageVersion || expected!==epoch)return;
            const page=result.page || result;
            content.replaceChildren();
            const heading=document.createElement('h3');heading.textContent=page.title||pageId;
            const badge=document.createElement('span');badge.className='wiki-badge';badge.textContent=labels[page.kind]||page.kind||'Wiki资料';
            const raw=String(page.content||'').replace(/^---\s*\r?\n[\s\S]*?\r?\n---\s*\r?\n/,'');
            const body=pageId==='index'?renderPageGraph(page):readableWiki(raw,page.kind==='confirmed_projection');
            content.append(heading,badge,body);
            const links=document.createElement('div');links.className='wiki-actions';
            for(const id of page.links || []) {
                const linked=pageList.find(item=>item.page_id===id);
                if(!linked)continue;
                const button=document.createElement('button');button.type='button';button.textContent=linked.title||id;
                button.addEventListener('click',()=>openPage(id));links.append(button);
            }
            if(links.childElementCount)content.append(links);
            nav.querySelectorAll('button').forEach(button=>button.setAttribute('aria-current',String(button.dataset.pageId===pageId)));
        } catch(error){showError(error,expected);}
    }
    function renderProfileGraph(graph) {
        return window.GreenProfileGraph.render(graph);
    }
    function renderPageGraph(page) {
        const ids = new Set(pageList.map(item => item.page_id));
        const graph = {nodes: pageList.map(item => ({node_id:item.page_id, node_type:'document', properties:{title:item.title||'资料页面'}})), edges:[]};
        for (const item of pageList) for (const target of item.links || (item.page_id===page.page_id ? page.links : []) || []) {
            if(ids.has(target))graph.edges.push({source:item.page_id,target,relation_type:'links_to'});
        }
        return window.GreenProfileGraph.render(graph,{label:'画像资料连接图',onOpen:openPage});
    }
    function readableWiki(raw, generated) {
        // Work on escaped text after Markdown formatting. Links resolve only to permitted page IDs.
        const body=document.createElement('div');body.className='answer-body';
        if(generated)raw=raw.replace(/^(?:账号内部编号|修订号|用户内部编号|profile_revision)[：:].*$/gm,'');
        body.innerHTML=formatContent(raw);
        const walker=document.createTreeWalker(body,NodeFilter.SHOW_TEXT),texts=[];
        while(walker.nextNode())texts.push(walker.currentNode);
        for(const node of texts){
            const pattern=/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g;let match,last=0;const fragment=document.createDocumentFragment();
            while((match=pattern.exec(node.textContent))){fragment.append(document.createTextNode(node.textContent.slice(last,match.index)));
                const path=match[1],label=match[2]||path.split('/').pop();
                const page=pageList.find(item=>item.page_id===path||item.title===label||
                    (path.includes('/domains/')&&item.page_id==='domain.'+path.split('/domains/')[1])||
                    (path.endsWith('/manual/notes')&&item.page_id==='manual.notes')||
                    (path.endsWith('/manual/corrections')&&item.page_id==='manual.corrections')||
                    (path.endsWith('/evidence')&&item.page_id==='evidence')||
                    (path.endsWith('/history')&&item.page_id==='history'));
                if(page){const button=document.createElement('button');button.type='button';button.className='wiki-inline-link';button.textContent=page.title||label;button.addEventListener('click',()=>openPage(page.page_id));fragment.append(button);}
                else fragment.append(document.createTextNode(match[2]||'关联资料'));
                last=pattern.lastIndex;
            }
            if(last){fragment.append(document.createTextNode(node.textContent.slice(last)));node.replaceWith(fragment);}
        }
        return body;
    }
    async function openProfileGraph() {
        if (!sessionId) { showAuthModal('login'); return; }
        if (!dialog.open) dialog.showModal();
        const version=++pageVersion; selectedPageId = null; status.textContent = '正在读取画像图谱…';
        content.replaceChildren();
        const expected = epoch;
        try {
            const result = await api('/api/profile/wiki/graph');
            if (expected !== epoch || version!==pageVersion) return;
            content.replaceChildren();
            const heading = document.createElement('h3'); heading.textContent = '画像图谱（实体与关系）';
            const hint = document.createElement('p'); hint.className = 'wiki-status';
            hint.textContent = '连线来自已记录的关系。点击节点或列表可核对事实、来源与关联；推测和确认信息保留各自状态。';
            content.append(heading, hint, renderProfileGraph(result.graph || {}));
        } catch (error) { showError(error, expected); }
    }
    window.openProfileWiki = async function () {
        if(!sessionId){showAuthModal('login');return;}
        stopStatusPolling();++reloadVersion;
        ++epoch;owner=sessionId;const expected=epoch;statusData={};pageList=[];selectedPageId=null;factsState.textContent='';
        requests.forEach(request=>request.abort());requests.clear();synthesis.replaceChildren();
        dialog.querySelectorAll('.wiki-actions > button').forEach(button=>button.disabled=true);
        if(!dialog.open)dialog.showModal();status.textContent='正在读取画像 Wiki…';
        content.replaceChildren();nav.replaceChildren();
        try {await reload();if(expected!==epoch)return;
            const initial=pageList.find(p=>p.page_id==='index')||pageList[0];if(initial)await openPage(initial.page_id);
        } catch(error){showError(error,expected);}finally{if(expected===epoch)startStatusPolling();}
    };
    async function mountEntry() {
        const token=sessionId, target=document.getElementById('profile-container'), version=++entryVersion;
        if(!token || !target)return;
        let statusResult, graphResult;
        try {
            const headers={'Authorization':'Bearer '+token,'cache':'no-store'};
            const [statusResp, graphResp]=await Promise.all([
                fetch('/api/profile/wiki/status',{headers}),
                fetch('/api/profile/wiki/graph',{headers})
            ]);
            if(!statusResp.ok)return;statusResult=await statusResp.json();
            graphResult=graphResp.ok?await graphResp.json():null;
        } catch(_){return;}
        if(token!==sessionId||version!==entryVersion)return;
        document.getElementById('profile-wiki-entry')?.remove();
        const card=document.createElement('div');card.id='profile-wiki-entry';card.className='wiki-entry';
        const heading=document.createElement('h3');heading.textContent='画像图谱';
        const paragraph=document.createElement('p');
        paragraph.textContent=(statusResult.enabled===false)
            ? '当前使用结构化画像，图谱尚未启用。'
            : '画像实体（兴趣 / 行为 / 阶段 / 偏好）与关系一览；具体事实与来源见下方属性列表。';
        card.append(heading, paragraph);
        const graph=graphResult&&graphResult.graph;
        if(graph && Array.isArray(graph.nodes) && graph.nodes.length) {
            card.append(renderProfileGraph(graph));
        } else {
            const empty=document.createElement('p');empty.textContent='画像图谱尚未生成，可先进行几次问答。';
            card.append(empty);
        }
        const actions=document.createElement('div');actions.className='wiki-actions';
        const wikiButton=document.createElement('button');wikiButton.type='button';wikiButton.textContent='查看画像 Wiki';
        wikiButton.addEventListener('click',window.openProfileWiki);
        actions.append(wikiButton);card.append(actions);target.append(card);
    }
    const originalLoad=window.loadProfile;
    window.loadProfile=async function(...args){const token=sessionId;const result=await originalLoad.apply(this,args);
        if(result?.rendered && token && token===sessionId)await mountEntry();return result;};
    if(typeof authReady!=='undefined')authReady.then(mountEntry).catch(()=>{});
    function closePanel() {stopStatusPolling();++epoch;++pageVersion;++reloadVersion;owner=null;statusData={};pageList=[];selectedPageId=null;requests.forEach(request=>request.abort());requests.clear();content.replaceChildren();nav.replaceChildren();synthesis.replaceChildren();status.textContent='';factsState.textContent='';dialog.querySelector('.wiki-search input').value='';dialog.close();}
    dialog.querySelector('[data-close]').addEventListener('click',closePanel);
    dialog.addEventListener('cancel',event=>{event.preventDefault();closePanel();});
    dialog.querySelector('[data-graph]').addEventListener('click',openProfileGraph);
    dialog.querySelector('[data-sync]').addEventListener('click',async event=>{
        const expected=epoch;event.target.disabled=true;
        stopStatusPolling();
        try {const result=await api('/api/profile/wiki/sync',{});if(expected!==epoch)return;await reload({refreshCurrentPage:true});if(expected===epoch)status.textContent+=result.scan?.issues?.length?' 同步完成；人工更正存在需检查的问题。':' 同步检查已完成。';}
        catch(error){showError(error,expected);}finally{event.target.disabled=false;if(expected===epoch)startStatusPolling();}
    });
    dialog.querySelector('form').addEventListener('submit',async event=>{
        event.preventDefault();selectedPageId=null;const expected=epoch,version=++pageVersion;
        try {const result=await api('/api/profile/wiki/search',{query:event.target.querySelector('input').value.trim()});
            if(expected!==epoch||version!==pageVersion)return;content.replaceChildren();
            const rows=result.results||result.pages||result.sources||[];
            if(!rows.length){content.textContent='没有匹配页面，可换一个词或先同步画像。';return;}
            for(const page of rows){const item=document.createElement('div');item.className='wiki-result';
                const button=document.createElement('button');button.type='button';button.textContent=page.title||page.page_id;
                button.addEventListener('click',()=>openPage(page.page_id));const snippet=document.createElement('p');
                snippet.textContent=page.excerpt||page.snippet||String(page.content||'').slice(0,300);item.append(button,snippet);content.append(item);}
        } catch(error){showError(error,expected);}
    });
    dialog.querySelector('[data-note]').addEventListener('click',async()=>{
        selectedPageId=null;
        const expected=epoch,version=++pageVersion;
        try {const result=await api('/api/profile/wiki/page',{page_id:'manual.notes'});
            if(expected!==epoch||version!==pageVersion)return;const page=result.page||result;
            content.innerHTML='<h3>我的补充说明</h3><p class="wiki-status">保存在你的Wiki，作为回答背景。需要改变人数、设备等具体字段，请使用“更正画像字段”。最多10000字。</p><textarea aria-label="Wiki补充说明" maxlength="10000"></textarea><div class="wiki-actions"><button type="button" data-save-note>保存补充</button><button type="button" data-reload-note hidden>重新读取最新版本</button></div>';
            const field=content.querySelector('textarea'),button=content.querySelector('button');field.value=page.content||'';
            const reload=content.querySelector('[data-reload-note]');
            reload.addEventListener('click',()=>dialog.querySelector('[data-note]').click());
            let baseHash=page.content_hash;
            button.addEventListener('click',async()=>{button.disabled=true;const current=field.value;
                try {const saved=await api('/api/profile/wiki/note',{content:current,base_hash:baseHash});
                    if(expected!==epoch||version!==pageVersion)return;baseHash=saved.content_hash||saved.page?.content_hash||saved.note?.content_hash;
                    status.textContent='补充说明已保存，下一轮相关问答会召回它。';}
                catch(error){if(expected===epoch&&version===pageVersion){showError(error,expected);if(error.status===409){reload.hidden=false;status.textContent+=' 当前草稿已保留；请先复制需要保留的内容，再重新读取最新版本。';}}}finally{button.disabled=false;}});
        }catch(error){showError(error,expected);}
    });
    dialog.querySelector('[data-edit]').addEventListener('click',()=>{
        selectedPageId=null;++pageVersion;const expected=epoch,version=pageVersion;
        const fields=statusData.editable_fields||statusData.schema||[];
        const choices=(Array.isArray(fields)?fields:Object.entries(fields).map(([name,value])=>({name,...value}))).map(item=>({...item,name:item.name||item.field||item.path})).filter(item=>item.name);
        content.innerHTML='<h3>更正画像字段</h3><p class="wiki-status">先提交更正建议，再核对旧值与新值并确认应用。期间如有新的对话更新，会提示冲突。</p><label>要更正的信息</label><select aria-label="要更正的画像字段"></select><p class="wiki-current" data-current></p><label>新值</label><div data-value-editor></div><label><input type="checkbox" aria-label="清除此项信息"> 清除此项信息</label><p class="wiki-status" data-help></p><button type="button">提交更正建议</button>';
        const select=content.querySelector('select'),editor=content.querySelector('[data-value-editor]');let input;
        const checkbox=content.querySelector('[type=checkbox]'),help=content.querySelector('[data-help]');
        for(const field of choices){const option=document.createElement('option');option.value=field.name;option.textContent=field.label||option.value;select.append(option);}
        function typeOf(item){return item.validation_type||item.type;}
        function isArray(item){return ['array','list','actions','interests'].includes(typeOf(item));}
        function isNumber(item){return ['number','integer','positive'].includes(typeOf(item));}
        function update(){const item=choices.find(f=>f.name===select.value)||{};editor.replaceChildren();checkbox.checked=false;
            content.querySelector('[data-current]').textContent='当前值：'+text(item.current_value);
            const options=item.type==='boolean'||typeOf(item)==='boolean'?[{value:'true',label:'是 / 使用'},{value:'false',label:'否 / 不使用'}]:item.options;
            if(options?.length){input=document.createElement('select');
                const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent='请选择';input.append(placeholder);
                for(const value of options){const option=document.createElement('option');option.value=String(typeof value==='object'?value.value:value);option.textContent=typeof value==='object'?value.label||optionLabels[option.value]||option.value:optionLabels[option.value]||option.value;input.append(option);}}
            else {input=document.createElement('input');input.type=isNumber(item)?'number':'text';
                if(isNumber(item)){input.step=typeOf(item)==='integer'?'1':'any';if(item.min!=null)input.min=item.min;if(item.max!=null)input.max=item.max;}else input.maxLength=isArray(item)?1000:500;}
            input.setAttribute('aria-label','画像新值');editor.append(input);
            input.value=item.current_value==null?'':Array.isArray(item.current_value)?item.current_value.join('、'):String(item.current_value);
            help.textContent=isArray(item)?'多个选项用逗号或顿号分隔；留空可提交空列表。':isNumber(item)?`范围：${item.min??'不限'} 至 ${item.max??'不限'}${typeOf(item)==='integer'?'，请填整数':''}。`:'';}
        select.addEventListener('change',update);update();
        checkbox.addEventListener('change',()=>{input.disabled=checkbox.checked;});
        const button=content.querySelector('button');button.disabled=!choices.length;
        if(!choices.length)help.textContent='暂未取得可更正字段，请同步或重新打开Wiki。';
        button.addEventListener('click',async()=>{const item=choices.find(f=>f.name===select.value)||{};
            let value=checkbox.checked?null:input.value.trim();
            if(!checkbox.checked){if(isNumber(item))value=value===''?NaN:Number(value);
                if(isArray(item))value=value.split(/[,，、;；\n]/).map(v=>v.trim()).filter(Boolean);
                if(typeOf(item)==='boolean')value=value==='true'?true:value==='false'?false:value;
                if(value===''){status.textContent='请填写或选择新值；如需删除，请勾选“清除此项信息”。';return;}}
            if(typeof value==='number'&&!Number.isFinite(value)){status.textContent='请填写有效数字。';return;}
            if(typeof value==='number'&&((item.min!=null&&value<item.min)||(item.max!=null&&value>item.max)||(typeOf(item)==='integer'&&!Number.isInteger(value)))){status.textContent='数值不在允许范围内，或需要填写整数。';return;}
            button.disabled=true;
            try {await api('/api/profile/wiki/proposals',{base_revision:statusData.profile_revision||statusData.revision,changes:{[select.value]:value}});
                if(expected===epoch&&version===pageVersion)await showProposals();}
            catch(error){showError(error,expected);}finally{button.disabled=false;}});
    });
    async function showProposals() {
        selectedPageId=null;const expected=epoch,version=++pageVersion;
        try {const result=await api('/api/profile/wiki/proposals');if(expected!==epoch||version!==pageVersion)return;
            content.replaceChildren();const heading=document.createElement('h3');heading.textContent='待确认与近期更正';content.append(heading);
            const proposals=result.proposals||[];
            if(!proposals.length){const p=document.createElement('p');p.textContent='目前没有待确认更正。';content.append(p);}
            for(const proposal of proposals){const card=document.createElement('article');card.className='wiki-proposal';
                const state=document.createElement('span');state.className='wiki-badge';state.textContent={pending:'待确认',applied:'已应用',rejected:'已拒绝',conflict:'版本冲突',invalid:'格式无效'}[proposal.status]||proposal.status;
                card.append(state);
                for(const [key,value] of Object.entries(proposal.changes||{})){const p=document.createElement('p');
                    const field=(statusData.editable_fields||[]).find?.(f=>(f.name||f.field||f.path)===key);
                    p.textContent=(field?.label||key)+'：'+text(proposal.before?.[key])+' → '+text(value);card.append(p);}
                if(proposal.status==='pending'){const buttons=document.createElement('div');buttons.className='wiki-actions';
                    for(const [action,label] of [['apply','确认应用'],['reject','拒绝']]){const button=document.createElement('button');button.type='button';button.textContent=label;
                        button.addEventListener('click',async()=>{button.disabled=true;try{const result=await api('/api/profile/wiki/proposals/'+action,{id:proposal.id});if(expected!==epoch||version!==pageVersion)return;await reload();if(expected!==epoch)return;await showProposals();if(expected===epoch&&action==='apply'){if(result.warnings?.length)status.textContent+=' '+result.warnings.join('；');await window.loadProfile();}}
                            catch(error){showError(error,expected);}finally{button.disabled=false;}});buttons.append(button);}card.append(buttons);}
                content.append(card);}
        }catch(error){showError(error,expected);}
    }
    dialog.querySelector('[data-proposals]').addEventListener('click',showProposals);
    window.addEventListener('green-profile-committed',async event=>{
        if(!dialog.open||owner!==sessionId)return;
        const expected=epoch;stopStatusPolling();
        try {await reload({refreshCurrentPage:true});if(expected===epoch&&event.detail?.status==='failed')factsState.textContent='本轮新信息未保存；以下仍是上次已存资料。';}
        catch(error){showError(error,expected);}finally{if(expected===epoch)startStatusPolling();}
    });
    window.addEventListener('pagehide',stopStatusPolling);
})();
