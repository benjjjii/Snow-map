{
// One engine for every edition. The page sets EDITION (see bayr.html) and loads QUESTIONS first.
const E=EDITION, LAP=E.lap, SECS=25, N=7, TIER=[.2,.4,.6,.8,1], NAMES=["Well-trodden","Main road","Back road","Farm track","Off the map"];
const $=s=>document.querySelector(s), panel=$('#panel');
const esc=s=>String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt()+';');
const miles=t=>t<0?0:LAP/N*TIER[t];
const store={get(k,d){try{return JSON.parse(localStorage.getItem(E.key+'.'+k))??d}catch{return d}},set(k,v){try{localStorage.setItem(E.key+'.'+k,JSON.stringify(v))}catch{}}};

// ---- Which round is it? Everyone shares the Island's date.
const today=()=>new Intl.DateTimeFormat('en-CA',{timeZone:E.zone,year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const dayNo=()=>Math.max(1,Math.round((Date.parse(today())-Date.parse(E.firstDay))/864e5)+1);
const rng=s=>()=>{s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296};
const shuffle=(n,r)=>{const a=[...Array(n).keys()];for(let i=n-1;i>0;i--){const j=r()*(i+1)|0;[a[i],a[j]]=[a[j],a[i]]}return a};
function dailySet(d){const per=Math.floor(QUESTIONS.length/N),c=Math.floor((d-1)/per),i=(d-1)%per;return shuffle(QUESTIONS.length,rng(E.seed+c*7919)).slice(i*N,i*N+N)}

// ---- Matching typed answers, forgiving small typos
const norm=s=>s.toLowerCase().normalize('NFD').replace(/&/g,' and ').replace(/\bsaint\b/g,'st').replace(/^\s*the\s+/,'').replace(/[^a-z0-9]/g,'');
function dist(a,b){let p=[...Array(b.length+1).keys()];for(let i=1;i<=a.length;i++){const c=[i];for(let j=1;j<=b.length;j++)c[j]=Math.min(p[j]+1,c[j-1]+1,p[j-1]+(a[i-1]!==b[j-1]));p=c}return p[b.length]}
// "Helen" is enough for Glen Helen: drop a generic first or last word, if only one answer then fits
const GENERIC='glen|port|lough|loch|river|slieau|mount|castle|street|road|avenue|promenade|bay|beach|strand|harbour|head|hill|mountain|bridge|corner|cottage|forest|park|gardens|island|water|burn|school|college|academy|grammar|high school|museum|abbey|friary|lighthouse|railway|united|market|cove|quoit|tor|wheal|mine|house';
const FIRST=new RegExp('^(the )?('+GENERIC+')[ -]','i'), LAST=new RegExp('[ -]('+GENERIC+')$','i');
function shortMatch(q,t){
  let hits=new Map(),bd=2;
  q.a.forEach((g,tier)=>g.forEach(v=>v.forEach(x=>[FIRST,LAST].forEach(re=>{
    if(!re.test(x))return;
    const k=norm(x.replace(re,'')),d=k===t?0:dist(k,t);
    if(k.length<3||d>1||(d&&k.length<4)||d>bd)return;
    if(d<bd){hits=new Map();bd=d}
    hits.set(v[0],{name:v[0],tier});
  }))));
  return hits.size===1?[...hits.values()][0]:null;
}
function match(q,text){
  const t=norm(text);if(!t)return null;let best=null,bd=9,tie=false;
  q.a.forEach((g,tier)=>g.forEach(v=>v.forEach(x=>{
    const k=norm(x),d=k===t?0:dist(k,t),ok=d===0||(d===1&&k.length>=5)||(d===2&&k.length>=9);
    if(!ok)return;
    if(d<bd){best={name:v[0],tier};bd=d;tie=false}else if(d===bd&&best.name!==v[0])tie=true;
  })));
  return tie?null:best||shortMatch(q,t);
}

// ---- Map: each edition gives rough lat/lon waypoints; the course is [mile, lat, lon, label]
const COURSE=E.course, xy=E.xy, LAB=E.labels;
const f=n=>n.toFixed(1);
function smooth(p,closed){let d='M'+p[0].map(f);const n=p.length,at=i=>closed?p[(i+n)%n]:p[Math.max(0,Math.min(n-1,i))];
  for(let i=0;i<(closed?n:n-1);i++){const[a,b,c,e]=[at(i-1),at(i),at(i+1),at(i+2)];d+=`C${f(b[0]+(c[0]-a[0])/7)},${f(b[1]+(c[1]-a[1])/7)} ${f(c[0]-(e[0]-b[0])/7)},${f(c[1]-(e[1]-b[1])/7)} ${f(c[0])},${f(c[1])}`}return d+(closed?'Z':'')}
const pts=COURSE.map(c=>xy([c[1],c[2]])), road=smooth(pts,false);
$('#map').innerHTML=E.scenery({smooth,xy,f})+`
<path d="${road}" fill="none" stroke="#fff" stroke-width="6.5" stroke-linejoin="round"/><path d="${road}" fill="none" stroke="#4a555a" stroke-width="4.4" stroke-linejoin="round"/>
<path id="done" d="${road}" fill="none" stroke="#cf142b" stroke-width="4.8" stroke-linejoin="round"/>
${COURSE.map((c,i)=>{if(!c[3])return'';const[x,y]=pts[i],[dx,dy,a]=LAB[c[3]];return`<circle cx="${f(x)}" cy="${f(y)}" r="2.6" fill="#fff" stroke="#10242b"/><text x="${f(x+dx)}" y="${f(y+dy)}" text-anchor="${a||'start'}">${c[3]}</text>`}).join('')}
<g id="traveller">${E.sprite}</g>`;
const done=$('#done'),cat=$('#traveller'),len=done.getTotalLength();
// distance along the drawn line for each waypoint, so miles land in the right place
const cum=(()=>{let k=0;return pts.map(([x,y])=>{let b=1e9,bi=k;for(let l=k;l<=len;l+=.5){const p=done.getPointAtLength(l),d=(p.x-x)**2+(p.y-y)**2;if(d<b){b=d;bi=l}if(d>b+900)break}return k=bi})})();cum[0]=0;cum[cum.length-1]=len;
const along=m=>{m=Math.max(0,Math.min(LAP,m));let i=1;while(COURSE[i][0]<m&&i<COURSE.length-1)i++;const a=COURSE[i-1][0],b=COURSE[i][0];return cum[i-1]+(cum[i]-cum[i-1])*(m-a)/(b-a)};
let shown=0,anim;
function place(m){shown=m;const l=along(m),p=done.getPointAtLength(l);done.style.strokeDasharray=`${l} ${len+9}`;done.style.visibility=l<.5?'hidden':'';cat.setAttribute('transform',`translate(${f(p.x)},${f(p.y)})`)}
function drive(to){cancelAnimationFrame(anim);if(to<=shown||matchMedia('(prefers-reduced-motion:reduce)').matches)return place(to);
  const from=shown,t0=performance.now();const step=t=>{const k=Math.min(1,Math.max(0,(t-t0)/1100)),e=1-(1-k)**3;place(from+(to-from)*e);if(k<1)anim=requestAnimationFrame(step)};anim=requestAnimationFrame(step)}

// ---- Game. g = {mode, day, set, res:[{t,n}], end}
let g=null,tick;
const total=r=>r.reduce((s,x)=>s+miles(x.t),0);
const save=()=>{if(g.mode==='daily')store.set('today',{day:g.day,set:g.set,res:g.res,end:g.end})};
const stats=()=>store.get('stats',{played:0,streak:0,best:0,last:0});
const whereAt=m=>{const c=COURSE.filter(c=>c[3]&&c[0]<=m+.01).pop();return m>=LAP-.01?E.finish:m<.5?E.start:'past '+c[3]};

function home(){
  clearInterval(tick);document.body.className='';
  const d=dayNo(),s=store.get('today',null),mine=s&&s.day===d;
  if(mine&&s.res.length>=N){g={mode:'daily',...s};return finish(true)}
  place(mine?total(s.res):0);
  const st=stats(),live=st.last>=d-1?st.streak:0;
  panel.innerHTML=`<h2>${E.headline}</h2>
  <p>Type an answer to each question. ${E.pitch}</p>
  <p>You have 25 seconds each. Wrong guesses only cost you time, and small spelling slips are forgiven.</p>
  <div class="row"><button class="go" id="start">${mine?'Carry on with':'Play'} round ${d}</button><button id="prac">Practise</button></div>
  <p class="small">${live?`Current streak: ${live} ${live===1?'day':'days'}. `:''}New round at midnight${E.midnight}.</p>`;
  $('#start').onclick=()=>{g=mine?{mode:'daily',...s}:{mode:'daily',day:d,set:dailySet(d),res:[],end:0};ask()};
  $('#prac').onclick=practise;
}
function practise(){g={mode:'practice',set:shuffle(QUESTIONS.length,Math.random).slice(0,N),res:[],end:0};place(0);ask()}

function ask(){
  document.body.className='play';
  const i=g.res.length,q=QUESTIONS[g.set[i]];
  if(!g.end)g.end=Date.now()+SECS*1000; // kept on reload, so refreshing doesn't stop the clock
  save();
  panel.innerHTML=`<div class="row sp small"><span>Question ${i+1} of ${N}${g.mode==='practice'?', practice':''}</span><span><b id="left">${SECS}</b> seconds</span></div>
  <div class="bar" id="bar"><i></i></div><h2>${esc(q.q)}</h2><p class="small">${esc(q.s)}</p>
  <form id="form"><input id="ans" aria-label="Your answer" placeholder="Your answer" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="go" maxlength="60"><button class="go">Go</button></form>
  <div class="row sp"><p id="msg" role="status"></p><button id="skip" type="button">Skip</button></div>`;
  const inp=$('#ans'),msg=$('#msg');inp.focus({preventScroll:true});scrollTo(0,0);
  $('#form').onsubmit=e=>{e.preventDefault();
    if(Date.now()>=g.end)return answer(-1,'');
    const v=inp.value.trim();if(!v)return;const m=match(q,v);
    if(m)return answer(m.tier,m.name);
    msg.textContent=`Not on our list: ${v}`;inp.select();inp.classList.remove('shake');void inp.offsetWidth;inp.classList.add('shake')};
  $('#skip').onclick=()=>answer(-1,'');
  clearInterval(tick);const run=()=>{const l=Math.max(0,g.end-Date.now());$('#left').textContent=Math.ceil(l/1000);$('#bar i').style.transform=`scaleX(${Math.min(1,l/SECS/1000)})`;$('#bar').className='bar'+(l<7000?' low':'');if(!l)answer(-1,'')};
  tick=setInterval(run,100);run();
}
function answer(t,n){
  clearInterval(tick);g.res.push({t,n});g.end=0;
  const i=g.res.length,q=QUESTIONS[g.set[i-1]],last=i>=N;
  if(last&&g.mode==='daily'){const s=stats();if(s.last!==g.day){s.streak=s.last===g.day-1?s.streak+1:1;s.last=g.day;s.played++;s.best=Math.max(s.best,total(g.res));store.set('stats',s)}}
  save();
  const easy=q.a.slice(0,2).flat().map(v=>v[0]).filter(x=>x!==n).slice(0,4).join(', ');
  const rare=q.a[4].slice(0,3).map(v=>v[0]).join(', ');
  panel.innerHTML=`<div class="small">Question ${i} of ${N}</div>
  ${t<0?`<h2>No distance this time</h2>`:`<div class="sign" role="status">${esc(n)}<br><b>+${miles(t).toFixed(1)} miles</b></div><h2>${NAMES[t]}</h2>`}
  <p>${t===4?'As rare as they come. Full distance.':`Would have gone further: <b>${esc(rare)}</b>.`}</p>
  <p>${t<0?'Common answers':'Other common answers'}: ${esc(easy)}.</p>
  <p class="small">${total(g.res).toFixed(1)} miles so far, ${whereAt(total(g.res))}.</p>
  <button class="go" id="next">${last?'See your result':'Next question'}</button>`;
  drive(total(g.res));$('#next').onclick=()=>last?finish():ask();$('#next').focus({preventScroll:true});
}
function finish(instant){
  document.body.className='';const tot=total(g.res),daily=g.mode==='daily',st=stats();
  instant?place(tot):drive(tot);
  const sq=g.res.map(r=>r.t<0?'⬛':['⬜','🟦','🟩','🟨','🟥'][r.t]).join('');
  const share=`${E.name} round ${g.day}\n${tot.toFixed(1)} of ${LAP.toFixed(1)} miles\n${sq}`;
  panel.innerHTML=`<div><p>${daily?`Round ${g.day}`:'Practice round'}</p><p class="big">${tot.toFixed(1)} miles</p><p>You got ${tot>=LAP-.01?E.finished:tot<.5?'no further than '+E.start:whereAt(tot)}.</p></div>
  ${daily?`<div class="stats"><div><b>${st.streak}</b>streak</div><div><b>${st.played}</b>played</div><div><b>${st.best.toFixed(1)}</b>best</div><div><b id="cd"></b>next round</div></div>`:''}
  <div class="row">${daily?'<button class="go" id="copy">Copy result</button>':''}<button id="again" class="${daily?'':'go'}">${daily?'Practise':'Practise again'}</button>${daily?'':'<button id="back">Daily round</button>'}</div><p id="shared" class="small" role="status" style="white-space:pre-line" hidden></p>
  <ol>${g.set.map((x,i)=>{const q=QUESTIONS[x],r=g.res[i];return`<li><details><summary><span>${esc(q.q)}</span><b>${miles(r.t).toFixed(1)}</b><span class="small">${r.t<0?'No answer':esc(r.n)+', '+NAMES[r.t].toLowerCase()}. Show answers</span></summary>${q.a.map((a,t)=>`<p><b>${NAMES[t]}, ${miles(t).toFixed(1)}:</b> ${a.map(v=>esc(v[0])).join(', ')}</p>`).join('')}</details></li>`}).join('')}</ol>`;
  if(daily){const cd=()=>{const e=$('#cd');if(!e)return clearInterval(tick);const[h,m]=new Intl.DateTimeFormat('en-GB',{timeZone:E.zone,hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date()).split(':').map(Number),l=1440-h*60-m;e.textContent=`${l/60|0}h ${l%60}m`;if(dayNo()!==g.day)home()};clearInterval(tick);tick=setInterval(cd,15000);cd();
    $('#copy').onclick=async()=>{const o=$('#shared');o.hidden=false;try{await navigator.clipboard.writeText(share);o.textContent='Copied. Paste it anywhere.'}catch{o.textContent='Couldn’t copy, so select this instead:\n'+share}}}
  else $('#back').onclick=home;
  $('#again').onclick=practise;scrollTo(0,0);
}
home();
}
