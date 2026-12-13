const {chromium}=require('playwright'),fs=require('fs'), assert=require('node:assert');
// Из корня проекта: node tests/check_workspace.cjs [папка для снимков]
// Нужны Playwright, Microsoft Edge и виртуальное окружение проекта.
const {execFileSync} = require('node:child_process');
const [schema, recipes] = JSON.parse(execFileSync('.venv/Scripts/python.exe', ['-X', 'utf8', '-c',
  'from klod import gen, gensolutions; import json; print(json.dumps([gen.schema(), gensolutions.catalog()]))'
]));
// Только локальная разметка и демо. Запросы к моделям и агенту не отправляются.
schema.comfy_installed = true;
for (const model of schema.engines) model.available = model.id === 'ideogram';
const folder = process.argv[2];
if (folder) fs.mkdirSync(folder, {recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try {
 const p=await browser.newPage({viewport:{width:1366,height:800}});
 p.setDefaultTimeout(2500);
 const errors=[];
 p.on('pageerror',e=>{errors.push(e.message);console.error(e)});
 await p.route('**/*',r=>{
  const u=new URL(r.request().url()),path=u.pathname;
  if(path.startsWith('/api/'))return r.fulfill({json:({
   '/api/gen/x/civitai/works':{items:['action-421.png','urban-421.png','ideogram-cat.jpg'].map((name,i)=>({
     id:i+1,username:'Demo',thumb:'/demo/'+name,url:'/demo/'+name,type:'image',has_prompt:i!==2,
     spec:{kind:'t2i',prompt:i===1?'anime':'photo',engine:i===0?'ideogram':null,
       civitai:{id:i+1,base:'SDXL',engine:i===0?'ideogram':null,lora:i===1}}
   }))},
   '/api/state':{model:'Qwen3-14B',features:{image:true},custom_models:[{name:'Qwen3-4B',path:'test.gguf'}]},'/api/model':{ok:true,mode:'custom:Qwen3-4B',msg:'ok'},'/api/sessions':[{name:'Мастерская',active:true,sessions:[{id:'one',title:'Приложение для заметок'},{id:'two',title:'Палитра для сайта'}]}],
   '/api/gen/x/models/catalog':{hw:{ram:16,vram:8},disk_free:10737418240,dir:'models',groups:[
    {id:'qwen3_4b',kind:'llm',name:'Qwen3-4B',style:'Агент',what:'Тестовая модель',license:[],items:[],installed:true,need:0,fit:{level:'ok',text:'потянет'},caps:[]},
    {id:'voice',kind:'feature',name:'Голосовой ввод',style:'Функция',what:'Тестовый компонент',license:[],items:[
     {key:'addon:one',rel:'one',file:'one.gguf',kind:'file',size:2048,installed:false,dl:{state:'downloading',got:1024,total:2048,pct:50,speed:1048576}},
     {key:'addon:two',rel:'two',file:'two.gguf',kind:'file',size:2048,installed:false,dl:{state:'queued',got:0,total:2048}}
    ],installed:false,need:0,fit:{level:'ok',text:'потянет'},caps:[]}
   ]},
   '/api/gen/x/shoot/list':{projects:[]},'/api/gen/upload':{ok:true,url:'/demo/ideogram-cat.jpg',name:'Кот.jpg',path:'test.jpg'},'/api/gen/gallery':[], '/api/projects':[], '/api/gen/schema':schema,'/api/gen/x/ready/solutions':recipes
  })[path]||{list:[],items:[],files:[]}});
  const fp=path==='/'?'web/index.html':'web'+path;
  return fs.existsSync(fp)?r.fulfill({path:fp}):r.abort();
 });
 await p.goto('http://localhost/');
 await p.waitForSelector('.proj-row');
 const shot=async n=>folder && p.screenshot({path:folder+'/'+n+'.png'});
 const click=async s=>p.locator(s).click();
 await shot('agent');
 await click('.starters button:first-child');
 assert(await p.locator('#input').inputValue());
 await click('#nav-toggle');assert(!await p.isVisible('#sidebar'));await click('#nav-toggle');
 await click('#model-tag');await click('#mm-download');
 await p.waitForSelector('.gx-model-card');
 assert.equal(await p.locator('.gx-model-card').count(),1);
 await p.getByRole('button',{name:'Функции',exact:true}).click();
 const voiceCard=p.locator('.gx-model-card').filter({hasText:'Голосовой ввод'});
 await voiceCard.waitFor();
 await voiceCard.locator('summary').click();
 assert.match(await voiceCard.innerText(),/50% · 1\.0 МБ\/с/);
 assert.match(await voiceCard.innerText(),/В очереди/);
 assert(!/undefined|downloading|queued/.test(await voiceCard.innerText()));
 await p.getByRole('button',{name:'Агент',exact:true}).last().click();
 await p.getByRole('button',{name:'✓ Выбрать в агенте',exact:true}).click();
 await p.waitForFunction(()=>document.querySelector('#model-tag').textContent.includes('Qwen3-4B'));
 await click('[data-mode=gen]');
 await p.waitForSelector('.sol-cards button');
 await p.waitForSelector('.example-image');
 await p.waitForFunction(()=>document.querySelector('.example-image').naturalWidth>0);
 await shot('studio');
 await click('.example-bar button:first-of-type');
 assert(await p.locator('.example-image').getAttribute('src')==='/demo/ideogram-cat.jpg');
 const [chooser]=await Promise.all([p.waitForEvent('filechooser'),click('.gen-actions .chip')]);
 await chooser.setFiles('web/demo/ideogram-cat.jpg');
 await p.waitForSelector('.thumb .x');
 assert((await p.innerText('.r-foot')).includes('Кот.jpg'));
 await click('.thumb .x');
 await p.waitForSelector('.example-bar');
 await click('.sol-cards button:last-child');
 assert((await p.locator('.example-image').getAttribute('src')).includes('urban'));
 await click('#preview-toggle');assert(!await p.isVisible('#gen-form')); await click('#preview-toggle');
 for(const tab of ['Шаблоны','По описанию','Коллаж','Видео','Редактор фото','Съёмка','Готовые решения']){
 await click('.gen-tab[title="'+tab+'"]');
 assert.equal(await p.innerText('#studio-title'),tab);
 assert(!/Cannot read|is not defined/.test(await p.innerText('#gen-form')));
 if(tab==='Редактор фото') assert(await p.isDisabled('#edit-undo'));
 if(tab==='Шаблоны'){
   const cards=p.locator('.gx-cv-works article');
   await cards.first().waitFor();
   assert.equal(await cards.count(),3);
   assert.equal(await p.locator('a[href*="syntx"]').count(),0);
   await cards.first().hover();
   assert(await cards.first().locator('.btn-gen').isVisible());
   await shot('trends');
   await p.getByText('С промптом',{exact:true}).click();
   assert.equal(await cards.count(),2);
   await p.getByText('Аниме и мультфильмы',{exact:true}).click();
   assert.equal(await cards.count(),1);
   await cards.first().locator('.gx-template-preview').click();
   await p.locator('.gx-cv-detail-media').waitFor();
   await p.keyboard.press('Escape');
 }
 if(tab==='Съёмка') await p.waitForSelector('.sh-block');
 console.log('OK',tab);
 }
 // Проверяем фактический запрос и повтор без запуска модели.
 const runs=[];
 const capture=r=>{runs.push(r.request().postDataJSON());return r.fulfill({json:{ok:false,msg:"Тест"}})};
 await p.route('**/api/gen/run',capture);
 const topic=id=>click('[data-topic="'+id+'"]');
 const detail=id=>p.locator('[data-detail="'+id+'"]');
 const group=name=>p.locator('.topic-panel summary').filter({hasText:name}).click();
 const submit=async()=>{
   const response=p.waitForResponse('**/api/gen/run');
   await click('#gen-form .gen-actions .btn-gen');
   await response;
   await p.waitForFunction(()=>Gen.S.formError==="Тест");
   return runs.at(-1);
 };
 await click('.gen-tab[title="Шаблоны"]');
 await p.getByText('Моя модель без LoRA',{exact:true}).click();
 const cvCards=p.locator('.gx-cv-works article');
 assert.equal(await cvCards.count(),1);
 await p.getByText('Все',{exact:true}).first().click();
 await p.evaluate(()=>Object.assign(Gen.S,{seed:"42",steps:"33",cfg:"8",count:3,magic:true,negative:"old"}));
 await cvCards.nth(1).hover();
 await cvCards.nth(1).locator('.btn-gen').click();
 assert.match(await p.innerText('#cv-applied'),/LoRA автора не подключены/);
 const imported=await submit();
 assert.deepEqual([imported.prompt,imported.seed,imported.steps,imported.cfg,imported.magic,imported.count,imported.negative],
                  ['anime',null,12,null,false,1,'']);
 assert.equal(imported.civitai.id,2);
 await click('#cv-applied button');
 runs.length=0;
 await click('.gen-tab[title="По описанию"]');
 assert.equal(await p.locator('[data-topic=hentai]').count(),0);
 for(const id of ['people','animals','anime','poster','placard','landscape']){
   await topic(id);
   assert(await p.locator('[data-detail]').count()>=10);
 }
 await topic('people');
 await detail('origin').selectOption({label:'Южная Азия'});
 await group('Поза и эмоции');
 await detail('pose').selectOption({label:'В шаге'});
 const area=p.locator('#gb-prompt textarea');
 await area.fill('На мосту');
 const portrait=await submit();
 assert.match(portrait.prompt,/На мосту.*South Asian, walking/s);
 await p.evaluate(s=>Gen.applySpec(s),portrait);
 assert.equal(await area.inputValue(),'На мосту');
 assert.equal(await detail('pose').inputValue(),'walking');
 assert.equal(await p.locator('.topic-preview').textContent(),portrait.prompt);
 await topic('poster');
 await group('Макет и надписи');
 await detail('title').fill('Лето <2026>');
 assert.match(await p.locator('.topic-preview').textContent(),/headline "Лето <2026>"/);
 await click('.topic-row button');
 assert.equal(await detail('title').inputValue(),'');
 await topic('');
 assert.equal((await submit()).prompt,'На мосту');
 p.once('dialog',d=>d.accept());
 await click('#gen-adult-global label');
 await topic('hentai');
 assert.match(await p.locator('.topic-preview').textContent(),/fictional adults/);
 await click('#gen-adult-global label');
 assert.equal(await p.locator('[data-topic=hentai]').count(),0);
 await area.fill('');
 await click('.gen-tab[title="Редактор фото"]');
 await click('.pd-tabs button:last-child');
 await topic('people');
 await group('Одежда');
 await detail('outfit').selectOption({label:'Пальто'});
 await click('#gen-form .gen-actions .btn-gen');
 assert.match(await p.innerText('#gen-form'),/Выдели место/);
 assert.equal(runs.length,2);
 await topic('animals');
 await detail('species').selectOption({label:'Лиса'});
 const animal=await submit();
 assert.match(animal.prompt,/Transform.*animal portrait, fox/);
 assert(!animal.maskRequired);
 await topic('');
 await click('.gen-tab[title="Готовые решения"]');
 const sceneDetails=p.locator('#sol-options textarea');
 await click('.sol-cards button:last-child');
 await sceneDetails.fill('Лишняя деталь аниме');
 await click('.sol-cards button:first-child');
 await click('#gen-form button:text("Взять кота")');
 await p.waitForSelector('.thumb .x');
 const cleanScene=await submit();
 assert.equal(cleanScene.solution.id,'action');
 assert.equal(cleanScene.description,'');
 assert.deepEqual(cleanScene.photos,['test.jpg']);
 await sceneDetails.fill('Красный автомобиль');
 assert.equal((await submit()).description,'Красный автомобиль');
 await sceneDetails.fill('');
 await click('.thumb .x');
 await p.unroute('**/api/gen/run',capture);
 console.log('OK темы, параметры, повтор, маска и 18+');
 // Наставник работает поверх реальных форм, без генерации и чтения личных фото.
 const learn = name=>p.locator('.tut-lesson').filter({hasText:name}).click();
 const next = ()=>click('.tut-btns .btn-gen');
 const action = label=>p.locator('#gen-form button').filter({hasText:label}).first().click();
 await click('#studio-learn');
 const lessonCount=await p.locator('.tut-lesson').count();
 assert(lessonCount>=14);
 await shot('lessons');
 await learn('Готовые решения');await click('.sol-cards button:first-child');
 await next(); await next();
 await p.waitForSelector('.tut-tip');
 await action('Взять кота');
 await p.waitForSelector('.thumb .x');
 await next();
 await p.waitForSelector('#sol-options.tut-focus');
 await click('#sol-options .chips:first-of-type button:last-child');
 await p.waitForSelector('#sol-options.tut-focus');
 await next(); await next();
 await p.waitForSelector('.tut-step:text("Шаг 5")');
 const file={path:'cat.jpg',url:'/demo/ideogram-cat.jpg',name:'cat.jpg'};
 const work={id:'one',kind:'edit',state:'done',files:[file],title:'Кот',...file};
 await p.route('**/api/gen/run',r=>r.fulfill({json:{ok:true,id:work.id}}));
 let polls=0;
 await p.route('**/api/gen/job?*',r=>r.fulfill({json:polls++ ? work : {...work,state:'running',files:[]}}));
 await p.route('**/api/gen/gallery',r=>r.fulfill({json:[work]}));
 await action('Создать кадр');
 await p.waitForSelector('.tut-btns .btn-gen:disabled');
 await p.waitForSelector('.tut-btns .btn-gen:enabled');
 await next();await next();
 await learn('Готовые решения');
 for(let i=0;i<4;i++)await next();
 await next();await p.waitForSelector('.tut-tip');
 await click('.tut-head .tut-link');
 await learn('Мои работы');await click('.gg-item');await next();await next();
 await learn('Сохранение и обмен');
 assert(await p.isVisible('.thumb .x'));
 let saved=[];
 await p.route('**/api/gen/x/prompts/save',r=>{
   saved.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}});
 });
 await p.route('**/api/gen/x/prompts/list*',r=>r.fulfill({json:{list:saved}}));
 await p.route('**/api/gen/x/ready/export',r=>r.fulfill({json:{parameters:r.request().postDataJSON()}}));
 await p.route('**/api/gen/x/ready/import',r=>r.fulfill({json:r.request().postDataJSON()}));
 p.once('dialog',d=>d.accept('Мой пример'));
 await action('Сохранить вариант');
 await p.waitForSelector('#sol-example button:text("Мой пример")');
 await next();
 const [download]=await Promise.all([p.waitForEvent('download'),action('Экспорт JSON')]);
 await next();
 await p.locator('#sol-example input[type=file]').setInputFiles({name:'demo.json',mimeType:'application/json',buffer:fs.readFileSync(await download.path())});
 await p.waitForSelector('.thumb .x',{state:'detached'});
 await next();
 const project={id:'demo',folder:'demo',state:'ready',items:[{name:'cat.jpg',detail:2,highlights:0,mark:'keep',color:{},spots:[],group:1}]};
 await p.route('**/api/gen/x/shoot/scan',r=>r.fulfill({json:project}));
 await p.route('**/api/gen/x/shoot/edit',r=>{
   project.items[0].spots=r.request().postDataJSON().spots||[];
   return r.fulfill({json:project});
 });
 await p.route('**/api/gen/x/shoot/export',r=>r.fulfill({json:{...project,report:'report.csv',exported:1,revision:1}}));
 await p.route('**/api/gen/x/shoot/*?*',r=>r.fulfill({path:'web/demo/ideogram-cat.jpg'}));
 await learn('Отбор съёмки');
 await next();await p.waitForSelector('.tut-tip');
 await action('Разобрать съёмку');
 await p.waitForSelector('#sh-color');
 await next(); await click('#gen-result button:text("Сетка")'); await next();
 await click('.sh-item');await click('#gen-result button:text("2×")');await next();await next();
 await learn('Цвет и локальный свет');await next();
 await action('Показать провалы');await next();await action('Локальный свет');
 await p.waitForFunction(()=>document.querySelector('#sh-stage img')?.naturalWidth);
 await click('#sh-stage');
 await p.waitForSelector('#sh-color button:text("свет · 1")');
 await next();await action('Копировать');await next();
 await learn('Экспорт съёмки');await next();
 await action('Проба до 3');await p.waitForSelector('#sh-export button:text("report.csv")');await next();await next();
 await learn('Пакетный режим');await action('Пакетный режим');await next();
 await p.waitForSelector('#gx-batch-source.tut-focus');
 await click('.tut-head .tut-link');
 await learn('Как писать промпт');
 const practice=p.locator('#practice-draft'), answer=practice.locator('textarea');
 const beforePractice=await p.evaluate(()=>Gen.S.prompt);
 await next();await answer.fill('Красивый кот');await next();
 assert.match(await p.innerText('.tut-tip'),/примету/);
 await answer.fill('Полосатый кот');await next();
 await answer.fill('дремлет у окна');await next();
 await answer.fill('свет справа');await next();
 const cat='Полосатый кот, дремлет у окна, свет справа';
 assert.equal(await practice.locator('output').innerText(),cat);
 await click('.tut-btns button:text("Назад")');
 assert.equal(await answer.inputValue(),'свет справа');await next();
 const generateSample=async prompt=>{
   const request=p.waitForRequest('**/api/gen/run');
   await practice.locator('.btn-gen').click();
   const data=(await request).postDataJSON();
   assert.equal(data.prompt,prompt);assert.equal(data.seed,421);
   assert(!data.topic && !data.magic && data.count===1);
   await practice.locator('.practice-result').waitFor();
 };
 await generateSample(cat);await next();
 await practice.locator('.chip').first().click();await next();
 assert.match(await p.innerText('.tut-tip'),/время суток/);
 await practice.locator('.chip').nth(1).click();await next();
 await answer.fill('Ночь и полдень на городской улице');await next();
 assert.match(await p.innerText('.tut-tip'),/разный свет/);
 await practice.locator('.chip').click();await next();
 assert.match(await p.innerText('.tut-tip'),/своим/);
 const city='Синий велосипед на пустой улице, в лужах отражаются фонари';
 await answer.fill(city);await next();await generateSample(city);await next();
 assert.deepEqual(await practice.locator('output').allTextContents(),[cat,city]);
 assert.equal(await practice.locator('.practice-result').count(),2);
 assert.equal(await p.evaluate(()=>Gen.S.prompt),beforePractice);
 p.once('dialog',d=>d.accept());
 await practice.locator('.chip').last().click();
 assert.equal(await area.inputValue(),city);
 await click('#studio-learn');
 // Обойти каждый урок без обязательного запуска тяжёлых операций.
 for(let i=0;i<lessonCount;i++){
   await p.locator('.tut-lesson').nth(i).click();
   for(let j=0;j<10 && await p.isVisible('.tut-step');j++){
     const target=await p.evaluate(()=>Gen.S.tutor && document.querySelector('.tut-focus')?.id);
     const title=await p.innerText('.tut-title');
     if(['Обработка фото как у фотографа','Коллаж для выпускного альбома','Картинка по описанию','Видео из изображения'].includes(title) && j>0 && !/Коллаж готов/.test(await p.innerText('.tut-body')))
       assert(target, title+' шаг '+(j+1)+' без подсветки');
     const skip=p.locator('.tut-btns button:text("Пропустить шаг")');
     if(await skip.count()) await skip.click(); else await next();
   }
   await p.waitForSelector('.tut-lessons');
 }
 await click('.tut-x');
 assert(!await p.isVisible('#gen-tutor'));
 console.log('OK:',lessonCount,'уроков, два промпта, проверка шагов, обмен JSON, съёмка и пакетный режим');
 for(const width of [1024,800,640]){
 await p.setViewportSize({width,height:720});
 await click('#nav-toggle');await click('.gen-tab[title="По описанию"]');
 await click('#studio-learn');await learn('Знакомство');await next();
 assert(await p.isVisible('#nav-toggle.tut-focus'));
 await click('.tut-btns button:text("Назад")');
 assert(await p.isVisible('#mode-switch.tut-focus'));
 assert(await p.locator('#gen-tutor').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
 await shot('lesson'+width);await click('#studio-learn');
 await shot(width);
 await click('[data-mode=agent]');
 assert(await p.isVisible('#input'));
 await click('[data-mode=gen]');
 }
 // На узком экране без моделей упражнение по-прежнему доступно.
 await p.evaluate(()=>{for(const e of Gen.S.schema.engines)e.available=false});
 await click('#studio-learn');await learn('Как писать промпт');await next();
 for(let i=0;i<3;i++){
   await practice.locator('.chip').first().click();
   assert(await practice.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
   await next();
 }
 assert.equal(await practice.locator('.btn-gen').count(),0);
 assert.match(await practice.innerText(),/без неё/);
 await click('.tut-x');
 assert.equal(await area.inputValue(),city);
 await p.route('**/api/state', r=>r.fulfill({json:{model:'Скачать модель',features:{image:false,studio:true,agent:false}}}));
 await p.setViewportSize({width:1366,height:800});
 await p.reload();
 await p.waitForSelector('#gb-photos');
 assert.equal(await p.innerText('#studio-title'),'Редактор фото');
 await click('#studio-models');
 await p.waitForSelector('.gx-model-card');
 await p.getByRole('button',{name:'Функции',exact:true}).click();
 await p.locator('.gx-model-card').filter({hasText:'Голосовой ввод'}).waitFor();
 await click('.gx-modal-x');
 await click('.gen-tab[title="Коллаж"]');
 await p.waitForSelector('#gb-photos');
 await click('[data-mode=agent]');
 await p.setViewportSize({width:640,height:720});
 await p.route('**/api/state', r=>r.fulfill({json:{model:'Local',features:{image:false}}}));
 await p.reload();
 await p.waitForSelector('#mode-switch',{state:'hidden'});
 assert(await p.isVisible('#input'));
 await p.keyboard.press('Control+b');
 assert(await p.isVisible('#sidebar'));
 await click('#btn-new');
 await p.waitForSelector('#welcome');
 assert.deepEqual(errors,[]);
 console.log('OK: переключение режимов, предпросмотр, узкие окна и агент без студии');
 }finally{await browser.close()}
})();
