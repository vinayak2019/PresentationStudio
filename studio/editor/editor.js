"use strict";
const $=id=>document.getElementById(id);
const send=(type,extra={})=>window.parent.postMessage({isStreamlitMessage:true,type,...extra},"*");
const clone=o=>JSON.parse(JSON.stringify(o));
// Browser edits only scalar element properties; immutable image/data payloads can be shared by undo snapshots.
const snapshot=d=>({...d,pages:d.pages.map(p=>({...p,items:p.items.map(e=>({...e}))}))});
const id=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const isText=e=>Boolean(e&&(e.type==="text"||(e.type==="shape"&&e.shape!=="line")));
const isMedia=e=>Boolean(e&&["image","chart","table","molecule"].includes(e.type));
const isLine=e=>Boolean(e&&e.type==="shape"&&e.shape==="line");
const textColor=e=>e.type==="shape"?(e.text_color||"#29273a"):(e.color||"#222640");
const fontStack=e=>({Arial:'"Studio Sans",Arial,sans-serif',"Times New Roman":'"Studio Serif","Times New Roman",serif',"Courier New":'"Studio Mono","Courier New",monospace'}[e.font||"Arial"]||'"Studio Sans",Arial,sans-serif');
const textAlign=e=>e.align||(e.type==="shape"?"center":"left");
const valign=e=>e.valign||(e.type==="shape"?"middle":"top");
const fillTransparent=e=>e.transparent??(e.type==="text");
const pad=e=>e.type==="shape"&&e.shape==="ellipse"?[Math.max(6,e.w*.15),Math.max(6,e.h*.15)]:[6,6];
const labels={text:"Text box",shape:"Shape",image:"Image",chart:"Data plot",table:"Data table",molecule:"Chemical drawing"};
let doc=null,project=null,dims=null,page=0,selected=null,base=0,dirty=false,blocked=0,pending=null,requested=null;
let history=[],future=[],timer=null,toastTimer=null,thumbTimer=null,scale=1,zoomMode="fit",zoomValue=1,activeTab="home",presentPage=0;
let editSession={id:null,lastAt:0},caret=null,typingComposing=false,leaving=false;
let editScreen="normal",frameRestore=null,fullscreenBusy=false;
const current=()=>doc?.pages[page];
const item=()=>current()?.items.find(e=>e.id===selected);
const usable=()=>dims.h-footer();
const footer=()=>Math.max(46,dims.h*.075);
const domFor=e=>$("stage").querySelector('[data-id="'+e.id+'"]');

function toast(message){$("toast").textContent=message;$("toast").style.display="block";clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("toast").style.display="none",2600)}
function checkpoint(){if(!doc)return;history.push(snapshot(doc));if(history.length>35)history.shift();future=[];buttons()}
function endEditGroup(){editSession={id:null,lastAt:0}}
function typingCheckpoint(e){const t=Date.now();if(editSession.id!==e.id||t-editSession.lastAt>1200){checkpoint();editSession.id=e.id}editSession.lastAt=t}
function changed(){dirty=true;$("status").textContent="Unsaved changes";clearTimeout(timer);if(!typingComposing)timer=setTimeout(()=>flush("autosave"),850)}
function plainDoc(){return {...doc,pages:doc.pages.map(p=>({...p,items:p.items.map(({preview,...e})=>e)}))}}
function flush(action){
  if(!doc||leaving)return;
  clearTimeout(timer);
  if(pending){if(["review","save","builder","home","logout"].includes(action))requested=action;return}
  if(action==="autosave"&&!dirty&&!blocked)return;
  const nonce=id(),report=blocked;pending={nonce,action,report};blocked=0;dirty=false;$("status").textContent="Saving…";
  if(["review","builder","home","logout"].includes(action)){if(editScreen!=="normal")exitEditFullscreen();leaving=true;$("studio").classList.add("leaving");document.activeElement?.blur()}
  send("streamlit:setComponentValue",{dataType:"json",value:{project_id:project,base_version:base,nonce,action,blocked:report,page_id:current().id,selected_id:selected,doc:plainDoc()}});
}
function onAck(a){
  if(!pending||a.ack_nonce!==pending.nonce)return;
  const prev=pending;pending=null;
  if(a.error){blocked+=prev.report;dirty=true;leaving=false;$("studio").classList.remove("leaving");$("status").textContent="Save failed";toast(a.error);requested=null;return}
  base=a.version;$("status").textContent=dirty?"Unsaved changes":"Saved";
  if(requested&&!leaving){const action=requested;requested=null;flush(action)}
  else if((dirty||blocked)&&!leaving){clearTimeout(timer);timer=setTimeout(()=>flush("autosave"),500)}
}
function updateFrameHeight(){if(editScreen!=="normal"||document.fullscreenElement)return;send("streamlit:setFrameHeight",{height:Math.ceil(document.body.scrollHeight)+2})}
window.addEventListener("message",ev=>{
  if(ev.source!==window.parent||ev.data?.type!=="streamlit:render")return;
  const a=ev.data.args;if(!a)return;
  if(project!==a.project_id){
    project=a.project_id;doc=clone(a.doc);dims=a.dims;base=a.version;page=Math.max(0,doc.pages.findIndex(p=>p.id===a.initial_page));$("projectName").textContent=a.project_title||"Untitled";$("projectName").title=(a.project_title||"Untitled")+(a.author?" · "+a.author:"");selected=null;history=[];future=[];dirty=false;blocked=0;pending=null;requested=null;leaving=false;caret=null;zoomMode="fit";endEditGroup();$("studio").classList.remove("leaving");setTab("home");render();$("status").textContent="Saved";
  }else onAck(a);
  updateFrameHeight();
});
send("streamlit:componentReady",{apiVersion:1});
send("streamlit:setFrameHeight",{height:880});

