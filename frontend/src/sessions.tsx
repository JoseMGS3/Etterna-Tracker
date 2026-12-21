import {useEffect, useRef, useState} from "react";
import {sessionRequest} from "./api";
import "./sessions.css";

type Phase = "quick"|"idle"|"warmup"|"capture"|"preview"|"active"|"closed"|"post"|"done";
type Mark = "pending"|"played"|"not_started"|"failed"|"abandoned";
type Item = {
  msd?:number|null; point?:number|null; index:number; title:string; pack:string|null; difficulty:string|null; rate:number;
  mark:Mark; result:Mark|"completed"|"conflict"; saved:boolean;
};
type Session = Partial<Filters> & {
  phase:Phase; busy:boolean; revision:number; items:Item[]; stage:string; error:string;
  asOf?:string; warmup?:string; started?:string; before?:number; gain?:number; verified?:number; report?:string; extra?:number;
};

const steps = ["Calentar","Capturar","Jugar","Auditar"];
const step:Record<Phase,number> = {quick:2,idle:0,warmup:0,capture:1,preview:1,active:2,closed:3,post:3,done:4};
const guidance:Record<Phase,[string,string]> = {
  quick:["Lista rápida","Práctica libre con la última búsqueda guardada. Se excluyen los charts de esa sesión y sus familias. Las estimaciones pueden haber cambiado. No se inicia una auditoría."],
  idle:["Sesión experimental","Calienta antes de medir tu rating. La selección se calculará con tus últimas partidas guardadas."],
  warmup:["Calentamiento libre","Juega lo que quieras. Cuando termines, cierra Etterna para guardar el perfil. La captura instala un exportador temporal en Rebirth."],
  capture:["Captura inicial","Abre Etterna y espera en selección de música sin jugar. Al continuar se restaurará Rebirth, se verificará la geometría y se calcularán los candidatos."],
  preview:["Revisa tu selección","Mantén Etterna en selección sin jugar. La duración ya incluye el rate. El tramo continuo mide el tiempo sin pausas mayores a 0,25 s. No hay límites de duración predeterminados."],
  active:["Sesión en curso","Un intento por chart al rate indicado. Marca Jugado si Etterna guardará el score, incluso si fallaste. Usa Fallo sin score solo si no se guardó."],
  closed:["Sesión cerrada","Mantén Etterna cerrado. Prepara la captura final de Rebirth antes de jugar otras canciones."],
  post:["Captura final","Abre Etterna y espera en selección de música sin jugar. Al auditar se restaura Rebirth y se comprueban los replays."],
  done:["Auditoría completada","El informe y los registros de esta sesión se conservan al comenzar la siguiente."],
};
const actions:Record<Phase,[string,string]> = {
  quick:["","Volver"],idle:["warmup","Empezar calentamiento"],warmup:["capture","Etterna cerrado · Preparar captura"],
  capture:["preview","Revisar y filtrar"],preview:["begin","Confirmar e iniciar"],active:["scan","Comprobar scores"],
  closed:["post","Etterna cerrado · Preparar captura final"],post:["audit","Restaurar y auditar"],
  done:["warmup","Nueva sesión"],
};
const options:[Mark,string][] = [["played","Jugado"],["not_started","Omitido"],["abandoned","Abandono"],["failed","Fallo sin score"]];
const status:Record<Item["result"],string> = {
  pending:"Pendiente", played:"Por comprobar", completed:"Score guardado", failed:"Fallo",
  not_started:"Omitido", abandoned:"Abandonado", conflict:"Conflicto de scores"
};

