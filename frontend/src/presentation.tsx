import {useState} from "react";
import type {Side} from "./api";

// Mania Hub dan-images.ts (MIT), adapted to Tracker integer-start display labels.
// No +0.5 adjustment: the backend already emits the agreed five-tier label.
export function danImage(label:string|null|undefined,side:Side){
  if(!label)return null;
  const match=label.trim().match(/^(\d+)(?:st|nd|rd|th)?\s*([+-]{0,2})$/i);
  const greek=label.trim().match(/^(alpha|beta|gamma|delta|epsilon|zeta|eta|theta|iota|kappa)\s*([+-]{0,2})$/i);
  const parsed=match??greek;
  if(!parsed)return null;
  const level=parsed[1].toLowerCase(),tier=parsed[2];
  if(side==="ln"&&(!match||Number(level)<1||Number(level)>17))return null;
  if(side==="rc"&&match&&(Number(level)<1||Number(level)>10))return null;
  const suffix:Record<string,string>={"--":"-low","-":"-mid-low","+":"-mid-high","++":"-high","":""};
  if(!(tier in suffix))return null;
  return "/images/dans/"+(side==="ln"?"ln":"reform")+"/"+level+suffix[tier]+"."+(greek?"webp":"svg");
}

export function DanBadge({label,side}:{label?:string|null;side:Side}){
  const src=danImage(label,side);
  const [failed,setFailed]=useState<string|null>(null);
  return src&&failed!==src?<img className="dan-art" src={src} alt={label??""} title={label??""} onError={()=>setFailed(src)}/>:<span className="dan-fallback">{label??"—"}</span>;
}

// Native Rebirth colorByMSD, also used for SSR on the evaluation/selection UI.
export function msdColor(x:number|null|undefined){
  if(x==null||!Number.isFinite(x))return undefined;
  const h=((Math.max(95-x/40*150,-50)%360)+360)%360;
  const s=.9,v=.9,c=v*s,m=v-c,z=c*(1-Math.abs(h/60%2-1));
  const rgb=h<60?[c,z,0]:h<120?[z,c,0]:h<180?[0,c,z]:h<240?[0,z,c]:h<300?[z,0,c]:[c,0,z];
  return "rgb("+rgb.map(n=>Math.round((n+m)*255)).join(",")+")";
}
export const danColors:Record<string,string>={jack:"#ec6a9c",tech:"#83cf6b",speed:"#5ab2f2",stamina:"#ad6b5d",ln:"#f07474"};

/** The actual played rate, not the reference/course rate. */
export function RateBadge({rate}:{rate:number|null|undefined}){
 if(rate==null||!Number.isFinite(rate)||rate<=0)return null;
 const tone=rate<1?"slow":rate>1?"fast":"normal";
 return <span className={"rate-badge rate-"+tone} title={"Played rate: "+rate+"x"}>{rate.toFixed(2)}x</span>;
}
