/** Shared native/Dan plot lane scope; left=columns 1–2, right=3–4. */
export type LaneScope="all"|"left"|"right"|"0"|"1"|"2"|"3";
export function laneMatches(lane:number,scope:LaneScope):boolean{
 return scope==="all"||(scope==="left"?lane===0||lane===1:scope==="right"?lane===2||lane===3:lane===Number(scope));
}
export type ManipSample=[row:number,lane:number,deviation:number];
export function manipMean(samples:readonly ManipSample[],scope:LaneScope):{value:number|null;count:number}{
 // A single lane is not a hand. Do not imply finger-specific MF.
 if(scope!=="all"&&scope!=="left"&&scope!=="right")return {value:null,count:0};
 let total=0,count=0;
 for(const s of samples)if(laneMatches(s[1],scope)&&Number.isFinite(s[2])&&s[2]>=0&&s[2]<=1.5){total+=s[2];count++}
 return {value:count?100*total/count:null,count};
}
