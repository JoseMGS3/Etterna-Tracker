/** Shared coordinate space for canvas markers and the SVG axes. */
export const W=760,H=200,L=42,R=12,T=12,B=25;
export const plotW=W-L-R,plotH=H-T-B;
const clamp=(v:number,lo:number,hi:number)=>Math.max(lo,Math.min(hi,v));
export function timeBounds(events:ReadonlyArray<{note_time:number}>):[number,number]{
 let lo=0,hi=0;
 for(const e of events){lo=Math.min(lo,e.note_time);hi=Math.max(hi,e.note_time)}
 return [lo,Math.max(lo+1,hi)];
}
export const xAt=(ms:number,lo:number,hi:number)=>L+plotW*clamp((ms-lo)/(hi-lo),0,1);
export const yAt=(offset:number)=>T+plotH*(1+clamp(offset,-180,180)/180)/2;
export function marker(ms:number,offset:number,miss:boolean,lo:number,hi:number){
 const size=miss?5:2.5;
 const x=clamp(xAt(ms,lo,hi),L+size/2,W-R-size/2);
 const y=clamp(yAt(miss?180:offset),T+size/2,H-B-size/2);
 return {x:x-size/2,y:y-size/2,size};
}
export const timeAt=(svgX:number,lo:number,hi:number)=>lo+clamp((svgX-L)/plotW,0,1)*(hi-lo);

/** Match the rendered CSS size and display density, with a bounded backing
 * buffer. The SVG still uses the same logical W/H coordinate space. */
export function rasterSize(cssWidth:number,cssHeight:number,dpr:number){
 const w=Math.max(1,Number.isFinite(cssWidth)?cssWidth:W);
 const h=Math.max(1,Number.isFinite(cssHeight)?cssHeight:H);
 const density=Number.isFinite(dpr)&&dpr>0?dpr:1;
 const scale=Math.min(density,4096/w,4096/h,Math.sqrt(8_388_608/(w*h)));
 return {width:Math.max(1,Math.floor(w*scale)),height:Math.max(1,Math.floor(h*scale))};
}
/** Align square edges to physical pixels, avoiding blurred fractional edges. */
export function rasterMarker(m:{x:number;y:number;size:number},width:number,height:number){
 const sx=width/W,sy=height/H;
 const left=Math.ceil(L*sx),right=Math.floor((W-R)*sx);
 const top=Math.ceil(T*sy),bottom=Math.floor((H-B)*sy);
 const x=clamp(Math.round(m.x*sx),left,Math.max(left,right-1));
 const y=clamp(Math.round(m.y*sy),top,Math.max(top,bottom-1));
 return {x,y,width:Math.max(0,Math.min(right-x,Math.max(1,Math.round((m.x+m.size)*sx)-x))),
             height:Math.max(0,Math.min(bottom-y,Math.max(1,Math.round((m.y+m.size)*sy)-y)))};
}
export function hasSelection(range:readonly number[],lo:number,hi:number){
 return range[0]!==lo||range[1]!==hi;
}
export function finishSelection(a:number,p:number,range:readonly number[],lo:number,hi:number,isClick:boolean):
 {action:"clear"|"focus"|"select";range:[number,number]}{
 if(isClick||a===p)return hasSelection(range,lo,hi)?
  {action:"clear",range:[lo,hi]}:{action:"focus",range:[lo,hi]};
 return {action:"select",range:[Math.min(a,p),Math.max(a,p)]};
}