type PickRow = {point?:number|null; title:string; chart:string; family:string; rate:number; dominant:string; values:Record<string,number>};
type Filters = {picks:PickRow[]; excluded:string[]; limits:Record<string,number>; available:number};
const fields = [
  ["duration","Duración máx. (s)"],
  ["overall","MSD máx."],["rateMin","Rate mín."],
  ["rateMax","Rate máx."],["count","Cantidad máxima"]
];
function forecast(msd?:number|null, point?:number|null){
  const value=(n:number|null|undefined,percent=false)=>
    typeof n==="number"&&Number.isFinite(n)?(percent?(100*n).toFixed(2)+"%":n.toFixed(2)):"—";
  return <small className="r33-forecast">
    <span>MSD <b>{value(msd)}</b></span>
    <span title="Precisión normalizada estimada para este rate si completas el chart">ACC predicha <b>{value(point,true)}</b></span>
  </small>;
}
function duration(seconds:number){
  const t=Math.round(seconds);
  return Math.floor(t/60)+":"+String(t%60).padStart(2,"0");
}
function Preview({data,busy,send,quick=false}:{quick?:boolean;data:Filters;busy:boolean;send:(op:string,fields?:object)=>Promise<void>}){
  const [dirty,edit]=useState(false);
  useEffect(()=>edit(false),[data]);
  const {picks,limits,available,excluded}=data;
  function field(name:string,label:string){
    return <label key={name}>{label}
      <input name={name} type="number" min={name==="count"?1:0} max={name==="count"?12:undefined}
        step={name==="count"?1:"any"} placeholder={name==="count"?"12":"Sin límite"} defaultValue={limits[name]??""}/>
    </label>;
  }
  return <section className="r33-preview">
    <details open={dirty||Object.keys(limits).length>0}><summary>Filtros opcionales</summary>
    <form onChange={()=>edit(true)} onSubmit={e=>{
      e.preventDefault();
      const values:Record<string,number>={};
      new FormData(e.currentTarget).forEach((v,k)=>{if(v!=="")values[k]=Number(v)});
      void send("filter",{limits:values});
    }}>
      <fieldset disabled={busy}>
        <legend>Filtros de la lista</legend>
        <div className="r33-fields">{fields.map(([k,l])=>field(k,l))}</div>
        <div className="r33-controls">
          <button className="r33-primary" type="submit">Aplicar filtros</button>
          <button type="button" onClick={()=>void send("reset")}>Restablecer lista y filtros</button>
        </div>
      </fieldset>
    </form></details>
    <div className="r33-numbers" aria-live="polite">
      <b>{picks.length} charts · {duration(picks.reduce((sum,p)=>sum+p.values.duration,0))}</b>
      <span>{available} familias disponibles</span><span>{excluded.length} retiradas</span>
    </div>
    {dirty&&<p role="status">Aplica los cambios para actualizar la lista antes de iniciar.</p>}
    {!picks.length&&<p role="status">Sin coincidencias. Amplía los filtros o restablece la lista.</p>}
    <ol className="r33-list">{picks.map((p,i)=><li key={p.chart}>
      <span className="r33-index">{i+1}</span>
      <div className="r33-song"><strong>{p.title}</strong>
        <small>{p.dominant}</small>{forecast(p.values.overall,p.point)}
      </div>
      <b className="r33-rate">{p.rate.toFixed(2)}×</b><span>{duration(p.values.duration)}</span>
      <button disabled={busy||dirty} onClick={()=>void send("replace",{index:i+1})}>Omitir</button>
    </li>)}</ol>
    <p>Omitir busca un reemplazo para esta lista. No cuenta como intento.</p>
    {!quick&&<button className="r33-primary" disabled={busy||dirty||!picks.length} onClick={()=>void send("begin")}>Confirmar e iniciar ({picks.length})</button>}
  </section>
}

function Clock({since}:{since:string}) {
  const [now,setNow]=useState(Date.now);
  useEffect(()=>{const id=setInterval(()=>setNow(Date.now()),1000);return ()=>clearInterval(id)},[]);
  const sec=Math.max(0,Math.floor((now-Date.parse(since))/1000));
  return <time>{String(Math.floor(sec/60)).padStart(2,"0")}:{String(sec%60).padStart(2,"0")}</time>;
}

