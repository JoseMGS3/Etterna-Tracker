import {useState} from "react";
import {snapshotHealth,exportHealth,updateProfile} from "./api";
import type {RuntimeStatus,HealthReport} from "./api";
import {useLocale} from "./locale";
const names:Record<string,[string,string]>={
 sqlite_integrity:["SQLite integrity","Integridad de SQLite"],foreign_keys:["Record references","Referencias entre registros"],
 required_metadata:["Published metadata","Metadatos publicados"],clears_shape:["Clears structure","Estructura de clears"],
 contribution_inputs_shape:["Contribution data","Datos de contribuciones"],play_count:["Score count","Cantidad de scores"],
 library_count:["Chart count","Cantidad de charts"],msd_coverage:["MSD coverage","Cobertura MSD"],
 native_rating_shape:["Native rating structure","Estructura del rating nativo"],calculated_ratings_shape:["Calculated Dan","Dan calculado"],
 final_ratings_shape:["Final Dan","Dan final"],dan_floor:["Dan and credential consistency","Consistencia de Dan y credenciales"],
 score_metric_consistency:["Score metrics","Métricas de scores"],skill_references:["Skillset scores","Scores por skillset"],
 dan_current:["Dan history reference","Referencia del historial Dan"],native_current:["Native history reference","Referencia del historial nativo"],
 dan_dates:["Dan dates","Fechas de Dan"],native_dates:["Native rating dates","Fechas del rating nativo"],
 dan_history_values:["Dan history values","Valores históricos Dan"],native_history_values:["Native history values","Valores históricos nativos"],
 dan_terminal_matches:["Dan terminal comparison","Comparación final Dan"],native_terminal_matches:["Native retrospective comparison","Comparación retrospectiva nativa"],
 snapshot_unavailable_or_invalid:["No readable publication","Publicación no disponible o inválida"]
};
export function Diagnostics({status,onRefresh}:{status:RuntimeStatus|null;onRefresh:()=>void}){
 const {t,lang}=useLocale(),[report,setReport]=useState<HealthReport|null>(null),[message,setMessage]=useState(""),[working,setWorking]=useState(false);
 async function run(action:"check"|"export"|"retry"){
  setWorking(true);setMessage("");
  try{
   if(action==="retry"){const job=await updateProfile();setMessage(job.accepted?t("Update requested.","Actualización solicitada."):job.reason??t("Update unavailable.","Actualización no disponible."));onRefresh()}
   else if(action==="export"){const x=await exportHealth();setReport(x.report);setMessage(t("Saved to: ","Guardado en: ")+x.path)}
   else setReport(await snapshotHealth());
  }catch(e){setMessage(String(e))}finally{setWorking(false)}
 }
 return <section className="panel settings-panel"><h2>{t("Diagnostics & recovery","Diagnóstico y recuperación")}</h2>
 <p className="muted">{t("Check the published snapshot without changing Etterna or your scores. Export only anonymous counts and check results.","Comprueba la publicación sin modificar Etterna ni tus scores. Exporta únicamente conteos anónimos y resultados de las comprobaciones.")}</p>
 <div className="health-actions"><button disabled={working||!!status?.busy} onClick={()=>void run("check")}>{t("Check data","Comprobar datos")}</button><button disabled={working||!!status?.busy} onClick={()=>void run("export")}>{t("Export diagnosis","Exportar diagnóstico")}</button><button disabled={working||!!status?.busy} onClick={()=>void run("retry")}>{t("Retry import","Reintentar importación")}</button></div>
 {working&&<p role="status">{t("Working…","Procesando…")}</p>}{message&&<p className="health-message" role="status">{message}</p>}
 {report&&<div aria-live="polite"><b>{report.ok?t("Consistency checks passed","Comprobaciones de consistencia aprobadas"):t("Data requires attention","Los datos requieren atención")}</b>
 <p className="muted">{t("Historical ratings may differ from current ratings. Warnings are not data corruption.","Los ratings históricos pueden diferir de los actuales. Las advertencias no indican corrupción.")}</p>
 <ul className="health-checks">{report.checks.map(x=><li key={x.code}><span>{names[x.code]?.[lang==="es"?1:0]??x.code}</span><strong className={"health-"+x.status}>{x.status==="ok"?t("OK","Correcto"):x.status==="warning"?t("Warning","Aviso"):t("Error","Error")}</strong></li>)}</ul></div>}
 </section>
}
