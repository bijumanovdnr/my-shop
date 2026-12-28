"use strict";
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const assert = require("node:assert/strict");

// Small DOM harness exercising the actual profile renderer without network calls.
class Element {
  constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.dataset={};this.attributes={};this.events={};this.hidden=false;this.value="";}
  set textContent(v){this.value=String(v);this.children=[];}
  get textContent(){return this.value+this.children.map(c=>c.textContent).join(" ");}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.value="";this.children=nodes;}
  setAttribute(k,v){this.attributes[k]=String(v);}
  getAttribute(k){return this.attributes[k];}
  addEventListener(k,v){this.events[k]=v;}
  click(){this.events.click?.();this.onclick?.({preventDefault(){}});}
  scrollIntoView(){this.scrolled=true;}
}
test("profile metrics and bonus links work with server data",()=>{
  const src=fs.readFileSync(path.join(__dirname,"web/app.js"),"utf8");
  const profile=src.slice(src.indexOf("const statusText="),src.indexOf("let opening=false;"));
  const helpers=src.slice(src.indexOf("const money ="),src.indexOf("function persist()"));
  const root=new Element("div"), links=[];
  const data={user:{name:"Test",username:"test",id:"4"},summary:{total:3,active:1,delivered:1},coin_balance:500,coin_summary:{earned:2500,used:2000},orders:[
    {id:"1",title:"ACTIVE",price:250000,quantity:1,size:"M",color:"Qora",status:"yangi",payment:"pending"},
    {id:"2",title:"DELIVERED",price:250000,quantity:1,size:"M",color:"Qora",status:"yetkazildi",payment:"paid"},
    {id:"3",title:"CANCELLED",price:250000,quantity:1,size:"M",color:"Qora",status:"bekor",payment:"pending"}
  ]};
  const context=vm.createContext({by:()=>root,doc:{createElement:t=>new Element(t)},data,config:{bot:"TestBot"},tg:{initData:"test",openTelegramLink:v=>links.push(v)},favorites:new Set(),cart:[]});
  vm.runInContext(helpers+profile+"\nrenderProfile(data);",context);
  const metrics=root.children[1].children, section=root.children[3], [title,tabs,list,coin]=section.children;
  assert.equal(metrics.length,3);
  for(const button of metrics){assert.equal(button.tagName,"BUTTON");assert.equal(button.getAttribute("aria-controls"),"profile-detail");}
  assert.equal(metrics[1].getAttribute("aria-pressed"),"true");
  assert.match(list.textContent,/ACTIVE/);assert.doesNotMatch(list.textContent,/DELIVERED|CANCELLED/);
  metrics[0].click();assert.equal(metrics[0].getAttribute("aria-pressed"),"true");assert.match(list.textContent,/ACTIVE.*DELIVERED.*CANCELLED/);assert.ok(section.scrolled);
  tabs.children[2].click();assert.doesNotMatch(list.textContent,/ACTIVE/);assert.match(list.textContent,/DELIVERED.*CANCELLED/);
  metrics[1].click();assert.match(list.textContent,/ACTIVE/);assert.doesNotMatch(list.textContent,/DELIVERED|CANCELLED/);
  metrics[2].click();assert.equal(title.textContent,"DON COIN");assert.equal(coin.hidden,false);assert.equal(list.hidden,true);assert.equal(tabs.hidden,true);
  assert.match(coin.textContent,/500 DON COIN/);assert.match(coin.textContent,/2 500 DON COIN/);assert.match(coin.textContent,/2 000 DON COIN/);
  coin.children.find(c=>c.textContent==="Bonus ishlatish").click();
  coin.children.find(c=>c.textContent==="Botda bonuslarim").click();
  assert.deepEqual(links,["https://t.me/TestBot?start=orders","https://t.me/TestBot?start=bonus"]);
  data.coin_balance=0;
  vm.runInContext("renderProfile(data);",context);
  const refreshed=root.children[3].children[3];
  assert.equal(refreshed.hidden,false);
  assert.match(refreshed.textContent,/0 DON COIN/);
  assert.ok(!refreshed.children.some(c=>c.textContent==="Bonus ishlatish"));
  root.children[1].children[0].click();
  assert.equal(refreshed.hidden,true);
});
