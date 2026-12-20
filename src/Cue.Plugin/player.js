(()=>{
 if(window.cue13Loaded)return;
 window.cue13Loaded=true;
 const fr=navigator.language.startsWith('fr');
 const names=fr?{Recap:'Passer le récap',Intro:'Passer l’intro',Outro:'Épisode suivant'}:
 {Recap:'Skip recap',Intro:'Skip intro',Outro:'Next episode'};
 const T=1e7, button=document.createElement('button');
 button.id='cueSkip';
 button.style.cssText='position:fixed;right:4vw;bottom:max(22vh,116px);z-index:2147483646;background:white;color:#12111a;border:0;border-radius:12px;padding:14px 21px;font:650 17px system-ui;cursor:pointer;box-shadow:0 3px 22px #0008';
 let pm,key,marks=[],next,active,busy=0;
 const get=(path,q)=>ApiClient.ajax({type:'GET',url:ApiClient.getUrl(path,q),dataType:'json'});
 async function load(item,k){
   marks=[];next=null;
   get('CuePreview/marks/'+item.Id).then(rows=>{
     if(key===k&&Array.isArray(rows))marks=rows;
   }).catch(()=>{});
   if(item.SeriesId&&!pm.getNextItem()?.item)
     get('Shows/'+item.SeriesId+'/Episodes',{UserId:ApiClient.getCurrentUserId(),StartItemId:item.Id,Limit:2}).then(x=>{
       if(key===k&&x.Items[0]?.Id===item.Id)next=x.Items[1];
     }).catch(console.warn);
 }
 function update(){
   if(!pm){
     if(!window.webpackChunk?.push||!window.ApiClient)return;
     window.webpackChunk.push([['cue-'+Date.now()],{},r=>{
       const id=r.m?.[68221] ? 68221 : Object.keys(r.m||{}).find(i=>String(r.m[i]).includes('._playQueueManager.getNextItemInfo')&&String(r.m[i]).includes('.nextTrack=function'));
       if(id)pm=Object.values(r(id)).find(x=>typeof x?.getNextItem==='function'&&x.seekMs);
     }]);
     if(!pm)return
   }
   const player=pm.getCurrentPlayer(), item=player && pm.currentItem(player),video=[...document.querySelectorAll('video:not([data-cue-preview])')].find(v=>!v.ended&&v.getClientRects().length);
   const k=item?.Type==='Episode'&&video&&!video.ended&&video.getClientRects().length&&pm.getCurrentPlayer()?.isLocalPlayer?
     ['Cue',ApiClient.serverId(),ApiClient.getCurrentUserId(),item.Id].join('/'):null;
   if(k!==key){key=k;if(k)load(item,k)}
   const t=k?pm.currentTime(player)/1000:0;
   active=k&&Date.now()>busy&&marks.find(m=>
     names[m.kind]&&m.start>=0&&t>=m.start&&t<m.end&&
     (m.kind!=='Outro'||(pm.getNextItem()?.item||next)?.Type==='Episode'));
   if(!active){button.remove();return}
   button.textContent=names[active.kind]+'  ▸▸';
   const host=document.fullscreenElement||document.body;
   if(button.parentNode!==host)host.append(button);
 }
 button.onclick=async()=>{
   const last=key,marker=active;if(!last||!marker)return;
   try{const rows=await get('CuePreview/marks/'+last.split('/').pop());if(last!==key||!Array.isArray(rows))return;marks=rows}catch{return}
   update();if(last!==key||!active||active.kind!==marker.kind||active.start!==marker.start||active.end!==marker.end)return;
   busy=Date.now()+900;button.remove();
   if(active.kind!=='Outro')pm.seekMs(active.end*1000);
   else if(pm.getNextItem()?.item)pm.nextTrack();
   else if(next)pm.play({ids:[next.Id],serverId:ApiClient.serverId(),fullscreen:true});
 };
 setInterval(()=>{try{update()}catch{button.remove();key=null}},300);
})();
