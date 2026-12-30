const id=new URLSearchParams(location.search).get('id');
const base='/api/report/'+encodeURIComponent(id||'');
const $=s=>document.querySelector(s);
const list=a=>Array.isArray(a)?a:[];
const value=v=>v==null||String(v).trim()===''?'غير محدد':String(v);
const num=n=>Number(n).toLocaleString('en');
const sections={minutes:'محضر الاجتماع',decisions:'القرارات',tasks:'المهام',policy_checks:'فحص السياسات',missing:'المعلومات الناقصة',objections:'الاعتراضات',summary:'الملخص'};
const verdicts={pending:'بانتظار المراجعة',approved:'معتمد ✓',rejected:'مرفوض'};
let data,timer,busy=false;
function el(p,tag,text,cls){
 const n=document.createElement(tag);if(text!==undefined)n.textContent=value(text);
 if(cls)n.className=cls;p.append(n);return n
}
function field(p,title,text){
 const n=el(p,'div',undefined,'field');el(n,'b',title+' · ');el(n,'span',text??null)
}
function jump(p,text,href,cls){const a=el(p,'a',text,cls);a.href=href;return a}
function say(message){const n=$('#toast');n.hidden=false;n.textContent=message;clearTimeout(timer);timer=setTimeout(()=>n.hidden=true,4500)}
async function request(path,opts={}){
 const r=await fetch(path,{cache:'no-store',...opts});let result;
 try{result=await r.json()}catch{throw Error('تعذّرت قراءة بيانات التقرير.')}
 if(!r.ok||result?.ok===false)throw Error(result?.error||'تعذّر تنفيذ الطلب. حدّث الصفحة وحاول مرة ثانية.')
 return result
}
function status(d){return Object.hasOwn(verdicts,d.status)?d.status:'pending'}
function stats(){
 const ds=data.decisions,approved=ds.filter(d=>status(d)==='approved').length,rejected=ds.filter(d=>status(d)==='rejected').length;
 $('#count').textContent=num(approved+rejected)+' من '+num(ds.length);
 $('#meter').max=Math.max(1,ds.length);$('#meter').value=approved+rejected;
 $('#counts').textContent=ds.length?num(approved)+' معتمد  ·  '+num(rejected)+' مرفوض  ·  '+num(ds.length-approved-rejected)+' معلّق':'لا توجد قرارات للمراجعة'
}
function links(d){
 return data.policy_checks.map((c,i)=>({c,i})).filter(({c})=>{
  if(c.result!=='مخالف'&&c.result!=='يحتاج تأكد')return false;
  if(c.decision_id!=null)return String(c.decision_id)===String(d.decision_id);
  return list(c.lines).some(n=>Number.isInteger(n)&&list(d.lines).includes(n))
 })
}
function comparison(p,c){
 if(c.said==null||c.required==null)return;
 const pair=el(p,'div',undefined,'comparison');
 for(const [label,v] of [['المذكور في الاجتماع',c.said],['المطلوب حسب السياسة',c.required]]){
  const col=el(pair,'div');el(col,'small',label);el(col,'bdi',v)
 }
}
async function decide(d,choice,by){
 const payload={decision_id:d.decision_id,status:choice,by};
 const r=await request(base+'/decision',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
 const result=r.decision;
 if(r.ok!==true||result?.status!==choice||result.decision_id!==d.decision_id)throw Error('ما وصل تأكيد الحفظ. حدّث الصفحة.');
 return result
}
function ask(d,choice,card){
 if(busy)return;
 const dialog=$('dialog'),approve=choice==='approved';
 dialog.dataset.action=choice;
 $('#confirmTitle').textContent=approve?'اعتماد القرار؟':'رفض القرار؟';
 $('#confirmText').textContent=String(d.decision||'').trim();
 $('#warning').textContent=approve&&links(d).some(({c})=>c.result==='مخالف')?'راجع فحص السياسات أولًا. اعتماد القرار لا يلغي أي مخالفة.':'';
 $('#confirm').textContent=approve?'تأكيد الاعتماد':'تأكيد الرفض';
 $('#host').value='';dialog.returnValue='';
 dialog.onclose=async()=>{
  const by=$('#host').value.trim();if(dialog.returnValue!=='yes'||busy||!by||d.status!=='pending')return;
  busy=true;card.querySelectorAll('button').forEach(b=>b.disabled=true);
  try{const {status,decided_by,decided_at}=await decide(d,choice,by);
   Object.assign(d,{status,decided_by,decided_at});card.replaceChildren();decision(card,d);stats();say('تم حفظ حالة القرار');decisionFilters.apply();card.tabIndex=-1;if(card.hidden){const next=decisionFilters.rows.find(r=>!r.hidden)||$('#decisions');next.tabIndex=-1;next.focus()}else card.focus({preventScroll:true})}
  catch(e){say(e.message||'ما انحفظ التغيير. حاول مرة ثانية.')}
  finally{busy=false;card.querySelectorAll('button').forEach(b=>b.disabled=false)}
 };
 dialog.showModal()
}
function decision(p,d){
 const line=el(p,'div',undefined,'spread'),s=status(d);
 el(line,'span',verdicts[s],'tag '+(s==='approved'?'good':s==='rejected'?'bad':''));
 el(line,'time',d.time??null);
 el(p,'h3',d.decision??null);field(p,'صاحب القرار',d.owner);if(d.reason)field(p,'السبب',d.reason);
 if(list(d.rejected).length){const a=el(p,'details');el(a,'summary','الخيارات المستبعدة');for(const r of d.rejected)field(a,value(r?.option),r?.reason)}
 for(const {c,i} of links(d)){
  const n=el(p,'div',undefined,c.result==='مخالف'?'alert':'alert caution');
  el(n,'b',value(c.result)+' · '+(c.decision_id!=null?'مرتبط بالقرار':'ورد في نفس النقاش'))
  comparison(n,c);el(n,'p',c.explanation??c.topic??null)
  const more=el(n,'details');el(more,'summary','المرجع · '+value(c.source)+' · '+value(c.clause));field(more,'موضوع الفحص',c.topic);field(more,'وقت النقاش',c.time)
 }
 if(s!=='pending'){
  const at=new Date(d.decided_at);
  const date=d.decided_at&&!isNaN(at)?at.toLocaleString('ar-SA-u-ca-gregory-nu-latn',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Riyadh'}):value(d.decided_at);
  field(p,s==='approved'?'اعتمد القرار':'رفض القرار',value(d.decided_by)+' · '+date);return
 }
 if(d.status!=='pending'||!String(d.decision_id??'').trim()||!d.decision||data.decisions.filter(x=>x.decision_id===d.decision_id).length!==1){
  el(p,'small','تعذّرت المراجعة. تحقّق من بيانات القرار.');return
 }
 const actions=el(p,'div',undefined,'buttons');
 for(const [choice,label,style] of [['approved','اعتماد','primary'],['rejected','رفض','reject']]){
  el(actions,'button',label,style).onclick=()=>ask(d,choice,p)
 }
}
function selectFilter(bar,title,options){
 const lab=el(bar,'label',title),s=el(lab,'select');
 for(const [v,t] of options){const o=el(s,'option',t);o.value=v}
 s.value='';return s
}
function controls(key,p,items){
 const bar=el(p,'div',undefined,'filters'), tests=[];
 function filter(title,options,match){
  const s=selectFilter(bar,title,options);tests.push(a=>!s.value||match(a,s.value));s.onchange=apply
 }
 if(key==='decisions'){
  filter('المراجعة',[['','كل القرارات'],['pending','كل المعلّقة'],['approved','المعتمدة'],['rejected','المرفوضة']],(a,v)=>status(a)===v)
  filter('فحص السياسات',[['','كل الحالات'],['مخالف','وردت مخالفة'],['يحتاج تأكد','يحتاج تأكد']],(a,v)=>links(a).some(x=>x.c.result===v))
 }
 if(key==='tasks'){
  const choices=k=>[['','الكل'],...Array.from(new Set(items.map(a=>value(a[k]))),v=>[v,v])];
  filter('المسؤول',choices('owner'),(a,v)=>value(a.owner)===v);
  filter('الموعد',choices('due'),(a,v)=>value(a.due)===v)
 }
 if(key==='policy_checks')filter('النتيجة',[['','كل النتائج'],...Array.from(new Set(items.map(a=>value(a.result))),v=>[v,v])],(a,v)=>value(a.result)===v)
 const lab=el(bar,'label','بحث'),query=el(lab,'input');query.type='search';query.placeholder=key==='tasks'?'اكتب اسم المهمة':key==='decisions'?'القرار أو صاحبه':'الموضوع أو رقم البند';query.value='';query.oninput=apply
 const info=el(p,'div',undefined,'results');info.setAttribute('aria-live','polite');
 const rows=[]
 if(key==='tasks'){
  const copy=el(p,'button','نسخ المهام الظاهرة','copyTasks')
  copy.onclick=async()=>{
   const text=items.filter((a,i)=>!rows[i].hidden).map(a=>[value(a.task),'المسؤول: '+value(a.owner),'الموعد: '+value(a.due)].join(' · ')).join('\n')
   if(!text)return say('ما فيه مهام ظاهرة للنسخ.')
   try{await navigator.clipboard.writeText(text);say('تم نسخ المهام الظاهرة')}catch{
    const area=el(p,'textarea');area.value=text;area.readOnly=true;area.select();area.onblur=()=>area.remove();say('النص محدد، انسخه يدويًا.')
   }
  }
 }
 function apply(){
  const phrase=query.value.trim().toLowerCase();let count=0
  rows.forEach((row,i)=>{
   const a=items[i],txt=[a.task,a.owner,a.decision,a.topic,a.source,a.clause,a.explanation,a.reason].map(v=>v??'').join(' ').toLowerCase()
   row.hidden=!(tests.every(test=>test(a))&&txt.includes(phrase));if(!row.hidden)count++
  })
  info.textContent=count===items.length?'':count?'المعروض '+num(count)+' من '+num(items.length):'ما فيه نتائج مطابقة. جرّب تغيير التصفية.'
 }
 bar.resetFilters=()=>{for(const s of bar.querySelectorAll('select'))s.value='';query.value='';apply()}
 return {rows,apply}
}
let decisionFilters

function normalize(s){
 return String(s).toLowerCase().replace(/[\u064b-\u065f\u0670ـ]/g,'').replace(/[أإآ]/g,'ا').replace(/ى/g,'ي').replace(/[٠-٩]/g,n=>String(n.charCodeAt(0)-1632)).replace(/٪/g,'%').replace(/[،,.:؟!]/g,' ')
}
function recall(p,entries){
 const search=el(p,'div',undefined,'recall');
 const lab=el(search,'label','ابحث في المحضر');lab.htmlFor='findText'
 const query=el(search,'input');query.type='search';query.id='findText';query.placeholder='اسم، موعد، أو كلمة من النقاش';
 const out=el(search,'div',undefined,'matches');out.setAttribute('aria-live','polite')
 const topics=el(p,'div',undefined,'topics');
 const passages=[]
 let lastHeading=''
 entries.forEach((item,i)=>{
  const a=el(p,'div',undefined,'moment');a.id='moment-'+i
  if(item.heading){
   lastHeading=item.heading;el(a,'h3',item.heading)
   jump(topics,item.heading,'#'+a.id)
  }
  if(item.time)el(a,'time',item.time)
  const para=el(a,'p')
  const tokens=list(item.emphasis).filter(v=>typeof v==='string'&&v.length).slice(0,12)
  let text=String(item.text)
  while(text){
   const match=tokens.map(t=>[text.indexOf(t),t]).filter(([i])=>i>=0).sort((a,b)=>a[0]-b[0])[0]
   if(!match){el(para,'span',text);break}
   const [j,word]=match
   if(j)el(para,'span',text.slice(0,j))
   el(para,'strong',word);text=text.slice(j+word.length)
  }
  if(item.follow_up){const note=el(a,'div',undefined,'follow');el(note,'b','للمتابعة');el(note,'span',item.follow_up)}
  passages.push({href:'#'+a.id,heading:lastHeading||'المحضر',text:item.text,search:normalize([item.text,item.time,item.follow_up,lastHeading].join(' '))})
 })
 query.oninput=()=>{
  out.replaceChildren()
  const words=normalize(query.value).trim().split(/\s+/).filter(Boolean)
  if(!words.length)return
  const matches=passages.filter(a=>words.every(w=>a.search.includes(w)))
  if(!matches.length){el(out,'p','ما لقينا هالكلمات في المحضر. جرّب اسمًا أو تاريخًا.');return}
  for(const item of matches){
   const result=jump(out,item.heading,item.href);el(result,'span',String(item.text).slice(0,100)+(item.text.length>100?'…':''))
  }
 }
}

function renderSection(key,p,items){
 if(!items.length)p.classList.add('empty');
 if(key==='minutes'){
  if(!items.length){el(p,'p','لا تتوفر تفاصيل للمحضر.','note');return}
  recall(p,items)
  jump(p,'مراجعة القرارات ↓','#decisions','readNext');return
 }
 if(key==='decisions'&&$('#reviewBox'))p.append($('#reviewBox'))

 if(!items.length){
  const empty={decisions:'لا توجد قرارات للمراجعة.',tasks:'لا توجد مهام مسندة.',policy_checks:'لم ترد نتائج لفحص السياسات.',missing:'لم تُسجّل معلومات ناقصة.',objections:'لم تُسجّل اعتراضات.',summary:'لم يصل ملخص الاجتماع.'};
  el(p,'p',empty[key],'note');return
 }
 if(key==='summary'){
  const intro=el(p,'div',undefined,'brief'),avatar=el(intro,'img');avatar.src='haseef.png';avatar.alt='حصيف';el(intro,'p',items[0]);
  for(const line of items.slice(1))el(p,'p',line);
  return
 }
 const filters=['decisions','tasks','policy_checks'].includes(key)?controls(key,p,items):null;
 if(key==='decisions')decisionFilters=filters;
 if(key==='tasks'){
  const table=el(p,'table'),head=el(el(table,'thead'),'tr'),rows=el(table,'tbody');
  for(const text of ['المهمة','المسؤول','الموعد'])el(head,'th',text);
  for(const t of items){const tr=el(rows,'tr');filters.rows.push(tr);el(el(tr,'td',t.task??null),'time',t.time??null);el(tr,'td',t.owner??null);el(tr,'td',t.due??null)}return
 }
 items.forEach((a,i)=>{
  const card=el(p,'article');if(filters)filters.rows.push(card);if(key==='decisions'){card.className='card';decision(card,a);return}
  const row=el(card,'div',undefined,'spread');
  if(key==='policy_checks'){
   card.id='check-'+i;el(row,'span',a.result??null,'tag '+(a.result==='مخالف'?'bad':a.result==='متوافق'?'good':''));
   el(row,'time',a.time??null);el(card,'h3',a.topic??null);comparison(card,a);el(card,'p',a.explanation??null);field(card,'المرجع',value(a.source)+' · '+value(a.clause))
  }else if(key==='objections'){
   el(row,'span',a.state??null,'tag '+(a.state==='محسوم'?'good':''));el(row,'time',a.time??null);
   el(card,'h3',a.objection??null);field(card,'المعترض',a.who);field(card,'السبب',a.reason);field(card,'الرد',a.response)
  }else{el(row,'time',a.time??null);el(card,'h3',a.item??null);field(card,'أهميتها',a.why)}
 })
}
async function load(){
 if((!id||!id.trim()||id==='.'||id==='..'))throw Error('افتح التقرير من نافذة الاجتماع.');
 data=await request(base);
 if(!data||!Object.keys(sections).some(k=>Array.isArray(data[k])))throw Error('الملف ما يحتوي على أقسام التقرير.');
 if(typeof data.summary==="string")data.summary=data.summary.trim()?[data.summary]:[];
 for(const k of Object.keys(sections))data[k]=list(data[k]).map(a=>k==='summary'?value(a):a||{});
 data.minutes=data.minutes.map(a=>typeof a==='string'?{text:a}:a).filter(a=>typeof a.text==='string'&&a.text.trim());
 if(!data.minutes.length){
  const rows=[];
  for(const d of data.decisions)if(d.decision)rows.push({time:d.time,text:[d.decision,d.reason?'السبب المذكور: '+d.reason:'',d.owner?'صاحب القرار: '+d.owner:''].filter(Boolean).join(' ')});
  for(const a of data.objections)if(a.objection)rows.push({time:a.time,text:[a.who?'ورد اعتراض من '+a.who+'.':'',a.objection,a.reason,a.response].filter(Boolean).join(' ')});
  for(const task of data.tasks)if(task.task)rows.push({time:task.time,text:[task.task,task.owner?'المسؤول: '+task.owner:'لم يُحدّد المسؤول.',task.due?'الموعد: '+task.due:'لم يُحدّد الموعد.'].join(' ')});
  for(const gap of data.missing)if(gap.item)rows.push({time:gap.time,text:[gap.item,gap.why].filter(Boolean).join(' ')});
  rows.sort((a,b)=>String(a.time||'~').localeCompare(String(b.time||'~')));
  
  data.minutes=rows;
 }


 const m=data.meeting||{};
 $('#title').textContent=(data.title||'تقرير الاجتماع').replace(/^تقرير اجتماع\s+/,'');
 document.title='حصيف | '+$('#title').textContent;
 if(m.date)el($('#meta'),'bdi',m.date);if(m.start||m.end)el($('#meta'),'bdi',value(m.start)+' – '+value(m.end)).dir='ltr';
 if(list(m.speakers).length){el($('#people'),'b','المتحدثون');el($('#people'),'span',m.speakers.map(value).join('، '))}
 $('#hint').textContent='المراجعة لمضيف الاجتماع. الاعتماد والرفض نهائيان.';
 stats();
 for(const [key,name] of Object.entries(sections)){
  const a=jump($('#toc'),name,'#'+key);if(!['minutes','summary'].includes(key))el(a,'span',num(data[key].length));
  const p=el($('#content'),'section');p.id=key;
  const h=el(p,'div',undefined,'sectionTitle');el(h,'h2',name);if(!['minutes','summary'].includes(key))el(h,'small',num(data[key].length));
  renderSection(key,p,data[key])
 }
 $('#loading').hidden=true;$('main').hidden=false;
 const download=$('#download');download.hidden=false;
 download.href=base+'/word';download.removeAttribute('download')
 $('#print').disabled=false;$('#print').onclick=()=>window.print();
 const nav=[...document.querySelectorAll('#toc a')],parts=[...document.querySelectorAll('section')];
 function track(){
  const top=parseInt(getComputedStyle(document.documentElement).getPropertyValue('--offset'))+40;
  let i=0;parts.forEach((p,j)=>{if(p.getBoundingClientRect().top<=top)i=j});
  if(innerHeight+scrollY>=document.documentElement.scrollHeight-2)i=parts.length-1;
  nav.forEach((a,j)=>{if(i===j)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current')})
 }
 addEventListener('scroll',track,{passive:true});track();
 if(location.hash)document.getElementById(location.hash.slice(1))?.scrollIntoView()
}
load().catch(e=>{$('#loading').hidden=false;$('#loading').textContent=e.message||'تعذّر فتح التقرير.'})
