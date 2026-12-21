import {LanguagePicker,useLocale} from "./locale";
import {useEffect,useState} from "react";
import {runtimeSettings,discoverEtterna,saveSettings,updateProfile} from "./api";
import type {RuntimeStatus} from "./api";
import {UpdateStrip} from "./settings";
import "./first-run.css";

type Discovery=Awaited<ReturnType<typeof discoverEtterna>>;
type Props={status:RuntimeStatus;error:string;refresh:()=>Promise<void>;settings:()=>void};

export function FirstRun({status,error,refresh,settings}:Props){
  const {t}=useLocale();
  const [root,chooseRoot]=useState("");
  const [profile,chooseProfile]=useState("");
  const [result,show]=useState<Discovery|null>(null);
  const [message,notify]=useState("");
  const [attempt,rescan]=useState(0);
  const [ready,setReady]=useState(false);
  const [saving,save]=useState(false);
  useEffect(()=>{
    let current=true;
    runtimeSettings().then(c=>{if(current){chooseRoot(c.root);chooseProfile(c.profile);setReady(true)}},
      e=>{if(current){notify(String(e));setReady(true)}});
    return ()=>{current=false};
  },[]);
  useEffect(()=>{
    if(!ready)return;
    let current=true;
    const id=setTimeout(()=>{
      discoverEtterna(root).then(r=>{
        if(!current)return;
        show(r);
        chooseProfile(p=>r.profiles.includes(p)?p:r.profiles.length===1?r.profiles[0]:"");
      },e=>{if(current)notify(String(e))});
    },250);
    return ()=>{current=false;clearTimeout(id)};
  },[root,attempt,ready]);
  function change(path:string){
    show(null);notify("");chooseRoot(path);chooseProfile("");rescan(x=>x+1);
  }
  const busy=status.busy||saving;
  const valid=!!result?.root&&result.cache&&result.profiles.includes(profile);
  async function start(){
    if(!valid||!result||busy)return;
    save(true);notify("");
    try{
      const saved=await saveSettings({root:result.root,profile});
      if(saved.blockers.length){notify(saved.blockers.join(" · "));return}
      const job=await updateProfile();
      if(!job.accepted)notify(job.reason||"Unable to start import");
    }catch(e){notify(String(e))}
    finally{await refresh();save(false)}
  }
  return <main className="first-run">
    <div className="welcome-brand">ETTERNA-TRACKER / 4K <LanguagePicker/></div>
    <h1>{t("Set up your tracker","Configura tu tracker")}</h1>
    <p>{t("Choose your local profile. Tracker reads saved scores and keeps its own databases outside Etterna.","Elige tu perfil local. Tracker lee los scores guardados y conserva sus bases de datos fuera de Etterna.")}</p>
    <fieldset disabled={busy||!ready}>
      <legend>{t("1 · Find Etterna","1 · Encuentra Etterna")}</legend>
      <label>{t("Installation folder or Etterna.exe","Carpeta de instalación o Etterna.exe")}
        <input placeholder={t("Paste the path to your game","Pega la ruta del juego")} value={root} onChange={e=>change(e.target.value)}/>
      </label>
      <div className="installations">
        {result?.roots.map(path=><button key={path} aria-pressed={path===result.root} onClick={()=>change(path)}>{path}</button>)}
        <button onClick={()=>{notify("");show(null);rescan(x=>x+1)}}>{t("Scan again","Buscar de nuevo")}</button>
      </div>
      {!result&&!message&&<p role="status">{t("Searching…","Buscando…")}</p>}
      {result&&!result.root&&<p>{result.roots.length?t("Select an installation.","Selecciona una instalación."):t("Look for the folder containing Songs and Save/LocalProfiles.","Busca la carpeta que contiene Songs y Save/LocalProfiles.")}</p>}
      {result?.root&&!result.cache&&<p role="alert">{t("Open Etterna, let it load your songs and close it to create Cache/cache.db. Then scan again.","Abre Etterna, espera a que cargue los charts y ciérralo para crear Cache/cache.db. Después vuelve a buscar.")}</p>}
    </fieldset>
    {result?.root&&<fieldset disabled={busy}>
      <legend>{t("2 · Select your profile","2 · Elige tu perfil")}</legend>
      {result.profiles.length===0&&<p>{t("Create a local profile in Etterna, save it and scan again.","Crea un perfil local en Etterna, guárdalo y vuelve a buscar.")}</p>}
      {result.profiles.map(path=><label className="profile-choice" key={path}>
        <input type="radio" name="profile" checked={profile===path} onChange={()=>chooseProfile(path)}/>
        <span>{result.names[path]||"Local player"}<small>{path}</small></span>
      </label>)}
    </fieldset>}
    <div className="installations">
      <button className="import-now" disabled={!valid||busy} onClick={()=>void start()}>{busy?t("Preparing your library…","Preparando biblioteca…"):t("Import scores","Importar scores")}</button>
      <button disabled={busy} onClick={settings}>{t("Advanced settings","Configuración avanzada")}</button>
    </div>
    {message&&<p role="alert">{message}</p>}
    {(error||status.busy||status.update.state==="error"||status.update.state==="pending")&&<UpdateStrip status={status} error={error}/>}
  </main>
}
