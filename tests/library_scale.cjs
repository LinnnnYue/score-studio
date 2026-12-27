const puppeteer=require('../src-tauri/resources/ccmz-engine/node_modules/puppeteer-core');
const path=require('node:path');
const http=require('node:http'),fs=require('node:fs'),assert=require('node:assert/strict');
const items = Array.from({length: 888}, (_,i) => ({rel: (i%2?'弦乐/':'钢琴/')+'练习 '+(i+1)+'.pdf', name:'练习 '+(i+1)+'.pdf', title:'春日练习 '+(i+1), artist:'林', album:'春天', pages:2, size:240522,key:i+1}));
const server = http.createServer((req,res)=>{
 const file = new URL(req.url,'http://127.0.0.1').pathname.slice(1)||'index.html';
 if(file.startsWith('api/'))return res.end(JSON.stringify(file==='api/library_meta'?items:{}));
 if(!(file==='index.html'||/^assets\/[\w.-]+$/.test(file))||!fs.existsSync('dist/'+file)){res.writeHead(404);return res.end();}
 res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html; charset=utf-8');
 res.end(fs.readFileSync('dist/'+file));
});
server.listen(0,'127.0.0.1',async()=>{
 let browser;
 try {
 browser=await puppeteer.launch({executablePath:[process.env['ProgramFiles(x86)'],process.env.ProgramFiles,process.env.LOCALAPPDATA]
     .filter(Boolean).map(d=>path.join(d,'Microsoft/Edge/Application/msedge.exe')).find(fs.existsSync),headless:true,args:['--no-first-run','--disable-extensions']});
 const p=await browser.newPage();
 const errors=[];
 p.on('pageerror',e=>errors.push(String(e)));
 await p.evaluateOnNewDocument(()=>{
   localStorage.setItem('scorestudio.dir','C:/演奏');
   window.open=()=>({});
 });
 await p.setViewport({width:1020,height:680});
 await p.goto('http://127.0.0.1:'+server.address().port+'/');
 await p.click('[data-view="library"]');
 await p.waitForSelector('.lib-pin');
 const tick=()=>p.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done()))));
 for(const factor of [1,1.25,1.5,1.75,2]){
   const width=Math.min(1020,Math.floor(1366/factor)),height=Math.min(680,Math.floor(768/factor)-40);
   await p.setViewport({width,height,deviceScaleFactor:factor});
   await tick();
   const layout=()=>p.evaluate(()=>{
     const box=id=>document.querySelector(id).getBoundingClientRect();
     const grid=document.querySelector('#libGrid');
     const buttons=Array.from(document.querySelectorAll('.lib-views button:not([hidden]),#libSearch,.card:first-child .lib-pin'));
     return {
       dpi:devicePixelRatio, overflow:grid.scrollWidth-grid.clientWidth,
       height:grid.clientHeight, columns:getComputedStyle(grid).gridTemplateColumns.split(' ').length,
       cover:box('.cover-wrap').width, hit:buttons.every(b=>{
         const r=b.getBoundingClientRect();
         return r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight &&
           b.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
       })
     };
   });
   const sizes=[];
   for(let i=0;i<3;i++){
     await p.$eval('#libGrid',g=>g.scrollTop=0);
     await tick();
     const info=await layout();
     console.log(width,height,info);
     assert.equal(info.dpi,factor);
     assert.ok(info.overflow<=1 && info.height>=150 && info.columns>=2 && info.hit);
     sizes.push(info.cover);
     if(process.env.SCORE_QA_SHOTS && i===0)await p.screenshot({path:'_verify/scale'+factor+'.png'});
     await p.click('#libDensity');
     await tick();
   }
   assert.ok(sizes[1]>=sizes[0] && sizes[2]<=sizes[0]);
   await p.click('#libSearch');
   await p.keyboard.sendCharacter('林 弦乐');
   await p.waitForFunction(()=>document.querySelectorAll('.card').length===444);
   await p.keyboard.press('Enter');
   await p.keyboard.press('ArrowRight');
   assert.equal(await p.evaluate(()=>document.activeElement.closest('.card')?.dataset.name),'弦乐/练习 4.pdf');
   await p.click('#libSearch');
   await p.keyboard.press('Escape');
   await p.waitForFunction(()=>document.querySelectorAll('.card').length===888);
   await p.$eval('#libGrid',g=>g.scrollTop=g.scrollHeight);
   await tick();
   assert.ok(await p.evaluate(()=>{
     const last=document.querySelector('.card:last-child .meta-row').getBoundingClientRect();
     const grid=document.querySelector('#libGrid').getBoundingClientRect();
     return last.bottom<=grid.bottom+1 && last.top>=grid.top;
   }));
 }
 // Keep a score in the middle of the library focused while changing screen geometry.
 await p.evaluate(()=>{
   const card = document.querySelectorAll('.card')[434];
   card.scrollIntoView({block:'center'});
   card.querySelector('.lib-open').focus({preventScroll:true});
 });
 await tick();
 for (const [width,height,deviceScaleFactor] of [
   [1512,870,1], [620,340,2], [910,610,1.25], [763,461,1.75], [1140,724,1.5], [1020,680,1]
 ]) {
   await p.setViewport({width,height,deviceScaleFactor});
   await tick();
   const result=await p.evaluate(()=>{
     const grid = document.querySelector('#libGrid');
     const box = grid.getBoundingClientRect();
     const card = document.activeElement.closest('.card');
     const control = document.querySelector('#libDensity').getBoundingClientRect();
     return {name:card?.dataset.name, visible:!!card &&
       card.getBoundingClientRect().top<box.bottom && card.getBoundingClientRect().bottom>box.top,
       widthOK:grid.scrollWidth<=grid.clientWidth+1, controls:control.right<=innerWidth};
   });
   assert.equal(result.name, '钢琴/练习 435.pdf');
   assert.ok(result.visible && result.widthOK && result.controls, JSON.stringify(result));
 }
 console.log('PASS focused score across 6 display transitions');
 assert.deepEqual(errors,[]);
 console.log('PASS 888 records, 5 scale factors, 3 cover sizes');
 } catch(e){console.error(e);process.exitCode=1} finally{await browser?.close();server.close();}
});
