/* Account-owned graph data only. No external libraries, HTML interpolation or network. */
(function () {
    'use strict';
    const types = {user:'我',interest:'兴趣',action:'行动',behavior_stage:'行为阶段',knowledge_level:'知识',preference:'偏好',
        rejected:'已拒绝',achievement:'成就',goal:'目标',carbon_footprint:'碳足迹',profile_fact:'个人资料',household_fact:'家庭资料',demographic_fact:'基础资料',document:'资料页面'};
    const names = {low_carbon_travel:'低碳出行',energy_saving:'家庭节能',waste_classification:'垃圾分类',green_consumption:'绿色消费',
        family_size:'家庭人数',monthly_electricity_bill:'月电费',city:'城市',appliances:'家电',priority:'行动优先目标',region:'地区',age_group:'年龄段',family:'家庭'};
    const relations = {has_interest:'关注',performs_action:'执行',has_goal:'目标',earned_achievement:'已获得',reduces_carbon:'减少碳排',
        has_fact:'已记录',has_profile_fact:'个人资料',has_household_fact:'家庭资料',has_demographic_fact:'基础资料',has_preference:'偏好',links_to:'连接资料'};
    const el = (tag, cls, text) => {const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
    const val = value => value == null ? '未记录' : Array.isArray(value) ? value.map(val).join('、') : typeof value==='object' ? JSON.stringify(value) : names[value] || String(value);
    const title = n => n.node_type==='user' ? '我' : n.properties?.title || n.properties?.name ||
        (n.properties?.field ? (names[n.properties.field] || n.properties.label || n.properties.field) + '：' + val(n.properties.value) :
        n.properties?.value != null ? val(n.properties.value) : names[String(n.node_id).replace(/^(interest|rejected)_/,'')] || types[n.node_type] || '已记录资料');
    window.GreenProfileGraph = {
        render(graph, options={}) {
            const nodes=(Array.isArray(graph?.nodes)?graph.nodes:[]).filter(n=>n && n.node_id), seen=new Set();
            const unique=nodes.filter(n=>!seen.has(n.node_id)&&seen.add(n.node_id));
            const byId=new Map(unique.map(n=>[n.node_id,n]));
            const edges=(Array.isArray(graph?.edges)?graph.edges:[]).filter(e=>byId.has(e.source)&&byId.has(e.target));
            const wrap=el('div','profile-graph-view');
            if(!unique.length){wrap.append(el('p','wiki-status','尚未记录可展示的关系。补充资料后可在这里查看。'));return wrap;}
            let selected=unique[0].node_id, zoom=1, compact=window.innerWidth<=650;
            const controls=el('div','graph-controls'),filter=el('select');filter.setAttribute('aria-label','筛选图谱类型');
            const all=el('option',null,'全部类型');all.value='';filter.append(all);
            for(const type of new Set(unique.map(n=>n.node_type))){const o=el('option',null,types[type]||'其他资料');o.value=type;filter.append(o);}
            controls.append(filter);
            const count=el('span','wiki-status');controls.append(count);
            const stage=el('div','graph-stage'),canvas=el('div','graph-canvas'),detail=el('aside','graph-detail');
            detail.setAttribute('aria-live','polite');stage.append(canvas,detail);
            const list=el('div','graph-node-list');list.setAttribute('aria-label','图谱节点列表');
            const svgNS='http://www.w3.org/2000/svg';
            const svgNode=(tag, attrs) => {const n=document.createElementNS(svgNS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);return n;};
            function render() {
                canvas.replaceChildren();list.replaceChildren();
                const filtered=unique.filter(n=>!filter.value||n.node_type===filter.value);
                let visible=filtered.slice(0,24);
                const chosen=filtered.find(n=>n.node_id===selected);
                if(chosen&&!visible.includes(chosen))visible=[...visible.slice(0,23),chosen];
                if(!chosen)selected=visible[0]?.node_id;
                count.textContent=`${unique.length} 个节点 · ${edges.length} 条关系${filtered.length>24?' · 图中显示24个，其余可从列表选择':''}`;
                const columns=compact?1:3, width=compact?280:840;
                const height=Math.max(280,Math.ceil(visible.length/columns)*78+50),svg=svgNode('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':options.label||'画像节点与真实关系'});
                svg.style.width=(zoom*100)+'%';
                const positions=new Map(visible.map((n,i)=>[n.node_id,{x:(compact?32:40)+(i%columns)*275,y:30+Math.floor(i/columns)*78}]));
                const neighbors=new Set([selected]);
                edges.forEach(e=>{if(e.source===selected)neighbors.add(e.target);if(e.target===selected)neighbors.add(e.source);});
                for(const e of edges){const a=positions.get(e.source),b=positions.get(e.target);if(!a||!b)continue;
                    const line=svgNode('path',{d:`M${a.x+108},${a.y+24} C${a.x+108},${a.y+62} ${b.x+108},${b.y-12} ${b.x+108},${b.y+24}`,
                        fill:'none',stroke:e.source===selected||e.target===selected?'#28765e':'#d4e2db','stroke-width':e.source===selected||e.target===selected?2:1});
                    const t=svgNode('title',{});t.textContent=relations[e.relation_type]||e.relation_type||'关联';line.append(t);svg.append(line);}
                for(const n of visible){const p=positions.get(n.node_id),g=svgNode('g',{transform:`translate(${p.x},${p.y})`});
                    const r=svgNode('rect',{width:216,height:48,rx:8,fill:n.node_id===selected?'#e6f3ec':'#fff',stroke:n.node_id===selected?'#28765e':'#ceddd4','stroke-width':n.node_id===selected?2:1});
                    g.append(r);const kind=svgNode('text',{x:12,y:16,'font-size':10,fill:'#60756c'});kind.textContent=types[n.node_type]||'资料';g.append(kind);
                    const label=svgNode('text',{x:12,y:34,'font-size':13,fill:'#19372e'});const text=title(n);label.textContent=text.length>14?text.slice(0,14)+'…':text;g.append(label);
                    const t=svgNode('title',{});t.textContent=text;g.append(t);g.style.cursor='pointer';g.addEventListener('click',()=>{selected=n.node_id;render();});svg.append(g);}
                canvas.append(svg);
                // The list is the keyboard/touch equivalent, including nodes outside the diagram cap.
                for(const n of filtered){const b=el('button',null,title(n));b.type='button';b.setAttribute('aria-pressed',String(n.node_id===selected));
                    b.addEventListener('click',()=>{selected=n.node_id;render();list.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});});list.append(b);}
                detail.replaceChildren();const current=byId.get(selected);if(!current)return;
                detail.append(el('span','wiki-badge',types[current.node_type]||'资料'),el('p','graph-selected-title',title(current)));
                const props=current.properties||{},dl=el('dl');
                const fields={field:'字段',value:'内容',status:'确认状态',source:'信息来源',observed_at:'记录时间',updated_at:'更新时间',estimated:'是否估计'};
                const labels={confirmed:'已确认',unconfirmed:'待确认',inferred:'推测',estimated:'估计',unknown:'未知',chat_explicit:'对话中明确提供',user_form:'本人填写',true:'是',false:'否'};
                for(const[k,label]of Object.entries(fields))if(props[k]!=null){dl.append(el('dt',null,label),el('dd',null,labels[String(props[k])]||val(props[k])));}
                if(dl.children.length)detail.append(dl);
                const adjacent=edges.filter(e=>e.source===selected||e.target===selected);
                detail.append(el('h5',null,`关联资料（${adjacent.length}）`));
                for(const e of adjacent){const other=byId.get(e.source===selected?e.target:e.source),b=el('button','graph-relation',(e.target===selected?'← ':'→ ')+(relations[e.relation_type]||e.relation_type||'关联')+'：'+title(other));
                    b.type='button';b.addEventListener('click',()=>{filter.value='';selected=other.node_id;render();});detail.append(b);}
                if(!adjacent.length)detail.append(el('p','wiki-status','尚未记录与其他节点的关系。'));
                if(options.onOpen){const b=el('button','graph-open','打开这份资料');b.type='button';b.addEventListener('click',()=>options.onOpen(current.node_id));detail.append(b);}
            }
            for(const[label,change]of [['缩小',-.25],['放大',.25],['适应窗口',0]]){const b=el('button',null,label);b.type='button';b.addEventListener('click',()=>{zoom=change?Math.max(.75,Math.min(2,zoom+change)):1;render();});controls.append(b);}
            filter.addEventListener('change',render);
            wrap.append(controls,el('p','graph-help','点击节点或下方列表查看关系与来源。放大后可在图内滚动。'),stage,list);
            if(window.ResizeObserver){const observer=new ResizeObserver(entries=>{
                if(!wrap.isConnected){observer.disconnect();return;}
                const next=entries[0].contentRect.width<480;if(next!==compact){compact=next;render();}
            });observer.observe(canvas);}
            render();return wrap;
        }
    };
})();
