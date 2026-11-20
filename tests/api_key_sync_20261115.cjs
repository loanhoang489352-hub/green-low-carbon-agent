const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert/strict');
const root=process.env.KEY_UI_ROOT||path.resolve(__dirname,'..');const html=fs.readFileSync(path.join(root,'web/index.html'),'utf8');
const code=html.slice(html.indexOf('async function syncStoredApiKey()'),html.indexOf('async function chatResponseOrError('));
(async()=>{const results=[];for(const mode of ['unbound','foreign','owned','get_failed','put_failed','session_changed','cache_owner_changed']){
 const values=new Map([['api_key','synthetic'],['api_provider','deepseek']]);if(mode!=='unbound')values.set('api_key_owner',mode==='foreign'?'other':'user-a');let posts=0;
 const ctx={userId:'user-a',sessionId:'session-a',localStorage:{getItem:k=>values.get(k)||null,removeItem:k=>values.delete(k)},getAuthHeaders:()=>({})};
 ctx.fetch=async(url,options)=>{if(url.endsWith('/model'))return {ok:mode!=='get_failed',json:async()=>{if(mode==='session_changed')ctx.sessionId='session-b';return {has_key:false};}};posts++;if(mode==='cache_owner_changed')values.set('api_key_owner','other');return {ok:mode!=='put_failed'};};
 const result=await vm.runInNewContext(code+';syncStoredApiKey()',ctx);
 assert.equal(posts,['owned','put_failed','cache_owner_changed'].includes(mode)?1:0);
 assert.equal(result,mode==='owned');assert.equal(values.has('api_key'),mode!=='owned');results.push({mode,passed:true});
}console.log(JSON.stringify(results));})().catch(e=>{console.error(e.message);process.exitCode=1;});
