const assert = require("node:assert/strict");
const {chromium} = require("playwright");
const {spawn} = require("node:child_process");
const {once} = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const tmp = process.env.DONWEAR_TEST_SCREEN_DIR;
const proc = spawn(process.env.PYTHON || "python", ["-u", "preview.py", "--no-browser"], {cwd: __dirname, stdio: ["ignore","pipe","inherit"]});
let result;
(async () => {
  const [buffer] = await once(proc.stdout, "data");
  const url = String(buffer).trim();
  const defaults = {headless:true,args:["--no-sandbox"]};
  if (process.env.CHROMIUM_BIN) defaults.executablePath = process.env.CHROMIUM_BIN;
  const browser = await chromium.launch(defaults);
  try {
    for (const viewport of [{width:390,height:844},{width:1440,height:960}]) {
      const context = await browser.newContext({viewport});
      const page = await context.newPage();
      const errors=[];
      page.on("pageerror",e=>errors.push(e.message));
      await page.route("https://telegram.org/**",route=>route.abort());
      await page.route("**/api/catalog",async route=>{
        const response=await route.fetch();
        const body=await response.json();body.bot="DonWearTestBot";body.demo=false;
        await route.fulfill({response,json:body});
      });
      await page.goto(url,{waitUntil:"domcontentloaded"});
      await page.getByText("4 ta mahsulot").waitFor();
      assert.equal(await page.locator(".card").count(),4);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),true);
      if(tmp){fs.mkdirSync(tmp,{recursive:true});await page.screenshot({path:path.join(tmp,"catalog-"+viewport.width+".png"),fullPage:true});}
      await page.getByRole("button",{name:"Ustki kiyim",exact:true}).click();
      await page.getByText("1 ta mahsulot", {exact:true}).waitFor();
      assert.equal(await page.locator(".card").count(),1);
      await page.getByRole("searchbox").fill("Qumrang");
      await page.getByText("Bu qidiruvda mahsulot topilmadi.").waitFor();
      await page.getByRole("button",{name:"Barchasi",exact:true}).click();
      await page.getByText("1 ta mahsulot", {exact:true}).waitFor();
      assert.match(await page.locator(".card h3").textContent(),/shim/);
      await page.locator(".favorite").click();
      await page.reload({waitUntil:"domcontentloaded"});
      await page.getByText("4 ta mahsulot").waitFor();
      await page.locator("#fav-open").click();
      assert.match(await page.locator("#favorites").textContent(),/keng shim/);
      await page.locator("#favorites").getByText("Tanlash",{exact:true}).click();
      await page.selectOption("#size","1");
      await page.selectOption("#color","0");
      await page.locator("#add").click();
      await page.reload({waitUntil:"domcontentloaded"});
      await page.getByText("4 ta mahsulot").waitFor();
      await page.locator("#cart-open").click();
      await page.getByRole("button",{name:"Soni oshirish"}).click();
      assert.match(await page.locator("#price-total").textContent(),/390\s000/);
      assert.equal(await page.locator("#checkout").getAttribute("href"),"https://t.me/DonWearTestBot?start=w1_2-1-0-2");
      assert.deepEqual(errors,[]);
      await context.close();
      console.log("Passed responsive catalogue, composed search, persisted favorites and cart, Telegram link:", viewport.width);
    }
  } finally {
    await browser.close();
  }
})().catch(e=>{result=e;console.error(e);process.exitCode=1;}).finally(()=>proc.kill());
