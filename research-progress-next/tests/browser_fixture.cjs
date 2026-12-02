// Serve the scripts/styles actually loaded by the progress page in its isolated browser tests.
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.resolve(__dirname, '../web/index.html'), 'utf8');
const assets = new Map([...html.matchAll(/(?:href|src)="assets\/([\w.-]+)"/g)]
  .map(([, name]) => ['/progress/assets/' + name, name]));

const browserOptions = {headless: true, executablePath: process.env.RESEARCH_BROWSER_EXECUTABLE};
const framework = {
  state:'ready', revision:'synthetic-framework', observed_at:'2026-11-14', view_name:'测试分类',
  levels:[{id:'first',label:'第一层',projects:[{id:'voice',name:'声音基础研究',stage:'1-探索与提交',
    section:'声音', members:['甲同学'],products:[],result:'已登记的项目进展',purpose:'研究声音',limit:'',next:''}]}],
  sections:[{id:'sound',label:'声音'}],project_count:1,
};
function teamFixture(pathname) {
  if (pathname === '/progress/api/team/framework') return framework;
  if (pathname === '/progress/api/notebooks/observed') return {items:[],total:0};
  if (pathname === '/progress/api/team-inventory') return {filename:'测试.xlsx',sheets:[],candidates:[],projects:{},materials:{}};
  if (pathname === '/progress/api/team/project-cards') return {mode:'generated',projects:[
    {id:'voice',name:'声音基础研究',stage:'1-探索与提交',section:'声音',level:'第一层',overview:'研究声音',members:['甲同学']}]};
}
module.exports = {assets, browserOptions, teamFixture};
