// Run with node --test tests/test_import.js. No network, filesystem writes or credentials.
const test = require('node:test')
const assert = require('node:assert/strict')
const runImport = require('../skills/notion-archive-import/scripts/import.js')
const cfg = {mode:'plan', batch:'SAMPLE-01', scripts:'scripts', work:'work',
             dataSource:'collection://abc', allView:'view://def'}
const snapshot = {
  policy:'external-originals-v2', batch:cfg.batch, total:1, summary:{warnings:[]},
  posts:[{id:'Example'}], rows:[{id:'IG-Example-01',order:101,files:[],state:{}}]
}
const schema = Object.fromEntries(Object.entries({
  画面:'title',编号:'text',帖子:'text',文件:'text',顺序:'number',原帖:'url',
  发布日期:'date',配文:'text',图片:'file',批次:'select',分析状态:'select',类型:'select'
}).map(([name,type])=>[name,{type}]))
function mock(results) {
  return {
    exec_command: async ({cmd})=>{
      assert.match(cmd,/ snapshot /)
      return {exit_code:0,output:JSON.stringify(snapshot)}
    },
    mcp__codex_apps__notion_fetch: async ({id})=>({structuredContent:{
      text:id===cfg.dataSource
        ? '<data-source-state>'+JSON.stringify({schema})+'</data-source-state>'
        : '<view id="test">'+JSON.stringify({dataSourceUrl:cfg.dataSource})+'</view>'
    }}),
    mcp__codex_apps__notion_query_data_sources: async ()=>({structuredContent:{results,has_more:false}})
  }
}
test('plan distinguishes new IDs from conflicts without writing',async ()=>{
  assert.equal((await runImport(cfg,mock([]))).new,1)
  const result=await runImport(cfg,mock([{编号:'IG-Example-01',批次:'ANOTHER-02',顺序:101}]))
  assert.deepEqual(result.crossBatch,['IG-Example-01'])
})
test('unverified Notion destination stops before uploads',async ()=>{
  await assert.rejects(runImport({...cfg,mode:'import'},mock([])),/verify private Notion/)
})
