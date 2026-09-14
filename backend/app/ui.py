INDEX_HTML = """<!doctype html>
<html lang='zh-CN'>
<head>
<meta charset='utf-8'>
<meta name='viewport' content='width=device-width,initial-scale=1'>
<title>双模型迭代评测框架</title>
<style>
body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:0;color:#1f2937;background:#f7f8fa}
h1{margin:0 0 4px}.muted{color:#6b7280}.shell{display:grid;grid-template-columns:240px minmax(0,1fr);min-height:100vh}
.sidebar{position:sticky;top:0;height:100vh;background:#fff;border-right:1px solid #e5e7eb;padding:22px 16px;box-sizing:border-box}
.brand{margin-bottom:20px}.brand p{margin:0}.content{padding:24px;max-width:1120px;width:100%;box-sizing:border-box}
.navBtn{display:block;width:100%;text-align:left;background:transparent;color:#1f2937;border:1px solid transparent;border-radius:8px;padding:10px 12px;margin:4px 0;cursor:pointer}
.navBtn.active{background:#e8f0f7;border-color:#c9d8e6;color:#123d61;font-weight:700}.navBtn:hover{background:#f3f4f6}
.view{display:none}.view.active{display:block}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:16px}
.card{background:white;border:1px solid #e5e7eb;border-radius:10px;padding:16px;box-shadow:0 1px 2px #0000000d}.wide{grid-column:1/-1}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}button{background:#1f4e78;color:#fff;border:0;border-radius:6px;padding:8px 12px;cursor:pointer}
button.secondary{background:#6b7280}button.danger{background:#9f1239}button:disabled{opacity:.55;cursor:wait}
input,select{padding:8px;border:1px solid #d1d5db;border-radius:6px;box-sizing:border-box}input[type=text],input[type=password]{width:100%}
label{display:block;margin:8px 0 4px;font-weight:600}pre{white-space:pre-wrap;background:#f3f4f6;padding:10px;border-radius:6px;max-height:260px;overflow:auto}
.profile,.importItem{display:grid;grid-template-columns:1fr auto auto;gap:8px;align-items:center;border-top:1px solid #e5e7eb;padding:10px 0}
.importItem{grid-template-columns:1fr auto}.switch{display:flex;gap:8px;align-items:center;margin:12px 0}
@media(max-width:760px){.shell{grid-template-columns:1fr}.sidebar{position:static;height:auto}.content{padding:16px}.navBtn{display:inline-block;width:auto;margin:4px 4px 4px 0}.grid{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class='shell'>
<aside class='sidebar'>
<div class='brand'><h1>双模型迭代评测框架</h1><p class='muted'>本机评测工具</p></div>
<button class='navBtn active' data-view='config' onclick="showView('config')">模型搜索配置</button>
<button class='navBtn' data-view='import' onclick="showView('import')">数据导入</button>
<button class='navBtn' data-view='records' onclick="showView('records')">导入记录</button>
<button class='navBtn' data-view='run' onclick="showView('run')">创建运行</button>
<button class='navBtn' data-view='result' onclick="showView('result')">结果</button>
</aside>
<main class='content'>
<section id='view-config' class='view active'><div class='grid'>
<section class='card wide'>
<h2>接口配置</h2>
<div class='row'>
<div style='flex:1;min-width:180px'><label>档案名称</label><input id='profileName' type='text' placeholder='例如 executor-main'></div>
<div style='flex:1;min-width:160px'><label>角色</label><select id='profileRole'><option value='precheck'>轻量预检</option><option value='executor'>执行者</option><option value='finder'>找错者</option><option value='generic'>通用</option></select></div>
<div style='flex:1;min-width:180px'><label>模型名称</label><input id='profileModel' type='text' placeholder='模型名称'></div>
</div>
<label>Base URL</label><input id='profileBase' type='text' placeholder='保存后写入 .env，不在页面列表中回显'>
<label>请求路径</label><input id='profilePath' type='text' value='chat/completions'>
<label>结构化输出模式</label><select id='profileStructured'><option value='auto'>自动（推荐：原生 JSON 失败时回退）</option><option value='native_json_object'>强制原生 JSON</option><option value='prompt_json'>提示词 JSON</option><option value='disabled'>关闭</option></select>
<label>推理强度</label><select id='profileReasoning'><option value='low'>low（推荐）</option><option value='minimal'>minimal</option><option value='none'>none</option><option value='medium'>medium</option><option value='high'>high</option></select>
<p class='muted'>不会主动发送 thinking.enabled；不支持 reasoning_effort 的服务会自动回退。</p>
<label>API Key（仅首次保存/更新时提交）</label><input id='profileKey' type='password' placeholder='不会显示在列表或运行快照中'>
<div class='row' style='margin-top:10px'><button onclick='saveProfile()'>保存模型档案</button><button class='secondary' onclick='loadProfiles()'>刷新档案</button></div>
<pre id='profilesOut'></pre><div id='profilesList'></div>
</section>
<section class='card'>
<h2>豆包搜索配置</h2>
<p class='muted'>运行时默认使用豆包 Web Search，不调用 Browser Agent。</p>
<label>豆包搜索 Base URL</label><input id='doubaoBase' type='text' placeholder='当前配置会自动回显'>
<label>豆包搜索 API Key（已配置时留空）</label><input id='searchKey' type='password' placeholder='服务端只保存密钥，不回显'>
<label>Browser Agent Base URL</label><input id='agentBase' type='text' placeholder='当前配置会自动回显'>
<label>Browser Agent API Key（如有，已配置时留空）</label><input id='agentKey' type='password' placeholder='服务端只保存密钥，不回显'>
<label>GLM-OCR Base URL</label><input id='ocrBase' type='text' placeholder='当前配置会自动回显'>
<label>GLM-OCR API Key（已配置时留空）</label><input id='ocrKey' type='password' placeholder='PDF/图片文档理解使用，不回显'>
<div class='row'><button onclick='saveSearchConfig()'>保存搜索配置</button><button class='secondary' onclick='testSearchConfig()'>测试豆包搜索</button></div>
<p id='searchMessage' class='muted'></p><pre id='searchOut'></pre>
</section>
</div></section>
<section id='view-import' class='view'><div class='grid'>
<section class='card'>
<h2>1. 导入规则</h2>
<p class='muted'>每类导入一份 Markdown 规则。</p>
<input id='checkfile' type='file' accept='.md,.markdown'><select id='category'><option value='knowledge_qa'>知识问答</option><option value='cultural_creation'>文化创作</option><option value='document_understanding'>文档理解</option></select>
<button onclick='importChecklist()'>导入规则</button><pre id='checkout'></pre>
</section>
<section class='card'>
<h2>2. 导入数据</h2>
<p class='muted'>选择文件后还需要点击“导入 Excel”；成功后会自动填写右侧数据集 ID。</p>
<label>评测模式</label><select id='evaluationMode'><option value='single_turn'>单轮</option><option value='multi_turn'>多轮</option></select>
<input id='datafile' type='file' accept='.xlsx'><button onclick='importDataset()'>导入 Excel</button>
<p id='datasetMessage' class='muted'></p><pre id='dataout'></pre>
</section>
</div></section>
<section id='view-records' class='view'><div class='grid'>
<section class='card wide'>
<h2>导入记录</h2>
<div class='row'><button class='secondary' onclick='loadImports()'>刷新导入记录</button></div>
<p id='importsMessage' class='muted'></p>
<h3>规则</h3><div id='checklistsList'></div>
<h3>Excel 数据集</h3><div id='datasetsList'></div>
</section>
</div></section>
<section id='view-run' class='view'><div class='grid'>
<section class='card'>
<h2>3. 创建运行</h2>
<label>数据集 ID</label><input id='datasetid' type='text' placeholder='导入后自动填入'>
<label>评测 Provider</label><select id='provider' onchange='toggleProfiles()'><option value='demo'>模拟 Provider</option><option value='chat_completions'>Chat Completions</option><option value='demo_pending'>模拟待核验</option><option value='demo_finder_failure'>模拟找错者失败</option></select>
<div id='modelSelectors'><label>执行者模型</label><select id='executorProfile'></select><label>找错者模型</label><select id='finderProfile'></select><label>轻量预检模型</label><select id='precheckProfile'></select></div>
<label>取证方式</label><select id='searchProvider'><option value='doubao_web_search'>豆包 Web Search（推荐）</option><option value='browser_agent'>Browser Agent</option></select>
<label class='switch'><input id='searchEnabled' type='checkbox' checked> 自动取证</label>
<label>Browser Agent profile_id</label><input id='agentProfile' type='text' placeholder='从 8010 的 Agent 模型配置列表复制'>
<button onclick='createRun()'>创建并启动</button><pre id='runout'></pre>
</section>
</div></section>
<section id='view-result' class='view'><div class='grid'>
<section class='card'>
<h2>4. 结果</h2>
<label>运行 ID</label><input id='runid' type='text' placeholder='运行 ID'>
<div class='row' style='margin-top:8px'><button class='secondary' onclick='refreshRun()'>刷新状态</button><button id='exportButton' onclick='exportRun()'>后台导出 Excel</button><button class='danger' onclick='cancelRun()'>停止运行</button></div>
<p id='progressOut' class='muted'>尚未创建运行。</p><p id='exportOut' class='muted'></p><pre id='resultout'></pre>
</section>
</div></section>
</main>
</div>
<script>
const $=id=>document.getElementById(id);
const j=(id,v)=>$(id).textContent=typeof v==='string'?v:JSON.stringify(v,null,2);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function apiJson(url,options={}){const r=await fetch(url,options);let x;try{x=await r.json()}catch(e){x={}}if(!r.ok){const d=x.detail;throw new Error((d&&d.message)||d||JSON.stringify(x)||r.statusText)}return x}
async function safeInit(fn,label){try{await fn()}catch(e){console.error(label,e)}}
function showView(name){document.querySelectorAll('.view').forEach(view=>view.classList.toggle('active',view.id==='view-'+name));document.querySelectorAll('.navBtn').forEach(button=>button.classList.toggle('active',button.dataset.view===name))}
async function loadProfiles(){try{const x=await apiJson('/api/profiles');j('profilesOut',x);['executorProfile','finderProfile','precheckProfile'].forEach(id=>{const s=$(id);const old=s.value;s.innerHTML='<option value="">未选择</option>';for(const p of (x.items||[])){const o=document.createElement('option');o.value=p.id;o.textContent=p.name+' / '+p.model+' ['+p.role+']'+(p.api_key_configured?' · key已配置':' · 无key')+(p.base_url_configured?' · URL已配置':' · 无URL');s.appendChild(o)}if(old)s.value=old});const list=$('profilesList');list.innerHTML=(x.items||[]).map(p=>`<div class='profile'><span><strong>${esc(p.name)}</strong><br><small>${esc(p.role)} · ${esc(p.model)}<br>Base URL：${esc(p.base_url||'未配置')} · 请求路径：${esc(p.request_path)}<br>结构化输出：${esc(p.structured_output_mode)}<br>API Key：${esc(p.api_key_masked||'未配置')}</small></span><button class='secondary' onclick="testProfile('${esc(p.id)}')">测试连接</button><button class='secondary' onclick="setJsonMode('${esc(p.id)}')">启用自动 JSON</button><span id='test-${esc(p.id)}' class='muted'></span></div>`).join('')||'<p class="muted">暂无模型档案。</p>'}catch(e){j('profilesOut','模型档案加载失败：'+e.message);throw e}}
async function saveProfile(){const body={name:$('profileName').value,role:$('profileRole').value,model:$('profileModel').value,base_url:$('profileBase').value,request_path:$('profilePath').value,structured_output_mode:$('profileStructured').value,reasoning_effort:$('profileReasoning').value,api_key:$('profileKey').value||null};try{j('profilesOut','正在保存…');const x=await apiJson('/api/profiles',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});$('profileKey').value='';j('profilesOut',x);await loadProfiles()}catch(e){j('profilesOut','保存失败：'+e.message)}}
async function testProfile(id){try{$('test-'+id).textContent=JSON.stringify(await apiJson('/api/profiles/'+id+'/test',{method:'POST'}))}catch(e){$('test-'+id).textContent='失败：'+e.message}}
async function setJsonMode(id){try{j('profilesOut',await apiJson('/api/profiles/'+id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({structured_output_mode:'auto'})}));await loadProfiles()}catch(e){j('profilesOut','更新失败：'+e.message)}}
async function loadSearchConfig(){const x=await apiJson('/api/search-config');$('doubaoBase').value=x.doubao_base_url||'';$('agentBase').value=x.browser_agent_base_url||'';$('ocrBase').value=x.glm_ocr_base_url||'';$('searchMessage').textContent='豆包 Key：'+(x.doubao_api_key_masked||'未配置')+'；Browser Agent Key：'+(x.browser_agent_api_key_masked||'未配置')+'；GLM-OCR Key：'+(x.glm_ocr_api_key_masked||'未配置')}
async function saveSearchConfig(){try{const body={doubao_base_url:$('doubaoBase').value||null,doubao_api_key:$('searchKey').value||null,browser_agent_base_url:$('agentBase').value||null,browser_agent_api_key:$('agentKey').value||null,glm_ocr_base_url:$('ocrBase').value||null,glm_ocr_api_key:$('ocrKey').value||null};const x=await apiJson('/api/search-config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});$('doubaoBase').value=x.doubao_base_url||'';$('agentBase').value=x.browser_agent_base_url||'';$('ocrBase').value=x.glm_ocr_base_url||'';$('searchKey').value='';$('agentKey').value='';$('ocrKey').value='';$('searchMessage').textContent='保存成功。豆包 Key：'+(x.doubao_api_key_masked||'未配置')+'；Browser Agent Key：'+(x.browser_agent_api_key_masked||'未配置')+'；GLM-OCR Key：'+(x.glm_ocr_api_key_masked||'未配置')}catch(e){$('searchMessage').textContent='保存失败：'+e.message}}
async function testSearchConfig(){try{const x=await apiJson('/api/search-config/test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:'美元兑人民币汇率 中间价 今日'})});$('searchMessage').textContent='测试成功，返回 '+x.count+' 条结果';j('searchOut',x)}catch(e){$('searchMessage').textContent='测试失败：'+e.message}}
function toggleProfiles(){$('modelSelectors').style.display='block'}
async function importChecklist(){const f=$('checkfile').files[0];if(!f)return alert('请选择 Markdown');const d=new FormData();d.append('file',f);d.append('category',$('category').value);try{j('checkout',await apiJson('/api/checklists/import',{method:'POST',body:d}));await loadImports()}catch(e){j('checkout','导入失败：'+e.message)}}
async function importDataset(){const f=$('datafile').files[0];if(!f)return alert('请选择 xlsx');$('datasetMessage').textContent='正在导入…';try{const d=new FormData();d.append('file',f);d.append('evaluation_mode',$('evaluationMode').value);const x=await apiJson('/api/datasets/import',{method:'POST',body:d});j('dataout',{id:x.id,filename:x.filename,evaluation_mode:x.evaluation_mode,case_count:x.cases?.length??0,source_sheet:x.source_sheet});$('datasetid').value=x.id;$('datasetMessage').textContent='导入成功：已写入数据集 ID，case 数量 '+(x.cases?.length??0)+'。';await loadImports()}catch(e){$('datasetMessage').textContent='导入失败：'+e.message}}
async function loadImports(){try{const [c,d]=await Promise.all([apiJson('/api/imports/checklists'),apiJson('/api/imports/datasets')]);$('checklistsList').innerHTML=(c.items||[]).map(x=>`<div class='importItem'><span><strong>${esc(x.source_filename)}</strong><br><small>${esc(x.category)} · ${x.item_count} 条规则 · ${esc(x.created_at)}<br>${esc(x.id)}</small></span><button class='danger' onclick="deleteChecklist('${esc(x.id)}')">删除</button></div>`).join('')||'<p class="muted">暂无规则记录。</p>';$('datasetsList').innerHTML=(d.items||[]).map(x=>`<div class='importItem'><span><strong>${esc(x.filename)}</strong><br><small>${x.case_count} 条 case · ${esc(x.evaluation_mode||'single_turn')} · 附件 ${x.attachment_count||0} 个 · ${esc(x.source_sheet)} · ${(x.categories||[]).map(esc).join(', ')} · ${esc(x.created_at)}<br>${esc(x.id)}</small></span><button class='danger' onclick="deleteDataset('${esc(x.id)}')">删除</button></div>`).join('')||'<p class="muted">暂无 Excel 记录。</p>';$('importsMessage').textContent=''}catch(e){$('importsMessage').textContent='导入记录加载失败：'+e.message;throw e}}
async function deleteChecklist(id){if(!confirm('确定删除这份规则吗？'))return;try{await apiJson('/api/imports/checklists/'+id,{method:'DELETE'});$('importsMessage').textContent='规则已删除。';await loadImports()}catch(e){$('importsMessage').textContent='删除失败：'+e.message}}
async function deleteDataset(id){if(!confirm('确定删除这份 Excel 数据集吗？'))return;try{await apiJson('/api/imports/datasets/'+id,{method:'DELETE'});$('importsMessage').textContent='Excel 数据集已删除。';await loadImports()}catch(e){$('importsMessage').textContent='删除失败：'+e.message}}
async function createRun(){if(!$('datasetid').value.trim()){j('runout','请先点击“导入 Excel”，确认数据集 ID 已自动填写。');return}const config={provider:$('provider').value,search_enabled:$('searchEnabled').checked,search_provider:$('searchProvider').value,browser_agent_profile_id:$('agentProfile').value||null,browser_agent_poll_interval_seconds:.5,executor_profile:$('executorProfile').value||null,finder_profile:$('finderProfile').value||null,precheck_profile:$('precheckProfile').value||null};try{const x=await apiJson('/api/runs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({dataset_id:$('datasetid').value,config})});j('runout',{id:x.id,status:x.status,dataset_id:x.dataset_id});$('runid').value=x.id;await apiJson('/api/runs/'+x.id+'/start',{method:'POST'});await refreshRun();pollRun()}catch(e){j('runout','创建/启动失败：'+e.message)}}
function renderRunSummary(x){const p=x.progress;if(p){$('progressOut').textContent='状态：'+x.status+'；进度：'+p.completed_cases+'/'+p.total_cases+'（'+p.percent+'%）'}else{$('progressOut').textContent='状态：'+(x.status||'未知')}$('resultout').textContent=x.latest_errors?.length?'最近错误：\\n'+x.latest_errors.join('\\n'):'';if(x.export)renderExportStatus(x.export)}
async function refreshRun(){const id=$('runid').value;if(!id)return null;try{const x=await apiJson('/api/runs/'+id);renderRunSummary(x);return x}catch(e){j('resultout','刷新失败：'+e.message);return null}}
async function pollRun(){for(let i=0;i<360;i++){await new Promise(resolve=>setTimeout(resolve,2000));const x=await refreshRun();if(!x||['completed','completed_with_warnings','failed','cancelled','interrupted'].includes(x.status))break}}
async function cancelRun(){const id=$('runid').value;if(!id)return;if(!confirm('确定停止该运行吗？已完成的 case 结果会保留。'))return;try{const x=await apiJson('/api/runs/'+id+'/cancel',{method:'POST'});$('progressOut').textContent='状态：'+(x.status||'未知')+'；运行已停止。';$('resultout').textContent=''}catch(e){j('resultout','停止失败：'+e.message)}}
function renderExportStatus(x){const status={not_started:'尚未导出',queued:'导出已排队',running:'正在后台生成 Excel',completed:'导出完成',failed:'导出失败'}[x.status]||x.status;$('exportOut').textContent=status+(x.snapshot==='running'?'：文件包含当前已完成进度。':'')+(x.error?'：'+x.error:'')}
async function pollExport(){const id=$('runid').value;if(!id)return;for(let i=0;i<120;i++){await new Promise(resolve=>setTimeout(resolve,1000));const x=await apiJson('/api/runs/'+id+'/exports');renderExportStatus(x);if(x.status==='completed'&&x.download){window.open(x.download,'_blank');break}if(['failed','not_started'].includes(x.status))break}}
async function exportRun(){const id=$('runid').value;if(!id)return;const button=$('exportButton');button.disabled=true;try{const x=await apiJson('/api/runs/'+id+'/exports',{method:'POST'});renderExportStatus(x);if(x.status==='completed'&&x.download){window.open(x.download,'_blank')}else{pollExport()}}catch(e){$('exportOut').textContent='导出启动失败：'+e.message}finally{button.disabled=false}}
safeInit(loadProfiles,'profiles');safeInit(loadSearchConfig,'search');safeInit(loadImports,'imports');toggleProfiles();
</script>
</body>
</html>"""
