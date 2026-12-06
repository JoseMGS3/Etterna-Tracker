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