function setTab(name){
  activeTab=name;
  document.querySelectorAll(".tab").forEach(el=>{const on=el.dataset.tab===name;el.classList.toggle("active",on);el.setAttribute("aria-selected",String(on))});
  document.querySelectorAll(".ribbon-panel").forEach(el=>{el.hidden=el.dataset.panel!==name});
  syncRibbon();
  requestAnimationFrame(updateFrameHeight);
}
document.querySelectorAll(".tab").forEach(el=>el.onclick=()=>setTab(el.dataset.tab));
function pressed(key,value){$(key).setAttribute("aria-pressed",String(Boolean(value)))}
function syncRibbon(){
  if(!doc)return;
  const e=item(),text=isText(e),media=isMedia(e),object=!!e,line=isLine(e);
  for(const node of document.querySelectorAll("[data-text]"))node.disabled=!text;
  for(const node of document.querySelectorAll("[data-fill]"))node.disabled=!text;
  for(const node of document.querySelectorAll("[data-outline]"))node.disabled=!(text||line);
  for(const node of document.querySelectorAll("[data-object]"))node.disabled=!object;
  for(const node of document.querySelectorAll("[data-figure]"))node.disabled=!media;
  for(const node of document.querySelectorAll("[data-image]"))node.disabled=e?.type!=="image";
  for(const node of document.querySelectorAll("[data-data]"))node.disabled=!(media&&e.type!=="image");
  $("figureTab").disabled=!media;
  $("selectionLabel").textContent=e?labels[e.type]+(line?" · line":""):"No selection";
  if(text){
    $("fontFamily").value=e.font||"Arial";$("fontSize").value=e.size||28;$("textColor").value=textColor(e);
    pressed("bold",e.bold);pressed("italic",e.italic);pressed("underline",e.underline);
    pressed("alignLeft",textAlign(e)==="left");pressed("alignCenter",textAlign(e)==="center");pressed("alignRight",textAlign(e)==="right");
    $("verticalAlign").value=valign(e);pressed("growBox",e.type==="text"&&e.auto_grow!==false);pressed("bullets",Boolean(e.text?.split("\n").filter(s=>s.trim()).length&&e.text.split("\n").filter(s=>s.trim()).every(s=>s.startsWith("• "))));
    $("fillColor").value=e.fill||"#ffffff";pressed("noFill",fillTransparent(e));
  }else{
    for(const key of ["bold","italic","underline","alignLeft","alignCenter","alignRight","bullets","noFill","growBox"])pressed(key,false);
  }
  if(text||line){
    $("outlineColor").value=line?e.color||"#393255":e.outline||"#6650a4";
    const width=line?(e.line_width||2):(e.outline_width||0);
    const opts=Array.from($("outlineWidth").options).map(x=>Number(x.value));
    $("outlineWidth").value=String(opts.reduce((a,b)=>Math.abs(b-width)<Math.abs(a-width)?b:a,0));
  }
  $("growBox").disabled=e?.type!=="text";if(object){for(const [k,p] of [["propX","x"],["propY","y"],["propW","w"],["propH","h"]])if(document.activeElement!==$(k))$(k).value=Math.round(e[p]);}
  if(media){
    if(document.activeElement!==$("figureCaption"))$("figureCaption").value=e.caption||"";
    if(document.activeElement!==$("figureSource"))$("figureSource").value=e.source||"";
    $("sourceKind").value=e.source_kind||"";
  }
  $("pageColor").value=current().background||"#ffffff";
  if(activeTab==="figure"&&!media)setTab("home");
}
function buttons(){
  if(!doc)return;
  $("undo").disabled=!history.length;$("redo").disabled=!future.length;
  const poster=dims.kind==="poster";
  $("pagesLabel").textContent=poster?"Poster":"Slides";
  for(const key of ["addPage","addPageSide","dupePage","upPage","downPage","removePage"])$(key).hidden=poster;
  $("removePage").disabled=doc.pages.length<2;$("addPage").disabled=doc.pages.length>=30;$("addPageSide").disabled=doc.pages.length>=30;
  $("dupePage").disabled=doc.pages.length>=30;$("upPage").disabled=page===0;$("downPage").disabled=page===doc.pages.length-1;
}
function dimensionsLabel(){return dims.iw.toFixed(2).replace(/\.00$/,"")+" × "+dims.ih.toFixed(2).replace(/\.00$/,"")+" in"}
function bounds(e){e.w=clamp(e.w,8,dims.w);e.h=clamp(e.h,8,usable());e.x=clamp(e.x,0,dims.w-e.w);e.y=clamp(e.y,0,usable()-e.h)}
function geometry(el,e){Object.assign(el.style,{left:e.x+"px",top:e.y+"px",width:e.w+"px",height:e.h+"px"})}
function textCss(el,e){
  Object.assign(el.style,{fontFamily:fontStack(e),fontSize:(e.size||28)+"px",fontWeight:e.bold?"700":"400",fontStyle:e.italic?"italic":"normal",textDecoration:e.underline?"underline":"none",color:textColor(e),textAlign:textAlign(e),lineHeight:"1.22"});
}
function applySurface(el,e){
  const surface=el.querySelector(".element-surface");if(!surface)return;
  surface.style.background="transparent";surface.style.borderRadius="0";surface.style.boxShadow="none";
  if(isLine(e)){const width=e.line_width||2;surface.style.background="linear-gradient(transparent calc(50% - "+width/2+"px), "+e.color+" calc(50% - "+width/2+"px), "+e.color+" calc(50% + "+width/2+"px), transparent calc(50% + "+width/2+"px))";return}
  if(isText(e)){
    if(!fillTransparent(e))surface.style.background=e.fill||"#ffffff";
    if(e.type==="shape"&&e.shape==="ellipse")surface.style.borderRadius="50%";
    if(e.outline_width>0)surface.style.boxShadow="inset 0 0 0 "+e.outline_width+"px "+(e.outline||"#6650a4");
  }
}
function layoutText(el,e,{grow=false}={}){
  const ta=el.querySelector(".text-editor"),me=el.querySelector(".text-measure"),display=el.querySelector(".text-display");
  const [px,py]=pad(e);
  if(ta&&me){
    textCss(ta,e);textCss(me,e);
    me.style.padding="0 "+px+"px";me.textContent=(e.text||"")+"\u200b";
    const contentHeight=me.offsetHeight||((e.size||28)*1.22*Math.max(1,(e.text||"").split("\n").length));
    if(grow&&e.type==="text"&&e.auto_grow!==false){
      const need=Math.ceil(contentHeight+2*py+2);
      if(need>e.h){e.h=Math.min(usable()-e.y,need);geometry(el,e)}
    }
    const free=Math.max(0,e.h-2*py-contentHeight);
    const top=py+(valign(e)==="middle"?free/2:valign(e)==="bottom"?free:0);
    ta.style.padding=top+"px "+px+"px "+py+"px";
    el.classList.toggle("overset",contentHeight>e.h-2*py+1&&Boolean(e.text));
  }else if(display){
    textCss(display,e);display.style.padding=py+"px "+px+"px";
    display.style.alignItems=valign(e)==="middle"?"center":valign(e)==="bottom"?"flex-end":"flex-start";
    display.firstElementChild.textContent=e.text||"";
    // Oversize text always starts from the top rather than losing its leading lines.
    const childHeight=display.firstElementChild.scrollHeight;
    if(childHeight>e.h-2*py)display.style.alignItems="flex-start";
  }
}
function renderMedia(el,e){
  const c=el.querySelector(".media-content");if(!c)return;
  c.replaceChildren();
  const img=new Image();img.src=e.type==="image"?e.src:e.preview;img.draggable=false;
  const label=[e.caption,e.source?"Source: "+e.source:""].filter(Boolean).join(" | "),band=label?Math.min(e.h*.30,36):0;
  Object.assign(img.style,{width:"100%",height:(e.h-band)+"px",objectFit:"contain",display:"block",flexShrink:"0"});c.append(img);
  if(label){const cap=document.createElement("div");cap.textContent=label;Object.assign(cap.style,{height:band+"px",fontSize:Math.min(12,band*.37)+"px",background:"#fff",color:"#35314b",padding:"2px 4px",overflow:"hidden",lineHeight:"1.2"});c.append(cap)}
}
function rememberCaret(ta,e){caret={id:e.id,start:ta.selectionStart,end:ta.selectionEnd,direction:ta.selectionDirection}}
function focusSelected({selectAll=false,restore=false}={}){
  const e=item();if(!isText(e))return;
  const ta=domFor(e)?.querySelector(".text-editor");if(!ta)return;
  ta.focus({preventScroll:true});
  if(selectAll)ta.select();else if(restore&&caret?.id===e.id)ta.setSelectionRange(Math.min(ta.value.length,caret.start),Math.min(ta.value.length,caret.end),caret.direction);else ta.setSelectionRange(ta.value.length,ta.value.length);
}
function makeElement(e,interactive){
  const el=document.createElement("div");el.className="element"+(isMedia(e)?" media":"");geometry(el,e);
  const surface=document.createElement("div");surface.className="element-surface";el.append(surface);applySurface(el,e);
  if(isText(e)){
    if(interactive){
      const ta=document.createElement("textarea");ta.className="text-editor";ta.setAttribute("aria-label",e.type==="shape"?"Shape text":"Text box");ta.value=e.text||"";ta.placeholder=e.type==="shape"?"Type here":"Type your text";ta.maxLength=20000;ta.spellcheck=true;ta.wrap="soft";
      const me=document.createElement("div");me.className="text-measure";me.setAttribute("aria-hidden","true");el.append(me,ta);
      const overset=document.createElement("div");overset.className="overflow-label";overset.textContent="Text overflows";el.append(overset);
      ta.addEventListener("focus",()=>{selectObject(e.id,{fromText:true});endEditGroup()});
      ta.addEventListener("pointerdown",ev=>{ev.stopPropagation();selectObject(e.id,{fromText:true})});
      ta.addEventListener("select",()=>rememberCaret(ta,e));ta.addEventListener("keyup",()=>rememberCaret(ta,e));ta.addEventListener("pointerup",()=>rememberCaret(ta,e));
      ta.addEventListener("blur",()=>{rememberCaret(ta,e);endEditGroup();ta.scrollTop=0});
      ta.addEventListener("compositionstart",()=>{typingComposing=true;clearTimeout(timer)});
      ta.addEventListener("compositionend",()=>{typingComposing=false;changed()});
      ta.addEventListener("input",()=>{typingCheckpoint(e);e.text=ta.value;layoutText(el,e,{grow:true});rememberCaret(ta,e);scheduleThumb();changed()});
      el.addEventListener("pointerdown",ev=>{if(ev.target===el&&ev.button===0){selectObject(e.id,{fromText:true});focusSelected({restore:true})}});
    }else{
      const d=document.createElement("div");d.className="text-display";const t=document.createElement("div");d.append(t);el.append(d);
    }
  }else if(isMedia(e)){const c=document.createElement("div");c.className="media-content";el.append(c);renderMedia(el,e)}
  if(interactive){
    el.dataset.id=e.id;
    if(!isText(e)){el.addEventListener("pointerdown",ev=>startDrag(ev,e,"move"));if(isMedia(e)&&e.type!=="image")el.addEventListener("dblclick",()=>{selectObject(e.id);flush("builder")})}
  }
  return el;
}
function makeCanvas(target,p,interactive,mini=false){
  target.replaceChildren();target.style.width=dims.w+"px";target.style.height=dims.h+"px";target.style.background=p.background;
  for(const e of p.items){const el=makeElement(e,interactive);target.append(el);if(isText(e))layoutText(el,e)}
  const f=document.createElement("div");f.className="footer";f.style.height=footer()+"px";
  if(!mini){f.textContent="Verification area — QR added on submission";const q=document.createElement("span");q.className="qr-placeholder";q.textContent="QR";f.append(q)}
  target.append(f);
}
function updateSelection(){
  $("stage").querySelectorAll(".element.selected").forEach(el=>{el.classList.remove("selected");el.querySelectorAll(".handle,.move-border").forEach(x=>x.remove())});
  const e=item();if(!e)return;const el=domFor(e);if(!el)return;el.classList.add("selected");
  for(const direction of ["top","right","bottom","left"]){
    const target=document.createElement("div");target.className="move-border "+direction;target.title="Drag to move";target.addEventListener("pointerdown",ev=>startDrag(ev,e,"move"));el.append(target);
  }
  for(const direction of ["nw","n","ne","e","se","s","sw","w"]){
    const h=document.createElement("button");h.type="button";h.tabIndex=-1;h.className="handle "+direction;h.title="Resize "+direction;h.setAttribute("aria-label","Resize "+direction);h.addEventListener("pointerdown",ev=>startDrag(ev,e,direction));el.append(h);
  }
  scaleHandles();
}
function selectObject(key,{fromText=false,switchTab=true}={}){
  const old=selected;
  selected=key;
  if(old!==selected){endEditGroup();caret=null;updateSelection()}
  if(switchTab){
    const e=item();
    if(isMedia(e)&&activeTab!=="arrange"&&activeTab!=="figure")setTab("figure");
    else if((isText(e)||isLine(e))&&(activeTab==="insert"||activeTab==="figure"||activeTab==="design"))setTab("home");
  }
  syncRibbon();
}
$("stage").addEventListener("pointerdown",ev=>{if(ev.target===$("stage")){selected=null;caret=null;endEditGroup();updateSelection();if(activeTab==="figure")setTab("home");syncRibbon()}});
function fitScale(){
  const r=$("stagewrap").getBoundingClientRect(),style=getComputedStyle($("stagewrap")),w=r.width-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)-3,h=r.height-parseFloat(style.paddingTop)-parseFloat(style.paddingBottom)-3;
  return Math.max(.08,Math.min(w/dims.w,h/dims.h));
}
function scaleHandles(){
  $("stage").querySelectorAll(".handle").forEach(h=>{const s=clamp(9/scale,8,34);h.style.width=s+"px";h.style.height=s+"px";h.style.borderWidth=Math.max(1,1.4/scale)+"px"});
  $("stage").querySelectorAll(".move-border").forEach(x=>{const sz=clamp(8/scale,8,28);if(x.classList.contains("top")||x.classList.contains("bottom")){x.style.height=sz+"px";x.style[x.classList.contains("top")?"top":"bottom"]=-sz/2+"px"}else{x.style.width=sz+"px";x.style[x.classList.contains("left")?"left":"right"]=-sz/2+"px"}});
}
function fit(){
  if(!doc)return;scale=zoomMode==="fit"?fitScale():zoomValue;
  $("stageScaled").style.width=dims.w*scale+"px";$("stageScaled").style.height=dims.h*scale+"px";$("stage").style.transform="scale("+scale+")";
  $("zoomText").textContent=Math.round(scale*100)+"%";$("zoomRange").value=clamp(Math.round(scale*100),20,200);
  scaleHandles();
}
function setZoom(z){zoomMode="manual";zoomValue=clamp(z,.20,2);fit()}
$("zoomRange").oninput=()=>setZoom(Number($("zoomRange").value)/100);
$("zoomOut").onclick=()=>setZoom(scale-.10);$("zoomIn").onclick=()=>setZoom(scale+.10);
$("fitZoom").onclick=()=>{zoomMode="fit";fit();$("stagewrap").scrollTo(0,0)};
function renderStage(){makeCanvas($("stage"),current(),true);fit();updateSelection()}
function renderPages(){
  const list=$("pageList"),scroll=list.scrollTop;list.replaceChildren();const poster=dims.kind==="poster";
  doc.pages.forEach((p,i)=>{
    const b=document.createElement("button");b.className="page"+(page===i?" active":"");b.setAttribute("aria-label","Open "+(poster?"poster":"slide "+(i+1)));b.setAttribute("aria-current",String(page===i));
    const mini=document.createElement("div");mini.className="mini";const c=document.createElement("div");c.className="canvas";
    mini.append(c);const label=document.createElement("span");label.className="pn";label.textContent=poster?"Poster":(i+1).toString();b.append(mini,label);list.append(b);
    const z=Math.max(30,mini.clientWidth)/dims.w;mini.style.height=dims.h*z+"px";makeCanvas(c,p,false,true);c.style.transform="scale("+z+")";
    b.onclick=()=>{if(i===page)return;document.activeElement?.blur();page=i;selected=null;caret=null;endEditGroup();render()};
  });
  list.scrollTop=scroll;
}
function renderCurrentThumbnail(){
  const b=$("pageList").children[page],mini=b?.querySelector(".mini"),c=mini?.querySelector(".canvas");
  if(!doc||!mini||!c)return;const z=Math.max(30,mini.clientWidth)/dims.w;mini.style.height=dims.h*z+"px";makeCanvas(c,current(),false,true);c.style.transform="scale("+z+")";
}
function scheduleThumb(){clearTimeout(thumbTimer);thumbTimer=setTimeout(renderCurrentThumbnail,130)}
function render(){
  if(!doc)return;page=clamp(page,0,doc.pages.length-1);
  $("format").textContent=doc.preset;$("dimensions").textContent=dimensionsLabel();$("canvasDimensions").textContent=dimensionsLabel();
  const poster=dims.kind==="poster";$("pageTitle").textContent=poster?"Research poster":"Slide "+(page+1);$("pageStatus").textContent=poster?"Poster":"Slide "+(page+1)+" of "+doc.pages.length;
  renderStage();renderPages();syncRibbon();buttons();
}
function updateObject(e,{thumb=true,grow=false}={}){
  const el=domFor(e);if(!el)return;
  geometry(el,e);applySurface(el,e);if(isText(e))layoutText(el,e,{grow});if(isMedia(e))renderMedia(el,e);
  if(thumb)scheduleThumb();
}
function startDrag(ev,e,direction){
  if(ev.button!==0||leaving)return;ev.preventDefault();ev.stopPropagation();
  document.activeElement?.blur();selectObject(e.id,{switchTab:direction==="move"&&!isText(e)});
  const startX=ev.clientX,startY=ev.clientY,old={x:e.x,y:e.y,w:e.w,h:e.h};
  let did=false;
  const move=mv=>{
    const dx=(mv.clientX-startX)/scale,dy=(mv.clientY-startY)/scale;
    if(!did&&Math.abs(dx)+Math.abs(dy)<2)return;
    if(!did){checkpoint();endEditGroup();did=true;if(e.type==="text"&&(direction.includes("n")||direction.includes("s"))&&direction!=="move")e.auto_grow=false}
    if(direction==="move"){
      e.x=clamp(old.x+dx,0,dims.w-old.w);e.y=clamp(old.y+dy,0,usable()-old.h);
    }else{
      let l=old.x,t=old.y,r=old.x+old.w,b=old.y+old.h;
      if(direction.includes("w"))l=clamp(old.x+dx,0,r-8);
      if(direction.includes("e"))r=clamp(old.x+old.w+dx,l+8,dims.w);
      if(direction.includes("n"))t=clamp(old.y+dy,0,b-8);
      if(direction.includes("s"))b=clamp(old.y+old.h+dy,t+8,usable());
      Object.assign(e,{x:l,y:t,w:r-l,h:b-t});
    }
    updateObject(e,{thumb:false});syncRibbon();
  };
  const stop=()=>{window.removeEventListener("pointermove",move);window.removeEventListener("pointerup",stop);window.removeEventListener("pointercancel",stop);if(did){if(e.type==="text"&&["e","w"].includes(direction))updateObject(e,{grow:true});changed();scheduleThumb();syncRibbon()}};
  window.addEventListener("pointermove",move);window.addEventListener("pointerup",stop,{once:true});window.addEventListener("pointercancel",stop,{once:true});
}
function modify(fn,{restore=false,grow=false}={}){
  const e=item();if(!e)return;const ta=domFor(e)?.querySelector(".text-editor");if(ta&&document.activeElement===ta)rememberCaret(ta,e);
  checkpoint();endEditGroup();fn(e);bounds(e);updateObject(e,{grow});syncRibbon();changed();
  if(restore&&isText(e)&&caret?.id===e.id)focusSelected({restore:true});
}
function textCommand(fn){
  if(!isText(item()))return;
  modify(fn,{restore:true,grow:true});const e=item();if(!e)return;
  const family=(e.font==="Times New Roman"?"Studio Serif":e.font==="Courier New"?"Studio Mono":"Studio Sans");
  const style=(e.italic?"italic ":"normal ")+(e.bold?"700 ":"400 ")+(e.size||28)+'px "'+family+'"';
  document.fonts?.load(style).then(()=>{if(item()?.id===e.id){const old=e.h;updateObject(e,{grow:true});if(e.h!==old){changed();syncRibbon()}}}).catch(()=>{});
}
function bindChange(key,fn){$(key).addEventListener("change",()=>fn($(key).value))}
bindChange("fontFamily",v=>textCommand(e=>e.font=v));
bindChange("fontSize",v=>{if(Number.isFinite(Number(v)))textCommand(e=>e.size=clamp(Number(v),8,160))});
$("fontGrow").onclick=()=>textCommand(e=>e.size=clamp((e.size||28)+2,8,160));
$("fontShrink").onclick=()=>textCommand(e=>e.size=clamp((e.size||28)-2,8,160));
for(const k of ["bold","italic","underline"])$(k).onclick=()=>textCommand(e=>e[k]=!e[k]);
for(const [k,a] of [["alignLeft","left"],["alignCenter","center"],["alignRight","right"]])$(k).onclick=()=>textCommand(e=>e.align=a);
bindChange("verticalAlign",v=>textCommand(e=>e.valign=v));
$("growBox").onclick=()=>{if(item()?.type==="text")modify(e=>e.auto_grow=e.auto_grow===false,{grow:true,restore:true})};
bindChange("textColor",v=>textCommand(e=>e[e.type==="shape"?"text_color":"color"]=v));
bindChange("fillColor",v=>modify(e=>{e.fill=v;e.transparent=false},{restore:true}));
$("noFill").onclick=()=>modify(e=>e.transparent=!fillTransparent(e),{restore:true});
bindChange("outlineColor",v=>modify(e=>{if(isLine(e))e.color=v;else{e.outline=v;if(!(e.outline_width>0))e.outline_width=2}},{restore:true}));
bindChange("outlineWidth",v=>modify(e=>{if(isLine(e))e.line_width=Math.max(1,Number(v));else e.outline_width=Number(v)},{restore:true}));
$("bullets").onclick=()=>{
  if(!isText(item()))return;
  modify(e=>{
    const lines=(e.text||"").split("\n"),remove=lines.filter(l=>l.trim()).length>0&&lines.filter(l=>l.trim()).every(l=>l.startsWith("• "));
    e.text=lines.map(l=>remove?l.replace(/^• /,""):"• "+l.replace(/^• /,"")).join("\n");
    const ta=domFor(e)?.querySelector(".text-editor");if(ta)ta.value=e.text;
  },{grow:true});
  focusSelected();
};
// Preserve the text caret when clicking a formatting button, as opposed to a menu/field.
for(const el of document.querySelectorAll("#fontGrow,#fontShrink,#bold,#italic,#underline,#alignLeft,#alignCenter,#alignRight,#bullets,#noFill,#growBox")){
  el.addEventListener("mousedown",ev=>{if(document.activeElement?.classList.contains("text-editor"))ev.preventDefault()});
}
for(const [k,p] of [["propX","x"],["propY","y"],["propW","w"],["propH","h"]])bindChange(k,v=>{if(Number.isFinite(Number(v)))modify(e=>{e[p]=Number(v);if(e.type==="text"&&p==="h")e.auto_grow=false},{grow:p==="w"})});
$("centerX").onclick=()=>modify(e=>e.x=(dims.w-e.w)/2);
$("centerY").onclick=()=>modify(e=>e.y=(usable()-e.h)/2);
function layer(mode){
  const e=item();if(!e)return;const a=current().items,i=a.indexOf(e);
  const n=mode==="front"?a.length-1:mode==="back"?0:clamp(i+(mode==="forward"?1:-1),0,a.length-1);
  if(n===i)return;checkpoint();endEditGroup();a.splice(i,1);a.splice(n,0,e);changed();render();
}
$("bringFront").onclick=()=>layer("front");$("sendBack").onclick=()=>layer("back");$("forward").onclick=()=>layer("forward");$("backward").onclick=()=>layer("backward");
function removeItem(){if(!item())return;checkpoint();endEditGroup();current().items=current().items.filter(e=>e.id!==selected);selected=null;caret=null;changed();render()}
function duplicateItem(){const e=item();if(!e||current().items.length>=150)return;checkpoint();endEditGroup();const x=clone(e);x.id=id();x.x+=18;x.y+=18;bounds(x);current().items.push(x);selected=x.id;caret=null;changed();render()}
$("homeDelete").onclick=$("deleteObject").onclick=removeItem;
$("homeDuplicate").onclick=$("duplicateObject").onclick=duplicateItem;
function changeBg(v){if(!doc)return;checkpoint();current().background=v;$("stage").style.background=v;scheduleThumb();syncRibbon();changed()}
bindChange("pageColor",changeBg);$("resetBg").onclick=()=>changeBg("#ffffff");
function bindFigure(key,prop,max){
  const node=$(key);node.addEventListener("input",()=>{const e=item();if(!isMedia(e))return;typingCheckpoint(e);e[prop]=node.value.slice(0,max);updateObject(e);changed()});node.addEventListener("blur",endEditGroup);
}
bindFigure("figureCaption","caption",220);bindFigure("figureSource","source",240);
bindChange("sourceKind",v=>{if(item()?.type==="image")modify(e=>e.source_kind=v)});
$("editData").onclick=()=>{if(isMedia(item())&&item().type!=="image")flush("builder")};
function findPlacement(w,h){
  // Favor free space and avoid dropping a new box on top of existing narrative text.
  const step=24,candidates=[];
  for(let y=30;y<=usable()-h;y+=step)for(let x=35;x<=dims.w-w;x+=step)candidates.push([x,y]);
  if(!candidates.length)return [Math.max(0,(dims.w-w)/2),Math.max(0,(usable()-h)/2)];
  function cost([x,y]){let score=0;for(const e of current().items){if(e.type==="shape"&&!e.text&&e.w>dims.w*.7)continue;const a=Math.max(0,Math.min(x+w,e.x+e.w)-Math.max(x,e.x)),b=Math.max(0,Math.min(y+h,e.y+e.h)-Math.max(y,e.y));score+=a*b}return score}
  return candidates.reduce((a,b)=>cost(b)<cost(a)?b:a);
}
function add(type,shape,src){
  if(!doc||leaving||current().items.length>=150)return;checkpoint();endEditGroup();
  const e={id:id(),type,x:35,y:30,w:type==="text"?Math.min(dims.w*.55,530):230,h:type==="text"?105:145};
  const style={text:"",size:28,bold:false,italic:false,underline:false,font:"Arial",outline:"#6650a4",outline_width:0};
  if(type==="text")Object.assign(e,style,{size:32,color:"#29273a",fill:"#ffffff",transparent:true,align:"left",valign:"top",auto_grow:true});
  if(type==="shape"){Object.assign(e,style,{shape,fill:"#ded5f4",color:"#6650a4",transparent:false,text_color:"#29273a",align:"center",valign:"middle"});if(shape==="line"){e.h=18;e.line_width=2;delete e.text}}
  if(type==="image")Object.assign(e,{src,w:350,h:260,caption:"",source:"",source_kind:""});
  [e.x,e.y]=findPlacement(e.w,e.h);bounds(e);current().items.push(e);selected=e.id;caret=null;
  setTab(type==="image"?"figure":"home");changed();render();
  if(isText(e))focusSelected();else if(type==="image")$("figureCaption").focus();
}
$("addText").onclick=$("insertText").onclick=()=>add("text");
$("homeShape").onclick=$("addRect").onclick=()=>add("shape","rectangle");
$("addEllipse").onclick=()=>add("shape","ellipse");$("addLine").onclick=()=>add("shape","line");
$("addImage").onclick=()=>$("file").click();
$("addData").onclick=()=>{selected=null;updateSelection();flush("builder")};
$("file").onchange=async ev=>{
  const f=ev.target.files[0];ev.target.value="";if(!f)return;
  if(!["image/png","image/jpeg"].includes(f.type)||f.size>20*1024*1024){toast("Choose a PNG or JPEG under 20 MB.");return}
  try{
    const bitmap=await createImageBitmap(f),z=Math.min(1,1800/Math.max(bitmap.width,bitmap.height)),c=document.createElement("canvas");c.width=Math.round(bitmap.width*z);c.height=Math.round(bitmap.height*z);
    const ctx=c.getContext("2d");ctx.drawImage(bitmap,0,0,c.width,c.height);let src=c.toDataURL("image/png");
    if(src.length>5_000_000){ctx.globalCompositeOperation="destination-over";ctx.fillStyle="white";ctx.fillRect(0,0,c.width,c.height);src=c.toDataURL("image/jpeg",.85)}
    bitmap.close?.();if(src.length>5_000_000)throw Error("too large");add("image",null,src);
  }catch{toast("The image could not be added.")}
};
function addPage(){if(!doc||dims.kind==="poster"||doc.pages.length>=30)return;checkpoint();endEditGroup();doc.pages.splice(page+1,0,{id:id(),background:"#ffffff",items:[]});page++;selected=null;caret=null;changed();render()}
$("addPage").onclick=$("addPageSide").onclick=addPage;
$("dupePage").onclick=()=>{if(doc.pages.length>=30)return;checkpoint();const p=clone(current());p.id=id();p.items.forEach(e=>e.id=id());doc.pages.splice(page+1,0,p);page++;selected=null;caret=null;changed();render()};
$("removePage").onclick=()=>{if(doc.pages.length<2)return;checkpoint();doc.pages.splice(page,1);page=Math.max(0,page-1);selected=null;caret=null;changed();render()};
function reorder(direction){const n=page+direction;if(n<0||n>=doc.pages.length)return;checkpoint();[doc.pages[page],doc.pages[n]]=[doc.pages[n],doc.pages[page]];page=n;changed();render()}
$("upPage").onclick=()=>reorder(-1);$("downPage").onclick=()=>reorder(1);
function restore(redo=false){
  const from=redo?future:history,to=redo?history:future;if(!from.length)return;
  const wasText=document.activeElement?.classList.contains("text-editor");
  const previousSelection=selected,where=caret;to.push(snapshot(doc));doc=from.pop();page=clamp(page,0,doc.pages.length-1);selected=current().items.some(e=>e.id===previousSelection)?previousSelection:null;endEditGroup();caret=selected?where:null;changed();render();if(wasText&&selected)focusSelected({restore:true});
}
$("undo").onclick=()=>restore(false);$("redo").onclick=()=>restore(true);
$("save").onclick=()=>flush("save");$("review").onclick=()=>flush("review");$("projectsBtn").onclick=()=>flush("home");$("signoutBtn").onclick=()=>flush("logout");
function block(ev){ev.preventDefault();ev.stopPropagation();if(doc){blocked++;changed();toast("Clipboard is disabled in this editor.")}}
for(const ev of ["copy","cut","paste","drop"])document.addEventListener(ev,block,true);
document.addEventListener("beforeinput",ev=>{if(["insertFromPaste","insertFromDrop","deleteByCut","insertFromPasteAsQuotation"].includes(ev.inputType))block(ev)},true);
document.addEventListener("keydown",ev=>{
  if(!doc)return;const mod=ev.ctrlKey||ev.metaKey,key=ev.key.toLowerCase(),active=document.activeElement,input=active&&["INPUT","TEXTAREA","SELECT"].includes(active.tagName);
  if(mod&&["c","x","v"].includes(key))return block(ev);
  if($("presentOverlay").classList.contains("on")){
    if(ev.key==="ArrowRight"||ev.key===" "){ev.preventDefault();goPresent(1)}
    else if(ev.key==="ArrowLeft"){ev.preventDefault();goPresent(-1)}
    else if(ev.key==="Escape")exitPresent();return;
  }
  if(ev.key==="Escape"&&editScreen==="maximized"){ev.preventDefault();exitEditFullscreen();return}
  if(mod&&key==="s"){ev.preventDefault();flush("save");return}
  if(mod&&(key==="z"||key==="y")){ev.preventDefault();restore(key==="y"||ev.shiftKey);return}
  if(mod&&isText(item())&&["b","i","u"].includes(key)){ev.preventDefault();textCommand(e=>{const k={b:"bold",i:"italic",u:"underline"}[key];e[k]=!e[k]});return}
  if(ev.key==="Escape"&&active?.classList.contains("text-editor")){active.blur();return}
  if(input)return;
  if(mod&&key==="d"&&item()){ev.preventDefault();duplicateItem();return}
  if(ev.key==="Delete"&&item()){ev.preventDefault();removeItem();return}
  if(item()&&["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(ev.key)){
    ev.preventDefault();const step=ev.shiftKey?10:1;modify(e=>{if(ev.key==="ArrowLeft")e.x-=step;if(ev.key==="ArrowRight")e.x+=step;if(ev.key==="ArrowUp")e.y-=step;if(ev.key==="ArrowDown")e.y+=step});
  }
});
// Full-screen editor is independent of presentation mode. Native fullscreen is preferred.
// A same-origin Streamlit component can maximize its iframe when browser policy denies it.
function setEditScreen(mode){
  editScreen=mode;const expanded=mode!=="normal",button=$("fullscreenBtn");
  $("studio").classList.toggle("edit-expanded",expanded);
  button.setAttribute("aria-pressed",String(expanded));
  button.setAttribute("aria-label",expanded?"Exit full-screen editing":"Enter full-screen editing");
  button.title=expanded?"Exit full-screen editing (Esc)":"Full-screen editing";
  $("fullscreenLabel").textContent=expanded?"Exit full screen":"Full screen";
  requestAnimationFrame(()=>{fit();updateFrameHeight();if($("presentOverlay").classList.contains("on"))renderPresent()});
}
function maximizeFrame(){
  try{
    const frame=window.frameElement;
    if(!frame||frame.tagName!=="IFRAME")return false;
    const props={position:"fixed",inset:"0",width:"100vw",height:"100vh","max-width":"none","max-height":"none",margin:"0",border:"0","z-index":"2147483647",background:"#f6f5f9"};
    const previous=Object.keys(props).map(k=>[k,frame.style.getPropertyValue(k),frame.style.getPropertyPriority(k)]);
    frameRestore=()=>{for(const [k,v,priority] of previous){if(v)frame.style.setProperty(k,v,priority);else frame.style.removeProperty(k)}};
    for(const [k,v] of Object.entries(props))frame.style.setProperty(k,v,"important");
    setEditScreen("maximized");return true;
  }catch{if(frameRestore)frameRestore();frameRestore=null;return false}
}
async function enterEditFullscreen(){
  if(!doc||leaving||fullscreenBusy||editScreen!=="normal")return;
  fullscreenBusy=true;
  try{
    const studio=$("studio");
    if(typeof studio.requestFullscreen==="function"&&document.fullscreenEnabled!==false){
      try{await studio.requestFullscreen();if(document.fullscreenElement===studio){setEditScreen("native");return}}catch{/* browser or iframe policy may prohibit native fullscreen */}
    }
    if(!maximizeFrame())toast("Full screen is unavailable in this browser. Use your browser’s full-screen control instead.");
  }finally{fullscreenBusy=false}
}
function exitEditFullscreen(){
  if(editScreen==="maximized"){if(frameRestore)frameRestore();frameRestore=null;setEditScreen("normal")}
  else if(document.fullscreenElement===$("studio")){document.exitFullscreen().catch(()=>toast("Use Esc to exit full screen."))}
  else setEditScreen("normal");
}
$("fullscreenBtn").onclick=()=>{if(editScreen==="normal")enterEditFullscreen();else exitEditFullscreen()};
document.addEventListener("fullscreenchange",()=>{
  if(document.fullscreenElement===$("studio")){setEditScreen("native");return}
  if(editScreen==="native"){setEditScreen("normal");if($("presentOverlay").classList.contains("on"))exitPresent();return}
  // Escape from a standalone full-screen slideshow should close the slideshow, not leave an overlay.
  if(!document.fullscreenElement&&$("presentOverlay").classList.contains("on")&&editScreen==="normal")exitPresent();
});
window.addEventListener("resize",()=>{fit();if($("presentOverlay").classList.contains("on"))renderPresent()});
window.addEventListener("pagehide",()=>{if(frameRestore){frameRestore();frameRestore=null}});

function renderPresent(){
  const overlay=$("presentOverlay");makeCanvas($("presentCanvas"),doc.pages[presentPage],false);const r=overlay.getBoundingClientRect(),z=Math.min((r.width-24)/dims.w,(r.height-70)/dims.h);
  $("presentScaled").style.width=dims.w*z+"px";$("presentScaled").style.height=dims.h*z+"px";$("presentCanvas").style.transform="scale("+z+")";
  $("presentNum").textContent=(presentPage+1)+" / "+doc.pages.length;$("prevPresent").disabled=presentPage===0;$("nextPresent").disabled=presentPage===doc.pages.length-1;
}
function goPresent(direction){presentPage=clamp(presentPage+direction,0,doc.pages.length-1);renderPresent()}
$("presentBtn").onclick=()=>{if(!doc)return;document.activeElement?.blur();presentPage=page;$("presentOverlay").classList.add("on");$("presentOverlay").setAttribute("aria-hidden","false");renderPresent();if(editScreen!=="normal")return;try{$("presentOverlay").requestFullscreen?.().then(renderPresent).catch(()=>{})}catch{}};
function exitPresent(){$("presentOverlay").classList.remove("on");$("presentOverlay").setAttribute("aria-hidden","true");if(document.fullscreenElement===$("presentOverlay"))document.exitFullscreen?.().catch(()=>{})}
$("prevPresent").onclick=()=>goPresent(-1);$("nextPresent").onclick=()=>goPresent(1);$("closePresent").onclick=exitPresent;
new ResizeObserver(()=>{fit();if($("presentOverlay").classList.contains("on"))renderPresent()}).observe($("stagewrap"));
new ResizeObserver(()=>{if(doc)scheduleThumb();updateFrameHeight()}).observe($("studio"));
let navigatorWidth=0;new ResizeObserver(()=>{const w=$("pageList").clientWidth;if(doc&&w!==navigatorWidth){navigatorWidth=w;renderPages()}}).observe($("pageList"));

if(document.fonts)document.fonts.addEventListener("loadingdone",()=>{if(!doc)return;for(const e of current().items){const el=domFor(e);if(isText(e)&&el)layoutText(el,e)}scheduleThumb()});
