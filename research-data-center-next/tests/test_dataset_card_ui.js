// Unit tests for hash routing and safe rendering, not a browser layout test.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, {hidden:false,innerHTML:'',textContent:'',value:'',
    addEventListener(){}, setAttribute(){}, querySelector(){return null;},
    replaceChildren(){this.innerHTML='';},focus(){},close(){this.open=false;}});
  return nodes.get(id);
}
const item = {id:'example',title:'<script>unsafe</script>',kind:'dataset',summary:'A short description',
  source:'feishu',category_id:'c',subcategory_id:'s',theme_id:'t',role:'数据资料',
  card:{metadata:{description:'Readable contents',languages:['中文'],modalities:['audio'],tasks:[]},
    preview:{available:false,reason:'No approved samples'},files:[],related_ids:[]}};
const context = {window:{}, document:{getElementById:node,querySelectorAll(){return [];},addEventListener(){}},
  location:{hash:'#datasets/example',origin:'http://localhost'}, URL, Blob, setTimeout,clearTimeout,setInterval,clearInterval,
  AbortController,Intl,console};
vm.createContext(context);
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../static/workspace.js'),'utf8'),context);
const view = context.window.createResearchWorkspace({api:async()=>({items:[item],themes:[{id:'t',label:'声音'}],categories:[{id:'c',label:'研究',children:[{id:'s',label:'语音'}]}],sources:[]}),openAsset(){}});
(async()=>{
  await view.show('data-platform','datasets/example',false);
  assert.match(node('dataset-detail').innerHTML,/Readable contents/);
  assert.match(node('dataset-detail').innerHTML,/&lt;script&gt;/);
  assert.equal(node('resource-library').hidden,true);
  context.location.hash='#datasets/example/preview';
  await view.show('data-platform','datasets/example/preview',false);
  assert.match(node('dataset-detail').innerHTML,/No approved samples/);
  item.card.preview = {available:true,rows:[{sample:'real-01',audio_file:'approved.wav',sample_rate_hz:4000}],schemas:[],note:'Actual file header'};
  await view.show('data-platform','datasets/example/preview',false);
  assert.match(node('dataset-detail').innerHTML,/<audio controls preload="metadata"/);
  assert.match(node('dataset-detail').innerHTML,/example\/preview\/approved.wav/);
  assert.match(node('dataset-detail').innerHTML,/4000/);
  item.card.storage_review = {checked_at:'2026-12-07',label:'原件已抽查',note:'核对 <范围>',
    locations:[{scope:'47',path:'/data/models/example'}]};
  for (const tab of ['card','files']) {
    context.location.hash='#datasets/example/'+tab;
    await view.show('data-platform','datasets/example/'+tab,false);
    assert.match(node('dataset-detail').innerHTML,/原件已抽查/);
    assert.match(node('dataset-detail').innerHTML,/核对 &lt;范围&gt;/);
    assert.match(node('dataset-detail').innerHTML,/47 {2}\/data\/models\/example/);
  }
  context.location.hash='#datasets/missing';
  await view.show('data-platform','datasets/missing',false);
  assert.match(node('dataset-detail').innerHTML,/未找到/);
  context.location.hash='#data-platform';
  await view.show('data-platform','data-platform',false);
  assert.equal(node('resource-library').hidden,false);
  assert.match(node('library-results').innerHTML,/#datasets\/example/);
  view.clear();
  assert.equal(node('dataset-detail').innerHTML,'');
  console.log('Dataset card routing, escaping, preview, navigation and logout checks passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
