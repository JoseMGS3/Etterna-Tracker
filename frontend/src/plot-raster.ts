/** Shared physical-pixel backing buffer for judgment canvases.
 * SVG axes and pointer coordinates remain in their own logical space. */
export function rasterSize(cssWidth:number,cssHeight:number,dpr:number){
 const w=Math.max(1,Number.isFinite(cssWidth)?cssWidth:760);
 const h=Math.max(1,Number.isFinite(cssHeight)?cssHeight:200);
 const density=Number.isFinite(dpr)&&dpr>0?dpr:1;
 const scale=Math.min(density,4096/w,4096/h,Math.sqrt(8_388_608/(w*h)));
 return {width:Math.max(1,Math.floor(w*scale)),height:Math.max(1,Math.floor(h*scale))};
}
/** Snap both edges to device pixels, retaining the logical marker size. */
export function rasterRect(x:number,y:number,size:number,logicalW:number,logicalH:number,width:number,height:number){
 const sx=width/logicalW,sy=height/logicalH;
 const left=Math.round(x*sx),top=Math.round(y*sy);
 return {x:left,y:top,width:Math.max(1,Math.round((x+size)*sx)-left),
         height:Math.max(1,Math.round((y+size)*sy)-top)};
}
/** Observe size and monitor DPI without changing canvas CSS dimensions.
 * Coalesce resize notifications; cancel all callbacks on unmount. */
export function observeRaster(canvas:HTMLCanvasElement,draw:(ctx:CanvasRenderingContext2D,width:number,height:number)=>void){
 const ctx=canvas.getContext("2d");if(!ctx)return ()=>{};
 let frame:number|null=null,media:MediaQueryList|undefined,active=true;
 const render=()=>{
  frame=null;if(!active)return;
  const rect=canvas.getBoundingClientRect();if(!rect.width||!rect.height)return;
  const {width,height}=rasterSize(rect.width,rect.height,window.devicePixelRatio);
  if(canvas.width!==width)canvas.width=width;
  if(canvas.height!==height)canvas.height=height;
  ctx.clearRect(0,0,width,height);
  draw(ctx,width,height);
 };
 const schedule=()=>{if(active&&frame===null)frame=window.requestAnimationFrame(render)};
 const densityChanged=()=>{
  media?.removeEventListener("change",densityChanged);
  media=window.matchMedia("(resolution: "+window.devicePixelRatio+"dppx)");
  media.addEventListener("change",densityChanged);schedule();
 };
 const observer=new ResizeObserver(schedule);observer.observe(canvas);
 window.addEventListener("resize",schedule);
 densityChanged();
 return()=>{active=false;observer.disconnect();window.removeEventListener("resize",schedule);
  media?.removeEventListener("change",densityChanged);if(frame!==null)window.cancelAnimationFrame(frame)};
}
