const desktop=new URLSearchParams(location.search).get('desktop')==='1';
document.documentElement.classList.toggle('desktop',desktop);
let opening=desktop;
const $=s=>document.querySelector(s), panel=$('#panel'), missing='غير محدد';
const states={
 idle:['جاهز لاجتماعك','أضف رابط زوم وحدّد القرار المطلوب.'],
 joining:['بانتظار الدخول','اسمح لحصيف بالدخول والتسجيل في زوم.'],
 live:['الاجتماع جارٍ','نادوا حصيف باسمه إذا احتجتوه.'],
 writing:['نجهّز التقرير','حصيف يراجع القرارات والمهام ويفحص السياسات.'],
 ready:['تقريركم جاهز','تقدر ترجع له من هنا.'],
 offline:['انقطع الاتصال','بنحاول نتصل من جديد تلقائيًا.'],
 error:['ما قدرنا نكمل','تأكّد من رابط زوم، ثم حاول مرة ثانية.']
};
let current='idle',view='',data,id,locked=false,playing=false,pending=false,last='',seen=new Set();
function node(p,tag,v,cls){const n=document.createElement(tag);if(v!==undefined)n.textContent=v??missing;if(cls)n.className=cls;p.append(n);return n}
function btn(p,s,fn,cls){const n=node(p,'button',s,cls);n.type='button';n.onclick=fn;return n}
function setState(s,note){
 current=s;
 $('#home').dataset.state=s;
 $('#new').textContent=s==='error'?'إعادة المحاولة':'اجتماع جديد';
 $('#status').textContent=states[s][0];
 $('#note').textContent=note||states[s][1];
 const stage=['joining','live','writing'].indexOf(s);
 $('#steps').hidden=stage<0;
 [...$('#steps').children].forEach((item,i)=>{
  item.className=i<stage?'done':i===stage?'now':'';
  if(i===stage)item.setAttribute('aria-current','step');else item.removeAttribute('aria-current')
 });
 $('#new').hidden=$('#new').disabled=stage>=0||s==='offline'||locked;
 $('#latest').hidden=!data||$('#new').disabled;
}
function closePanel(){panel.close();panel.replaceChildren();view='';if(pending){pending=false;summary()}}
panel.oncancel=e=>{e.preventDefault();if(!locked)closePanel()};
function frame(type,title,sub){
 view=type;panel.className=type==='full'?'wide':'';panel.replaceChildren();
 panel.dataset.view=type;
 const h=node(panel,'header'),t=node(h,'div',undefined,'heading');
 const mark=node(t,'img',undefined,'mark');mark.src='logo.svg';mark.alt='حصيف';
 node(t,'h1',title).id='title';node(t,'p',sub);
 node(h,'div',undefined,'face');
 const close=btn(h,'×',()=>{if(!locked)closePanel()});close.setAttribute('aria-label','إغلاق');
 if(!panel.open)panel.showModal();panel.scrollTop=0
}
function meeting(){
 frame('form','اجتماع جديد','');
 const f=node(panel,'form',undefined,'scroll');f.autocomplete='off';f.id='fields';
 f.innerHTML=`<div class="split"><label for="decision">القرار المطلوب <em>*</em></label></div>
 <input id="decision" name="decision" maxlength="300" required>
 <label>موضوع الاجتماع <em>*</em><input name="topic" maxlength="300" required></label>
 <label>رابط زوم <em>*</em><input name="link" required type="url" dir="ltr" spellcheck="false" aria-describedby="err"></label><div id="err" class="error" role="alert"></div>
 <details><summary>نقاط النقاش والقيود <small>اختياري</small></summary><label>وش بنناقش؟<textarea name="points" rows="2"></textarea></label><label>وش القيود اللي نراعيها؟<textarea name="constraints" maxlength="800" rows="2"></textarea></label></details>
 <label class="row consent"><input name="consent" type="checkbox" required>أؤكد أن جميع الحضور وافقوا على التسجيل</label><div role="alert" class="error" id="fail"></div>`;
 const foot=node(panel,'footer'),send=node(foot,'button','دخّل حصيف','primary');send.setAttribute('form','fields');send.disabled=true;
 const cancel=btn(foot,'إلغاء',closePanel);
 function valid(){let ok=false;try{const u=new URL(f.link.value);ok=u.protocol==='https:'&&/(^|\.)zoom\.(us|com|com\.cn)$/.test(u.hostname)&&/\/j\/\d{9,12}(?:\/|$)/.test(u.pathname)&&!!u.searchParams.get('pwd')?.trim()}catch{}
 $('#err').textContent=f.link.value&&!ok?'تأكّد إن الرابط كامل وفيه رمز الدخول.':'';
 send.disabled=locked||!ok||!f.topic.value.trim()||!f.decision.value.trim()||!f.consent.checked;return !send.disabled}
 f.onchange=valid;f.oninput=e=>{if(e.target===f.link)f.consent.checked=false;valid()};
 f.onsubmit=async e=>{e.preventDefault();if(!valid())return;
 const payload={link:f.link.value.trim(),topic:f.topic.value.trim(),decision:f.decision.value.trim(),points:f.points.value.split('\n').map(v=>v.trim()).filter(Boolean),constraints:f.constraints.value.trim(),consent:true};
 generation++;locked=cancel.disabled=send.disabled=true;send.textContent='جارٍ الإرسال…';
 try{let body=JSON.stringify(payload), headers={'Content-Type':'application/json'};
 let r=await request('/api/start',{method:'POST',headers,body});if(!r.ok)throw Error(r.error||'تعذّر بدء الاجتماع')
 generation++;locked=false;closePanel();setState('joining')}
 catch(err){locked=cancel.disabled=false;send.textContent='دخّل حصيف';$('#fail').textContent=err.message;valid();$('#fail').scrollIntoView({block:'nearest'})}}
 f.querySelector('details').ontoggle=e=>{
  if(e.target.open&&f.scrollHeight>f.clientHeight)f.scrollTo({top:e.target.offsetTop-f.offsetTop-8,behavior:'instant'})
 };
 if(matchMedia('(pointer:fine)').matches)f.decision.focus({preventScroll:true})
}
async function request(url,opts={}){const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),15000);try{let r=await fetch(url,{cache:'no-store',signal:ctrl.signal,...opts});const obj=await r.json();if(!r.ok&&!obj.error)throw Error();if(!r.ok&&opts.method!=='POST')throw Error();if(!r.ok)return {ok:false,error:obj.error};return obj}catch{throw Error('ما قدرنا نتصل بالخادم. تأكّد من الاتصال وتأكّد من رابط زوم، ثم حاول مرة ثانية.')}finally{clearTimeout(timer)}}
const names=['الملخص','القرارات','الاعتراضات','المعلومات الناقصة','فحص السياسات','المهام'];
const labels={decision:'القرار',owner:'المسؤول',reason:'السبب',who:'المعترض',objection:'الاعتراض',response:'الرد',state:'الحالة',item:'المعلومة الناقصة',why:'أهميتها',topic:'الموضوع',result:'النتيجة',source:'المرجع',clause:'البند',explanation:'التوضيح',task:'المهمة',due:'الموعد'};
const list=a=>Array.isArray(a)?a:[],get=x=>x??missing,src=x=>get(x.source)+' · '+get(x.clause);
function full(k=0){
 const url=new URL('report.html',location.href);url.searchParams.set('id',String(id));
 if(k)url.hash=['summary','decisions','objections','missing','policy_checks','tasks'][k];
 const width=Math.min(1190,screen.availWidth-32),height=Math.min(920,screen.availHeight-40);
 const left=(screen.availLeft||0)+Math.round((screen.availWidth-width)/2);
 const top=(screen.availTop||0)+Math.round((screen.availHeight-height)/2);
 const reportWindow=window.open(url.href,'_blank',`popup=yes,resizable=yes,scrollbars=yes,width=${width},height=${height},left=${left},top=${top}`);
 if(reportWindow){reportWindow.focus();return}
 if(!panel.querySelector('.blocked')){
  const msg=node(panel.querySelector('.scroll'),'p','اسمح بالنوافذ المنبثقة لفتح التقرير، ثم حاول مرة ثانية.','error blocked');
  msg.scrollIntoView({block:'nearest'})
 }
}
function foot(){const f=node(panel,'footer');btn(f,'التقرير الكامل',()=>full(),'primary');btn(f,'تحميل',()=>{let a=document.createElement('a');a.href='/api/report/'+encodeURIComponent(id)+'/word';a.click()})}
function summary(){
 frame('summary','تقرير',String(data.title||'').replace(/^تقرير اجتماع /,'') );
 const a=node(panel,'div',undefined,'scroll'),b=list(data.policy_checks).filter(x=>x?.result==='مخالف');
 const h=node(a,'div',undefined,'split');node(h,'h2',b.length?'مخالفات السياسات ('+b.length+')':'فحص السياسات',b.length?'risk':'');node(h,'small',data.meeting?.date||'');
 const checks=list(data.policy_checks), uncertain=checks.filter(x=>x?.result==='يحتاج تأكد').length;
 if(!b.length&&!uncertain)node(a,'p',checks.length?'ما فيه مخالفات مسجّلة':'ما وصلنا فحص للسياسات','quiet');
 if(uncertain)btn(a,'بنود تحتاج مراجعة ('+uncertain+')',()=>full(4),'more');
 for(const x of b.slice(0,3)){
  if(x.said!=null&&x.required!=null){
   const v=node(a,'div',undefined,'riskbox');node(v,'b',get(x.topic));
   const ns=node(v,'div',undefined,'nums');
   for(const [value,desc] of [[x.said,'المذكور في الاجتماع'],[x.required,'المطلوب حسب السياسة']]){
    const n=node(ns,'div');node(n,'b',value).dir='auto';node(n,'span',desc,'muted')
   }
   node(v,'small',src(x))
  }else{const n=node(a,'div',undefined,'item');node(n,'b',get(x.topic),'risk');node(n,'small',src(x))}
 }
 function more(p,l,k){if(l>3)btn(p,'و'+(l-3)+' غيرها ←',()=>full(k),'more')}
 more(a,b.length,4);
 for(const [k,arr] of [[1,list(data.decisions)],[5,list(data.tasks)]]){const g=node(a,'details',undefined,'group');node(g,'summary',names[k]+'  ·  '+arr.length);if(!arr.length)node(g,'p','لا يوجد في هذا الاجتماع');
 for(const x of arr.slice(0,3)){const n=node(g,'div',undefined,'item');node(n,'p',get(k===1?x.decision:x.task));node(n,'small',get(x.owner)+(k===5?' · '+get(x.due):''))}more(g,arr.length,k);if(k===1&&arr.length)btn(g,'مراجعة القرارات',()=>full(1),'more');g.ontoggle=()=>{if(g.open)g.scrollIntoView({block:'nearest'})}}
 foot(false)
}
let generation=0;
async function check(){
 const epoch=generation;
 try{if(locked||playing)return;let s=await request('/api/status');if(locked||epoch!==generation)return;if(!Object.hasOwn(states,s.state))throw Error();
 if(opening){
  opening=false;
  if(s.state==='idle'&&!view){setState('idle');meeting()}
 }
 if(s.state==='ready'&&s.id==null)throw Error();
 if(s.state==='ready'&&s.id!=null){let key=('live:')+s.id;if(last===key){if(current!=='ready')setState('ready');return}
 let d=await request('/api/report/'+encodeURIComponent(s.id));if(!d||d.ok===false)throw Error();if(view==='summary'||locked||epoch!==generation)return;data=d;id=s.id;last=key;setState('ready');let known=seen.has(key);try{known=known||localStorage.getItem('haseef.seen.'+key)==='1'}catch{}
 if(!known){seen.add(key);try{localStorage.setItem('haseef.seen.'+key,'1')}catch{}if(view==='form')pending=true;else summary()}}
 else if(current!==s.state)setState(s.state,s.state==='error'?s.error:undefined)
 }catch{if(!locked)setState('offline')}finally{setTimeout(check,3000)}}
$('#new').onclick=meeting;$('#latest').onclick=summary;setState('idle');check();
