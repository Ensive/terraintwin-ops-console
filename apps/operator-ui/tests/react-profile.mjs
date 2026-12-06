import {chromium,expect} from '@playwright/test'
import {writeFile} from 'node:fs/promises'
const base=process.env.DEMO_URL||'http://127.0.0.1:4173'
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage({viewport:{width:1440,height:960}})
  const http=page.request
  await http.post(base+'/api/session',{data:{role:'operator'}})
  const mission=await(await http.post(base+'/api/missions',{data:{name:'React profiling run'}})).json()
  const run=await(await http.post(base+'/api/missions/'+mission.id+'/runs',{data:{}})).json()
  await page.goto(base+'/missions/'+mission.id+'?profile=1')
  await page.getByRole('button',{name:'Start simulation',exact:true}).click()
  await page.getByRole('button',{name:'Hold simulation',exact:true}).waitFor()
  await page.getByRole('button',{name:'Split',exact:true}).click()
  await page.locator('.terrain-scene canvas').waitFor()
  await page.waitForTimeout(1000)
  await page.evaluate(()=>window.__terrainProfile.commits.length=0)
  for(let i=0;i<20;i++){await page.locator('.asset-card').nth(i%2).click();await page.waitForTimeout(150)}
  const data=await page.evaluate(()=>window.__terrainProfile.commits.slice())
  expect(data.length).toBeGreaterThan(0)
  data.sort((a,b)=>a-b)
  const result={browser:browser.version(),run:run.id,mode:'Vite development, StrictMode, React Profiler, headless split view, 20 selections',samples:data.length,
    p95ActualDurationMs:data[Math.floor(data.length*.95)],durationsMs:data}
  await writeFile('../../docs/evidence/react-profiler.json',JSON.stringify(result,null,2))
  await page.getByRole('button',{name:'Abort',exact:true}).click()
  await page.getByRole('button',{name:'Confirm abort',exact:true}).click()
  await page.getByRole('button',{name:'New run',exact:true}).waitFor()
  console.log(result.samples,result.p95ActualDurationMs)
}finally{await browser.close()}
