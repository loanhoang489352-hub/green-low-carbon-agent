(function () {
    'use strict';

    const lines = [
        { text: '今天也一起少一点碳 🌱', prompt: '给我一个今天就能完成的低碳小行动' },
        { text: '想看一条适合你的绿色建议吗？', prompt: '根据我的画像推荐一个最适合我的低碳行动' },
        { text: '出门前，我可以帮你比一比路线 🚲', prompt: '帮我规划一次绿色低碳出行' },
        { text: '家里哪里最容易悄悄耗电？', prompt: '帮我检查家庭中最容易忽略的耗电问题' }
    ];

    function init() {
        const root = document.getElementById('eco-companion');
        const stage = document.getElementById('eco-companion-stage');
        const bubble = document.getElementById('eco-companion-bubble');
        const toggle = document.getElementById('eco-companion-toggle');
        const status = document.getElementById('eco-companion-status');
        if (!root || !stage || !bubble || !toggle || !status) return;


        // Presentation preferences stay in this browser; never enter model context.
        const appearanceKey = 'green_companion_appearance_v1';
        const defaults = {name:'小绿', image:'classic', color:'#047857'};
        const pictures = {classic:'/eco-companion-v1.png', portrait:'/agent-avatar.jpg'};
        const colors = ['#047857','#0369a1','#7c3aed','#b45309'];
        const storedImage = (value, maxLength) => typeof value === 'string' && value.length < maxLength &&
            /^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(value);
        function validAppearance(value) {
            const image = value?.image;
            return {name:typeof value?.name === 'string' ? value.name.replace(/[\u0000-\u001f<>]/g,'').trim().slice(0,12) || '小绿' : '小绿',
                image: Object.hasOwn(pictures,image || '') || storedImage(image,700000) ? image : 'classic',
                avatar: storedImage(value?.avatar,160000) ? value.avatar : null,
                color:colors.includes(value?.color) ? value.color : defaults.color};
        }
        let appearance;
        try { appearance = validAppearance(JSON.parse(localStorage.getItem(appearanceKey) || 'null')); }
        catch (_) { appearance = {...defaults}; }
        function applyAppearance() {
            const petImage = pictures[appearance.image] || appearance.image;
            const chatImage = appearance.avatar || (appearance.image === 'classic' ? '/agent-avatar.jpg' : petImage);
            const main = stage.querySelector('img');
            if (main && main.getAttribute('src') !== petImage) main.src = petImage;
            if (main) main.alt = appearance.name + '的陪伴形象';
            root.querySelector('.eco-companion-status strong').textContent = appearance.name;
            root.setAttribute('aria-label',appearance.name + '低碳助手');
            root.style.setProperty('--companion-accent',appearance.color);
            document.querySelectorAll('.welcome-pet img').forEach(img=>{if(img.getAttribute('src')!==petImage) img.src=petImage;});
            document.querySelectorAll('.message.assistant .message-avatar img').forEach(img=>{
                if (img.getAttribute('src')!==chatImage) img.src=chatImage;
                img.alt=appearance.name;
            });
        }
        const customize = document.createElement('button');
        customize.type='button'; customize.className='eco-companion-customize';
        customize.textContent='✎';customize.title='定制小绿形象';customize.setAttribute('aria-label','定制小绿形象');
        root.appendChild(customize);
        function openAppearance() {
            const opener=document.activeElement;
            const dialog=document.createElement('dialog');dialog.className='companion-appearance-dialog';
            dialog.setAttribute('aria-label','定制小绿形象');
            dialog.innerHTML='<form method="dialog"><header><div><small>我的低碳伙伴</small><h2>让小绿更像你的伙伴</h2></div><button type="button" data-cancel aria-label="关闭形象定制">×</button></header>'+
                '<div class="companion-appearance-preview"><img alt="形象预览"><strong></strong></div>'+
                '<label>伙伴昵称<input name="nickname" maxlength="12" required></label>'+
                '<fieldset><legend>选择形象</legend><div class="companion-appearance-options"><button type="button" data-image="classic">经典小绿</button><button type="button" data-image="portrait">头像伙伴</button></div></fieldset>'+
                '<label>上传参考照片<input type="file" name="picture" accept="image/png,image/jpeg,image/webp"></label><p class="appearance-help">支持 PNG、JPG、WebP，最大 2 MB。先上传，再生成专属角色。</p>'+
                '<button type="button" data-prepare-saved hidden>优化已保存形象：裁去浅色背景</button><p class="appearance-help">此操作只在本站处理已保存的形象，不调用 MiniMax，也不消耗生成额度；预览后才应用。</p>'+
                '<p class="appearance-help" data-provider-status>正在检查 MiniMax 图片生成配置…</p>'+
                '<details class="companion-provider-settings"><summary>配置 MiniMax 图片 Key</summary><label>MiniMax API Key<input type="password" name="miniMaxKey" autocomplete="off" placeholder="填写你自己的 MiniMax API Key"></label><button type="button" data-save-key>保存图片生成 Key</button><p class="appearance-help">仅保存到当前登录账号，不切换聊天模型；图片权限和额度在生成时验证。</p></details>'+
                '<label class="appearance-help"><input type="checkbox" name="generationConsent">同意将这张照片发送至 MiniMax，使用我自己的 Key 对应额度生成角色。</label>'+
                '<div class="companion-appearance-options"><button type="button" data-generate>生成专属静态立绘</button><button type="button" data-original>直接使用照片</button></div>'+
                '<p class="appearance-help">模型生成静态角色立绘，本站尝试裁去浅色背景；宠物有轻量互动动效，但不是逐帧动画。结果需预览后保存。不会自动切换付费方式；关闭窗口不取消已提交的生成。</p>'+
                '<fieldset><legend>主题色</legend><div class="companion-appearance-colors"></div></fieldset>'+
                '<p role="status" class="appearance-feedback"></p><p class="appearance-help">仅保存在当前浏览器，不跨设备同步。</p>'+
                '<footer><button type="button" data-reset>恢复默认</button><button type="button" data-cancel>取消</button><button type="submit" class="appearance-save">保存形象</button></footer></form>';
            let draft={...appearance}, loading=false, savingKey=false, revision=0, reference=null, directPhoto=null, needsGeneration=false;
            const form=dialog.querySelector('form'), feedback=dialog.querySelector('[role=status]');
            const preview=dialog.querySelector('.companion-appearance-preview');
            const providerStatus=dialog.querySelector('[data-provider-status]');
            const providerSettings=dialog.querySelector('.companion-provider-settings');
            const prepareSaved=dialog.querySelector('[data-prepare-saved]');
            prepareSaved.hidden=!storedImage(appearance.image,700000);
            async function requestJson(url, body, token, method='POST') {
                let response;
                try {
                    response=await fetch(url,{method,headers:{'Authorization':'Bearer '+token,...(body===null?{}:{'Content-Type':'application/json'})},
                        ...(body===null?{}:{body:JSON.stringify(body)}),signal:AbortSignal.timeout(20000)});
                } catch (error) {
                    throw new Error(error?.name==='TimeoutError' ? '连接超时，请检查网络后重试。' : '网络连接失败，请检查网络后重试。');
                }
                let result={};
                try { result=await response.json(); } catch (_) {}
                if(!response.ok){
                    const fallback=({401:'登录已失效，请重新登录。',413:'照片过大，请换一张更小的图片。',429:'请求过于频繁，请稍后重试。',503:'生成服务繁忙，请稍后重试。'})[response.status] || '生成请求失败，请稍后重试。';
                    const failure=new Error(result?.error?.message || result?.message || fallback);
                    failure.code=result?.error?.code || result?.code || '';
                    failure.httpStatus=response.status;
                    throw failure;
                }
                if(!result || typeof result!=='object')throw new Error('生成服务返回了无效响应，请稍后重试。');
                return result;
            }
            async function refreshProviderStatus() {
                const token=localStorage.getItem('green_agent_session_id');
                if(!token){providerStatus.textContent='请先登录，再配置 MiniMax 图片 Key。';providerSettings.open=true;return;}
                try {
                    const result=await requestJson('/api/companion/provider',null,token,'GET');
                    if(!dialog.isConnected || token!==localStorage.getItem('green_agent_session_id'))return;
                    providerStatus.textContent=result.configured ? '当前账号已保存 MiniMax 图片 Key；图片权限与额度将在生成时验证。' : '当前账号尚未配置 MiniMax 图片 Key，请在下方填写。';
                    providerSettings.open=!result.configured;
                } catch (error) {
                    if(dialog.isConnected && token===localStorage.getItem('green_agent_session_id'))providerStatus.textContent=error.message;
                }
            }
            async function saveImageKey() {
                if(savingKey)return;
                const token=localStorage.getItem('green_agent_session_id');
                if(!token){feedback.textContent='请先登录，再保存 MiniMax 图片 Key。';return;}
                const key=form.elements.miniMaxKey.value.trim();
                if(!key){feedback.textContent='请填写你的 MiniMax API Key。';return;}
                savingKey=true;feedback.textContent='正在保存图片生成 Key…';
                try {
                    await requestJson('/api/companion/provider-key',{api_key:key},token);
                    if(!dialog.isConnected || token!==localStorage.getItem('green_agent_session_id'))return;
                    form.elements.miniMaxKey.value='';
                    providerStatus.textContent='当前账号已保存 MiniMax 图片 Key；图片权限与额度将在生成时验证。';
                    providerSettings.open=false;
                    feedback.textContent='图片生成 Key 已保存到当前账号，聊天模型未切换。';
                } catch(error) {
                    if(dialog.isConnected && token===localStorage.getItem('green_agent_session_id'))feedback.textContent=error.message;
                } finally {savingKey=false;}
            }
            dialog.querySelector('[data-save-key]').addEventListener('click',saveImageKey);
            form.elements.miniMaxKey.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();saveImageKey();}});
            function renderDraft() {
                preview.querySelector('img').src=pictures[draft.image] || draft.image;
                preview.querySelector('strong').textContent=draft.name;
                preview.style.setProperty('--appearance-color',draft.color);
                dialog.querySelectorAll('[data-image]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.image===draft.image)));
                dialog.querySelectorAll('[data-color]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.color===draft.color)));
            }
            form.elements.nickname.value=draft.name;
            form.elements.nickname.addEventListener('input',()=>{draft.name=form.elements.nickname.value;renderDraft();});
            dialog.querySelectorAll('[data-image]').forEach(b=>b.addEventListener('click',()=>{revision++;loading=false;draft.image=b.dataset.image;draft.avatar=null;needsGeneration=false;feedback.textContent='';renderDraft();}));
            colors.forEach((color,i)=>{const b=document.createElement('button');b.type='button';b.dataset.color=color;b.style.background=color;b.setAttribute('aria-label',['森林绿','晴空蓝','鸢尾紫','暖阳棕'][i]);b.addEventListener('click',()=>{draft.color=color;renderDraft();});dialog.querySelector('.companion-appearance-colors').appendChild(b);});
            form.elements.picture.addEventListener('change', async()=>{
                const file=form.elements.picture.files[0];if(!file)return;
                const version=++revision;
                reference=null;directPhoto=null;needsGeneration=false;
                if (!['image/png','image/jpeg','image/webp'].includes(file.type) || file.size>2*1024*1024) {loading=false;feedback.textContent='请选择不超过 2 MB 的 PNG、JPG 或 WebP 图片。';return;}
                loading=true;feedback.textContent='正在处理图片…';
                let bitmap;
                try {
                    bitmap=await createImageBitmap(file);
                    if (bitmap.width*bitmap.height>16000000) throw new Error('dimensions');
                    const factor=Math.min(1,1024/Math.max(bitmap.width,bitmap.height));
                    const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(bitmap.width*factor));canvas.height=Math.max(1,Math.round(bitmap.height*factor));
                    const context=canvas.getContext('2d');context.fillStyle='#ffffff';context.fillRect(0,0,canvas.width,canvas.height);
                    context.drawImage(bitmap,0,0,canvas.width,canvas.height);
                    let encoded='';
                    for(const quality of [.94,.9,.84]){encoded=canvas.toDataURL('image/jpeg',quality);if(encoded.length<1300000)break;}
                    if (encoded.length>=1300000) throw new Error('size');
                    const display=document.createElement('canvas');
                    const displayFactor=Math.min(1,512/Math.max(bitmap.width,bitmap.height));
                    display.width=Math.max(1,Math.round(bitmap.width*displayFactor));display.height=Math.max(1,Math.round(bitmap.height*displayFactor));
                    display.getContext('2d').drawImage(bitmap,0,0,display.width,display.height);
                    const original=display.toDataURL('image/webp',.86);
                    if(original.length>=700000)throw new Error('display size');
                    if (version!==revision || !dialog.isConnected)return;
                    reference=encoded;directPhoto=original;needsGeneration=true;preview.querySelector('img').src=encoded;feedback.textContent='参考照片已准备好，请点击生成专属静态立绘，或明确选择直接使用照片。';
                } catch (_) {if(version===revision)feedback.textContent='这张图片无法使用，请换一张有效图片。';}
                finally {bitmap?.close();if(version===revision)loading=false;}
            });
            dialog.querySelector('[data-original]').addEventListener('click',()=>{
                if(!directPhoto){feedback.textContent='请先上传参考照片。';return;}
                revision++;loading=false;draft.image=directPhoto;draft.avatar=null;needsGeneration=false;renderDraft();feedback.textContent='已选择直接使用原照片，保存后应用。';
            });
            prepareSaved.addEventListener('click',async()=>{
                if(loading)return;
                const token=localStorage.getItem('green_agent_session_id');
                if(!token){feedback.textContent='请登录后再优化已保存的形象。';return;}
                const version=++revision;loading=true;feedback.textContent='正在本站裁剪形象，不会调用 MiniMax…';
                try{
                    const result=await requestJson('/api/companion/prepare',{image:appearance.image},token);
                    if(version!==revision || !dialog.isConnected || token!==localStorage.getItem('green_agent_session_id'))return;
                    if(!result.background_removed){feedback.textContent='这张图的背景不够均匀，无法可靠去除。可保留现用形象或重新生成。';return;}
                    const candidate=validAppearance({...draft,image:result.image,avatar:result.avatar});
                    if(candidate.image==='classic')throw new Error('裁剪结果无效，请保留现用形象。');
                    draft=candidate;needsGeneration=false;renderDraft();feedback.textContent='已裁去浅色背景并裁出聊天头像；预览后点击保存。';
                }catch(error){if(version===revision && dialog.isConnected)feedback.textContent=error.message;}
                finally{if(version===revision)loading=false;}
            });
            dialog.querySelector('[data-generate]').addEventListener('click',async()=>{
                if(loading){feedback.textContent='正在处理，请稍候。';return;}
                if(!reference){feedback.textContent='请先上传参考照片。';return;}
                if(!form.elements.generationConsent.checked){feedback.textContent='请先勾选照片发送与额度使用说明。';return;}
                const token=localStorage.getItem('green_agent_session_id');
                if(!token){feedback.textContent='请登录，并在设置中保存你自己的 MiniMax Key。';return;}
                const version=++revision;loading=true;feedback.textContent='正在用 MiniMax 生成专属角色，可能需要几分钟…';
                const current=()=>version===revision && dialog.isConnected && token===localStorage.getItem('green_agent_session_id');
                try{
                    const task=await requestJson('/api/companion/generate',{image:reference,consent:true},token);
                    if(!current())return;
                    for(let attempt=0;attempt<360;attempt++){
                        await new Promise(resolve=>setTimeout(resolve,1200));if(!current())return;
                        const result=await requestJson('/api/companion/generation',{job_id:task.job_id},token);if(!current())return;
                        if(result.status==='failed')throw new Error(result.error||'角色生成失败');
                        if(result.status==='done'){
                            if(!result.background_removed){
                                if(storedImage(result.image,700000))preview.querySelector('img').src=result.image;
                                feedback.textContent='此次结果的背景无法可靠去除，未达到宠物立绘门槛，不能保存。请重新生成或直接使用照片；本次可能已消耗额度。';
                                return;
                            }
                            const candidate=validAppearance({...draft,image:result.image,avatar:result.avatar});
                            if(candidate.image==='classic')throw new Error('服务未返回可用图片');
                            draft=candidate;needsGeneration=false;renderDraft();
                            feedback.textContent='已生成并裁去浅色背景；请预览后保存。';return;
                        }
                    }
                    throw new Error('等待结果超时，可能已消耗额度，请确认后再手动重试。');
                }catch(error){if(current()){
                    feedback.textContent=error.message||'网络中断，可能已开始生成，请确认额度后再重试。';
                    if(error.code==='BAD_REQUEST' && /MiniMax Key/.test(error.message)){providerSettings.open=true;providerStatus.textContent='当前账号尚未配置 MiniMax 图片 Key，请在下方填写。';}
                }}
                finally{if(version===revision)loading=false;}
            });
            const close=()=>{revision++;dialog.close();dialog.remove();const menu=opener?.closest('details');const target=menu && !menu.open ? menu.querySelector('summary') : opener;(target?.isConnected ? target : customize).focus();};
            dialog.querySelectorAll('[data-cancel]').forEach(b=>b.addEventListener('click',close));
            dialog.addEventListener('cancel',e=>{e.preventDefault();close();});
            dialog.querySelector('[data-reset]').addEventListener('click',()=>{revision++;loading=false;draft={...defaults};reference=null;directPhoto=null;needsGeneration=false;form.elements.nickname.value=draft.name;form.elements.picture.value='';feedback.textContent='已恢复默认预览，点击保存应用。';renderDraft();});
            form.addEventListener('submit',e=>{
                e.preventDefault();if(loading){feedback.textContent='请等待图片处理完成。';return;}
                if(needsGeneration){feedback.textContent='请先生成专属角色，或选择直接使用照片。';return;}
                const next=validAppearance(draft);
                try {localStorage.setItem(appearanceKey,JSON.stringify(next));}
                catch (_) {feedback.textContent='浏览器存储不可用或已满，未保存，请换小图或检查浏览器设置。';return;}
                appearance=next;applyAppearance();close();
            });
            document.body.appendChild(dialog);renderDraft();dialog.showModal();form.elements.nickname.focus();refreshProviderStatus();
        }
        customize.addEventListener('click',openAppearance);
        document.getElementById('companion-appearance-button')?.addEventListener('click',openAppearance);
        applyAppearance();
        const appearanceObserver=new MutationObserver(applyAppearance);
        const chat=document.getElementById('chat-container');
        if(chat)appearanceObserver.observe(chat,{childList:true,subtree:true});
        window.addEventListener('storage',event=>{if(event.key===appearanceKey){try{appearance=validAppearance(JSON.parse(event.newValue));}catch(_){appearance={...defaults};}applyAppearance();}});

        let lineIndex = 0;
        let stateTimer = null;
        const mobileQuery = matchMedia('(max-width: 760px)');
        const compactKey = () => mobileQuery.matches
            ? 'green_pet_compact_mobile'
            : 'green_pet_compact';
        const layoutKey = () => mobileQuery.matches ? 'green_pet_layout_mobile' : 'green_pet_layout';
        let scale = 1;
        let position = null;
        let gesture = null;
        let suppressClickUntil = 0;
        const pointers = new Map();
        const tools = document.createElement('div');
        tools.className = 'eco-companion-tools';
        tools.setAttribute('aria-label', '宠物大小与位置');
        tools.innerHTML = '<button type="button" data-pet-size="smaller" title="缩小宠物" aria-label="缩小宠物">−</button>' +
            '<span class="eco-companion-scale">100%</span>' +
            '<button type="button" data-pet-size="larger" title="放大宠物" aria-label="放大宠物">+</button>' +
            '<button type="button" data-pet-size="reset" title="恢复默认大小与位置" aria-label="恢复默认大小与位置">↺</button>';
        root.appendChild(tools);
        const sizeLabel = tools.querySelector('.eco-companion-scale');
        const resize = document.createElement('button');
        resize.type = 'button';
        resize.className = 'eco-companion-resize';
        resize.title = '拖动调整大小，也可使用方向键';
        resize.setAttribute('aria-label', '拖动调整宠物大小，方向键放大或缩小');
        resize.textContent = '↘';
        root.appendChild(resize);
        stage.title = '拖动移动 · 滚轮缩放 · 手机双指缩放';
        stage.setAttribute('aria-label', '小绿：点击互动，拖动移动，滚轮或双指缩放');

        function maximumScale() {
            return Math.max(.5, Math.min(2, (innerWidth - 24) / root.offsetWidth, (innerHeight - 24) / root.offsetHeight));
        }

        function place(x, y) {
            position = {
                x: Math.max(12, Math.min(x, Math.max(12, innerWidth - root.offsetWidth * scale - 12))),
                y: Math.max(12, Math.min(y, Math.max(12, innerHeight - root.offsetHeight * scale - 12)))
            };
            root.style.left = `${position.x}px`;
            root.style.top = `${position.y}px`;
            root.style.right = 'auto';
            root.style.bottom = 'auto';
        }

        function saveLayout() {
            try { localStorage.setItem(layoutKey(), JSON.stringify({scale, position})); } catch (_) {}
        }

        function setScale(next, anchor) {
            const rect = root.getBoundingClientRect();
            const origin = anchor || {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
            const old = scale;
            scale = Math.max(.5, Math.min(maximumScale(), next));
            root.style.setProperty('--pet-scale', scale);
            sizeLabel.textContent = `${Math.round(scale * 100)}%`;
            root.dataset.scale = scale.toFixed(3);
            place(origin.x - (origin.x - rect.left) * scale / old,
                  origin.y - (origin.y - rect.top) * scale / old);
        }

        function restoreLayout() {
            scale = 1;
            position = null;
            root.style.removeProperty('left'); root.style.removeProperty('top');
            root.style.removeProperty('right'); root.style.removeProperty('bottom');
            root.style.setProperty('--pet-scale', '1');
            root.dataset.scale = '1.000';
            sizeLabel.textContent = '100%';
            try {
                const saved = JSON.parse(localStorage.getItem(layoutKey()) || 'null');
                if (!saved || !Number.isFinite(saved.scale)) return;
                setScale(saved.scale);
                if (Number.isFinite(saved.position?.x) && Number.isFinite(saved.position?.y)) place(saved.position.x, saved.position.y);
            } catch (_) {}
        }

        function fit() {
            if (!position) return;
            scale = Math.max(.5, Math.min(scale, maximumScale()));
            root.style.setProperty('--pet-scale', scale);
            root.dataset.scale = scale.toFixed(3);
            sizeLabel.textContent = `${Math.round(scale * 100)}%`;
            place(position.x, position.y);
        }

        function beginGesture(event, kind) {
            if (event.pointerType === 'mouse' && event.button !== 0) return;
            pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
            event.currentTarget.setPointerCapture(event.pointerId);
            const rect = root.getBoundingClientRect();
            if (pointers.size === 2 && kind === 'move') {
                const [a, b] = [...pointers.values()];
                gesture = {kind: 'pinch', distance: Math.max(1, Math.hypot(b.x-a.x, b.y-a.y)), scale,
                    anchor: {x: (a.x+b.x)/2, y: (a.y+b.y)/2}};
                suppressClickUntil = Date.now() + 700;
            } else if (pointers.size === 1) {
                gesture = {kind, x: event.clientX, y: event.clientY, left: rect.left, top: rect.top,
                    scale, width: root.offsetWidth, moved: false};
            }
            root.style.setProperty('--pet-x', '0deg'); root.style.setProperty('--pet-y', '0deg');
        }

        function moveGesture(event) {
            if (!gesture || !pointers.has(event.pointerId)) return;
            event.preventDefault();
            pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
            if (gesture.kind === 'pinch' && pointers.size >= 2) {
                const [a, b] = [...pointers.values()];
                setScale(gesture.scale * Math.hypot(b.x-a.x, b.y-a.y) / gesture.distance, gesture.anchor);
            } else if (gesture.kind === 'resize') {
                setScale(gesture.scale + (event.clientX-gesture.x + event.clientY-gesture.y) / (gesture.width * 2),
                    {x: gesture.left, y: gesture.top});
                gesture.moved = true;
            } else if (gesture.kind === 'move') {
                const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
                if (Math.hypot(dx, dy) > 5 || gesture.moved) {
                    gesture.moved = true;
                    place(gesture.left + dx, gesture.top + dy);
                }
            }
            if (gesture.kind === 'pinch' || gesture.moved) {
                root.classList.add('is-dragging');
                suppressClickUntil = Date.now() + 700;
            }
        }

        function endGesture(event) {
            if (!pointers.has(event.pointerId)) return;
            const wasMoving = gesture && (gesture.moved || gesture.kind === 'pinch');
            pointers.delete(event.pointerId);
            if (pointers.size === 1 && gesture?.kind === 'pinch') {
                const [remaining] = [...pointers.values()];
                const rect = root.getBoundingClientRect();
                gesture = {kind:'move', x:remaining.x, y:remaining.y, left:rect.left, top:rect.top, moved:true};
            } else if (!pointers.size) {
                gesture = null;
                root.classList.remove('is-dragging');
                if (wasMoving) { suppressClickUntil = Date.now() + 700; saveLayout(); }
            }
        }

        for (const [element, kind] of [[stage, 'move'], [resize, 'resize']]) {
            element.addEventListener('pointerdown', event => beginGesture(event, kind));
            element.addEventListener('pointermove', moveGesture);
            element.addEventListener('pointerup', endGesture);
            element.addEventListener('pointercancel', endGesture);
            element.addEventListener('lostpointercapture', endGesture);
            element.addEventListener('dragstart', event => event.preventDefault());
        }
        root.addEventListener('wheel', event => {
            event.preventDefault();
            setScale(scale * Math.exp(-Math.max(-120, Math.min(120, event.deltaY)) * .002),
                {x:event.clientX, y:event.clientY});
            saveLayout();
        }, {passive:false});
        tools.addEventListener('click', event => {
            const action = event.target.closest('[data-pet-size]')?.dataset.petSize;
            if (!action) return;
            if (action === 'reset') {
                try { localStorage.removeItem(layoutKey()); } catch (_) {}
                restoreLayout();
            } else { setScale(scale + (action === 'larger' ? .1 : -.1)); saveLayout(); }
        });
        resize.addEventListener('keydown', event => {
            if (['ArrowUp','ArrowRight','ArrowDown','ArrowLeft'].includes(event.key)) {
                event.preventDefault();
                setScale(scale + (['ArrowUp','ArrowRight'].includes(event.key) ? .1 : -.1));
                saveLayout();
            }
        });
        window.addEventListener('resize', fit);

        function applyCompact(compact) {
            root.classList.toggle('is-compact', compact);
            toggle.textContent = compact ? '+' : '−';
            toggle.setAttribute('aria-expanded', String(!compact));
            toggle.setAttribute('aria-label', compact ? '展开低碳陪伴宠物' : '收起低碳陪伴宠物');
            try { localStorage.setItem(compactKey(), compact ? '1' : '0'); } catch (_) {}
            requestAnimationFrame(() => { fit(); });
        }

        function showLine(index) {
            lineIndex = (index + lines.length) % lines.length;
            bubble.textContent = lines[lineIndex].text;
            bubble.dataset.prompt = lines[lineIndex].prompt;
        }

        function setState(next, text) {
            clearTimeout(stateTimer);
            root.dataset.state = next;
            const labels = { idle: '在线陪伴', thinking: '正在思考', happy: '发现新叶子' };
            status.textContent = labels[next] || labels.idle;
            if (text) bubble.textContent = text;
            if (next === 'happy') {
                stateTimer = setTimeout(() => setState('idle'), 1700);
            } else if (next === 'idle' && !text) {
                showLine(lineIndex);
            }
            requestAnimationFrame(fit);
        }

        function interact() {
            if (root.classList.contains('is-compact')) {
                applyCompact(false);
                return;
            }
            showLine(lineIndex + 1);
            setState('happy', lines[lineIndex].text);
        }

        toggle.addEventListener('click', () => applyCompact(!root.classList.contains('is-compact')));
        stage.addEventListener('click', event => {
            if (Date.now() < suppressClickUntil && event.detail !== 0) {event.preventDefault(); return;}
            interact();
        });
        stage.addEventListener('keydown', event => {
            const directions = {ArrowLeft:[-16,0],ArrowRight:[16,0],ArrowUp:[0,-16],ArrowDown:[0,16]};
            if (directions[event.key]) {
                event.preventDefault();const rect=root.getBoundingClientRect();
                const [dx,dy]=directions[event.key];place(rect.left+dx,rect.top+dy);saveLayout();return;
            }
            if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); interact(); }
        });
        stage.addEventListener('pointermove', event => {
            if (gesture || event.pointerType === 'touch') return;
            if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
            const rect = stage.getBoundingClientRect();
            const x = (event.clientX - rect.left) / rect.width - .5;
            const y = (event.clientY - rect.top) / rect.height - .5;
            root.style.setProperty('--pet-y', `${x * 8}deg`);
            root.style.setProperty('--pet-x', `${y * -6}deg`);
        });
        stage.addEventListener('pointerleave', () => {
            root.style.setProperty('--pet-x', '0deg');
            root.style.setProperty('--pet-y', '0deg');
        });
        bubble.addEventListener('click', () => {
            const input = document.getElementById('message-input');
            if (!input) return;
            input.value = bubble.dataset.prompt || lines[lineIndex].prompt;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.focus();
            setState('happy', '已经帮你放进输入框啦 ✨');
        });

        try {
            const saved = localStorage.getItem(compactKey());
            applyCompact(saved === null ? true : saved === '1');
        } catch (_) {
            applyCompact(true);
        }
        restoreLayout();
        mobileQuery.addEventListener?.('change', event => {
            pointers.clear(); gesture = null; root.classList.remove('is-dragging');
            try {
                const saved = localStorage.getItem(compactKey());
                applyCompact(saved === null ? true : saved === '1');
            } catch (_) { applyCompact(true); }
            restoreLayout();
        });
        showLine(0);
        window.greenPet = { setState, celebrate: text => setState('happy', text || '完成啦，长出一片新叶子！') };

        document.addEventListener('visibilitychange', () => {
            if (!document.hidden && root.dataset.state === 'idle') showLine(lineIndex + 1);
        });
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
