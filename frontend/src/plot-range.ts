/** Backend traces are sorted by native row or Dan note time. Inclusive bounds,
 * stable ties (first in original order), no sampling or judgment changes. */
export function lower<T>(rows:readonly T[],at:number,key:(e:T)=>number){
 let lo=0,hi=rows.length;
 while(lo<hi){const m=(lo+hi)>>>1;if(key(rows[m])<at)lo=m+1;else hi=m}
 return lo;
}
export function upper<T>(rows:readonly T[],at:number,key:(e:T)=>number){
 let lo=0,hi=rows.length;
 while(lo<hi){const m=(lo+hi)>>>1;if(key(rows[m])<=at)lo=m+1;else hi=m}
 return lo;
}
export function section<T>(rows:readonly T[],a:number,b:number,key:(e:T)=>number){
 return rows.slice(lower(rows,a,key),upper(rows,b,key));
}
export function nearest<T>(rows:readonly T[],at:number,key:(e:T)=>number):T|null{
 if(!rows.length)return null;
 const i=lower(rows,at,key);
 const right=i<rows.length?rows[i]:null;
 if(i===0)return right;
 const left=rows[lower(rows,key(rows[i-1]),key)];
 return right!==null&&Math.abs(key(right)-at)<Math.abs(key(left)-at)?right:left;
}