export function Sessions(){
  const [s,set]=useState<Session|null>(null);
  const [error,fail]=useState("");
  const [waiting,wait]=useState(false);
  const [confirm,ask]=useState("");
  const ticket=useRef(0);

  async function request(op?:string,fields:object={}){
    const n=++ticket.current;
    if(op){wait(true);ask("")}
    try{
      const next=await sessionRequest<Session>(op?{op,revision:s?.revision,...fields}:{});
      if(n===ticket.current){set(next);fail("")}
    }catch(e){if(n===ticket.current)fail(String(e))}
    finally{if(n===ticket.current)wait(false)}
  }
  useEffect(()=>{void request();return ()=>{ticket.current++}},[]);
  useEffect(()=>{
    if(!s?.busy||waiting||error)return;
    const id=setTimeout(()=>void request(),1200);
    return ()=>clearTimeout(id);
  },[s,waiting,error]);
  if(!s)return <section className="panel" role="status">{error||"Cargando sesión…"} {error&&<button onClick={()=>void request()}>Reintentar</button>}</section>;
  const {phase,items}=s, busy=waiting||s.busy;
  const [title,description]=guidance[phase], [op,action]=actions[phase];
  const resolved=items.filter(x=>!["pending","played","conflict"].includes(x.result)).length;
  const saved=items.filter(x=>x.saved).length;
  const clock=phase==="warmup"?s.warmup:phase==="active"?s.started:null;
  const active=phase==="active";
  const canClose=resolved===items.length&&!s.extra;
  const secondary=phase==="warmup"?"cancel":phase==="capture"||phase==="post"?"restore":active||phase==="closed"||phase==="preview"?"archive":"";
  if(phase==="quick"&&s.picks){
    async function quickAction(op:string, fields:object={}){
      if(!s?.picks)return;
      const excluded=op==="replace"?[...(s.excluded??[]),s.picks[(fields as {index:number}).index-1].family]:s.excluded;
      return request("quick",op==="reset"?{limits:{},excluded:[]}:
        {excluded,limits:s.limits,...(op==="filter"?fields:{})});
    }
    return <div className="r33">
      <section className="r33-hero">
        <div className="r33-heading"><h1>{title}</h1><button disabled={busy} onClick={()=>void request()}>Volver</button></div>
        <p>{description}</p><small>Selección del {s.asOf} · Ordena tus partidas como prefieras.</small>
        {error&&<p role="alert">{error}</p>}
      </section>
      <Preview quick key={JSON.stringify([s.limits,s.excluded])} data={s as Filters} busy={busy} send={quickAction}/>
    </div>
  }
  return <div className="r33">
    <ol className="r33-steps">{steps.map((name,i)=><li key={name} data-state={i<step[phase]?"done":i===step[phase]?"current":"next"}><span>{i<step[phase]?"✓":i+1}</span>{name}</li>)}</ol>
    <section className="r33-hero">
      <div className="r33-heading"><div><small>R33 · ETTERNA 4K</small><h1>{title}</h1></div>{clock&&<Clock since={clock}/>}</div>
      <p>{busy && (phase==="capture"||phase==="post"||phase==="warmup"||phase==="closed")
        ? "Espera a que termine la operación antes de abrir, cerrar o usar Etterna."
        : description}</p>
      {items.length>0&&<div className="r33-numbers">
        <b>Overall inicial {s.before?.toFixed(4)}</b><span>{saved} con score</span><span>{resolved} de {items.length} resueltos</span>
        {s.gain!=null&&<b>{s.gain>=0?"+":""}{s.gain.toFixed(5)} Overall · {s.verified} verificados</b>}
      </div>}
      {active&&<><progress value={resolved} max={items.length} aria-label="Resultados resueltos"/><p>Cierra Etterna y comprueba los scores antes de terminar. Puedes corregir las marcas hasta el cierre.</p></>}
      {s.report&&<p className="r33-path">{s.report}</p>}
      {busy&&<p role="status" className="r33-stage">{s.stage||"Procesando…"}</p>}
      {!!s.extra&&<p role="alert">Hay {s.extra} scores fuera de la selección. Revisa las dificultades y los rates.</p>}
      {(error||s.error)&&<p role="alert">{error||s.error} <button disabled={waiting} onClick={()=>void request()}>Actualizar vista</button></p>}
      <div className="r33-controls">
        {(phase==="idle"||phase==="done")&&<button disabled={busy} onClick={()=>void request("quick",{limits:{},excluded:[]})}>Lista rápida</button>}
        {phase!=="preview"&&<button className="r33-primary" disabled={busy} onClick={()=>void request(op)}>{action}</button>}
        {phase==="capture"&&<button disabled={busy} onClick={()=>void request("freeze")}>Iniciar sin revisar</button>}
        {active&&<button disabled={busy||!canClose} onClick={()=>ask("finish")}>Cerrar sesión</button>}
        {secondary&&<button disabled={busy} onClick={()=>secondary==="archive"?ask(secondary):void request(secondary)}>
          {secondary==="restore"?"Restaurar tema y volver":secondary==="archive"?"Archivar sin auditar":"Cancelar calentamiento"}
        </button>}
      </div>
      {confirm&&<div className="r33-confirm" role="group" aria-label="Confirmación">
        <p>{confirm==="finish"?"¿Etterna está cerrado? Se fijarán las anotaciones. Después no podrás cambiarlas.":"¿Archivar esta sesión sin auditoría? Se conservarán sus archivos, pero no podrás reanudarla en este panel."}</p>
        <button disabled={busy} onClick={()=>void request(confirm)}>Confirmar</button> <button onClick={()=>ask("")}>Volver</button>
      </div>}
    </section>
    {phase==="preview"&&s.picks&&<Preview key={s.revision} data={s as Filters} busy={busy} send={request}/>}
    {items.length>0&&<ol className="r33-list">{items.map(row=><li key={row.index}>
      <span className="r33-index">{String(row.index).padStart(2,"0")}</span>
      <div className="r33-song"><strong>{row.title}</strong><small>{[row.pack,row.difficulty].filter(Boolean).join(" · ")}</small>{forecast(row.msd,row.point)}</div>
      <b className="r33-rate">{row.rate.toFixed(2)}×</b>
      <span className="r33-result" data-saved={row.saved}>{status[row.result]}</span>
      {active&&!row.saved&&<div className="r33-options" role="group" aria-label={row.title}>
        {options.map(([key,label])=><button key={key} disabled={busy||!!confirm||row.result==="conflict"} aria-pressed={row.mark===key}
          onClick={()=>void request("mark",{index:row.index,result:row.mark===key?"pending":key})}>{label}</button>)}
      </div>}
    </li>)}</ol>}
  </div>
}
