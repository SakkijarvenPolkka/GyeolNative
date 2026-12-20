// Independent oracles use exact integers and alternative recurrences.
export function knapsack(items,cap,seed){
  let old=Array(cap+1).fill(0);
  for(let i=0;i<items;i++){
    const weight=1+(13*i+seed)%23,value=5+(29*i+7*seed)%73;
    old=old.map((p,j)=>j<weight?p:Math.max(p,old[j-weight]+value));
  }
  return old[cap];
}
export function pathCost(width,height,seed){
  // Reverse direction and a separate row to avoid identical data dependencies.
  let next=Array(width+1).fill(Infinity);
  next[width-1]=0;
  for(let y=height-1;y>=0;y--){
    const curr=Array(width+1).fill(Infinity);
    for(let x=width-1;x>=0;x--){
      const cost=1+((x+29)*(y+17)-29*17+seed)%31;
      curr[x]=cost+Math.min(next[x],curr[x+1]);
    }
    next=curr;
  }
  return next[0];
}
export const inputs={
  triangular:[8000000],squares:[2000000],multiples:[2000000],sum32:[200000],
  update4:[500000],scatter:[200000],route:[512,256,17],packing:[2000,255,7]
};
export function oracle(name,values=inputs[name]){
  const n=BigInt(values[0]);
  const tri=x=>x*(x+1n)/2n;
  const mult=d=>d*tri(n/d);
  switch(name){
    case 'triangular':return tri(n);
    case 'squares':return n*(n+1n)*(2n*n+1n)/6n;
    case 'multiples':return mult(3n)+mult(5n)-mult(15n);
    case 'sum32':return 176n*n;
    case 'update4':return n/4n*10n+tri(n%4n);
    case 'scatter':return n+n/256n+(n%256n>17n?1n:0n);
    case 'packing':return BigInt(knapsack(...values));
    case 'route':return BigInt(pathCost(...values));
    default:throw Error(name);
  }
}
