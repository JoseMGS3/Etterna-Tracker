import React,{createContext,useContext,useState,useEffect} from "react";
type Language="en"|"es";
const Locale=createContext<{lang:Language;setLang:(l:Language)=>void;t:(en:string,es:string)=>string}>({lang:"en",setLang:()=>{},t:en=>en});
export function LocaleProvider({children}:{children:React.ReactNode}){
 const [lang,setLang]=useState<Language>(()=>{try{return localStorage.getItem("tracker-language")==="es"?"es":"en"}catch{return "en"}});
 useEffect(()=>{document.documentElement.lang=lang;try{localStorage.setItem("tracker-language",lang)}catch{}},[lang]);
 return <Locale.Provider value={{lang,setLang,t:(en,es)=>lang==="es"?es:en}}>{children}</Locale.Provider>
}
export const useLocale=()=>useContext(Locale);
export function LanguagePicker(){
 const {lang,setLang}=useLocale();
 return <select aria-label="Language / Idioma" value={lang} onChange={e=>setLang(e.target.value==="es"?"es":"en")}><option value="en">English</option><option value="es">Español</option></select>
}
