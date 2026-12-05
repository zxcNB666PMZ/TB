const {chromium}=require('playwright');
const path=require('path');const fs=require('fs');const {pathToFileURL}=require('url');
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});try{
const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
await page.goto(pathToFileURL(path.join(__dirname,'index.html')).href);await page.waitForTimeout(900);
await page.locator('.statusbar').scrollIntoViewIfNeeded();await page.waitForTimeout(900);
await page.locator('#sound').click();await page.waitForFunction(()=>document.querySelector('#sound').getAttribute('aria-pressed')==='true');
await page.locator('#sound').click();if(await page.locator('#sound').getAttribute('aria-pressed')!=='false')throw Error('Music pause failed');
await page.locator('#sfx').click();if(await page.locator('#sfx').getAttribute('aria-pressed')!=='false')throw Error('SFX toggle failed');
if(!await page.locator('.click-bloom').count())throw Error('Missing click effect');
await page.reload();if(await page.locator('#sfx').getAttribute('aria-pressed')!=='false')throw Error('SFX setting did not persist');
await page.emulateMedia({reducedMotion:'reduce'});await page.locator('#sfx').click();await page.waitForTimeout(850);await page.locator('#sfx').click();if(await page.locator('.click-bloom').count())throw Error('Reduced motion effect present');
const wav=fs.readFileSync(path.join(__dirname,'cloud-letter.wav'));if(wav.toString('ascii',0,4)!=='RIFF'||wav.readUInt32LE(40)!==wav.length-44)throw Error('Invalid WAV');
let energy=0;for(let i=44;i<wav.length;i+=2)energy+=Math.abs(wav.readInt16LE(i));if(energy===0)throw Error('Silent audio');
if(errors.length)throw Error(errors.join('\n'));console.log('PASS: music play/pause, WAV content, click effect, persisted SFX toggle, reduced motion; no page errors.');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});
